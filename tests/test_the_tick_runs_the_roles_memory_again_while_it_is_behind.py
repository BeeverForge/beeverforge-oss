"""The knowledge tick does not wait six hours while the role's memory has a backlog.

After the map, the distillation and the documents, the tick runs the memory pass again while the
pass says lines are left - bounded by a count and by the workflow's clock - behind a patch marker,
so a history recorded before it replays. A pass that failed ends the loop and never the tick; each
project has its own tick, so one backlog holds nobody else's.
"""

from __future__ import annotations

import uuid

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
from beeverforge.runtime.temporal.workflow import KnowledgeRefreshWorkflow

pytestmark = pytest.mark.owns_its_engine

RAN: list[str] = []


def _stand_ins(more_for):
    """The tick's four activities stood in for; the memory one says `more` for the first
    `more_for` calls of each project."""
    calls: dict[str, int] = {}

    @activity.defn(name="refresh_knowledge")
    async def refresh(inp: KnowledgeRefreshInput) -> str:
        return "unchanged"

    @activity.defn(name="distil_conversations")
    async def distil(inp: KnowledgeRefreshInput) -> str:
        return "ok"

    @activity.defn(name="ingest_documents")
    async def documents(inp: KnowledgeRefreshInput) -> str:
        RAN.append(f"documents:{inp.project}")
        return "none"

    @activity.defn(name="remember_conversations")
    async def remember(inp: KnowledgeRefreshInput) -> dict:
        calls[inp.project] = calls.get(inp.project, 0) + 1
        RAN.append(f"memory:{inp.project}")
        if more_for == "fails":
            raise RuntimeError("the pass fell over")
        return {"said": "read", "more": calls[inp.project] <= more_for}

    return [refresh, distil, documents, remember]


async def _tick(env, activities, project="acme"):
    async with Worker(env.client, task_queue="tq-memory", workflows=[KnowledgeRefreshWorkflow],
                      activities=activities, workflow_runner=UnsandboxedWorkflowRunner()):
        handle = await env.client.start_workflow(
            KnowledgeRefreshWorkflow.run, project, id=f"okf-{uuid.uuid4()}",
            task_queue="tq-memory")
        out = await handle.result()
        return out, await handle.fetch_history()


async def _env():
    return await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)


async def test_the_memory_is_run_again_while_it_says_lines_are_left_and_then_stops():
    RAN.clear()
    env = await _env()
    try:
        await _tick(env, _stand_ins(more_for=3))
    finally:
        await env.shutdown()

    assert RAN == ["documents:acme"] + ["memory:acme"] * 4, (
        "after the documents: three passes that said more, and the one that said no")


async def test_a_backlog_that_never_ends_is_bounded_by_the_count():
    RAN.clear()
    env = await _env()
    try:
        await _tick(env, _stand_ins(more_for=10_000))
    finally:
        await env.shutdown()

    assert RAN.count("memory:acme") == 8, "a backlog that never ends is read eight more times"


async def test_a_pass_that_fails_ends_the_loop_and_not_the_tick():
    RAN.clear()
    env = await _env()
    try:
        said, _history = await _tick(env, _stand_ins(more_for="fails"))
    finally:
        await env.shutdown()

    assert RAN.count("memory:acme") == 1
    assert said == "unchanged; conversations: ok; documents: none"


async def test_a_history_recorded_before_the_loop_still_replays(monkeypatch):
    real = wf.workflow.patched

    def before_the_loop(marker):
        return False if marker == wf._THE_MEMORY_CATCHES_UP else real(marker)

    RAN.clear()
    env = await _env()
    try:
        monkeypatch.setattr(wf.workflow, "patched", before_the_loop)
        _said, old = await _tick(env, _stand_ins(more_for=3))
        monkeypatch.setattr(wf.workflow, "patched", real)
    finally:
        await env.shutdown()
    assert "memory:acme" not in RAN, "the recording is not of a tick from before"

    await Replayer(workflows=[KnowledgeRefreshWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(old)


def test_the_worker_registers_the_memory_activity_and_the_pass_heartbeats():
    from beeverforge.runtime.temporal.activities import remember_conversations
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert remember_conversations in WORKER_ACTIVITIES
    assert wf.MEMORY_PASS_HEARTBEAT.total_seconds() < wf.MEMORY_PASS_CEILING.total_seconds()
    assert wf.MEMORY_CATCH_UP_WITHIN.total_seconds() <= 3600


def test_the_activity_says_more_only_when_the_pass_did_and_a_failed_pass_says_no(monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: SimpleNamespace(name=name)))
    monkeypatch.setattr("beeverforge.product.index.retrieval.said_of", lambda p: [])
    report = SimpleNamespace(more=True, sentence=lambda: "5 conversation(s) read for memory")
    monkeypatch.setattr("beeverforge.product.remember.run", lambda *a, **k: report)

    assert acts._do_remember_more(KnowledgeRefreshInput(project="acme")) == {
        "said": "5 conversation(s) read for memory", "more": True}

    def broken(*a, **k):
        raise RuntimeError("the store fell over")

    monkeypatch.setattr("beeverforge.product.remember.run", broken)
    assert acts._do_remember_more(KnowledgeRefreshInput(project="acme")) == {
        "said": "memory: failed", "more": False}
