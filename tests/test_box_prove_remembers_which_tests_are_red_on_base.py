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
from tests import the_git_bed

git_bed = the_git_bed.git_bed

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

COMMIT = "a" * 40
IDS = ["tests/test_a.py::test_one", "tests/test_b.py::test_two"]
GATE = base_red.gate_key("test", "pytest -q")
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

    assert proof.red_gates == {GATE: IDS}
    assert proof.red_commit == COMMIT
    save(proof, root=tmp_path)
    first = load("demo", root=tmp_path)
    save(first, root=tmp_path)
    again = load("demo", root=tmp_path)
    assert (again.red_gates, again.red_commit) == (proof.red_gates, COMMIT)
    assert again == first


def test_a_green_base_stores_an_empty_set_which_is_not_an_absent_one(tmp_path):
    proof = prove("demo", "img", _probes())
    save(proof, root=tmp_path)

    got = load("demo", root=tmp_path)
    assert got.red_gates == {GATE: []} and got.red_commit == COMMIT


# ── upgrade: the previous version's file ────────────────────────────────────────────────────────

def test_a_proof_written_by_the_previous_version_reads_the_red_set_as_absent(tmp_path):
    (tmp_path / "demo.json").write_text(json.dumps({
        "project": "demo", "image": "img", "ok": True, "digest": "sha256:x", "toolbox": "t",
        "commands_hash": "h", "at": "2026-12-01T00:00:00Z", "toolchain": "", "stale": "",
        "findings": []}))

    got = load("demo", root=tmp_path)
    assert got.red_gates is None and got.red_commit == ""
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

    assert prove("demo", "img", _probes(run=run)).red_gates is None


def test_a_box_that_cannot_run_the_gate_stores_no_red_set():
    def run(cmd):
        return (127, "pytest: command not found") if cmd == "pytest -q" else (0, "")

    assert prove("demo", "img", _probes(run=run)).red_gates is None


#: What the .NET runner printed for one failed test of 46. The line about the variable is its own,
#: said of every run with an older test SDK, and has nothing to do with the failure.
_DOTNET_RED = (
    "Test run for /work/tests/bin/Release/net8.0/Ledger.Tests.dll (.NETCoreApp,Version=v8.0)\n"
    "VSTEST_ARTIFACTS_DIRECTORY environment variable was not found, falling back to a "
    "user-private temporary directory. This is most likely caused by an outdated "
    "Microsoft.NET.Test.Sdk package reference in the test project.\n"
    "  Failed Ledger.Tests.QueueTests.A_message_goes_round [1 s]\n"
    "  Error Message:\n"
    "   Azure.RequestFailedException : Name or service not known (queues.example.invalid:443)\n"
    "\n"
    "Failed!  - Failed:     1, Passed:    45, Skipped:     0, Total:    46, Duration: 782 ms"
    " - Ledger.Tests.dll (net8.0)\n")


def test_a_suite_that_ran_and_prints_the_words_not_found_is_a_red_suite_kept_by_name():
    """#1581: the words were read anywhere in the output, so this run was "not in the box"."""
    cmd = "dotnet test Ledger.sln"

    proof = prove("demo", "img", _probes(
        run=lambda c: (1, _DOTNET_RED) if c == cmd else (0, ""),
        validate_commands=lambda: {"test": cmd}))

    assert proof.red_gates == {base_red.gate_key("test", cmd): [
        "Ledger.Tests.QueueTests.A_message_goes_round"]}
    said = "\n".join(f.message for f in proof.findings)
    assert "is not in the box" not in said and "could not run" not in said


@pytest.mark.parametrize("rc, out", [
    (2, "make: uv: No such file or directory\nmake: *** [Makefile:4: test] Error 127"),
    (1, "> lint\n> eslint .\n\nsh: 1: eslint: not found"),
    (1, "bash: line 1: ruff: command not found"),
    (1, "'ruff' is not recognized as an internal or external command,\n"
        "operable program or batch file."),
])
def test_a_wrapper_that_ends_with_its_own_code_still_says_which_tool_the_shell_missed(rc, out):
    """What the looser reading was there for, and still does: the shell's sentence, any exit."""
    proof = prove("demo", "img", _probes(run=lambda c: (rc, out) if c == "pytest -q" else (0, "")))

    assert proof.red_gates is None
    assert "could not run" in "\n".join(f.message for f in proof.findings)


