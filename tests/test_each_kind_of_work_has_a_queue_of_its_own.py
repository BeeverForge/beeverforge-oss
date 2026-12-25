"""#1297: conversations, builds and rounds do not wait behind one another. The long activities of
each kind go to a queue of their own with a limit of its own; workflows stay where they were."""

from __future__ import annotations

import asyncio
import os
import threading
import uuid
from collections.abc import Sequence
from contextlib import AsyncExitStack
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity, workflow
from temporalio.api.workflowservice.v1 import DescribeTaskQueueResponse
from temporalio.common import RawValue
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.observability import factory_health as fh
from beeverforge.runtime.temporal import (
    BUILDS_QUEUE,
    CONVERSATIONS_QUEUE,
    FORMER_TASK_QUEUE,
    ROUNDS_QUEUE,
    TASK_QUEUE,
    max_concurrent_activities,
    retire,
)
from beeverforge.runtime.temporal import worker as worker_module
from beeverforge.runtime.temporal.queues import KIND_QUEUES, QUEUE_OF, ByKind

pytestmark = pytest.mark.owns_its_engine


@activity.defn(name="run_job")
async def _build() -> str:
    return activity.info().task_queue


@activity.defn(name="conversation_turn")
async def _turn() -> str:
    return activity.info().task_queue


@activity.defn(name="check_pr_status")
async def _short() -> str:
    return activity.info().task_queue


@workflow.defn(name="OneOfEach", sandboxed=False)
class _OneOfEach:
    @workflow.run
    async def run(self) -> list[str]:
        return [await workflow.execute_activity(name, start_to_close_timeout=timedelta(minutes=1),
                                                result_type=str)
                for name in ("run_job", "conversation_turn", "check_pr_status")]


def _worker(env, queue, *, workflows=(), interceptors=()):
    return Worker(env.client, task_queue=queue, workflows=list(workflows),
                  activities=[_build, _turn, _short], interceptors=list(interceptors),
                  workflow_runner=UnsandboxedWorkflowRunner())


async def _asked_on(env, queue):
    handle = await env.client.start_workflow(_OneOfEach.run, id=f"k-{uuid.uuid4().hex}",
                                             task_queue=queue)
    return await handle.result(), await handle.fetch_history()


async def test_a_long_activity_goes_to_the_queue_of_its_kind():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with _worker(env, TASK_QUEUE, workflows=[_OneOfEach], interceptors=[ByKind()]), \
                _worker(env, BUILDS_QUEUE), _worker(env, CONVERSATIONS_QUEUE):
            went, _ = await _asked_on(env, TASK_QUEUE)
    assert went == [BUILDS_QUEUE, CONVERSATIONS_QUEUE, TASK_QUEUE]


@workflow.defn(name="EveryActivity", sandboxed=False)
class _EveryActivity:
    @workflow.run
    async def run(self) -> None:
        """Every activity the worker runs, asked for by its own function as the workflows do."""
        await asyncio.gather(*(
            workflow.execute_activity(one, args=[], start_to_close_timeout=timedelta(minutes=1))
            for one in worker_module.WORKER_ACTIVITIES), return_exceptions=True)


async def test_every_activity_of_the_worker_waits_on_the_queue_of_its_kind():
    went = {}

    @activity.defn(dynamic=True)
    async def any_of_them(args: Sequence[RawValue]) -> None:
        went[activity.info().activity_type] = activity.info().task_queue

    async with await WorkflowEnvironment.start_time_skipping() as env, AsyncExitStack() as up:
        for queue in (TASK_QUEUE, *KIND_QUEUES):
            await up.enter_async_context(Worker(
                env.client, task_queue=queue, activities=[any_of_them],
                workflows=[_EveryActivity] if queue == TASK_QUEUE else [],
                interceptors=[ByKind()], workflow_runner=UnsandboxedWorkflowRunner()))
        await env.client.execute_workflow(_EveryActivity.run, id="every", task_queue=TASK_QUEUE)

    names = [a.__temporal_activity_definition.name for a in worker_module.WORKER_ACTIVITIES]
    assert went == {name: QUEUE_OF.get(name, TASK_QUEUE) for name in names}
    assert went["product_sweep"] == ROUNDS_QUEUE
    assert went["run_job"] == BUILDS_QUEUE
    assert went["conversation_turn"] == CONVERSATIONS_QUEUE


async def test_what_a_workflow_on_the_former_queue_asks_for_stays_there():
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with _worker(env, FORMER_TASK_QUEUE, workflows=[_OneOfEach],
                           interceptors=[ByKind()]):
            went, _ = await _asked_on(env, FORMER_TASK_QUEUE)
    assert went == [FORMER_TASK_QUEUE] * 3


async def test_a_history_recorded_on_one_queue_replays_with_the_queues_apart():
    """No `patched` marker: a replay matches an activity by type and id, not by its queue."""
    async with await WorkflowEnvironment.start_time_skipping() as env:
        async with _worker(env, TASK_QUEUE, workflows=[_OneOfEach]):
            went, history = await _asked_on(env, TASK_QUEUE)
    assert went == [TASK_QUEUE] * 3
    await Replayer(workflows=[_OneOfEach], interceptors=[ByKind()],
                   workflow_runner=UnsandboxedWorkflowRunner()).replay_workflow(history)


