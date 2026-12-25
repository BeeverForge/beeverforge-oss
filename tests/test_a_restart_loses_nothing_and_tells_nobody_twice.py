"""#1297, "Done when": a worker restart planted in the middle of a conversation turn, a build and a
deploy watch loses nothing and tells nobody twice. The breakdown's is
`test_a_breakdown_cut_by_a_restart_is_finished_by_the_next_worker`.

The workers are the worker's own shape: one on `TASK_QUEUE` for the workflows and one for each kind
of long activity, all told to stop together and all replaced."""

from __future__ import annotations

import asyncio
import threading
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.contracts import JobState
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import door, voice
from beeverforge.product.engine import Message, Reply
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.activities import conversation_report, conversation_turn
from beeverforge.runtime.temporal.conversation import ConversationWorkflow
from beeverforge.runtime.temporal.io import (
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
    JobParams,
)
from beeverforge.runtime.temporal.queues import KIND_QUEUES, ByKind
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow, JobWorkflow
from tests import test_a_job_goes_on_when_its_worker_goes as job

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@asynccontextmanager
async def _the_workers(env, workflows, activities, *, drain: float = 0):
    """Leaving the block is the restart's first half: every worker is told to stop, and waits
    `drain` seconds for what it runs before cancelling it."""
    workers = [Worker(env.client, task_queue=queue,
                      workflows=workflows if queue == TASK_QUEUE else [], activities=activities,
                      interceptors=[ByKind()], workflow_runner=UnsandboxedWorkflowRunner(),
                      max_cached_workflows=0,
                      graceful_shutdown_timeout=timedelta(seconds=drain))
               for queue in (TASK_QUEUE, *KIND_QUEUES)]
    running = [asyncio.ensure_future(w.run()) for w in workers]
    try:
        yield workers
    finally:
        await asyncio.gather(*(w.shutdown() for w in workers))
        await asyncio.gather(*running)


# ── a conversation turn ─────────────────────────────────────────────────────────────────────────

async def test_a_turn_cut_by_a_restart_is_answered_by_the_next_worker_once(
        env, monkeypatch, tmp_path):
    from beeverforge.product.engine_words import open_watched
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    books = Project(name="books", repo_path="/work/books", language="pt-BR",
                    product=ProductConfig(docs_repo="acme/books-docs", agent_name="Nina"))
    ProjectRegistry(path).add(books)
    turns: list[bool] = []          # each attempt: whether it knew it was running again
    begun, over = threading.Event(), threading.Event()

    def turn(project, inp, *, again=False, **_):
        turns.append(again)
        if not again:
            begun.set()
            over.wait(20)           # still at work when its worker is told to stop
        return [Reply(text=f"resposta a: {inp.text}", addressed_to=inp.speaker,
                      in_reply_to=inp.id, conversation=inp.conversation)]

    monkeypatch.setattr(acts, "_conversation_turn", turn)
    parts = ([ConversationWorkflow], [conversation_turn, conversation_report])
    try:
        async with _the_workers(env, *parts):
            ack = await door.receive(
                Message(project="books", conversation="sala", speaker="U0ANA",
                        text="exporta o relatório", via="panel", mentions_role=True),
                project=books, client=env.client,
                settings=door.Settings(debounce_seconds=0.1, bound_seconds=600.0))
            assert await asyncio.to_thread(begun.wait, 20)
        async with _the_workers(env, *parts):
            handle = env.client.get_workflow_handle(ack.workflow_id)
            for _ in range(400):
                # as whoever shows the conversation reads it: the engine holds it sealed (#16)
                got = open_watched(await handle.query("watch", 0), product_key(books), "sala")
                if any("resposta" in r["text"] for e in got["entries"] for r in e.get("replies", [])):
                    break
                await asyncio.sleep(0.05)
    finally:
        over.set()

    said = [r["text"] for e in got["entries"] for r in e.get("replies", [])]
    assert turns == [False, True], turns
    assert said.count("resposta a: exporta o relatório") == 1, said
    assert voice.broke(language="pt-BR") not in said, said


