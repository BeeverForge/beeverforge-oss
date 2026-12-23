"""The knowledge tick does not wait six hours while the role's memory has a backlog.

After the map, the distillation and the documents, the tick runs the memory pass again while the
pass says lines are left - bounded by a count and by the workflow's clock - behind a patch marker,
so a history recorded before it replays. A pass that failed ends the loop and never the tick; each
project has its own tick, so one backlog holds nobody else's.
"""

from __future__ import annotations

import asyncio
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

    @activity.defn(name="tell_the_operators_the_memory_is_behind")
    async def tell(inp: KnowledgeRefreshInput) -> None:
        RAN.append(f"told:{inp.project}")

    return [refresh, distil, documents, remember, tell]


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

    assert RAN == ["documents:acme"] + ["memory:acme"] * 4 + ["told:acme"], (
        "after the documents: three passes that said more, the one that said no, and then the "
        "operators' notice, asked once for the tick")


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


async def test_a_tick_cancelled_during_a_pass_ends_cancelled_and_tells_nobody():
    from temporalio.client import WorkflowFailureError
    from temporalio.exceptions import CancelledError

    RAN.clear()
    reading, let_go = asyncio.Event(), asyncio.Event()

    @activity.defn(name="remember_conversations")
    async def remember(inp: KnowledgeRefreshInput) -> dict:
        reading.set()
        await let_go.wait()
        return {"said": "read", "more": False}

    stand_ins = _stand_ins(more_for=0)
    stand_ins[3] = remember
    env = await _env()
    try:
        async with Worker(env.client, task_queue="tq-memory", workflows=[KnowledgeRefreshWorkflow],
                          activities=stand_ins, workflow_runner=UnsandboxedWorkflowRunner()):
            handle = await env.client.start_workflow(
                KnowledgeRefreshWorkflow.run, "acme", id=f"okf-{uuid.uuid4()}",
                task_queue="tq-memory")
            await asyncio.wait_for(reading.wait(), 30)
            await handle.cancel()
            try:
                with pytest.raises(WorkflowFailureError) as ended:
                    await asyncio.wait_for(handle.result(), 30)
            finally:
                let_go.set()
    finally:
        await env.shutdown()

    assert isinstance(ended.value.cause, CancelledError)
    assert "told:acme" not in RAN


async def test_a_history_recorded_before_the_loop_still_replays(monkeypatch):
    real = wf.workflow.patched

    def before_the_loop(marker):
        if marker in (wf._THE_MEMORY_CATCHES_UP, wf._THE_OPERATORS_HEAR_THE_MEMORY):
            return False
        return real(marker)

    RAN.clear()
    env = await _env()
    try:
        monkeypatch.setattr(wf.workflow, "patched", before_the_loop)
        _said, old = await _tick(env, _stand_ins(more_for=3))
        monkeypatch.setattr(wf.workflow, "patched", real)
    finally:
        await env.shutdown()
    assert "memory:acme" not in RAN and "told:acme" not in RAN, (
        "the recording is not of a tick from before")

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


def _project_with_a_record(tmp_path, monkeypatch, *, lines: int, oldest_hours: float,
                           told: str = ""):
    """A product whose memory pass wrote its record (`remember.note_lag`) now."""
    import json
    from datetime import UTC, datetime, timedelta
    from types import SimpleNamespace

    from beeverforge.product import remember
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    project = SimpleNamespace(name="acme", language="en",
                              product=SimpleNamespace(enabled=True, docs_repo="acme/docs"))
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda name: project))
    now = datetime.now(UTC)
    path = remember.lag_path(project)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "shape": 1, "at": now.isoformat(), "lines": lines, "chars": lines * 100,
        "conversations": 1 if lines else 0,
        "oldest": (now - timedelta(hours=oldest_hours)).isoformat() if lines else "",
        "told": told}))
    return project


