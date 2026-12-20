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
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_walking_skeleton as spine

from beeverforge import box_prove, factory, loader
from beeverforge.adapters.sandbox.timeouts import TIMEOUT_MARKER
from beeverforge.box_prove import Probes, prove
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.observability.events import FileEventSink
from beeverforge.orchestrator import base_red, base_red_hold
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.paths import events_file
from beeverforge.testing.local_flow import run_flow
from tests import the_git_bed

git_bed = the_git_bed.git_bed

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

A = "tests/test_a.py::test_a"
B = "tests/test_b.py::test_b"
GATE = base_red.gate_key("test", "pytest -q")
RED = "a" * 40  # the commit the cards saw the tests red on
NEWER = "b" * 40
PROJECT = "testbed"


@pytest.fixture
def proofs(tmp_path, monkeypatch):
    folder = tmp_path / "proofs"
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(folder))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    return folder


def _proof(red: dict[str, list[str]] | None, commit: str = NEWER):
    return SimpleNamespace(red_gates=red, red_commit=commit if red is not None else "")


def _raise(card: str, tests=(A,), base=RED, gate=GATE, **kw):
    return base_red_hold.raise_hold(PROJECT, base=base, seen=[(gate, t) for t in tests],
                                    card=card, **kw)


@pytest.fixture
def writes(monkeypatch):
    """How many times the hold's file was written."""
    count = []
    real = base_red_hold._write
    monkeypatch.setattr(base_red_hold, "_write", lambda *a, **k: (count.append(1), real(*a, **k)))
    return count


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


def test_the_file_is_written_only_when_the_hold_changes(proofs, writes):
    _raise("#1")
    assert len(writes) == 1
    _raise("#1")  # a card already listed, the same tests
    assert len(writes) == 1
    _raise("#2")  # a new card: the content changes
    assert len(writes) == 2
    _raise("#2")
    _raise("#1", tests=(A,), base=NEWER)  # the same test, seen again on another base: kept as first seen
    assert len(writes) == 2
    assert base_red_hold.load(PROJECT).reds[0].base == RED


# ── it clears when a later prove of a newer base shows the tests green ───────────────────────────

def test_the_hold_clears_when_a_newer_base_shows_every_test_green(proofs):
    _raise("#1", tests=(A, B))

    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []})) is None
    assert base_red_hold.load(PROJECT) is None


def test_only_the_tests_that_turned_green_leave_the_hold_and_the_rest_are_seen_on_the_newer_base(
        proofs):
    _raise("#1", tests=(A, B))

    left = base_red_hold.reconcile(PROJECT, _proof({GATE: [B]}))

    assert left.tests == (B,) and left.reds[0].base == NEWER
    assert base_red_hold.load(PROJECT).text() == f"main is red in the box: {B}"


def test_a_hold_for_a_moved_base_is_rechecked_at_the_next_prove_and_age_clears_nothing(proofs):
    _raise("#1")
    path = base_red_hold.path_of(PROJECT)
    old = json.loads(path.read_text())
    old["raised_at"] = "2001-01-01T00:00:00+00:00"
    path.write_text(json.dumps(old))

    assert base_red_hold.load(PROJECT).tests == (A,)  # no prove: a year later it is still up
    assert base_red_hold.reconcile(PROJECT, _proof({GATE: [A]}, commit="c" * 40)).tests == (A,)
    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []}, commit="d" * 40)) is None


def test_a_prove_of_the_same_red_commit_clears_nothing(proofs):
    _raise("#1")

    assert base_red_hold.reconcile(PROJECT, _proof({GATE: []}, commit=RED)).tests == (A,)
    assert base_red_hold.load(PROJECT).tests == (A,)


def test_a_prove_that_measured_nothing_leaves_the_hold_up(proofs):
    _raise("#1")

    assert base_red_hold.reconcile(PROJECT, _proof(None)).tests == (A,)  # failed or timed out
    assert base_red_hold.load(PROJECT).tests == (A,)


def test_a_test_whose_gate_the_new_proof_did_not_measure_is_not_green_and_stays_held(proofs):
    _raise("#1")
    renamed = base_red.gate_key("test", "pytest -q tests")  # the gate's command changed

    assert base_red_hold.reconcile(PROJECT, _proof({renamed: []})).tests == (A,)
    assert base_red_hold.reconcile(PROJECT, _proof({})).tests == (A,)
    assert base_red_hold.load(PROJECT).reds[0].gate == GATE


