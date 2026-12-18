"""A breakdown round whose worker went away is run again by the workflow, and nobody is told.

THE DEFECT. Every install restarts the worker. A requirement being broken down into cards at that
moment lost its round: the activity ran ONE attempt, a worker that went away ended it, and the
person who asked read that the breakdown did not finish. The same workflow already runs a bounded
next round that reuses what the last one filed, and its message promises that asking again files
nothing twice, so the safe re-run existed and was not used when the worker died.

WHAT IS HELD HERE, each on Temporal's own test server with the real `ProductBreakdownWorkflow`:

- a round whose worker was restarted, or whose heartbeat stopped, is run AGAIN, as the same round
  (the same `rounds_left`), at most `BREAKDOWN_RE_RUNS` more times, and the person is told nothing;
- when those are used up the person is told it did not finish, as before, and the workflow fails;
- a real error the breakdown raised is not run again, and neither is the ceiling of one round, and
  neither is a workflow an operator cancelled;
- a breakdown in flight when this version is installed replays, and takes the new way at its next
  failure.

The times are the test's: the workflow reads its heartbeat and ceiling from module constants, which
an unsandboxed worker lets a test shorten to a second.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    RetryState,
    TimeoutType,
)
from temporalio.exceptions import (
    TimeoutError as EngineTimeout,
)
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    BREAKDOWN_RE_RUNS,
    BREAKDOWN_ROUNDS,
    ProductBreakdownInput,
)
from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

TQ = "breakdown-rerun-test"
DONE = [{"ok": True, "ref": "#41", "url": "", "detail": "", "existed": False,
         "nothing_to_build": False}]
ASK_AGAIN = [{"ok": False, "ref": "", "retry": True, "detail": "", "existed": False,
              "nothing_to_build": False}]

#: What each attempt of the round does, in order; the last one repeats.
SCRIPT: list[str] = []
ATTEMPTS: list[ProductBreakdownInput] = []
TOLD: list[ProductBreakdownInput] = []
STARTED = {"event": None}


@activity.defn(name="product_role_break_down")
async def _a_round(inp: ProductBreakdownInput) -> list[dict]:
    ATTEMPTS.append(inp)
    STARTED["event"].set()
    what = SCRIPT[min(len(ATTEMPTS), len(SCRIPT)) - 1]
    if what == "silent":
        await asyncio.sleep(3600)        # never beats: the engine hears nothing
    if what == "beating":
        while True:                      # beats, and never ends: only the ceiling stops it
            activity.heartbeat()
            await asyncio.sleep(0.1)
    if what == "error":
        raise ApplicationError("the harness failed", non_retryable=True)
    return ASK_AGAIN if what == "ask-again" else DONE


@activity.defn(name="product_breakdown_did_not_finish")
async def _told(inp: ProductBreakdownInput) -> bool:
    TOLD.append(inp)
    return True


@pytest.fixture
async def env(monkeypatch):
    ATTEMPTS.clear()
    TOLD.clear()
    SCRIPT.clear()
    STARTED["event"] = asyncio.Event()
    monkeypatch.setattr(wf, "_ROUND_HEARTBEAT", timedelta(seconds=1))
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env, **kw):
    return Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                  activities=[_a_round, _told], workflow_runner=UnsandboxedWorkflowRunner(),
                  max_cached_workflows=0, **kw)


def _input(**kw) -> ProductBreakdownInput:
    return ProductBreakdownInput(project="acme", number=7, actor="bia", asked_for=True,
                                 conversation="C1", room="R1", **kw)


async def _run(env, *script: str, conversation: bool = True):
    SCRIPT[:] = script
    inp = _input() if conversation else ProductBreakdownInput(
        project="acme", number=7, actor="bia", asked_for=False)
    async with _worker(env):
        try:
            return await asyncio.wait_for(env.client.execute_workflow(
                ProductBreakdownWorkflow.run, inp, id=f"breakdown-{uuid.uuid4()}", task_queue=TQ),
                timeout=60)
        except Exception as exc:  # noqa: BLE001 — each case asserts on what ended it
            return exc


# ── the worker went away: run the round again, tell nobody ──────────────────────────────────────

@pytest.mark.owns_its_engine
async def test_a_round_whose_heartbeat_stopped_is_run_again_and_the_person_is_told_nothing(env):
    filed = await _run(env, "silent", "done")

    assert filed == DONE, filed
    assert len(ATTEMPTS) == 2
    assert TOLD == [], "the person was told it did not finish about a round that was run again"


@pytest.mark.owns_its_engine
async def test_a_round_run_again_is_the_same_round_not_the_next_one(env):
    await _run(env, "silent", "done")

    assert [a.rounds_left for a in ATTEMPTS] == [BREAKDOWN_ROUNDS - 1, BREAKDOWN_ROUNDS - 1]


@pytest.mark.owns_its_engine
async def test_a_worker_restarted_in_the_middle_of_the_round_runs_it_again_on_the_new_one(env):
    SCRIPT[:] = ["silent", "done"]
    async with _worker(env, graceful_shutdown_timeout=timedelta(0)):
        handle = await env.client.start_workflow(
            ProductBreakdownWorkflow.run, _input(), id=f"breakdown-{uuid.uuid4()}",
            task_queue=TQ)
        await asyncio.wait_for(STARTED["event"].wait(), timeout=20)
    # the worker is gone, as an install takes it; the next one finds the round to do again
    async with _worker(env):
        filed = await asyncio.wait_for(handle.result(), timeout=60)

    assert filed == DONE and len(ATTEMPTS) == 2
    assert TOLD == []


@pytest.mark.owns_its_engine
async def test_the_rounds_still_follow_each_other_after_a_round_was_run_again(env):
    filed = await _run(env, "silent", "ask-again", "done")

    assert filed == DONE
    assert [a.rounds_left for a in ATTEMPTS] == [BREAKDOWN_ROUNDS - 1, BREAKDOWN_ROUNDS - 1,
                                                 BREAKDOWN_ROUNDS - 2]


@pytest.mark.owns_its_engine
async def test_a_round_that_keeps_losing_its_worker_is_run_the_named_number_of_times_and_told(env):
    failed = await _run(env, "silent")

    assert isinstance(failed, Exception) and not isinstance(failed, asyncio.TimeoutError)
    assert len(ATTEMPTS) == 1 + BREAKDOWN_RE_RUNS
    assert [(t.conversation, t.room) for t in TOLD] == [("C1", "R1")], TOLD


@pytest.mark.owns_its_engine
async def test_a_breakdown_no_conversation_asked_for_is_run_again_the_same_way(env):
    filed = await _run(env, "silent", "done", conversation=False)

    assert filed == DONE and len(ATTEMPTS) == 2 and TOLD == []


# ── what is NOT run again ───────────────────────────────────────────────────────────────────────

@pytest.mark.owns_its_engine
async def test_an_error_the_breakdown_itself_raised_is_not_run_again(env):
    failed = await _run(env, "error", "done")

    assert isinstance(failed, Exception)
    assert len(ATTEMPTS) == 1, "a real error was run again"
    assert len(TOLD) == 1


@pytest.mark.owns_its_engine
async def test_the_ceiling_of_a_round_is_not_run_again(env, monkeypatch):
    monkeypatch.setattr(wf, "_ROUND_CEILING", timedelta(seconds=1))
    monkeypatch.setattr(wf, "_ROUND_HEARTBEAT", timedelta(seconds=30))

    failed = await _run(env, "beating", "done")

    assert isinstance(failed, Exception)
    assert len(ATTEMPTS) == 1, "a round that ran to its ceiling was run again"
    assert len(TOLD) == 1


@pytest.mark.owns_its_engine
async def test_a_breakdown_an_operator_cancelled_is_not_run_again(env):
    SCRIPT[:] = ["silent"]
    async with _worker(env):
        handle = await env.client.start_workflow(
            ProductBreakdownWorkflow.run, _input(), id=f"breakdown-{uuid.uuid4()}",
            task_queue=TQ)
        await asyncio.wait_for(STARTED["event"].wait(), timeout=20)
        await handle.cancel()
        with pytest.raises(Exception):  # noqa: B017, PT011 — whatever ends a cancelled run
            await asyncio.wait_for(handle.result(), timeout=30)

    assert len(ATTEMPTS) == 1, "a cancelled breakdown was run again"


def test_the_number_of_runs_again_is_small_and_named():
    assert BREAKDOWN_RE_RUNS == 3


def _with_cause(cause: BaseException) -> ActivityError:
    error = ActivityError("the round ended", scheduled_event_id=1, started_event_id=2,
                          identity="w", activity_type="product_role_break_down", activity_id="1",
                          retry_state=RetryState.MAXIMUM_ATTEMPTS_REACHED)
    error.__cause__ = cause
    return error


def test_the_cause_alone_says_whether_a_worker_went_away():
    """`_the_worker_went_away` called on each failure the engine gives, with no double of it."""
    assert wf._the_worker_went_away(_with_cause(
        EngineTimeout("no heartbeat", type=TimeoutType.HEARTBEAT, last_heartbeat_details=[])))
    assert wf._the_worker_went_away(_with_cause(
        ApplicationError("shut down", type="WorkerShutdown")))
    assert not wf._the_worker_went_away(_with_cause(
        EngineTimeout("the ceiling", type=TimeoutType.START_TO_CLOSE, last_heartbeat_details=[])))
    assert not wf._the_worker_went_away(_with_cause(
        ApplicationError("the breakdown broke", type="RuntimeError")))
    assert not wf._the_worker_went_away(_with_cause(RuntimeError("anything else")))


# ── a breakdown in flight when this is installed ────────────────────────────────────────────────

@pytest.mark.owns_its_engine
async def test_a_breakdown_that_ended_the_old_way_replays_and_one_in_flight_takes_the_new_way(
        env, monkeypatch):
    """Two recordings made WITHOUT the marker of the new way, as a worker before this one wrote
    them: one whose round lost its worker and ended with the telling, and one still running its
    round. Both replay on this code, and the second, when its worker goes, runs the round again."""
    from temporalio import workflow as tw

    real = tw.patched
    SCRIPT[:] = ["silent", "done"]
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == wf._A_ROUND_IS_RUN_AGAIN
                  else real(name))
        async with _worker(env):
            ended = env.client.get_workflow_handle(
                (await env.client.start_workflow(
                    ProductBreakdownWorkflow.run, _input(), id=f"breakdown-{uuid.uuid4()}",
                    task_queue=TQ)).id)
            with pytest.raises(Exception):  # noqa: B017, PT011 — the old way ends in failure
                await asyncio.wait_for(ended.result(), timeout=60)
            old_end = await ended.fetch_history()
        assert len(TOLD) == 1 and len(ATTEMPTS) == 1, "the recording is not of the old way"

        ATTEMPTS.clear()
        TOLD.clear()
        STARTED["event"].clear()
        async with _worker(env, graceful_shutdown_timeout=timedelta(0)):
            running = await env.client.start_workflow(
                ProductBreakdownWorkflow.run, _input(), id=f"breakdown-{uuid.uuid4()}",
                task_queue=TQ)
            await asyncio.wait_for(STARTED["event"].wait(), timeout=20)
            in_flight = await running.fetch_history()

    replayer = Replayer(workflows=[ProductBreakdownWorkflow],
                        data_converter=pydantic_data_converter,
                        workflow_runner=UnsandboxedWorkflowRunner())
    await replayer.replay_workflow(old_end)
    await replayer.replay_workflow(in_flight)

    # the same breakdown, its worker gone and a new one up: it takes the new way
    SCRIPT[:] = ["done"]
    started = time.monotonic()
    async with _worker(env):
        filed = await asyncio.wait_for(running.result(), timeout=60)
    assert filed == DONE and TOLD == [], (filed, TOLD, time.monotonic() - started)
    await replayer.replay_workflow(await running.fetch_history())
