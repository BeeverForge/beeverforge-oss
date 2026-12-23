"""What the product role handed to the Tech Lead is written in the background, durably, and never
twice (ADR-0061): the workflow runs the activity again when its worker went away, tells nobody for
it, and tells the conversation that handed it over only when it could not be finished.

Each case is on Temporal's own test server with the real `TechLeadCardsWorkflow`; the times are the
test's (the workflow reads its heartbeat from a module constant).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    BREAKDOWN_RE_RUNS,
    TechLeadCardsInput,
    techlead_cards_workflow_id,
)
from beeverforge.runtime.temporal.workflow import TechLeadCardsWorkflow

TQ = "techlead-cards-test"
DONE = [{"ok": True, "ref": "#41", "url": "", "detail": "", "existed": False}]
SCRIPT: list[str] = []
ATTEMPTS: list[TechLeadCardsInput] = []
TOLD: list[TechLeadCardsInput] = []


@activity.defn(name="techlead_writes_cards")
async def _writes(inp: TechLeadCardsInput) -> list[dict]:
    ATTEMPTS.append(inp)
    what = SCRIPT[min(len(ATTEMPTS), len(SCRIPT)) - 1]
    if what == "silent":
        await asyncio.sleep(3600)
    if what == "error":
        raise ApplicationError("the harness failed", non_retryable=True)
    return DONE


@activity.defn(name="techlead_cards_did_not_finish")
async def _told(inp: TechLeadCardsInput) -> bool:
    TOLD.append(inp)
    return True


@pytest.fixture
async def env(monkeypatch):
    ATTEMPTS.clear(), TOLD.clear(), SCRIPT.clear()
    monkeypatch.setattr(wf, "_ROUND_HEARTBEAT", timedelta(seconds=1))
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _run(env, *script: str):
    SCRIPT[:] = script
    inp = TechLeadCardsInput(project="acme", order={"id": "o1", "said": "x"}, conversation="C1",
                             room="R1", actor="ana")
    async with Worker(env.client, task_queue=TQ, workflows=[TechLeadCardsWorkflow],
                      activities=[_writes, _told], workflow_runner=UnsandboxedWorkflowRunner(),
                      max_cached_workflows=0):
        try:
            return await asyncio.wait_for(env.client.execute_workflow(
                TechLeadCardsWorkflow.run, inp, id=f"{uuid.uuid4()}", task_queue=TQ), timeout=60)
        except Exception as exc:  # noqa: BLE001 — each case asserts on what ended it
            return exc


@pytest.mark.owns_its_engine
async def test_a_worker_that_went_away_is_run_again_and_nobody_is_told(env):
    assert await _run(env, "silent", "done") == DONE
    assert len(ATTEMPTS) == 2 and TOLD == []


@pytest.mark.owns_its_engine
async def test_the_runs_are_bounded_and_then_the_conversation_is_told(env):
    out = await _run(env, "silent")
    assert isinstance(out, Exception) and len(ATTEMPTS) == BREAKDOWN_RE_RUNS + 1
    assert [t.conversation for t in TOLD] == ["C1"]


@pytest.mark.owns_its_engine
async def test_an_error_the_turn_raised_is_not_run_again_and_is_told(env):
    out = await _run(env, "error", "done")
    assert isinstance(out, Exception) and len(ATTEMPTS) == 1 and len(TOLD) == 1


def test_a_hand_over_has_one_workflow_id_of_its_own():
    assert techlead_cards_workflow_id("acme", "o1") == "beeverforge-techlead-cards-acme-o1"
    assert techlead_cards_workflow_id("acme", "o1") != techlead_cards_workflow_id("acme", "o2")


def test_the_worker_registers_the_hand_over_workflow_and_both_its_activities():
    import inspect

    from beeverforge.runtime.temporal import worker

    source = inspect.getsource(worker)
    for name in ("TechLeadCardsWorkflow", "techlead_writes_cards", "techlead_cards_did_not_finish"):
        assert source.count(name) >= 2, name