@workflow.defn(name="Ask", sandboxed=False)
class _Ask:
    @workflow.run
    async def run(self, name: str) -> str:
        return await workflow.execute_activity(
            name, start_to_close_timeout=timedelta(minutes=5), result_type=str)


async def test_a_full_builds_queue_holds_no_answer_to_a_person():
    release = asyncio.Event()

    @activity.defn(name="run_job")
    async def long_build() -> str:
        await release.wait()
        return "built"

    async with await WorkflowEnvironment.start_time_skipping() as env:
        workers = [
            Worker(env.client, task_queue=TASK_QUEUE, workflows=[_Ask], activities=[_short],
                   interceptors=[ByKind()], workflow_runner=UnsandboxedWorkflowRunner(),
                   max_concurrent_activities=1),
            Worker(env.client, task_queue=BUILDS_QUEUE, activities=[long_build],
                   max_concurrent_activities=1),
            Worker(env.client, task_queue=CONVERSATIONS_QUEUE, activities=[_turn],
                   max_concurrent_activities=1)]
        async with workers[0], workers[1], workers[2]:
            build = await env.client.start_workflow(_Ask.run, "run_job", id="b",
                                                    task_queue=TASK_QUEUE)
            turn = await env.client.start_workflow(_Ask.run, "conversation_turn", id="t",
                                                   task_queue=TASK_QUEUE)
            assert await asyncio.wait_for(turn.result(), 30) == CONVERSATIONS_QUEUE
            release.set()
            assert await build.result() == "built"


def test_the_worker_serves_every_queue_with_its_own_limit(monkeypatch):
    built = []
    monkeypatch.setattr(worker_module, "Worker", lambda client, **kw: built.append(kw))
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_BUILDS", "3")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_CONVERSATIONS", "0")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_ROUNDS", "many")

    worker_module._workers(object(), (TASK_QUEUE, FORMER_TASK_QUEUE))

    assert {w["task_queue"]: w["max_concurrent_activities"] for w in built} == {
        TASK_QUEUE: 8, FORMER_TASK_QUEUE: 8, BUILDS_QUEUE: 3, CONVERSATIONS_QUEUE: 1,
        ROUNDS_QUEUE: 4}
    assert [bool(w["workflows"]) for w in built] == [True, True, False, False, False]
    for one in built:   # all drain alike, and each can run whatever waits on its queue
        assert one["activities"] is worker_module.WORKER_ACTIVITIES
        assert ByKind in [type(i) for i in one["interceptors"]]
        assert one["graceful_shutdown_timeout"] == timedelta(seconds=retire.seconds())


async def test_every_slot_has_a_thread_whatever_the_machine(monkeypatch):
    """Activities do their work in `asyncio.to_thread`, whose own pool on two CPUs is six
    threads: a full builds queue then held every conversation in spite of the queues."""
    monkeypatch.setattr(os, "cpu_count", lambda: 2)
    monkeypatch.setattr(os, "process_cpu_count", lambda: 2, raising=False)
    slots = sum(max_concurrent_activities(queue) for queue in (TASK_QUEUE, *KIND_QUEUES))
    all_at_once = threading.Barrier(slots)

    worker_module._a_thread_for_every_slot((TASK_QUEUE,))

    # each waits until every slot's thread is running; a smaller pool breaks the barrier
    await asyncio.gather(*(asyncio.to_thread(all_at_once.wait, 10) for _ in range(slots)))


def test_every_activity_that_is_sent_to_a_queue_is_one_the_worker_runs():
    run = {a.__temporal_activity_definition.name for a in worker_module.WORKER_ACTIVITIES}
    assert set(QUEUE_OF) <= run
    assert set(QUEUE_OF.values()) == set(KIND_QUEUES)


def test_the_limit_of_a_queue_has_a_default(monkeypatch):
    for queue, name in ((BUILDS_QUEUE, "BUILDS"), (ROUNDS_QUEUE, "ROUNDS")):
        monkeypatch.delenv(f"BEEVERFORGE_MAX_CONCURRENT_{name}", raising=False)
        assert max_concurrent_activities(queue) == {BUILDS_QUEUE: 8, ROUNDS_QUEUE: 4}[queue]


async def test_the_health_check_says_a_queue_nothing_takes_from(monkeypatch):
    from beeverforge.runtime.temporal import view

    now = datetime.now(UTC)

    class Engine:
        async def describe_task_queue(self, asked):
            answer = DescribeTaskQueueResponse()
            if asked.task_queue.name != CONVERSATIONS_QUEUE:
                answer.pollers.add().last_access_time.FromDatetime(now)
            return answer

    async def connect():
        return SimpleNamespace(workflow_service=Engine())

    monkeypatch.setattr(view, "connect", connect)
    monkeypatch.setattr(view, "temporal_config", lambda: ("engine:7233", "default"))
    source = await fh._read_worker()
    assert source["unpolled"] == [CONVERSATIONS_QUEUE]
    said = fh.worker_check(source, {}, {"worker_unseen_fail_seconds": 120}, now)
    assert said.status == fh.WARN and CONVERSATIONS_QUEUE in said.said