def test_the_same_test_id_in_two_gates_is_two_holds_on_the_hold(proofs):
    other = base_red.gate_key("unit", "pytest -q unit")
    _raise("#1")
    _raise("#2", gate=other)

    left = base_red_hold.reconcile(PROJECT, _proof({GATE: [], other: [A]}))

    assert [(r.gate, r.test) for r in left.reds] == [(other, A)]


def test_a_prove_that_changes_nothing_writes_nothing(proofs, writes):
    _raise("#1")
    base_red_hold.reconcile(PROJECT, _proof({GATE: [A]}, commit=RED))
    base_red_hold.reconcile(PROJECT, _proof(None))
    base_red_hold.reconcile(PROJECT, _proof({"other": []}))

    assert len(writes) == 1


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
    assert not list(proofs.glob("*.base-red-hold"))


_RECORD = {"version": 1, "reds": [{"gate": "g", "test": "t", "base": "b"}], "cards": [],
           "earlier": []}


@pytest.mark.parametrize("text", [
    "{", "[]", json.dumps({**_RECORD, "version": 99}), json.dumps({**_RECORD, "reds": []}),
    json.dumps({**_RECORD, "reds": [{"gate": "g"}]}), json.dumps({**_RECORD, "cards": "x"})])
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


_LONG = "tests/test_long.py::test_" + "x" * 200  # longer than a gate tail line (160 characters)


def test_a_test_id_cut_by_the_gate_tail_still_lists_the_card(proofs, tmp_path):
    journal = tmp_path / "journal"
    _journal(journal, "700", state="on_hold", tail=f"FAILED {_LONG} - assert False"[:160])
    _journal(journal, "701", state="on_hold", tail="FAILED tests/test_long.py::test_xx - boom")

    hold, _ = _raise("#9", tests=(_LONG,), journal_dir=journal)

    assert hold.earlier == ("#700",)  # the card is listed; one whose test only starts alike is not


def test_a_card_whose_journal_names_no_test_is_not_listed_for_one(proofs, tmp_path):
    journal = tmp_path / "journal"
    _journal(journal, "700", state="on_hold", tail="the gate printed nothing useful")

    hold, _ = _raise("#9", journal_dir=journal)

    assert hold.earlier == ()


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
_REAL_GATE = base_red.gate_key("test", _GATE_COMMAND)
_RED_TEST = "def test_a():\n    assert False, 'red on main'\n"


def _git(args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout.strip()


def _red_repo(bed, tmp_path: Path, test: str = _RED_TEST) -> Path:
    """A repository (from the git bed) whose `main` carries a red test, with an origin to push to."""
    src = tmp_path / "src"
    (src / "tests").mkdir(parents=True)
    (src / "tests" / "test_a.py").write_text(test)
    (src / "README.md").write_text("# app\n")
    origin = the_git_bed.a_bare_origin(bed, src, tmp_path / "bed")
    repo = origin.parent / "seed"
    _git(["remote", "add", "origin", str(origin)], repo)
    _git(["fetch", "origin"], repo)
    _git(["branch", "--set-upstream-to=origin/main", "main"], repo)
    return repo


def _fix_the_test(repo: Path) -> str:
    (repo / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "fix the test"], repo)
    return _git(["rev-parse", "HEAD"], repo)


class _OpeningForge(spine.FakeForge):
    def __init__(self) -> None:
        super().__init__()
        self.all_opened: list[dict] = []

    def open_pr(self, *, head, base, title, body):
        self.all_opened.append({"head": head, "body": body})
        return f"https://forge/pr/{len(self.all_opened)}"


class _Agent:
    def __init__(self, repairs: bool = False) -> None:
        self.repairs = repairs

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "feature.py").write_text("x = 1\n")
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log, **_):
        assert self.repairs, "a failure red on base must spend no repair"
        return AgentRunResult(ok=True, cost_usd=0.01)


def _project(repo: Path) -> Project:
    return Project(name=PROJECT, repo_path=str(repo),
                   tracker=ProviderRef(kind="github", repo="testbed/app"))