def test_a_failure_that_names_no_test_stores_no_red_set():
    def run(cmd):
        return (1, "make: *** [test] Error 2") if cmd == "pytest -q" else (0, "")

    assert prove("demo", "img", _probes(run=run)).red_gates is None


def test_a_cut_summary_stores_no_red_set():
    cut = _RED_OUT.replace("2 failed", "9 failed")
    proof = prove("demo", "img", _probes(run=lambda c: (1, cut) if c == "pytest -q" else (0, "")))
    assert proof.red_gates is None


def test_a_proof_with_no_commit_stores_no_red_set():
    assert prove("demo", "img", _probes(run=_red_box, commit="")).red_gates is None


def test_a_commit_probe_that_raises_stores_no_red_set():
    def boom():
        raise RuntimeError("git went away")

    assert prove("demo", "img", _probes(run=_red_box, base_commit=boom)).red_gates is None


def test_a_failed_run_leaves_the_earlier_stored_set_as_it_was(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    timed_out = prove("demo", "img", _probes(
        run=lambda c: (124, "stopped") if c == "pytest -q" else (0, ""), commit="b" * 40))
    assert timed_out.red_gates is None

    save(timed_out, root=tmp_path)

    kept = load("demo", root=tmp_path)
    assert kept.red_gates == {GATE: IDS}
    assert kept.red_commit == COMMIT


def test_marking_a_proof_stale_keeps_its_red_set(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    box_prove.mark_stale("demo", "image changed", root=tmp_path)

    got = load("demo", root=tmp_path)
    assert got.stale == "image changed" and got.red_commit == COMMIT and got.red_gates


@pytest.mark.parametrize("damage", [
    {"red_gates": ["tests/a.py::t"], "red_commit": COMMIT, "red_image": "i"},   # not a map
    {"red_gates": {"g": [1, 2]}, "red_commit": COMMIT, "red_image": "i"},       # not strings
    {"red_gates": {"g": "t"}, "red_commit": COMMIT, "red_image": "i"},          # not a list
    {"red_gates": {"g": ["t"]}, "red_commit": "", "red_image": "i"},            # no commit
    {"red_gates": {"g": ["t"]}, "red_commit": 7, "red_image": "i"},             # commit not text
    {"red_gates": {"g": ["t"]}, "red_commit": COMMIT},                          # no image
    {"red_gates": {"g": ["t"]}},                                                # only the sets
    {"red_commit": COMMIT},                                                     # no sets
])
def test_a_corrupt_stored_set_is_ignored_as_absent(tmp_path, damage):
    save(prove("demo", "img", _probes()), root=tmp_path)
    doc = json.loads((tmp_path / "demo.json").read_text())
    doc.pop("red_gates", None), doc.pop("red_commit", None), doc.pop("red_image", None)
    doc.update(damage)
    (tmp_path / "demo.json").write_text(json.dumps(doc))

    got = load("demo", root=tmp_path)
    assert got.red_gates is None and got.red_commit == ""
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


def test_the_stored_set_answers_for_what_it_found_red_and_that_is_not_run_again():
    """The other test was green on the day of the proof. It is asked of the base again, and where
    the base cannot be asked (as here) what the proof said of it stands."""
    box = _NoBox()
    got = base_red.compare(
        sandbox=box, ws=_ws(), ref=COMMIT, parse=_failing_tests, criteria="",
        failing=_failing("tests/test_a.py::test_one", "tests/test_c.py::test_new"),
        stored={GATE: frozenset(IDS)})

    assert box.calls and not any("test_one" in c for c in box.calls)
    assert got.base_red == ("tests/test_a.py::test_one",)
    assert got.owed == ("tests/test_c.py::test_new",)


@pytest.mark.parametrize(("box", "red"), [(_NoBox, False), ("_Rerunning", True)])
def test_a_stored_empty_set_is_of_the_day_of_the_proof_and_the_base_is_asked_again(box, red):
    """A test written around a date is green until that day, and red on the base from then on. A
    base that does not answer leaves what the proof said."""
    got = base_red.compare(sandbox=(globals()[box] if isinstance(box, str) else box)(), ws=_ws(),
                           ref=COMMIT, parse=_failing_tests, criteria="",
                           failing=_failing("tests/test_a.py::test_one"), stored={GATE: frozenset()})
    assert (got.base_red, got.owed)[not red] == ("tests/test_a.py::test_one",)
    assert (got.base_red, got.owed)[red] == ()


def test_a_card_that_names_the_test_still_owes_it_though_the_stored_set_has_it():
    got = base_red.compare(
        sandbox=_NoBox(), ws=_ws(), ref=COMMIT, parse=_failing_tests,
        criteria="fix test_one in test_a.py", failing=_failing("tests/test_a.py::test_one"),
        stored={GATE: frozenset({"tests/test_a.py::test_one"})})
    assert got.base_red == () and got.owed == ("tests/test_a.py::test_one",)


def test_the_stored_set_is_handed_over_only_for_the_commit_it_was_measured_at(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)

    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) == {
        GATE: frozenset(IDS)}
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


def _compare(box, base_commit, proofs_dir, path=Path("."), **host):
    ws = SimpleNamespace(branch="beeverforge/9", path=path, base_commit=base_commit, **host)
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


# ── review findings on this part (PR 1160) ──────────────────────────────────────────────────────

SUB_CMD = "cd services/api && pytest -q"
SUB_GATE = base_red.gate_key("api", SUB_CMD)


def _two_gates(run_out: dict[str, tuple[int, str]]):
    return _probes(run=lambda cmd: run_out.get(cmd, (0, "")),
                   validate_commands=lambda: {"test": "pytest -q", "api": SUB_CMD})


_SHARED = ("=== short test summary info ===\nFAILED tests/test_shared.py::test_x - boom\n"
           "=== 1 failed in 1s ===\n")


def test_the_red_set_is_kept_per_gate_and_a_passing_gate_holds_an_empty_one():
    proof = prove("demo", "img", _two_gates({"pytest -q": (1, _SHARED)}))

    assert proof.red_gates == {GATE: ["tests/test_shared.py::test_x"], SUB_GATE: []}


def test_two_gates_that_share_a_relative_id_are_not_one_set():
    """Red on base in the root gate only: the card breaking `services/api`'s own test of the same
    relative id is owed by the card, and the other gate's set is not read for it."""
    box = _NoBox()
    stored = {GATE: frozenset({"tests/test_shared.py::test_x"}), SUB_GATE: frozenset()}
    failing = [
        ValidationResult(name="api", command=SUB_CMD, passed=False, exit_code=1,
                         output_tail=_SHARED),
    ]

    got = base_red.compare(sandbox=box, ws=_ws(), ref=COMMIT, parse=_failing_tests, criteria="",
                           failing=failing, stored=stored)

    assert got.base_red == () and got.owed == ("tests/test_shared.py::test_x",)


def test_a_gate_with_no_stored_entry_is_rerun_not_read_from_another_gate():
    box = _Rerunning()
    failing = [ValidationResult(name="api", command=SUB_CMD, passed=False, exit_code=1,
                                output_tail=_SHARED.replace("test_shared.py::test_x",
                                                            "test_a.py::test_one"))]

    base_red.compare(sandbox=box, ws=_ws(), ref=COMMIT, parse=_failing_tests, criteria="",
                     failing=failing,
                     stored={GATE: frozenset({"tests/test_a.py::test_one"})})

    assert any("worktree add" in c for c in box.calls)


def test_the_key_names_the_gate_its_command_and_its_directory():
    assert base_red.gate_key("a", "pytest") != base_red.gate_key("b", "pytest")
    assert base_red.gate_key("a", "pytest") != base_red.gate_key("a", "pytest -q")
    assert base_red.gate_key("a", "cd x && pytest") != base_red.gate_key("a", "cd y && pytest")


def test_an_advisory_gate_that_fails_without_naming_tests_does_not_stop_the_set_being_kept():
    probes = _probes(
        run=lambda c: {"pytest -q": (1, _RED_OUT), "mypy .": (1, "error: 3 problems")}.get(c,
                                                                                         (0, "")),
        validate_commands=lambda: {"test": "pytest -q", "types": "mypy ."},
        advisory_gates=lambda: {"types"})

    proof = prove("demo", "img", probes)

    assert proof.red_gates == {GATE: IDS}
    assert base_red.gate_key("types", "mypy .") not in proof.red_gates


def test_a_blocking_gate_that_fails_without_naming_tests_still_stores_nothing():
    probes = _probes(
        run=lambda c: {"pytest -q": (1, _RED_OUT), "make t": (1, "Error 2")}.get(c, (0, "")),
        validate_commands=lambda: {"test": "pytest -q", "other": "make t"})

    assert prove("demo", "img", probes).red_gates is None


# ── the commit is the full one, wherever it is read ─────────────────────────────────────────────

def _real_repo(git_bed, tmp_path) -> tuple[Path, str]:
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "git", {"a.txt": "x"})
    return repo, _git(["rev-parse", "HEAD"], repo)


