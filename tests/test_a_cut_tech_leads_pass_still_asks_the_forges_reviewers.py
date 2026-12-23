"""#1303 sixth reading, G4: a restart that cuts the Tech Lead's own pass (settling what the first
review found not met) still ends the way any other settled pass does — the forge's reviewers are
asked, where the cut road used to tell with `ask_reviewers=False` because `_the_tech_leads_pass`
never reached its own release to consume the held telling.

The real `JobWorkflow`, with real heads named by what each part of the road returns.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import contextlib

import pytest
import test_a_card_that_waited_for_main_merges_nothing_unless_a_person_does as six
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck, Finding
from beeverforge.contracts.run import THE_PULL_REQUEST_WAS_ALREADY_OPEN, NamedTest
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    ReviewPassInput,
    RunJobInput,
    WhoseCommitsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine
_run = six._run


@pytest.fixture
async def env():
    """An engine of this test file's OWN, not borrowed: the barrier guard
    (`test_the_suite_cannot_reach_a_live_engine.py`) requires every file that lifts it to start
    its own ephemeral server rather than importing another file's fixture by name."""
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


A, B = "a" * 40, "b" * 40
NOT_MET = ReviewResult(decision="rejected", score=40, summary="read", evidence_checked=True,
                      acceptance=[AcceptanceCheck(criterion="it works", status="failed",
                                                  evidence="app/x.py:4 stops", settled_by="pass")],
                      findings=[Finding(severity="high", description="stops", file="app/x.py",
                                        criterion="1")])


def _ask_reviewers_said() -> list:
    return [t.get("ask_reviewers") if isinstance(t, dict) else getattr(t, "ask_reviewers", t)
            for t in after._TOLD]


async def _cut_leads_pass(env, *, whose: bool, approves: bool):
    """The first review found a criterion not met; the Tech Lead's own `adjust` pass, due on that
    finding, is the one a restart cuts. On resume the walk finds the pull request open and asks
    whose the commits are; a new reading then settles it."""
    after._FIRST.clear()
    after._FIRST.update(read_commit=A, review=NOT_MET, criteria=["it works"],
                        named_tests=[NamedTest(criterion=1, test="tests/test_x.py", found=True,
                                               collected=True)])
    head._AUTO[0] = False
    gate._CI[0], gate._MSTATE[0] = head.QUIET, "blocked"
    runs: list = []
    died: list = []
    got: list = []
    whose_asked: list = []

    @activity.defn(name="run_job")
    async def ran(inp: RunJobInput) -> RunResult:
        runs.append(inp)
        if len(runs) == 1:
            return await after.mock_run_job(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=after.PR,
                         branch="beeverforge/12", read_commit="",
                         pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)

    @activity.defn(name="adjust_pr")
    async def adj(inp: AdjustInput) -> RunResult:
        died.append("adjust")
        if len(died) > 1:
            return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                             code_changed=False)
        raise RuntimeError("the worker was restarted")

    @activity.defn(name="only_the_factorys")
    async def mine(inp: WhoseCommitsInput) -> bool | None:
        whose_asked.append(inp)
        return whose

    @activity.defn(name="review_pr")
    async def reads(inp: ReviewPassInput) -> RunResult:
        got.append(inp.first[:1])
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=approves, read_commit=B,
                         left_to_a_person=[] if approves else [{"why": "not-met"}],
                         review=six.MET if approves else NOT_MET, reading_criteria=["it works"])

    asked, mocks = six._read_commit(run_job=ran, adjust_pr=adj, review_pr=reads,
                                    only_the_factorys=mine)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        assert await _run(env, lambda: bool(died))
        for _ in range(30):
            if got or whose_asked:
                break
            with contextlib.suppress(Exception):
                if await h.query(JobWorkflow.awaiting_action):
                    await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
            await _run(env, lambda: bool(got or whose_asked), n=1)
        gate._CI[0], gate._MSTATE[0] = six.GREEN, "clean"
        await _run(env, lambda: bool(asked) or bool(after._TOLD), n=20)
        with contextlib.suppress(Exception):
            await h.terminate("done")
    return whose_asked, got, asked


async def test_the_cut_settles_as_the_factorys_and_is_left_to_a_person(env):
    """Whose the commits are says yes; the new review still finds the criterion not met — the
    held opening telling is released here, as it would be had the pass never been cut, and the
    forge's reviewers are asked."""
    whose_asked, got, asked = await _cut_leads_pass(env, whose=True, approves=False)
    assert len(whose_asked) == 1 and got == ["a"] and asked == []
    assert True in _ask_reviewers_said(), _ask_reviewers_said()


async def test_the_cut_settled_by_somebody_else_is_a_persons_with_the_reviewers_asked_too(env):
    """Whose the commits are says no: the cut pass answers for nothing, there is no new reading,
    the card is a person's as any push by somebody else leaves it — and the held opening telling
    is released here too (#1303, delta reading, G4's other half), the forge's reviewers asked
    exactly as they would be had the pass settled as the factory's own."""
    whose_asked, got, asked = await _cut_leads_pass(env, whose=False, approves=True)
    assert len(whose_asked) == 1 and got == [] and asked == []
    assert True in _ask_reviewers_said(), _ask_reviewers_said()
