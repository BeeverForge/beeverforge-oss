"""#1297 — a worker sent SIGUSR1 retires: it takes no new work, finishes what it holds and ends.
SIGTERM means what it did, during a retire too.

The workers are the real ones (`worker._workers`, served by `worker.serve`) on Temporal's test
server, with a workflow and activities of the test's own and bounds of a second or two."""

from __future__ import annotations

import asyncio
import logging
import os
import signal
from datetime import timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.observability import health
from beeverforge.runtime.temporal import TASK_QUEUE, retire, worker
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.queues import KIND_QUEUES

pytestmark = pytest.mark.owns_its_engine

#: what the activity `hold` saw, in order
SEEN: list[str] = []
RELEASE: dict[str, asyncio.Event] = {}


@activity.defn
async def hold(name: str) -> str:
    """At work until released, beating as the long activities do."""
    SEEN.append(f"began {name}")
    try:
        while not RELEASE[name].is_set():
            activity.heartbeat(name)
            await asyncio.sleep(0.05)
    except asyncio.CancelledError:
        details = activity.cancellation_details()
        SEEN.append(f"cut {name}: ends={acts._the_work_must_end(details)} "  # noqa: SLF001
                    f"shutdown={details.worker_shutdown} asked={details.cancel_requested} "
                    f"cancelled={activity.is_cancelled()}")
        raise
    SEEN.append(f"done {name}")
    return name


@workflow.defn(sandboxed=False)
class Holds:
    def __init__(self) -> None:
        self.cancel = False

    @workflow.signal
    def stop_it(self) -> None:
        self.cancel = True

    @workflow.run
    async def run(self, name: str) -> str:
        running = workflow.start_activity(
            hold, name, start_to_close_timeout=timedelta(hours=1),
            heartbeat_timeout=timedelta(seconds=2),
            retry_policy=RetryPolicy(maximum_attempts=1),
            cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED)
        await workflow.wait_condition(lambda: self.cancel or running.done())
        if self.cancel:
            running.cancel()
        return await running


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    SEEN.clear()
    RELEASE.clear()
    health.forget()
    monkeypatch.setattr(worker, "WORKER_ACTIVITIES", [hold])
    monkeypatch.setattr(worker, "WORKER_WORKFLOWS", [Holds])
    # the workflow is not in the sandbox, and heartbeats reach the server at once
    monkeypatch.setattr(worker, "Worker", lambda *a, **kw: Worker(
        *a, **kw, workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0,
        max_heartbeat_throttle_interval=timedelta(seconds=0.1),
        default_heartbeat_throttle_interval=timedelta(seconds=0.1)))
    monkeypatch.setattr(worker, "DRAIN_SECONDS", 1)
    monkeypatch.setenv(retire.VARIABLE, "30")


async def until(said, within: float = 15) -> None:
    async with asyncio.timeout(within):
        while not said():
            await asyncio.sleep(0.02)


async def serving(env) -> tuple[list, asyncio.Task]:
    workers = worker._workers(env.client, (TASK_QUEUE,))  # noqa: SLF001
    task = asyncio.ensure_future(worker.serve(workers))
    await until(lambda: all(w.is_running for w in workers))
    return workers, task


async def start(env, name: str):
    RELEASE[name] = asyncio.Event()
    return await env.client.start_workflow(Holds.run, name, id=name, task_queue=TASK_QUEUE)


async def ends_of(handle) -> list[tuple]:
    """How the engine recorded each end of the workflow's activity."""
    ends = []
    async for event in handle.fetch_history_events():
        for kind in ("completed", "failed", "canceled", "timed_out"):
            field = f"activity_task_{kind}_event_attributes"
            if not event.HasField(field):
                continue
            attributes = getattr(event, field)
            failure = getattr(attributes, "failure", None)
            ends.append((kind,) if failure is None else (
                kind, failure.message, failure.application_failure_info.type,
                failure.application_failure_info.non_retryable,
                getattr(attributes, "retry_state", None)))
    return ends


async def test_a_retiring_worker_takes_nothing_new_and_finishes_what_it_holds(
        env, caplog):
    caplog.set_level(logging.INFO, logger="beeverforge.worker")
    workers, old = await serving(env)
    first = await start(env, "first")
    await until(lambda: "began first" in SEEN)

    os.kill(os.getpid(), signal.SIGUSR1)
    await until(lambda: "BEEVERFORGE_RETIRING" in caplog.text)
    assert "1 activities still running" in caplog.text
    assert (await health.ready())["retiring"] is True

    # nobody takes the new job's workflow task nor its activity while only the retiring one is up
    second = await start(env, "second")
    RELEASE["second"].set()
    await asyncio.sleep(1.5)  # past a stop's time, too
    assert SEEN == ["began first"] and not old.done()

    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[Holds], activities=[hold],
                      workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0):
        assert await asyncio.wait_for(second.result(), 20) == "second"
        RELEASE["first"].set()
        assert await asyncio.wait_for(first.result(), 20) == "first"
        await asyncio.wait_for(old, 15)

    assert SEEN == ["began first", "began second", "done second", "done first"]
    assert await ends_of(first) == [("completed",)]
    assert "BEEVERFORGE_RETIRED" in caplog.text


