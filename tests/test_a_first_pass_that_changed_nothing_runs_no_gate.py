"""A first pass that left the tree as it found it ends before any gate runs.

WHAT A DEPLOYMENT SAW. A builder stopped before writing any code and said why in plain words. Every
gate of the project then ran on the untouched tree, for twenty minutes, with the project's only lane
held and other cards waiting, and the card went back to be refined, as it could have at once.

The real `JobRunner` on real git. The box keeps every command it was asked to run, and each pass of
the builder leaves a mark among them: what ran after a mark is what that pass cost.
"""
from __future__ import annotations

from pathlib import Path

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.contracts import stop as stops
from tests import test_walking_skeleton as spine

repo = spine.repo

GATE = "echo the-gate-ran"
PASS = "a pass of the builder"
WHY = "I stopped before writing any code: the card asks for two things that contradict each other."


class _Box(WorktreeSandbox):
    def __init__(self, **kw) -> None:
        super().__init__(**kw)
        self.commands: list[str] = []

    def run(self, *, workspace, command, **kw):
        self.commands.append(command)
        return super().run(workspace=workspace, command=command, **kw)

    def gates_run(self, *, after_pass: int | None = None) -> int:
        """How many times the gate ran: at all, or after the given pass (the first is 0)."""
        commands = self.commands
        if after_pass is not None:
            marks = [i for i, c in enumerate(commands) if c == PASS]
            commands = commands[marks[after_pass]:]
        return sum(GATE in c for c in commands)


def _writes(name: str, body: str = "x\n"):
    def act(workspace):
        path = workspace.path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body)
    return act


def _nothing(workspace):
    pass


class _Builder:
    """One act a pass, in order; the last words of each pass are `WHY`."""

    def __init__(self, box: _Box, *acts) -> None:
        self.box, self.acts = box, list(acts)

    def _one(self, workspace) -> AgentRunResult:
        self.box.commands.append(PASS)
        self.acts.pop(0)(workspace)
        return AgentRunResult(ok=True, summary=WHY, cost_usd=0.01)

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return self._one(workspace)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return self._one(workspace)


def _job(repo: Path, tmp_path: Path, *acts, gate: str = GATE, **manifest):
    box = _Box(root=tmp_path / "wt")
    ticket = Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                    acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
    tracker = spine.FakeTracker(ticket)
    runner = spine._runner(
        repo, tracker,
        Manifest(**{"validate": {"test": gate}, "repair_max_attempts": 2, **manifest}),
        tmp_path, sandbox=box, agent=_Builder(box, *acts))
    return runner, box, tracker


#: green on the base, and on the change only once `fixed.txt` is there
RED = spine.of_the_card(f"{GATE}; test -f fixed.txt")


# ── the first pass ──────────────────────────────────────────────────────────────────────────────

def test_a_first_pass_that_writes_nothing_and_says_why_goes_to_refinement_with_no_gate_run(
        repo: Path, tmp_path: Path):
    runner, box, tracker = _job(repo, tmp_path, _nothing)

    result = runner.run("#1")

    assert box.gates_run() == 0
    assert result.state is JobState.NEEDS_REFINEMENT and result.stop.code == stops.NOTHING_CHANGED
    assert WHY in result.note and any(WHY in c for c in tracker.comments)
    assert JobState.VALIDATING not in tracker.states and runner.forge.opened is None


def test_a_first_pass_that_writes_something_runs_the_gates(repo: Path, tmp_path: Path):
    runner, box, _ = _job(repo, tmp_path, _writes("feature.py"))

    result = runner.run("#1")

    assert result.state is JobState.PR_OPEN and box.gates_run() == 1


def test_a_first_pass_that_wrote_only_a_workflow_file_the_commit_drops_still_runs_the_gates(
        repo: Path, tmp_path: Path):
    runner, box, _ = _job(repo, tmp_path, _writes(".github/workflows/ci.yml", "on: push\n"))

    runner.run("#1")

    assert box.gates_run() >= 1


def test_no_repair_pass_is_spent_on_a_gate_that_is_red_on_the_tree_nobody_touched(
        repo: Path, tmp_path: Path):
    """The gates of an untouched tree used to run, and a red one bought repair passes for a card
    whose builder had already said it could not be built."""
    runner, box, _ = _job(repo, tmp_path, _nothing, _writes("fixed.txt"), _writes("more.txt"),
                          gate=RED)

    result = runner.run("#1")

    assert box.gates_run() == 0 and box.commands.count(PASS) == 1
    assert result.state is JobState.NEEDS_REFINEMENT and WHY in result.note


def test_a_repair_that_changes_nothing_still_has_its_gates_run_again(repo: Path, tmp_path: Path):
    """Only the first pass ends early. A red gate after a repair that changed nothing may be the
    environment's, and is run again as it always was; red again, no other repair follows."""
    runner, box, _ = _job(repo, tmp_path, _writes("feature.py"), _nothing, _nothing, gate=RED)

    result = runner.run("#1")

    assert result.state is JobState.ON_HOLD
    assert box.gates_run(after_pass=1) >= 1 and box.commands.count(PASS) == 2  # no second repair
