"""A job ends at its merge: refreshing the code map never holds the lane the next card needs.

Observed on a deployment: the refresh ran inside the job, between the merge and the job's end. Twice
in one morning it ran to its ten-minute limit and was cancelled, and for those ten minutes the
project's only lane stood still, the requester was not told their change went in, and the map stayed
behind anyway — with the reason in nobody's hands.

Runs the REAL `JobWorkflow` and the REAL `KnowledgeRefreshWorkflow` on Temporal's time-skipping test
server, with mocked activities.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    JobParams,
    KnowledgeBehindInput,
    KnowledgeRefreshInput,
    MergeCheckInput,
    MergedInput,
    PreflightInput,
    PreflightVerdict,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow

pytestmark = pytest.mark.owns_its_engine

TQ = "test-the-lane-is-freed-at-the-merge"
PR = "https://github.com/acme/app/pull/12"

#: what happened, in the order it happened
SEEN: list[str] = []
#: a refresh waits here while the test holds it open
HOLD: list[asyncio.Event] = []
#: how many refreshes still fail, and what each says
FAILS: list[str] = []
TOLD: list[KnowledgeBehindInput] = []


@pytest.fixture(autouse=True)
def _fresh():
    for bucket in (SEEN, HOLD, FAILS, TOLD):
        bucket.clear()


@activity.defn(name="run_job")
async def opened(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR)


@activity.defn(name="check_pr_status")
async def merged(inp: MergeCheckInput) -> str:
    return "merged"


@activity.defn(name="refresh_knowledge")
async def refresh(inp: KnowledgeRefreshInput) -> str:
    SEEN.append(f"refresh {inp.issue}")
    if HOLD:
        await HOLD[0].wait()
    if FAILS:
        raise ApplicationError(FAILS.pop(0))
    SEEN.append(f"refreshed {inp.issue}")
    return "published"


@activity.defn(name="tell_the_operators_the_map_is_behind")
async def told(inp: KnowledgeBehindInput) -> None:
    TOLD.append(inp)


@activity.defn(name="tell_the_requester_it_merged")
async def requester(inp: MergedInput) -> bool:
    SEEN.append("requester told")
    return True


@activity.defn(name="settle_ticket")
async def settle(inp: HoldSyncInput) -> str:
    return inp.state


@activity.defn(name="preflight_check")
async def fits(inp: PreflightInput) -> PreflightVerdict:
    return PreflightVerdict(verdict="fit")


@activity.defn(name="notify_coordinator_say")
async def quiet(inp: CoordinatorSayInput) -> None:
    return None


@activity.defn(name="fetch_ticket_title")
async def a_title(inp) -> str:
    return "the card"


@activity.defn(name="record_outcome")
async def journalled(inp: HoldSyncInput) -> str:
    SEEN.append("job over")
    return "ok"


@activity.defn(name="read_ci_checks")
async def green(inp: MergeCheckInput) -> CiDecision:
    return CiDecision(verdict="success")


@activity.defn(name="distil_conversations")
async def distil(inp: KnowledgeRefreshInput) -> str:
    SEEN.append("distilled")
    return "none"


@activity.defn(name="ingest_documents")
async def ingest(inp: KnowledgeRefreshInput) -> str:
    SEEN.append("ingested")
    return "none"


MOCKS = [opened, merged, refresh, told, requester, settle, fits, quiet, a_title, journalled, green,
         distil, ingest]
FLOWS = [JobWorkflow, KnowledgeRefreshWorkflow]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env):
    return Worker(env.client, task_queue=TQ, workflows=FLOWS, activities=MOCKS)


async def _job(env, issue: str = "10"):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue=issue, promote=False),
        id=f"job-{issue}-{uuid.uuid4()}", task_queue=TQ)


async def _until(said, what: str) -> None:
    for _ in range(600):
        if said():
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"never happened: {what} — seen {SEEN}, told {TOLD}")


async def test_the_job_ends_at_the_merge_while_the_map_is_still_being_refreshed(env):
    """The lane is the job's: it is free when the job completes, and the job completes with the
    refresh still running. The requester has heard by then."""
    HOLD.append(asyncio.Event())
    async with _worker(env):
        h = await _job(env)
        result = await asyncio.wait_for(h.result(), timeout=20)
        assert result.state == JobState.MERGED
        assert (await h.describe()).status == WorkflowExecutionStatus.COMPLETED
        assert "requester told" in SEEN and "job over" in SEEN, SEEN
        assert "refreshed 10" not in SEEN, "the job waited for the map"

        await _until(lambda: "refresh 10" in SEEN, "the refresh started on its own")
        HOLD[0].set()
        flight = env.client.get_workflow_handle(wf.knowledge_after_merge_id("p"))
        assert "published" in await asyncio.wait_for(flight.result(), timeout=20)
    assert SEEN[-1] == "refreshed 10"
    # the merge refreshes the map, as it always did: the rest of the tick stays the schedule's
    assert "distilled" not in SEEN and "ingested" not in SEEN


async def test_a_merge_while_a_refresh_runs_is_refreshed_by_the_same_flight(env):
    """Two merges a minute apart: one refresh at a time, and the second merge's code is read."""
    HOLD.append(asyncio.Event())
    async with _worker(env):
        await asyncio.wait_for((await _job(env, "10")).result(), timeout=20)
        await _until(lambda: "refresh 10" in SEEN, "the first refresh")
        await asyncio.wait_for((await _job(env, "11")).result(), timeout=20)
        assert "refresh 11" not in SEEN, "two refreshes of one project ran side by side"
        HOLD[0].set()
        flight = env.client.get_workflow_handle(wf.knowledge_after_merge_id("p"))
        await asyncio.wait_for(flight.result(), timeout=20)
    assert [s for s in SEEN if s.startswith("refresh")] == [
        "refresh 10", "refreshed 10", "refresh 11", "refreshed 11"]