async def test_a_jobs_cancel_still_reaches_a_retiring_worker(env):
    _workers, old = await serving(env)
    handle = await start(env, "job")
    await until(lambda: "began job" in SEEN)
    os.kill(os.getpid(), signal.SIGUSR1)
    await until(lambda: health._RETIRING)  # noqa: SLF001

    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[Holds],
                      workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0):
        await handle.signal(Holds.stop_it)
        await asyncio.wait_for(old, 20)

    assert SEEN == ["began job",
                    "cut job: ends=True shutdown=False asked=True cancelled=True"]
    assert [end[0] for end in await ends_of(handle)] == ["canceled"]


async def the_sdks_own_cut(env) -> tuple[list, list]:
    """What the SDK does when the grace it was built with ends: the reference."""
    SEEN.clear()
    old = [Worker(env.client, task_queue=queue,
                  workflows=[Holds] if queue == TASK_QUEUE else [], activities=[hold],
                  workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0)
           for queue in (TASK_QUEUE, *KIND_QUEUES)]
    running = [asyncio.ensure_future(w.run()) for w in old]
    handle = await start(env, "reference")
    await until(lambda: "began reference" in SEEN)
    await asyncio.gather(*(w.shutdown() for w in old))
    await asyncio.gather(*running)
    # the workflow's end needs a worker to take it
    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[Holds],
                      workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0):
        with pytest.raises(Exception, match="Workflow execution failed"):
            await asyncio.wait_for(handle.result(), 20)
    return [s.replace("reference", "job") for s in SEEN], await ends_of(handle)


@pytest.mark.parametrize("how", ["sigterm", "sigterm during a retire", "the retire's bound",
                                 "ctrl-c"])
async def test_what_is_cut_ends_as_under_the_sdks_own_shutdown(env, monkeypatch, caplog, how):
    caplog.set_level(logging.INFO, logger="beeverforge.worker")
    seen, ends = await the_sdks_own_cut(env)
    assert (ends[0][0], ends[0][2]) == ("failed", "WorkerShutdown")
    SEEN.clear()
    if how == "the retire's bound":
        monkeypatch.setattr(worker, "DRAIN_SECONDS", 600)
        monkeypatch.setenv(retire.VARIABLE, "1")

    _workers, old = await serving(env)
    handle = await start(env, "job")
    await until(lambda: "began job" in SEEN)
    if how != "sigterm" and how != "ctrl-c":
        os.kill(os.getpid(), signal.SIGUSR1)
        await until(lambda: health._RETIRING)  # noqa: SLF001
    if how.startswith("sigterm"):
        os.kill(os.getpid(), signal.SIGTERM)
    elif how == "ctrl-c":
        old.cancel()  # what `asyncio.run` does on SIGINT
    await asyncio.wait({old}, timeout=15)
    assert old.done()

    async with Worker(env.client, task_queue=TASK_QUEUE, workflows=[Holds],
                      workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0):
        with pytest.raises(Exception, match="Workflow execution failed"):
            await asyncio.wait_for(handle.result(), 20)
    assert SEEN == seen
    assert await ends_of(handle) == ends
    # whoever watches the old worker of an upgrade reads this line, and it must not say all is done
    assert "BEEVERFORGE_RETIRED:" not in caplog.text
    assert ("BEEVERFORGE_RETIRE_CUT: this worker ends, and 1 " in caplog.text) == ("retire" in how)


async def test_one_worker_failing_gives_what_runs_a_stops_time_not_the_retires(env):
    workers, old = await serving(env)
    await start(env, "job")
    await until(lambda: "began job" in SEEN)
    await workers[0]._config["on_fatal_error"](RuntimeError("the poll broke"))  # noqa: SLF001
    await until(lambda: any(s.startswith("cut job: ends=True shutdown=True") for s in SEEN))
    old.cancel()
    await asyncio.wait({old}, timeout=15)
    assert old.done()


@pytest.mark.parametrize(("raw", "seconds"), [
    ("", retire.ACTIVITY_CEILING), ("90", 90), ("0", retire.ACTIVITY_CEILING),
    ("soon", retire.ACTIVITY_CEILING)])
def test_the_retires_bound_is_read_from_the_environment(monkeypatch, raw, seconds):
    monkeypatch.setenv(retire.VARIABLE, raw)
    assert retire.seconds() == seconds


def test_a_temporalio_that_cannot_be_reached_ends_the_process_at_a_stops_time(monkeypatch, caplog):
    """An upgrade that moved the private parts must not leave a stop waiting the retire's bound."""
    ended: list[int] = []
    monkeypatch.setattr(retire, "_end", lambda: ended.append(1))
    moved = [SimpleNamespace()]

    retire._cut(moved)

    assert ended == [1] and "BEEVERFORGE_STOP_CUT" in caplog.text
    assert "unknown" in str(retire.held(moved)), "the count would stop a retire from starting"