def _card(repo: Path, tmp_path: Path, project: Project, issue: str, *, forge=None,
          repairs: bool = False):
    """One card through the real `JobRunner`, its journal written where the project's journals are."""
    ticket = Ticket(id=f"#{issue}", title="feature", objective="add x", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="feature.py defines x")])
    runner = spine._runner(repo, spine.FakeTracker(ticket, assignees=["someone"]),
                           Manifest(validate={"test": _GATE_COMMAND}, repair_max_attempts=2),
                           tmp_path, agent=_Agent(repairs), forge=forge or _OpeningForge(),
                           events=FileEventSink(events_file(project, f"#{issue}")))
    runner.project = project
    return runner.run(f"#{issue}")


def _real_box(repo: Path, *, times_out: bool = False, during=None):
    """The box of a proof: the real gate command, as a subprocess, in the real repo. `times_out`
    answers the gate as the box does when it stops it at its limit, without waiting; `during` runs
    while the gate is running."""
    def run(cmd, **_):
        if cmd == _GATE_COMMAND:
            if during is not None:
                during()
            if times_out:
                return 124, f"{TIMEOUT_MARKER} killed after 1s — the command exceeded the wall."
        done = subprocess.run(cmd, shell=True, cwd=repo, capture_output=True, text=True,
                              timeout=300)
        return done.returncode, done.stdout + done.stderr
    return run


def _probes(repo: Path, commit: str, **box) -> Probes:
    return Probes(
        resolve_digest=lambda image: "sha256:" + "a" * 64,
        image_platform=lambda image: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda image: {}, run_in_box=_real_box(repo, **box),
        harness_reachable=lambda: (True, ""), setup_commands=lambda: [],
        validate_commands=lambda: {"test": _GATE_COMMAND}, harness_name=lambda: "claude",
        base_commit=lambda: commit)


def _prove_the_box(monkeypatch, project: Project, repo: Path, commit: str, *, ref: str = "",
                   **box):
    """`prove_the_box` itself, with the box's probes over the real repo and the real gate."""
    @contextmanager
    def probes(view, image, **_):
        yield _probes(repo, commit, **box)

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setattr(box_prove, "box_probes", probes)
    monkeypatch.setattr(factory, "resolve_box_image", lambda *a, **k: "img")
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *a, **k: repo)
    monkeypatch.setattr(loader, "load_manifest", lambda *a, **k: Manifest(
        validate={"test": _GATE_COMMAND}))
    return box_prove.prove_the_box(project, ref=ref)