def test_the_operators_are_told_once_while_the_memory_is_a_day_behind_and_again_after_it_caught_up(
        tmp_path, monkeypatch):
    from beeverforge.product import remember
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities as acts

    said: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: said.append(sentence) or True)
    project = _project_with_a_record(tmp_path, monkeypatch, lines=40, oldest_hours=30)
    tell = KnowledgeRefreshInput(project="acme")

    asyncio.run(acts.tell_the_operators_the_memory_is_behind(tell))
    asyncio.run(acts.tell_the_operators_the_memory_is_behind(tell))

    assert len(said) == 1, "once while the backlog lasts, not at every tick"
    assert "40 lines" in said[0] and "4000 characters" in said[0] and "acme" in said[0]
    # the next pass measures the same backlog: still told, still not repeated
    from datetime import UTC, datetime, timedelta
    behind = remember.Behind(lines=30, chars=3000, conversations=1,
                             oldest=(datetime.now(UTC) - timedelta(hours=29)).isoformat())
    remember.note_lag(project, behind)
    asyncio.run(acts.tell_the_operators_the_memory_is_behind(tell))
    assert len(said) == 1
    # caught up: the record forgets it, and a later backlog is told again
    remember.note_lag(project, remember.Behind())
    asyncio.run(acts.tell_the_operators_the_memory_is_behind(tell))
    assert len(said) == 1, "nothing is said when the memory is up to date"
    remember.note_lag(project, behind)
    asyncio.run(acts.tell_the_operators_the_memory_is_behind(tell))
    assert len(said) == 2


def test_a_notice_no_channel_took_is_tried_again_at_the_next_tick(tmp_path, monkeypatch):
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities as acts

    took = iter([False, True, True])
    said: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: said.append(sentence) or next(took))
    _project_with_a_record(tmp_path, monkeypatch, lines=40, oldest_hours=30)

    for _ in range(3):
        asyncio.run(acts.tell_the_operators_the_memory_is_behind(
            KnowledgeRefreshInput(project="acme")))

    assert len(said) == 2, "tried again after it did not go out, and not after it did"


def test_nothing_is_said_while_the_memory_is_less_than_a_day_behind(tmp_path, monkeypatch):
    from beeverforge.runtime import ready
    from beeverforge.runtime.temporal import activities as acts

    said: list[str] = []
    monkeypatch.setattr(ready, "tell_the_operators",
                        lambda project, card, sentence: said.append(sentence) or True)
    _project_with_a_record(tmp_path, monkeypatch, lines=40, oldest_hours=5)

    asyncio.run(acts.tell_the_operators_the_memory_is_behind(KnowledgeRefreshInput(project="acme")))

    assert said == []


def test_the_notice_carries_numbers_and_a_moment_and_no_word_said_in_every_language(
        tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge.runtime import ready

    record = {"lines": 7, "chars": 900, "conversations": 2, "oldest": "2026-12-01T10:00:00+00:00",
              "secret": "a word somebody said"}
    for language in ("en", "pt-BR", "pt-PT"):
        text = ready.memory_behind_said(SimpleNamespace(name="acme", language=language),
                                        hours=24, record=record)
        assert "7" in text and "900" in text and "2026-12-01T10:00:00+00:00" in text
        assert "somebody said" not in text
    assert ready.memory_behind_said(SimpleNamespace(name="acme", language="pt-BR"), hours=24,
                                    record=record) != ready.memory_behind_said(
        SimpleNamespace(name="acme", language="en"), hours=24, record=record)


def test_a_pass_with_nothing_due_pays_nothing(tmp_path, monkeypatch):
    from beeverforge.product import remember
    from beeverforge.runtime.temporal import activities as acts

    _project_with_a_record(tmp_path, monkeypatch, lines=0, oldest_hours=0)
    called = []
    monkeypatch.setattr(remember, "run", lambda *a, **k: called.append(1))
    monkeypatch.setattr("beeverforge.product.index.retrieval.said_of",
                        lambda p: called.append("recall index loaded") or [])

    assert acts._do_remember_more(KnowledgeRefreshInput(project="acme")) == {
        "said": "memory: nothing due", "more": False}
    assert called == []


def test_the_worker_registers_the_notice():
    from beeverforge.runtime.temporal.activities import tell_the_operators_the_memory_is_behind
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert tell_the_operators_the_memory_is_behind in WORKER_ACTIVITIES