# ── a build ─────────────────────────────────────────────────────────────────────────────────────

async def test_a_build_cut_by_a_restart_is_finished_and_every_word_is_said_once(env):
    said: list[str] = []

    def counted(name, answer):
        @activity.defn(name=name)
        async def it(inp) -> object:
            said.append(f"{name} {inp}")
            return answer
        return it

    tellings = {"notify_coordinator_say": None, "tell_the_requester": True,
                "tell_the_requester_it_merged": True, "record_outcome": "ok",
                "record_job_metrics": None}
    quiet = [a for a in job.QUIET
             if a.__temporal_activity_definition.name not in tellings]
    parts = ([JobWorkflow],
             [job._run, job._status, job._checks, job._merge, job._review, job._who, *quiet,
              *(counted(name, answer) for name, answer in tellings.items())])
    job.RUNS.clear()
    job.CHECKS.clear()
    job.SCRIPT[:] = ["silent", "done"]
    job.STARTED["run"] = asyncio.Event()

    async with _the_workers(env, *parts):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="87", promote=False),
            id=f"wf-{uuid.uuid4()}", task_queue=TASK_QUEUE)
        await asyncio.wait_for(job.STARTED["run"].wait(), timeout=30)
    async with _the_workers(env, *parts):
        result = await asyncio.wait_for(h.result(), timeout=60)

    assert result.state is JobState.MERGED, result
    assert [r.attempt for r in job.RUNS] == [0, 1]
    names = [line.split()[0] for line in said]
    assert names.count("tell_the_requester_it_merged") == 1, said
    assert names.count("record_outcome") == 1, said
    assert len(said) == len(set(said)), said      # no sentence is said again


# ── a deploy watch ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cut", ["the read of the deploy", "the telling of the outcome"])
async def test_a_deploy_watch_cut_by_a_restart_settles_and_tells_once(env, cut):
    """The read is cancelled and read again. The telling is short: the old worker finishes it
    inside its drain, so the next one does not say it again."""
    reads: list[int] = []
    told: list[str] = []
    settled: list[str] = []
    begun, go = asyncio.Event(), asyncio.Event()

    @activity.defn(name="check_deploy_status")
    async def status(inp: DeployStatusInput) -> dict:
        reads.append(1)
        if cut == "the read of the deploy" and len(reads) == 1:
            begun.set()
            await asyncio.Event().wait()
        return {"status": "success", "run_url": "u/7"}

    @activity.defn(name="notify_deploy")
    async def notify(inp: DeployNotifyInput) -> None:
        if cut == "the telling of the outcome":
            begun.set()
            await go.wait()
        told.append(inp.status)

    @activity.defn(name="settle_ticket")
    async def settle(inp: HoldSyncInput) -> str:
        settled.append("settled")
        return ""

    @activity.defn(name="record_outcome")
    async def record(inp: HoldSyncInput) -> str:
        settled.append("recorded")
        return "ok"

    parts = ([DeployWatchWorkflow], [status, notify, settle, record])
    drain = 0 if cut == "the read of the deploy" else 20
    async with _the_workers(env, *parts, drain=drain):
        h = await env.client.start_workflow(
            DeployWatchWorkflow.run,
            DeployWatchInput(project="p", issue="10", pr_url="https://x/pr/1",
                             workflow="deploy.yml", delivers=True),
            id=f"dw-{uuid.uuid4()}", task_queue=TASK_QUEUE)
        await asyncio.wait_for(begun.wait(), timeout=30)
        asyncio.get_running_loop().call_later(0.2, go.set)   # once the stop has been asked
    async with _the_workers(env, *parts):
        assert await asyncio.wait_for(h.result(), timeout=60) == "success"

    assert told == ["success"], told
    assert settled == ["settled", "recorded"], settled