def test_two_cards_on_a_known_red_base_test_open_two_prs_under_one_hold_and_a_prove_clears_it(
        proofs, tmp_path, monkeypatch, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    red_commit = _git(["rev-parse", "HEAD"], repo)
    forge = _OpeningForge()
    project = _project(repo)

    flow = run_flow(seed_title="card one", seed_body="add x",
                    extra_seeds=[("card two", "add y")],
                    sizer=lambda *_: {"verdict": "fit", "reasons": "one change"},
                    code=lambda issue: _card(repo, tmp_path, project, issue, forge=forge))

    # two cards, two opened PRs, neither parked
    assert len(flow.coded) == 2
    assert [r.state for r in flow.coded.values()] == [JobState.PR_OPEN, JobState.PR_OPEN]
    assert len(forge.all_opened) == 2
    assert all(f"`{A}`" in pr["body"] for pr in forge.all_opened)
    # ONE hold on the project, naming the test, with both cards behind it
    hold = base_red_hold.load(PROJECT)
    assert hold.tests == (A,) and len(hold.cards) == 2
    assert [(r.gate, r.base) for r in hold.reds] == [(_REAL_GATE, red_commit)]
    assert len(list(proofs.glob("*.base-red-hold"))) == 1

    # a prove of the commit the hold was seen on still has the test red: it stays
    assert _prove_the_box(monkeypatch, project, repo, red_commit).proof.red_gates == {
        _REAL_GATE: [A]}
    assert base_red_hold.load(PROJECT).tests == (A,)

    # the base is fixed; `prove_the_box` of the fixed commit, the real gate as a subprocess, clears
    fixed = _fix_the_test(repo)
    run = _prove_the_box(monkeypatch, project, repo, fixed)

    assert run.proof.red_gates == {_REAL_GATE: []} and run.proof.red_commit == fixed
    assert base_red_hold.load(PROJECT) is None


def test_a_card_that_joins_the_hold_while_the_clearing_prove_runs_does_not_keep_it_up(
        proofs, tmp_path, monkeypatch, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    red_commit = _git(["rev-parse", "HEAD"], repo)
    project = _project(repo)
    _raise("#1", base=red_commit, gate=_REAL_GATE)
    fixed = _fix_the_test(repo)

    def cards_meet_it_meanwhile():
        _raise("#1", base=red_commit, gate=_REAL_GATE)  # one already listed
        _raise("#2", base=red_commit, gate=_REAL_GATE)  # one that is new

    _prove_the_box(monkeypatch, project, repo, fixed, during=cards_meet_it_meanwhile)

    assert base_red_hold.load(PROJECT) is None


def test_a_proof_of_a_branch_does_not_touch_the_hold(proofs, tmp_path, monkeypatch, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    red_commit = _git(["rev-parse", "HEAD"], repo)
    _raise("#1", base=red_commit, gate=_REAL_GATE)
    before = base_red_hold.path_of(PROJECT).read_text()
    fixed = _fix_the_test(repo)

    run = _prove_the_box(monkeypatch, _project(repo), repo, fixed, ref="a-branch")

    assert run.proof.red_gates == {_REAL_GATE: []} and run.recorded_at is None
    assert base_red_hold.path_of(PROJECT).read_text() == before


def test_a_prove_whose_gate_times_out_leaves_the_hold_up_whatever_an_earlier_proof_kept(
        proofs, tmp_path, monkeypatch, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    red_commit = _git(["rev-parse", "HEAD"], repo)
    project = _project(repo)
    _raise("#1", base=red_commit, gate=_REAL_GATE)
    fixed = _fix_the_test(repo)
    # an earlier proof of a green commit is on file: its red set is kept by a run that fails
    box_prove.save(prove(PROJECT, "img", _probes(repo, fixed)))
    assert box_prove.load(PROJECT).red_gates == {_REAL_GATE: []}

    run = _prove_the_box(monkeypatch, project, repo, "c" * 40, times_out=True)

    assert run.proof.red_gates is None  # measured nothing
    assert box_prove.load(PROJECT).red_gates == {_REAL_GATE: []}  # the earlier set, kept on file
    assert base_red_hold.load(PROJECT).tests == (A,)  # and never read as this run's measurement


def test_cards_parked_before_the_hold_existed_are_listed_once_and_run_again_without_a_park(
        proofs, tmp_path, monkeypatch, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    project = _project(repo)
    with monkeypatch.context() as before_the_change:
        before_the_change.setattr(JobRunner, "_compare_with_base", lambda self, *a, **k: None)
        parked = _card(repo, tmp_path, project, "700", repairs=True)
    assert parked.state is JobState.ON_HOLD and base_red_hold.load(PROJECT) is None

    met_it = _card(repo, tmp_path, project, "701")
    resumed = _card(repo, tmp_path, project, "700")

    assert met_it.state is JobState.PR_OPEN and resumed.state is JobState.PR_OPEN
    hold = base_red_hold.load(PROJECT)
    assert hold.earlier == ("#700",) and "#700" in hold.text()


def test_a_test_id_longer_than_the_gate_tail_line_still_lists_the_parked_card(
        proofs, tmp_path, monkeypatch, git_bed):
    long_name = "test_" + "x" * 200
    repo = _red_repo(git_bed, tmp_path, f"def {long_name}():\n    assert False\n")
    project = _project(repo)
    with monkeypatch.context() as before_the_change:
        before_the_change.setattr(JobRunner, "_compare_with_base", lambda self, *a, **k: None)
        assert _card(repo, tmp_path, project, "700", repairs=True).state is JobState.ON_HOLD

    assert _card(repo, tmp_path, project, "701").state is JobState.PR_OPEN

    hold = base_red_hold.load(PROJECT)
    assert hold.tests == (f"tests/test_a.py::{long_name}",) and hold.earlier == ("#700",)


def test_a_card_still_opens_its_pr_when_the_hold_cannot_be_written(
        proofs, tmp_path, git_bed):
    repo = _red_repo(git_bed, tmp_path)
    proofs.mkdir(parents=True)
    base_red_hold.path_of(PROJECT).mkdir()  # the record cannot be written
    forge = _OpeningForge()

    result = _card(repo, tmp_path, _project(repo), "5", forge=forge)

    assert result.state is JobState.PR_OPEN and len(forge.all_opened) == 1
