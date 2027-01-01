"""Small things a job's engine did wrong, each driven where it happens.

The real `JobRunner` on real git and the worktree box; the builder, the forge and the tracker are
doubles. No model, no network.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_a_first_pass_that_changed_nothing_runs_no_gate as first_pass

from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.adapters.sandbox.timeouts import (
    LAUNCHER_TIMEOUT,
    TIMEOUT_EXIT,
    timeout_result,
)
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import AgentRunResult, JobState, Manifest, ValidationResult
from beeverforge.contracts import stop as stops
from beeverforge.ops import impediment
from beeverforge.orchestrator.validation import as_gate, could_not_run
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import attempts
from beeverforge.runtime.temporal.io import CiRepairInput, ConflictPassInput
from beeverforge.techlead.classify import PROJECT
from tests import test_walking_skeleton as spine
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    THE_BASES,
    git_bed,
    resolves,
    world,
)
from tests.test_the_merge_watch_gives_a_conflict_a_pass import opened  # noqa: F401

repo = spine.repo

# ── a question from a pass that finished and changed nothing ────────────────────────────────────

ASKS = ('I need a choice before I write anything.\n\n```json\n{"question": "Which store?", '
        '"options": [{"key": "A", "label": "the first"}, {"key": "B", "label": "the second"}]}\n'
        "```")
LACKS = '```json\n{"missing_material": "the list of stores was not where the card says"}\n```'


def _asking(repo: Path, tmp_path: Path, act, *, said: str = ASKS):
    runner, box, tracker = first_pass._job(repo, tmp_path, act)

    def one(workspace):
        box.commands.append(first_pass.PASS)
        act(workspace)
        return AgentRunResult(ok=True, summary=said, cost_usd=0.01)

    runner.agent._one = one
    return runner, box, tracker


@pytest.mark.parametrize("said", [ASKS, f"{LACKS}\n\n{ASKS}"], ids=["alone", "with what it lacks"])
def test_a_finished_pass_that_changed_nothing_and_asks_is_heard(repo, tmp_path, said):
    runner, box, tracker = _asking(repo, tmp_path, first_pass._nothing, said=said)

    result = runner.run("#1")

    assert result.state is JobState.BLOCKED and result.stop.code == stops.DECISION_NEEDED
    assert result.decision.question == "Which store?"
    assert [o.key for o in result.decision.options] == ["A", "B"]
    assert any("the second" in c for c in tracker.comments)
    assert box.gates_run() == 0


def test_a_pass_that_wrote_something_is_judged_by_its_diff_whatever_it_asks(repo, tmp_path):
    runner, box, _ = _asking(repo, tmp_path, first_pass._writes("feature.py"))

    result = runner.run("#1")

    assert result.state is JobState.PR_OPEN and box.gates_run() == 1


# ── a git of the host that does not answer ──────────────────────────────────────────────────────

ARGV = ["git", "fetch", "https://forge.invalid/acme/app"]


class _Silent(WorktreeSandbox):
    """`rebase_onto_base` or, after it, `publish_branch` reaches its time."""

    def __init__(self, *args, at: str, **kwargs):
        super().__init__(*args, **kwargs)
        self.at, self.rebased = at, False

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        if self.at == "rebase":
            raise subprocess.TimeoutExpired(ARGV, 1)
        self.rebased = True
        return "rebased"

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        if self.rebased:
            raise subprocess.TimeoutExpired(ARGV, 1)
        super().publish_branch(workspace=workspace, remote_url=remote_url)


@pytest.mark.parametrize(("at", "code", "says"), [
    ("rebase", stops.REBASE_FAILED, "could not rebase"),
    ("push", stops.REBASE_FAILED, "could not be updated"),
])
def test_a_git_that_reaches_its_time_at_the_merge_holds_the_card(repo, tmp_path, at, code, says):
    tracker = spine.FakeTracker(spine._sizing_ticket_id("#31"))
    manifest = Manifest(merge_policy="auto", validate={"test": "true", "security": "true"})
    runner = spine._runner(repo, tracker, manifest, tmp_path,
                           sandbox=_Silent(root=tmp_path / "wt", at=at))

    result = runner.run("#31")

    assert result.state is JobState.ON_HOLD and result.stop.code == code, result.note
    assert says in result.note and "forge.invalid" not in result.note
    assert not runner.forge.merged


def test_a_red_build_is_still_read_when_git_does_not_answer(repo, tmp_path):
    tracker = spine.FakeTracker(spine._sizing_ticket_id("#31"))
    box = _Silent(root=tmp_path / "wt", at="rebase")
    runner = spine._runner(repo, tracker, Manifest(validate={"test": "true"}), tmp_path,
                           sandbox=box)
    ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/31")
    (ws.path / "feature.py").write_text("x = 1\n")
    spine._git(["add", "-A"], ws.path)
    spine._git(["-c", "user.email=bot@example.invalid", "-c", "user.name=bot",
                "commit", "-qm", "the feature"], ws.path)

    got = runner._the_line_broke_it(tracker.get_ticket("#31"), ws, "main", "beeverforge/31",
                                    "boom", "https://forge/pr/1", may_be_old=False)

    assert got == (None, "boom")


# ── a gate the system killed ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("code", [137, -9])
def test_a_killed_command_says_nothing_of_the_code(code):
    assert could_not_run(code, "collected 12 items\n") and str(code) in could_not_run(code, "")


def test_our_own_wall_is_not_read_as_a_kill():
    code, said = timeout_result("make test", 1)

    assert code == TIMEOUT_EXIT and could_not_run(code, said) == ""


@pytest.mark.parametrize("gate", ["exit 137", "kill -9 $$"], ids=["137", "signal"])
def test_a_killed_gate_gets_no_repair_and_is_said_as_one_that_could_not_run(
        repo, tmp_path, gate):
    runner, box, _ = first_pass._job(
        repo, tmp_path, first_pass._writes("feature.py"), first_pass._writes("more.py"),
        gate=spine.of_the_card(gate))

    result = runner.run("#1")

    assert box.commands.count(first_pass.PASS) == 1
    assert result.state is JobState.ON_HOLD and result.stop.code == stops.GATE_DID_NOT_RUN
    assert result.hold_cause == PROJECT
    assert "memory" in result.note and "command is missing" not in result.note


def test_a_gate_killed_by_a_persons_stop_files_no_problem_of_the_box(monkeypatch):
    from beeverforge.orchestrator.machine import JobRunner

    filed: list = []
    monkeypatch.setattr(impediment, "report", lambda *a, **k: filed.append(a))
    runner = JobRunner.__new__(JobRunner)
    runner.project, runner.stop = SimpleNamespace(name="acme"), Stop()
    killed = [ValidationResult(name="test", command="t", exit_code=137, passed=False,
                               unrunnable="it was killed")]

    runner._account_for_gates_that_could_not_run(killed)
    runner.stop.request("a person stopped it")
    runner._account_for_gates_that_could_not_run(killed)

    assert len(filed) == 1


def test_a_killed_secret_scan_still_keeps_the_push(repo, tmp_path):
    ticket = spine._sizing_ticket_id("#31")
    box = WorktreeSandbox(root=tmp_path / "wt")
    runner = spine._runner(repo, spine.FakeTracker(ticket), Manifest(), tmp_path, sandbox=box)
    runner._scans = lambda: {"security": as_gate("exit 137")}
    ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/31")

    assert runner._a_secret_in_what_is_pushed(ticket, ws, "beeverforge/31")


# ── a pass over a pull request has the time its gates need ──────────────────────────────────────

PASSES = {
    "a red check": lambda: acts._run_ci_repair(
        CiRepairInput(project="p", issue="9", pr_url="https://x/pull/1", sandbox="x"), "r",
        ci_log="red"),
    "a conflict": lambda: acts._run_conflict_pass(
        ConflictPassInput(project="p", issue="9", pr_url="https://x/pull/1", sandbox="x"), "r"),
}


@pytest.mark.parametrize("which", sorted(PASSES))
def test_a_pass_on_a_remote_box_is_waited_for_as_long_as_a_job(which, monkeypatch, tmp_path):
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(kind="github", options={}),
                              forge=None)
    launched: list[dict] = []

    class _Launched(Exception):
        pass

    def launch(_project, _kind, _box, **kw):
        launched.append(kw)
        raise _Launched

    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda p, i: ("o/app", i))
    monkeypatch.setattr(acts, "installed_box_traits",
                        lambda kind: SimpleNamespace(remote=True))
    monkeypatch.setattr(acts, "_remote_launch", launch)
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *a, **k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: tmp_path / "events")

    with pytest.raises(_Launched):
        PASSES[which]()

    assert launched[0]["timeout"] == LAUNCHER_TIMEOUT


# ── what a change that waits is held for ────────────────────────────────────────────────────────

def test_a_pass_that_left_the_declared_parts_says_that_is_what_holds_it(opened):
    green = {name: "true" for name in ("test", "lint", "type", "security")}

    def elsewhere(ws, box):
        resolves(ws, box)
        (ws.path / "elsewhere.py").write_text("X = 1\n")

    result, _, _, _, _ = opened(
        {"shared.py": THE_BASES}, elsewhere, validate=green,
        components={"app": {"path": "shared.py", "stack": "python", "validate": green}})

    assert result.state is JobState.ON_HOLD, result.note
    assert "elsewhere.py" in result.note and "high risk" in result.note


# ── what a restart says of the last try ─────────────────────────────────────────────────────────

def test_the_last_try_of_the_last_look_is_not_run_again():
    look = "look_at_authorised_merge"

    assert attempts.after_a_restart(look, 1, 1)[0]          # an ordinary look: the next one
    assert attempts.after_a_restart(look, 1, 6)[0]          # the last look, with tries left
    safe, why = attempts.after_a_restart(look, 6, 6)
    assert not safe and "nothing looks again" in why


def test_an_answer_to_a_comment_is_not_promised_another_run():
    _, why = attempts.after_a_restart("work_out_card_comment", 1, 1)

    assert "last try" in why