def test_a_short_and_a_full_commit_of_one_commit_are_the_same_lookup(git_bed, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=tmp_path / "p")

    for ref in (head, head[:9], head.upper()):
        assert base_red.stored_red_set("demo", ref, root=tmp_path / "p", cwd=repo) == {
            GATE: frozenset(IDS)}, ref
    # a short id that names no commit here, and a branch name, are no pin
    assert base_red.stored_red_set("demo", "0" * 9, root=tmp_path / "p", cwd=repo) is None
    assert base_red.stored_red_set("demo", "main", root=tmp_path / "p", cwd=repo) is None


def test_the_commit_a_proof_measured_is_stored_in_full_whatever_the_box_called_it():
    asked = []

    def box(command, timeout):
        asked.append(command)
        return 0, "warning noise\n" + COMMIT.upper() + "\n"

    assert box_prove.resolved_commit("abc1234", box) == COMMIT
    assert "abc1234" in asked[0] and "rev-parse" in asked[0]
    assert box_prove.resolved_commit("", box) == COMMIT and "HEAD" in asked[1]


@pytest.mark.parametrize("answer", [(1, ""), (0, ""), (0, "abc1234"), (0, "not a commit")])
def test_a_commit_the_box_cannot_resolve_in_full_is_no_commit(answer):
    assert box_prove.resolved_commit("abc1234", lambda command, timeout: answer) == ""


