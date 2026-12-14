"""One project hold instead of N parks for a red base (#1145, part c of #1123).

Cards that fail on a test already red on `main` raise ONE hold on the project, naming the test IDs.
No card is parked for it. A later `box prove` of a newer base takes off the tests it measures green.
The last test drives two cards through the real poller, pre-flight and queue loop of
`beeverforge/testing/local_flow.py`, the real job runner, a real git repo and the real gate command
as a subprocess; only the forge, tracker and model are fakes.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_walking_skeleton as spine

from beeverforge import box_prove
from beeverforge.box_prove import Probes, prove
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.orchestrator import base_red, base_red_hold
from beeverforge.testing.local_flow import run_flow

A = "tests/test_a.py::test_a"
B = "tests/test_b.py::test_b"
GATE = base_red.gate_key("test", "pytest -q")
PROJECT = "testbed"


@pytest.fixture
def proofs(tmp_path, monkeypatch):
    folder = tmp_path / "proofs"
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(folder))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    return folder


def _proof(red: dict[str, list[str]] | None, commit: str = "b" * 40, at: str = "2999-01-01T00:00:00+00:00"):
    return SimpleNamespace(red_gates=red, red_commit=commit, at=at)


def _raise(card: str, tests=(A,), base="a" * 40, **kw):
    return base_red_hold.raise_hold(PROJECT, base=base, tests=tests, card=card, **kw)


# ── one hold, however many cards ─────────────────────────────────────────────────────────────────

def test_two_cards_on_the_same_red_test_make_one_hold_and_the_second_adds_none(proofs):
    first = _raise("#1")
    second = _raise("#2")

    assert first is not None and first[1] is True
    assert second is not None and second[1] is False  # already up: nothing new to say
    hold = base_red_hold.load(PROJECT)
    assert hold.tests == (A,) and hold.cards == ("#1", "#2")
    assert hold.text() == f"main is red in the box: {A}"
    assert len(list(proofs.glob("*.base-red-hold"))) == 1


def test_a_second_card_on_another_red_test_adds_it_to_the_same_hold(proofs):
    _raise("#1")
    _raise("#2", tests=(B,))

    assert base_red_hold.load(PROJECT).tests == (A, B)


# ── it clears when a later prove shows the tests green ───────────────────────────────────────────

def test_the_hold_clears_when_a_newer_base_shows_every_test_green(proofs):
    _raise("#1", tests=(A, B))

    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []})) is None
    assert base_red_hold.load(PROJECT) is None


def test_only_the_tests_that_turned_green_leave_the_hold(proofs):
    _raise("#1", tests=(A, B))

    left = base_red_hold.reconcile(PROJECT, _proof({GATE: [B]}))

    assert left.tests == (B,) and left.base == "b" * 40
    assert base_red_hold.load(PROJECT).text() == f"main is red in the box: {B}"


def test_a_hold_for_a_moved_base_is_rechecked_at_the_next_prove_not_cleared_by_age(proofs):
    _raise("#1")
    path = base_red_hold.path_of(PROJECT)
    old = json.loads(path.read_text())
    old["raised_at"] = old["updated_at"] = "2001-01-01T00:00:00+00:00"
    path.write_text(json.dumps(old))

    # no prove: a year later it is still up
    assert base_red_hold.load(PROJECT).tests == (A,)
    # a prove of another commit that still has the test red keeps it
    assert base_red_hold.reconcile(PROJECT, _proof({GATE: [A]}, commit="c" * 40)).tests == (A,)
    # and one that shows it green clears it
    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []}, commit="d" * 40)) is None


def test_a_prove_that_measured_nothing_leaves_the_hold_up(proofs):
    _raise("#1")

    assert base_red_hold.reconcile(PROJECT, _proof(None)).tests == (A,)  # failed or timed out
    assert base_red_hold.load(PROJECT).tests == (A,)


def test_a_proof_older_than_the_hold_says_nothing_of_it(proofs):
    _raise("#1")

    held = base_red_hold.reconcile(PROJECT, _proof({GATE: []}, at="2001-01-01T00:00:00+00:00"))

    assert held.tests == (A,)


def test_a_prove_that_raises_leaves_the_hold_and_the_proof_stands(proofs, monkeypatch):
    _raise("#1")

    def broken(*a, **k):
        raise RuntimeError("disk gone")

    monkeypatch.setattr(base_red_hold, "reconcile", broken)
    box_prove._re_check_the_hold(PROJECT, _proof({GATE: []}))  # must not raise

    assert base_red_hold.load(PROJECT).tests == (A,)


# ── upgrade ──────────────────────────────────────────────────────────────────────────────────────

def test_a_project_with_no_hold_record_starts_with_none(proofs):
    assert base_red_hold.load(PROJECT) is None
    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []})) is None
    assert not list(proofs.glob("*")) or not any(p.suffix == ".base-red-hold" for p in proofs.iterdir())


@pytest.mark.parametrize("text", ["{", "[]", '{"version": 99, "tests": ["x"], "base": "b", '
                                  '"cards": [], "earlier": []}',
                                  '{"version": 1, "tests": [], "base": "b", "cards": [], "earlier": []}'])
def test_a_damaged_or_unknown_record_is_ignored_not_misread(proofs, text):
    proofs.mkdir(parents=True)
    base_red_hold.path_of(PROJECT).write_text(text)

    assert base_red_hold.load(PROJECT) is None


def test_the_record_is_no_file_an_older_orchestrator_reads(proofs):
    _raise("#1")

    names = {p.name for p in proofs.iterdir()}
    assert f"{PROJECT}.base-red-hold" in names
    assert box_prove.load(PROJECT) is None  # the proof reader never meets it
    assert box_prove.mark_stale(PROJECT, "x") == 0


def _journal(folder: Path, issue: str, *, state: str, tail: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    events = [{"kind": "note", "message": "the failing gates", "data": {"gates": [
        {"name": "test", "output_tail": tail}]}},
        {"kind": "state", "message": state, "data": {"reason": "x"}}]
    (folder / f"{issue}-events.jsonl").write_text("\n".join(json.dumps(e) for e in events))


def test_cards_parked_before_this_change_are_listed_once_in_the_hold_text(proofs, tmp_path):
    journal = tmp_path / "journal"
    _journal(journal, "700", state="on_hold", tail=f"FAILED {A} - assert False")
    _journal(journal, "701", state="on_hold", tail="FAILED tests/test_other.py::test_z - boom")
    _journal(journal, "702", state="pr_open", tail=f"FAILED {A}")

    hold, first = _raise("#9", journal_dir=journal)
    again, _ = _raise("#10", journal_dir=journal)

    assert first and hold.earlier == ("#700",)
    assert again.earlier == ("#700",)  # once, not again
    assert "#700" in hold.text() and "resume" in hold.text()


# ── failure and cleanup ──────────────────────────────────────────────────────────────────────────

def test_a_hold_that_cannot_be_written_is_logged_and_raises_nothing(proofs, caplog):
    proofs.mkdir(parents=True)
    base_red_hold.path_of(PROJECT).mkdir()  # a directory where the file goes

    with caplog.at_level("WARNING", logger="beeverforge.base_red_hold"):
        got = _raise("#1")

    assert got is None
    assert "could not" in caplog.text


# ── real conditions: the poller, pre-flight and queue loop, a real repo and the real gate ────────

_GATE_COMMAND = f"{sys.executable} -m pytest -q -p no:cacheprovider tests"


def _git(args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


class _OpeningForge(spine.FakeForge):
    def __init__(self) -> None:
        super().__init__()
        self.all_opened: list[dict] = []

    def open_pr(self, *, head, base, title, body):
        self.all_opened.append({"head": head, "body": body})
        return f"https://forge/pr/{len(self.all_opened)}"


class _Agent:
    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "feature.py").write_text("x = 1\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log, **_):
        raise AssertionError("a failure red on base must spend no repair")


def _real_box(repo: Path):
    """The box of a proof: the real gate command, as a subprocess, in the real repo."""
    def run(cmd):
        done = subprocess.run(cmd, shell=True, cwd=repo, capture_output=True, text=True,
                              timeout=300)
        return done.returncode, done.stdout + done.stderr
    return run


def _probes(repo: Path, commit: str) -> Probes:
    return Probes(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda image: {}, run_in_box=_real_box(repo),
        harness_reachable=lambda: (True, ""), setup_commands=lambda: [],
        validate_commands=lambda: {"test": _GATE_COMMAND}, harness_name=lambda: "claude",
        base_commit=lambda: commit)


def test_two_cards_on_a_known_red_base_test_open_two_prs_under_one_hold_and_a_prove_clears_it(
        proofs, tmp_path):
    repo = spine.repo.__wrapped__(tmp_path)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert False, 'red on main'\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "a red test on main"], repo)
    _git(["push", "origin", "main"], repo)
    red_commit = _git(["rev-parse", "HEAD"], repo)

    forge = _OpeningForge()
    project = Project(name=PROJECT, repo_path=str(repo),
                      tracker=ProviderRef(kind="github", repo="testbed/app"))
    runners = {}

    def code(issue: str):
        ticket = Ticket(id=f"#{issue}", title="feature", objective="add x", repo="o/app",
                        acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")])
        runner = spine._runner(repo, spine.FakeTracker(ticket, assignees=["someone"]),
                               Manifest(validate={"test": _GATE_COMMAND}, repair_max_attempts=2),
                               tmp_path, agent=_Agent(), forge=forge)
        runner.project = project
        runners[issue] = runner
        return runner.run(f"#{issue}")

    flow = run_flow(seed_title="card one", seed_body="add x",
                    extra_seeds=[("card two", "add y")],
                    sizer=lambda *_: {"verdict": "fit", "reasons": "one change"}, code=code)

    # two cards, two opened PRs, neither parked
    assert len(flow.coded) == 2
    assert [r.state for r in flow.coded.values()] == [JobState.PR_OPEN, JobState.PR_OPEN]
    assert len(forge.all_opened) == 2
    assert all(f"`{A}`" in pr["body"] for pr in forge.all_opened)
    # ONE hold on the project, naming the test, with both cards behind it
    hold = base_red_hold.load(PROJECT)
    assert hold.tests == (A,) and len(hold.cards) == 2
    assert len(list(proofs.glob("*.base-red-hold"))) == 1

    # the base is fixed; a prove of a fixed commit, the real gate as a subprocess, clears it
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "fix the test"], repo)
    fixed = _git(["rev-parse", "HEAD"], repo)
    assert fixed != red_commit
    proof = prove(PROJECT, "img", _probes(repo, fixed))
    assert proof.red_gates == {GATE: []} or list(proof.red_gates.values()) == [[]]
    box_prove._re_check_the_hold(PROJECT, proof)

    assert base_red_hold.load(PROJECT) is None


def test_a_card_still_opens_its_pr_when_the_hold_cannot_be_written(proofs, tmp_path, monkeypatch):
    repo = spine.repo.__wrapped__(tmp_path)
    (repo / "tests").mkdir()
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert False\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "red"], repo)
    _git(["push", "origin", "main"], repo)
    proofs.mkdir(parents=True)
    base_red_hold.path_of(PROJECT).mkdir()  # the record cannot be written

    ticket = Ticket(id="#5", title="feature", objective="add x", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")])
    forge = _OpeningForge()
    runner = spine._runner(repo, spine.FakeTracker(ticket, assignees=["someone"]),
                           Manifest(validate={"test": _GATE_COMMAND}, repair_max_attempts=2),
                           tmp_path, agent=_Agent(), forge=forge)
    runner.project = Project(name=PROJECT, repo_path=str(repo),
                             tracker=ProviderRef(kind="github", repo="testbed/app"))

    result = runner.run("#5")

    assert result.state is JobState.PR_OPEN and len(forge.all_opened) == 1
