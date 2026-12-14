"""`box prove` remembers which tests are red on base (#1144, part b of #1123).

The proof stores the failing test IDs with the commit it measured them at. The comparison of part
a (#1143) uses that set when the card's base IS that commit — no box call — and reruns on the base
otherwise. A proof written before this carries no such field, which reads as ABSENT, never empty.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge import box_prove
from beeverforge.box_prove import Probes, load, prove, save
from beeverforge.contracts import ValidationResult
from beeverforge.orchestrator import base_red
from beeverforge.orchestrator.machine import _failing_tests

COMMIT = "a" * 40
_RED_OUT = ("=== short test summary info ===\n"
            "FAILED tests/test_a.py::test_one - assert False\n"
            "FAILED tests/test_b.py::test_two - boom\n"
            "=== 2 failed, 5 passed in 1.0s ===\n")


def _probes(run=None, commit=COMMIT, **kw) -> Probes:
    base = dict(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda image: {},
        run_in_box=run or (lambda cmd: (0, "")),
        harness_reachable=lambda: (True, ""),
        setup_commands=lambda: [],
        validate_commands=lambda: {"test": "pytest -q"},
        harness_name=lambda: "claude",
        base_commit=lambda: commit,
    )
    base.update(kw)
    return Probes(**base)


def _red_box(cmd):
    return (1, _RED_OUT) if cmd == "pytest -q" else (0, "")


# ── the proof stores the red set with its commit ────────────────────────────────────────────────

def test_a_proof_stores_the_failing_tests_and_the_commit_and_a_second_read_is_unchanged(tmp_path):
    proof = prove("demo", "img", _probes(run=_red_box))

    assert proof.red_set == ["tests/test_a.py::test_one", "tests/test_b.py::test_two"]
    assert proof.red_commit == COMMIT
    save(proof, root=tmp_path)
    first = load("demo", root=tmp_path)
    save(first, root=tmp_path)
    again = load("demo", root=tmp_path)
    assert (again.red_set, again.red_commit) == (proof.red_set, COMMIT)
    assert again == first


def test_a_green_base_stores_an_empty_set_which_is_not_an_absent_one(tmp_path):
    proof = prove("demo", "img", _probes())
    save(proof, root=tmp_path)

    got = load("demo", root=tmp_path)
    assert got.red_set == [] and got.red_commit == COMMIT


# ── upgrade: the previous version's file ────────────────────────────────────────────────────────

def test_a_proof_written_by_the_previous_version_reads_the_red_set_as_absent(tmp_path):
    (tmp_path / "demo.json").write_text(json.dumps({
        "project": "demo", "image": "img", "ok": True, "digest": "sha256:x", "toolbox": "t",
        "commands_hash": "h", "at": "2026-12-01T00:00:00Z", "toolchain": "", "stale": "",
        "findings": []}))

    got = load("demo", root=tmp_path)
    assert got.red_set is None and got.red_commit == ""
    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) is None


def test_the_file_is_still_a_proof_the_previous_version_reads(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    doc = json.loads((tmp_path / "demo.json").read_text())
    # the previous `load` reads these keys by name and ignores the rest
    for key in ("project", "image", "ok", "digest", "toolbox", "commands_hash", "at",
                "toolchain", "stale", "findings"):
        assert key in doc


# ── failure and cleanup ─────────────────────────────────────────────────────────────────────────

def test_a_run_that_times_out_stores_no_red_set(tmp_path):
    def run(cmd):
        return (124, "timed out after 60s") if cmd == "pytest -q" else (0, "")

    assert prove("demo", "img", _probes(run=run)).red_set is None


def test_a_box_that_cannot_run_the_gate_stores_no_red_set():
    def run(cmd):
        return (127, "pytest: command not found") if cmd == "pytest -q" else (0, "")

    assert prove("demo", "img", _probes(run=run)).red_set is None


def test_a_failure_that_names_no_test_stores_no_red_set():
    def run(cmd):
        return (1, "make: *** [test] Error 2") if cmd == "pytest -q" else (0, "")

    assert prove("demo", "img", _probes(run=run)).red_set is None


def test_a_cut_summary_stores_no_red_set():
    cut = _RED_OUT.replace("2 failed", "9 failed")
    proof = prove("demo", "img", _probes(run=lambda c: (1, cut) if c == "pytest -q" else (0, "")))
    assert proof.red_set is None


def test_a_proof_with_no_commit_stores_no_red_set():
    assert prove("demo", "img", _probes(run=_red_box, commit="")).red_set is None


def test_a_commit_probe_that_raises_stores_no_red_set():
    def boom():
        raise RuntimeError("git went away")

    assert prove("demo", "img", _probes(run=_red_box, base_commit=boom)).red_set is None


def test_a_failed_run_leaves_the_earlier_stored_set_as_it_was(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    timed_out = prove("demo", "img", _probes(
        run=lambda c: (124, "stopped") if c == "pytest -q" else (0, ""), commit="b" * 40))
    assert timed_out.red_set is None

    save(timed_out, root=tmp_path)

    kept = load("demo", root=tmp_path)
    assert kept.red_set == ["tests/test_a.py::test_one", "tests/test_b.py::test_two"]
    assert kept.red_commit == COMMIT


def test_marking_a_proof_stale_keeps_its_red_set(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    box_prove.mark_stale("demo", "image changed", root=tmp_path)

    got = load("demo", root=tmp_path)
    assert got.stale == "image changed" and got.red_commit == COMMIT and got.red_set


@pytest.mark.parametrize("damage", [
    {"red_set": "tests/a.py::t", "red_commit": COMMIT},       # not a list
    {"red_set": [1, 2], "red_commit": COMMIT},                # not strings
    {"red_set": ["tests/a.py::t"], "red_commit": ""},         # no commit
    {"red_set": ["tests/a.py::t"], "red_commit": 7},          # commit not a string
    {"red_set": ["tests/a.py::t"]},                           # half of the pair
    {"red_commit": COMMIT},                                   # the other half
])
def test_a_corrupt_stored_set_is_ignored_as_absent(tmp_path, damage):
    save(prove("demo", "img", _probes()), root=tmp_path)
    doc = json.loads((tmp_path / "demo.json").read_text())
    doc.pop("red_set", None), doc.pop("red_commit", None)
    doc.update(damage)
    (tmp_path / "demo.json").write_text(json.dumps(doc))

    got = load("demo", root=tmp_path)
    assert got.red_set is None and got.red_commit == ""
    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) is None


def test_a_file_cut_off_mid_write_is_no_proof_and_no_stored_set(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    text = (tmp_path / "demo.json").read_text()
    (tmp_path / "demo.json").write_text(text[: len(text) // 2])

    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) is None


def test_a_save_leaves_no_partial_file_beside_the_record(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["demo.json"]


# ── the comparison reads the stored set only for the commit it was measured at ──────────────────

class _NoBox:
    """A box that fails the test on any use: the comparison must not rerun."""

    def __init__(self):
        self.calls = []

    def run(self, *, workspace, command, timeout):
        self.calls.append(command)
        raise AssertionError(f"the box was called: {command}")


def _failing(*ids: str) -> list[ValidationResult]:
    lines = "".join(f"FAILED {i} - x\n" for i in ids)
    return [ValidationResult(name="test", command="pytest -q", passed=False, exit_code=1,
                             output_tail=f"{lines}=== {len(ids)} failed in 1s ===\n")]


def _ws():
    return SimpleNamespace(branch="beeverforge/9", path=Path("."))


def test_the_stored_set_answers_when_the_base_is_the_proven_commit_and_the_box_is_not_called():
    box = _NoBox()
    got = base_red.compare(
        sandbox=box, ws=_ws(), ref=COMMIT, parse=_failing_tests, criteria="",
        failing=_failing("tests/test_a.py::test_one", "tests/test_c.py::test_new"),
        stored=frozenset({"tests/test_a.py::test_one", "tests/test_b.py::test_two"}))

    assert box.calls == []
    assert got.base_red == ("tests/test_a.py::test_one",)
    assert got.owed == ("tests/test_c.py::test_new",)


def test_a_stored_empty_set_says_nothing_is_red_on_base_without_a_rerun():
    box = _NoBox()
    got = base_red.compare(sandbox=box, ws=_ws(), ref=COMMIT, parse=_failing_tests, criteria="",
                           failing=_failing("tests/test_a.py::test_one"), stored=frozenset())
    assert box.calls == [] and got.base_red == () and got.owed == ("tests/test_a.py::test_one",)


def test_a_card_that_names_the_test_still_owes_it_though_the_stored_set_has_it():
    got = base_red.compare(
        sandbox=_NoBox(), ws=_ws(), ref=COMMIT, parse=_failing_tests,
        criteria="fix test_one in test_a.py", failing=_failing("tests/test_a.py::test_one"),
        stored=frozenset({"tests/test_a.py::test_one"}))
    assert got.base_red == () and got.owed == ("tests/test_a.py::test_one",)


def test_the_stored_set_is_handed_over_only_for_the_commit_it_was_measured_at(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)

    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) == frozenset(
        {"tests/test_a.py::test_one", "tests/test_b.py::test_two"})
    assert base_red.stored_red_set("demo", "b" * 40, root=tmp_path) is None
    assert base_red.stored_red_set("demo", "main", root=tmp_path) is None
    assert base_red.stored_red_set("other", COMMIT, root=tmp_path) is None
    assert base_red.stored_red_set("demo", "", root=tmp_path) is None


def _runner(box, project="demo"):
    from beeverforge.orchestrator.machine import JobRunner

    runner = JobRunner.__new__(JobRunner)
    runner.sandbox = box
    runner.project = SimpleNamespace(name=project)
    runner.manifest = SimpleNamespace(validation={}, components=[])
    runner._emit = lambda *a, **k: None
    return runner


def _ticket():
    from beeverforge.contracts import AcceptanceCriterion, Ticket

    return Ticket(id="#9", title="t", objective="o", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")])


@pytest.fixture
def proofs(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path))
    return tmp_path


def _compare(box, base_commit, proofs_dir):
    ws = SimpleNamespace(branch="beeverforge/9", path=Path("."), base_commit=base_commit)
    return _runner(box)._compare_with_base(
        _ticket(), ws, "main", _failing("tests/test_a.py::test_one"), False)


def test_the_runner_uses_the_stored_set_when_its_base_commit_is_the_proven_one(proofs):
    save(prove("demo", "img", _probes(run=_red_box)), root=proofs)
    box = _NoBox()

    got = _compare(box, COMMIT, proofs)

    assert box.calls == [] and got.base_red == ("tests/test_a.py::test_one",)


class _Rerunning:
    def __init__(self):
        self.calls = []

    def run(self, *, workspace, command, timeout):
        self.calls.append(command)
        if "worktree add" in command:
            return 0, ""
        if "pytest" in command:
            return 1, "FAILED tests/test_a.py::test_one - x\n=== 1 failed in 1s ===\n"
        return 0, ""


def test_the_runner_reruns_on_base_when_the_commit_differs_and_never_uses_the_old_set(proofs):
    save(prove("demo", "img", _probes(run=_red_box)), root=proofs)
    box = _Rerunning()

    got = _compare(box, "c" * 40, proofs)

    assert any("worktree add" in c for c in box.calls)
    assert got.base_red == ("tests/test_a.py::test_one",)


def test_the_runner_reruns_on_base_when_the_proof_is_the_previous_versions(proofs):
    (proofs / "demo.json").write_text(json.dumps(
        {"project": "demo", "image": "img", "ok": True, "findings": []}))
    box = _Rerunning()

    _compare(box, COMMIT, proofs)

    assert any("worktree add" in c for c in box.calls)


def test_a_stored_set_does_not_survive_a_newer_base_on_the_same_proof(proofs):
    save(prove("demo", "img", _probes(run=_red_box)), root=proofs)
    save(prove("demo", "img", _probes(commit="d" * 40)), root=proofs)  # a later, green proof
    box = _Rerunning()

    _compare(box, COMMIT, proofs)  # the card's base is the older commit: its set is gone

    assert any("worktree add" in c for c in box.calls)


# ── real conditions: a real repo, the real `box prove`, a real subprocess gate ──────────────────

def _docker_answers() -> bool:
    if not shutil.which("docker"):
        return False
    try:
        return subprocess.run(["docker", "info"], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _git(args, cwd):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


_GATE_SCRIPT = textwrap.dedent("""
    import sys
    from pathlib import Path
    from types import SimpleNamespace
    from beeverforge.contracts import AcceptanceCriterion, Ticket, ValidationResult
    from beeverforge.orchestrator.machine import JobRunner, _failing_tests

    class Box:
        calls = []
        def run(self, **kw):
            Box.calls.append(kw["command"])
            return 1, "the box was called"

    runner = JobRunner.__new__(JobRunner)
    runner.sandbox = Box()
    runner.project = SimpleNamespace(name=sys.argv[2])
    runner.manifest = SimpleNamespace(validation={}, components=[])
    runner._emit = lambda *a, **k: None
    ws = SimpleNamespace(branch="beeverforge/1", path=Path("."), base_commit=sys.argv[1])
    red = ValidationResult(name="test", command="pytest -q", passed=False, exit_code=1,
                           output_tail="FAILED tests/test_red.py::test_red - x\\n"
                                       "=== 1 failed in 1s ===\\n")
    got = runner._compare_with_base(
        Ticket(id="#1", title="t", objective="o", repo="o/a",
               acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")]),
        ws, "main", [red], False)
    print("BASE_RED=" + ",".join(got.base_red) + " CALLS=" + str(len(Box.calls)))
""")


@pytest.mark.skipif(not _docker_answers() and not os.environ.get("TEST_REQUIRE_DOCKER"),
                    reason="the container box needs a docker daemon, and none answers here")
def test_the_real_box_prove_stores_the_red_test_and_a_card_gate_reads_it_without_a_rerun(
        tmp_path, monkeypatch):
    from beeverforge.factory import resolve_box_image

    image = resolve_box_image(sandbox="container")
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
        pytest.skip(f"the box image {image!r} is not built on this machine")
    repo = tmp_path / "app"
    (repo / "tests").mkdir(parents=True)
    (repo / "tests" / "test_red.py").write_text("def test_red():\n    assert False\n")
    _git(["init", "-b", "main"], repo)
    _git(["-c", "user.email=a@b", "-c", "user.name=n", "add", "-A"], repo)
    _git(["-c", "user.email=a@b", "-c", "user.name=n", "commit", "-m", "red base"], repo)
    head = _git(["rev-parse", "HEAD"], repo)
    proofs = tmp_path / "proofs"
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(proofs))
    project = SimpleNamespace(name="demo")
    manifest = SimpleNamespace(setup=[], validation={}, base_branch="main", components=[])

    with box_prove.box_probes(project, image, repo_path=repo, manifest=manifest, key="demo",
                              sandbox="container") as probes:
        probes.validate_commands = lambda: {"test": "python -m pytest -q"}
        proof = prove("demo", image, probes)
    save(proof, root=proofs)

    stored = load("demo", root=proofs)
    assert stored.red_set == ["tests/test_red.py::test_red"] and stored.red_commit == head

    out = subprocess.run([sys.executable, "-c", _GATE_SCRIPT, head, "demo"], capture_output=True,
                         text=True, env={**os.environ, "BEEVERFORGE_PROOFS": str(proofs)})
    assert "BASE_RED=tests/test_red.py::test_red CALLS=0" in out.stdout, out.stderr