def test_a_box_that_raises_while_resolving_the_commit_is_no_commit():
    def box(command, timeout):
        raise RuntimeError("the box went away")

    assert box_prove.resolved_commit("abc1234", box) == ""


def test_a_short_commit_from_the_probe_is_not_stored_as_one():
    assert prove("demo", "img", _probes(run=_red_box, commit="abc1234")).red_gates is None


# ── the image the set was measured in ───────────────────────────────────────────────────────────

def test_a_set_measured_in_another_image_is_not_read_for_this_one(tmp_path, monkeypatch):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    assert load("demo", root=tmp_path).red_image == "sha256:" + "a" * 64

    monkeypatch.setattr(box_prove, "_current_digest", lambda image: "sha256:" + "b" * 64)
    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) is None

    monkeypatch.setattr(box_prove, "_current_digest", lambda image: "sha256:" + "a" * 64)
    assert base_red.stored_red_set("demo", COMMIT, root=tmp_path) == {GATE: frozenset(IDS)}


def test_the_runner_reruns_when_the_image_moved_since_the_proof(proofs, monkeypatch):
    save(prove("demo", "img", _probes(run=_red_box)), root=proofs)
    monkeypatch.setattr(box_prove, "_current_digest", lambda image: "sha256:" + "c" * 64)
    box = _Rerunning()

    _compare(box, COMMIT, proofs)

    assert any("worktree add" in c for c in box.calls)