async def test_a_refresh_that_fails_is_tried_again_and_nobody_is_told(env):
    FAILS.append("the push was refused")
    async with _worker(env):
        said = await env.client.execute_workflow(
            KnowledgeRefreshWorkflow.run, args=["p", "10"], id=f"k-{uuid.uuid4()}", task_queue=TQ)
    assert said == "published"
    assert SEEN.count("refresh 10") == 2 and TOLD == []


async def test_a_refresh_that_keeps_failing_is_said_once_to_the_operators_with_its_cause(env):
    FAILS.extend(["the push was refused"] * 9)
    async with _worker(env):
        said = await env.client.execute_workflow(
            KnowledgeRefreshWorkflow.run, args=["p", "10"], id=f"k-{uuid.uuid4()}", task_queue=TQ)
    assert said.startswith("failed"), said
    [one] = TOLD
    assert one.project == "p" and one.issue == "10"
    assert "the push was refused" in one.why
    assert one.tries == SEEN.count("refresh 10") == 3


async def test_a_scheduled_tick_whose_map_failed_still_reads_the_documents(env):
    FAILS.extend(["the push was refused"] * 9)
    async with _worker(env):
        said = await env.client.execute_workflow(
            KnowledgeRefreshWorkflow.run, "p", id=f"k-{uuid.uuid4()}", task_queue=TQ)
    assert "documents: none" in said
    assert len(TOLD) == 1 and "ingested" in SEEN


async def test_a_refresh_stopped_at_its_limit_says_the_limit_and_the_step(env, monkeypatch):
    """`cancelled` said nothing on the deployment: the limit and the step it was on do."""
    @activity.defn(name="refresh_knowledge")
    async def stuck(inp: KnowledgeRefreshInput) -> str:
        SEEN.append("refresh")
        while True:
            activity.heartbeat("describing 3 changed module(s)")
            await asyncio.sleep(0.05)

    monkeypatch.setattr(wf, "KNOWLEDGE_ROUND_CEILING", timedelta(seconds=2))
    # unsandboxed: the sandbox imports the workflow's module afresh, with the limit it ships
    async with Worker(env.client, task_queue=TQ, workflows=FLOWS,
                      workflow_runner=UnsandboxedWorkflowRunner(),
                      activities=[stuck, *[m for m in MOCKS if m is not refresh]]):
        await env.client.execute_workflow(
            KnowledgeRefreshWorkflow.run, args=["p", "10"], id=f"k-{uuid.uuid4()}", task_queue=TQ)
    [one] = TOLD
    assert "limit" in one.why and "describing 3 changed module(s)" in one.why, one.why


def _markers_as(monkeypatch, answer: bool):
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched",
                        lambda name: answer if name == wf._THE_MAP_HAS_ITS_OWN_FLIGHT
                        else real(name))


async def test_a_job_that_refreshed_inside_itself_replays_what_it_recorded(env, monkeypatch):
    """A job whose history holds the refresh between the merge and its end keeps that sequence; the
    same history through the new arm diverges, so the green replay proves the marker."""
    with monkeypatch.context() as m:
        _markers_as(m, False)
        async with _worker(env):
            h = await _job(env)
            await asyncio.wait_for(h.result(), timeout=20)
        history = await h.fetch_history()
    assert SEEN.index("refreshed 10") < SEEN.index("requester told"), (
        "the recording is not the old sequence it claims to be")

    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(history)
    _markers_as(monkeypatch, True)
    with pytest.raises(Exception, match="(?i)determinis|TMPRL1100"):
        await Replayer(workflows=FLOWS,
                       data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_tick_recorded_before_the_retries_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == wf._A_FAILED_REFRESH_IS_TRIED_AGAIN
                  else real(name))
        async with _worker(env):
            h = await env.client.start_workflow(KnowledgeRefreshWorkflow.run, "p",
                                                id=f"k-{uuid.uuid4()}", task_queue=TQ)
            await h.result()
        history = await h.fetch_history()
    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(history)
