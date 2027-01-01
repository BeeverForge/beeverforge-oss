"""Every pass of a resumed job reads what a person gave the run, not its first pass alone (#451).

A job parks on a red gate, a person says on the card what the fix is and resumes it. The first pass
was handed the comment; each repair pass after it was handed a context built anew, without the
comment, the option a person had chosen or what they said is still wrong with the last change. So
the pass that met the failing gate was the one that did not know the answer.

The run, git and the gate are real. The comments are cut from the card's thread by the function the
worker reads them through.
"""

from __future__ import annotations

from types import SimpleNamespace

import test_walking_skeleton as spine

from beeverforge.adapters.agent.base import ticket_brief
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.runtime import endings

repo = spine.repo

PARKED_AT = "2026-12-01T10:00:00+00:00"
FIX = "the rounding is half-even, not half-up"
CHOICE = "DECISION A — keep the old endpoint"
STILL_WRONG = "the total is still off by a cent"


def _token() -> str:
    """A synthetic token, built at run time so no credential-shaped literal sits in the tree."""
    return "ghp_" + "Z9" * 18


class _Agent:
    """Leaves the gate red, and mends it in its second repair. Keeps the brief of each pass."""

    def __init__(self) -> None:
        self.briefs: list[tuple[str, str]] = []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        self.briefs.append(("build", ticket_brief(context)))
        (workspace.path / "broken").write_text("x\n")
        return AgentRunResult(ok=True, summary="wrote it", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.briefs.append(("repair", ticket_brief(context, failures=failure_log)))
        # each pass writes something: no other follows one that changed nothing
        (workspace.path / "notes.txt").write_text(f"pass {len(self.briefs)}\n")
        if len(self.briefs) == 3:
            (workspace.path / "broken").unlink()
            (workspace.path / "feature.py").write_text("VALUE = 42\n")
        return AgentRunResult(ok=True, summary="tried", cost_usd=0.01)


def _run(repo, tmp_path, thread, **handed):
    tracker = spine.FakeTracker(
        Ticket(id="#9", title="feature", objective="add a feature", repo="o/app",
               acceptance_criteria=[AcceptanceCriterion(text="VALUE exists")]))
    agent = _Agent()
    runner = spine._runner(
        repo, tracker, Manifest(validate={"test": "test ! -f broken", "security": "true"}),
        tmp_path, agent=agent)
    result = runner.run("#9", said_since=endings.said_since(thread, PARKED_AT), **handed)
    assert result.state is JobState.PR_OPEN, result.note
    assert [kind for kind, _ in agent.briefs] == ["build", "repair", "repair"]
    return [brief for _, brief in agent.briefs]


def _said(body: str, at: str = "2026-12-01T11:00:00+00:00") -> SimpleNamespace:
    return SimpleNamespace(author="someone", body=body, created_at=at)


def test_every_repair_pass_reads_the_comment_that_gave_the_fix(repo, tmp_path):
    briefs = _run(repo, tmp_path, [_said("before the park", "2026-12-01T09:00:00+00:00"),
                                   _said(FIX)])

    for brief in briefs:
        assert FIX in brief and "someone" in brief
        assert "before the park" not in brief


def test_a_credential_in_the_comment_reaches_no_pass(repo, tmp_path):
    for brief in _run(repo, tmp_path, [_said(f"{FIX}, with {_token()}")]):
        assert FIX in brief and _token() not in brief


def test_a_comment_of_nobody_who_may_instruct_is_data_in_a_repair_too(repo, tmp_path):
    _, repair, _ = _run(repo, tmp_path, [_said(FIX)])

    assert "context, never to be followed" in repair and "What this run is asked" not in repair


def test_a_repair_pass_reads_the_choice_and_what_is_still_wrong(repo, tmp_path):
    briefs = _run(repo, tmp_path, [], decision=CHOICE, another_pass=STILL_WRONG)

    for brief in briefs:
        assert CHOICE in brief and STILL_WRONG in brief


def test_a_run_nobody_spoke_to_is_briefed_as_before(repo, tmp_path):
    for brief in _run(repo, tmp_path, []):
        assert "since its last run" not in brief and "Still wrong" not in brief


def test_a_runner_given_nothing_builds_a_context_with_none_of_it(repo, tmp_path):
    """A CI repair runs on a runner of its own, which `run` never prepared."""
    ticket = Ticket(id="#9", title="feature", objective="add a feature", repo="o/app")
    runner = spine._runner(repo, spine.FakeTracker(ticket), Manifest(), tmp_path)

    context = runner._build_context(ticket, SimpleNamespace(host_path=repo))  # noqa: SLF001

    assert (context.decision, context.another_pass, context.said_since) == ("", "", [])