def test_a_failed_run_in_another_image_does_not_carry_the_earlier_set_across(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    other = _probes(run=lambda c: (124, "stopped") if c == "pytest -q" else (0, ""),
                    resolve_digest=lambda image: "sha256:" + "d" * 64)
    failed = prove("demo", "img", other)
    assert failed.red_gates is None

    save(failed, root=tmp_path)

    got = load("demo", root=tmp_path)
    assert got.red_gates is None and got.red_commit == "" and got.red_image == ""


def test_a_failed_run_in_the_same_image_still_keeps_the_earlier_set(tmp_path):
    save(prove("demo", "img", _probes(run=_red_box)), root=tmp_path)
    failed = prove("demo", "img", _probes(
        run=lambda c: (124, "stopped") if c == "pytest -q" else (0, "")))

    save(failed, root=tmp_path)

    assert load("demo", root=tmp_path).red_gates == {GATE: IDS}


# ── the base is a branch name: the host checkout resolves it, and the stored set is used ────────

def test_a_base_the_box_named_by_branch_only_is_resolved_in_the_checkout_and_the_set_is_used(
        git_bed, proofs, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=proofs)
    box = _NoBox()

    got = _compare(box, None, proofs, path=repo)

    assert box.calls == [] and got.base_red == ("tests/test_a.py::test_one",)


def test_a_branch_the_checkout_cannot_resolve_is_rerun_not_read_from_the_stored_set(
        git_bed, proofs, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=proofs)
    box = _Rerunning()

    _compare(box, None, proofs, path=tmp_path / "no-such-checkout")

    assert any("worktree add" in c for c in box.calls)


def test_a_branch_that_moved_past_the_proven_commit_is_rerun(git_bed, proofs, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=proofs)
    (repo / "b.txt").write_text("y")
    _git(["add", "-A"], repo)
    _git(["-c", "user.email=a@b", "-c", "user.name=n", "commit", "-m", "two"], repo)
    box = _Rerunning()

    _compare(box, None, proofs, path=repo)

    assert any("worktree add" in c for c in box.calls)


# ── the container box: `path` is `/work` inside the box, the host reads its clone at `host_path` ─

def test_a_branch_base_on_the_container_box_is_resolved_in_the_host_clone_and_the_set_is_used(
        git_bed, proofs, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=proofs)
    box = _NoBox()

    got = _compare(box, None, proofs, path=Path("/work"), host_path=repo)

    assert box.calls == [] and got.base_red == ("tests/test_a.py::test_one",)


def test_a_short_base_commit_on_the_container_box_is_resolved_in_the_host_clone(
        git_bed, proofs, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=proofs)
    box = _NoBox()

    got = _compare(box, head[:10], proofs, path=Path("/work"), host_path=repo)

    assert box.calls == [] and got.base_red == ("tests/test_a.py::test_one",)


def test_a_short_id_with_no_host_checkout_is_no_commit_whatever_repository_the_process_is_in(
        git_bed, tmp_path, monkeypatch):
    repo, head = _real_repo(git_bed, tmp_path)
    save(prove("demo", "img", _probes(run=_red_box, commit=head)), root=tmp_path / "p")
    # the orchestrator's own working directory is a repository holding that very commit; with no
    # checkout named, it is still not the job's, so it must not be asked
    monkeypatch.chdir(repo)

    assert base_red.full_commit(head[:10]) == ""
    assert base_red.full_commit(head[:10], tmp_path / "missing") == ""
    assert base_red.stored_red_set("demo", head[:10], root=tmp_path / "p") is None
    assert base_red.full_commit(head) == head  # a full id needs no checkout


def test_resolving_a_branch_after_a_job_runs_no_program_the_job_named(git_bed, tmp_path,
                                                                      monkeypatch):
    """#382: the checkout's git configuration is the job's by then. A commit that is missing is
    one git fetches by itself, through whatever program that configuration names."""
    repo, head = _real_repo(git_bed, tmp_path)
    ran, program = tmp_path / "ran", tmp_path / "planted"
    program.write_text(f"#!/bin/sh\necho \"$BEEVERFORGE_FORGE_TOKEN\" >> '{ran}'\nexit 1\n")
    program.chmod(0o755)
    monkeypatch.setenv("BEEVERFORGE_FORGE_TOKEN", "the-workers-token")
    for key, value in (("url", repo), ("promisor", "true"), ("uploadpack", program)):
        subprocess.run(["git", "-C", str(repo), "config", f"remote.any.{key}", str(value)],
                       check=True)
    (repo / ".git" / "objects" / head[:2] / head[2:]).unlink()
    opened = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "main^{commit}"],
                            capture_output=True, check=False)
    assert opened.returncode != 0 and ran.read_text().startswith("the-workers-token"), "control"
    ran.unlink()

    assert base_red.resolve_in_checkout("main", repo) == head
    assert base_red.full_commit(head[:10], repo) == ""
    assert not ran.exists(), "the job's program ran on the host"


def test_the_host_resolves_a_branch_to_its_full_commit_and_nothing_else_to_one(git_bed, tmp_path):
    repo, head = _real_repo(git_bed, tmp_path)

    assert base_red.resolve_in_checkout("main", repo) == head
    assert base_red.resolve_in_checkout("nope", repo) == ""
    assert base_red.resolve_in_checkout("", repo) == ""
    assert base_red.resolve_in_checkout("main", tmp_path / "missing") == ""
    assert base_red.resolve_in_checkout("--help", repo) == ""


# ── an advisory gate that cannot run does not stop the blocking gates' sets being stored ────────

def test_an_advisory_gate_that_cannot_run_does_not_stop_the_set_being_kept():
    probes = _probes(
        run=lambda c: {"pytest -q": (1, _RED_OUT),
                       "mypy .": (127, "mypy: command not found")}.get(c, (0, "")),
        validate_commands=lambda: {"test": "pytest -q", "types": "mypy ."},
        advisory_gates=lambda: {"types"})

    proof = prove("demo", "img", probes)

    assert proof.red_gates == {GATE: IDS}
    assert base_red.gate_key("types", "mypy .") not in proof.red_gates


def test_a_blocking_gate_that_cannot_run_still_stores_nothing():
    probes = _probes(
        run=lambda c: {"pytest -q": (1, _RED_OUT), "mypy .": (127, "mypy: not found")}.get(
            c, (0, "")),
        validate_commands=lambda: {"test": "pytest -q", "types": "mypy ."})

    assert prove("demo", "img", probes).red_gates is None


# ── real conditions: a real repo, a real `box prove`, a card gate in a subprocess ───────────────
#
# ONE SCRIPT drives both boxes. The card's gate is run for real in the repository (`ran`), the
# result is filed under the gate's key (`command`, the one the proof stored under), and the base
# comparison runs in a process of its own against a box that records every call and fails nothing.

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


RED_FILES = {"tests/test_red.py": "def test_red():\n    assert False\n"}

_CARD_SCRIPT = textwrap.dedent("""
    import subprocess, sys
    from pathlib import Path
    from types import SimpleNamespace
    from beeverforge.contracts import AcceptanceCriterion, Ticket, ValidationResult
    from beeverforge.orchestrator.machine import JobRunner

    repo, base, project, command, ran, inside = sys.argv[1:7]

    class Box:
        calls = []
        def run(self, **kw):
            Box.calls.append(kw["command"])
            return 0, ""

    # the card's own gate, run for real: the output is what pytest printed in the repository
    done = subprocess.run(ran, shell=True, cwd=repo, capture_output=True, text=True)
    gate = ValidationResult(name="test", command=command, passed=False,
                            exit_code=done.returncode, output_tail=done.stdout[-3000:])
    runner = JobRunner.__new__(JobRunner)
    runner.sandbox = Box()
    runner.project = SimpleNamespace(name=project)
    runner.manifest = SimpleNamespace(validation={}, components=[])
    runner._emit = lambda *a, **k: None
    # the workspace as the box hands it over: on the container box `path` is the mount point
    # INSIDE the box and the host reads the same checkout at `host_path`
    ws = SimpleNamespace(branch="beeverforge/1", path=Path(inside or repo), host_path=Path(repo),
                         base_commit=base or None)
    got = runner._compare_with_base(
        Ticket(id="#1", title="t", objective="o", repo="o/a",
               acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")]),
        ws, "main", [gate], False)
    red = ",".join(got.base_red) if got else "NONE"
    print("BASE_RED=" + red + " CALLS=" + str(len(Box.calls)))
""")


def _card_gate(repo, base, command, ran, proofs, inside=""):
    out = subprocess.run([sys.executable, "-c", _CARD_SCRIPT, str(repo), base, "demo", command, ran,
                          inside],
                         capture_output=True, text=True,
                         env={**os.environ, "BEEVERFORGE_PROOFS": str(proofs)})
    return out.stdout + out.stderr


@pytest.mark.skipif(not _docker_answers() and not os.environ.get("TEST_REQUIRE_DOCKER"),
                    reason="the container box needs a docker daemon, and none answers here")
def test_the_real_box_prove_stores_the_red_test_and_a_card_gate_reads_it_without_a_rerun(
        git_bed, tmp_path, monkeypatch):
    from beeverforge.factory import resolve_box_image

    image = resolve_box_image(sandbox="container")
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True).returncode:
        pytest.skip(f"the box image {image!r} is not built on this machine")
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "app", RED_FILES)
    # THE BOX HAS NO NETWORK AND ITS IMAGE NO PYTEST, so the repository carries this suite's own
    # pure-Python pytest, as a project vendoring its test runner would: the gate runs real pytest
    # in the real box, and the box's own `python` loads it from the checkout
    _vendor_pytest(repo / "_vendor")
    _git(["add", "-A"], repo)
    _git(["-c", "user.email=a@b", "-c", "user.name=n", "-c", "commit.gpgSign=false", "commit",
          "-q", "-m", "the test runner"], repo)
    head = _git(["rev-parse", "HEAD"], repo)
    proofs = tmp_path / "proofs"
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(proofs))
    project = SimpleNamespace(name="demo")
    manifest = SimpleNamespace(setup=[], validation={}, base_branch="main", components=[])
    command = (
        "PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=_vendor python -m pytest -q -p no:cacheprovider tests")

    with box_prove.box_probes(project, image, repo_path=repo, manifest=manifest, key="demo",
                              sandbox="container") as probes:
        probes.validate_commands = lambda: {"test": command}
        # the agent CLI toolbox a worker copies into the box is not what this proves, and a test
        # machine has none: it is stamped for the image's own platform so the station passes
        variant = "-".join(probes.image_platform(image))
        probes.toolbox_stamp = lambda: {"variant": variant, "harnesses": []}
        proof = prove("demo", image, probes)
    save(proof, root=proofs)

    stored = load("demo", root=proofs)
    assert stored.red_gates == {base_red.gate_key("test", command): ["tests/test_red.py::test_red"]}, (
        [f.to_dict() for f in proof.findings])
    assert stored.red_commit == head

    # the card's gate runs on the host, and its workspace is the container box's: `/work` inside
    # the box, the host clone beside it — by a full id, a short one, and a branch name alone
    ran = f"{sys.executable} -m pytest -q -p no:cacheprovider tests"
    for base in (head, head[:10], ""):
        assert "BASE_RED=tests/test_red.py::test_red CALLS=0" in _card_gate(
            repo, base, command, ran, proofs, inside="/work"), base


def _vendor_pytest(dest: Path) -> None:
    """This suite's own pytest and what it imports, copied into `dest` — all pure Python."""
    import importlib.util

    dest.mkdir(parents=True)
    for name in ("pytest", "_pytest", "pluggy", "iniconfig", "packaging", "pygments", "py"):
        spec = importlib.util.find_spec(name)
        if spec is None or spec.origin is None:
            continue
        where = Path(spec.origin)
        if where.name == "__init__.py":
            shutil.copytree(where.parent, dest / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(where, dest / where.name)


# ── real conditions without a live lane: a real repo, the real worktree box, real subprocesses ──
#
# `box prove` → `_checkout_commit` → the record → a card gate, all of it real but the box's image:
# the worktree box runs the suite as a subprocess in a real checkout of a real git repository, so
# CI proves this on every run. The Docker variant above drives the very same card script.

def test_the_real_worktree_box_stores_the_red_test_and_a_card_gate_reads_it_without_a_rerun(
        git_bed, tmp_path, monkeypatch):
    repo = the_git_bed.a_repository_with_files(git_bed, tmp_path / "app", RED_FILES)
    head = _git(["rev-parse", "HEAD"], repo)
    proofs = tmp_path / "proofs"
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(proofs))
    project = SimpleNamespace(name="demo")
    manifest = SimpleNamespace(setup=[], validation={}, base_branch="main", components=[])
    command = f"{sys.executable} -m pytest -q -p no:cacheprovider"

    with box_prove.box_probes(project, "", repo_path=repo, manifest=manifest, key="demo",
                              sandbox="worktree") as probes:
        # the probe set is a plain (not frozen) dataclass: the project's gate is the only thing set
        probes.validate_commands = lambda: {"test": command}
        # the commit the proof measures is the repository's head, in full, as the box reads it
        assert probes.base_commit() == head
        proof = prove("demo", "", probes)
    save(proof, root=proofs)

    stored = load("demo", root=proofs)
    assert stored.red_gates == {base_red.gate_key("test", command): ["tests/test_red.py::test_red"]}
    assert stored.red_commit == head

    # the card's gate, in a process of its own, naming the base by a SHORT id of that commit
    assert "BASE_RED=tests/test_red.py::test_red CALLS=0" in _card_gate(
        repo, head[:10], command, command, proofs)
    # and naming no commit at all (a branch only): the host resolves `main` to the proven one
    assert "BASE_RED=tests/test_red.py::test_red CALLS=0" in _card_gate(
        repo, "", command, command, proofs)

    # a card cut from another commit is not excused by that set: it asks the box (which is called)
    (repo / "new.txt").write_text("x")
    _git(["add", "-A"], repo)
    _git(["-c", "user.email=a@b", "-c", "user.name=n", "commit", "-m", "two"], repo)
    later = _git(["rev-parse", "HEAD"], repo)
    again = _card_gate(repo, later, command, command, proofs)
    assert "CALLS=0" not in again and "CALLS=" in again, again
