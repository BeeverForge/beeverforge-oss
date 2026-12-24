# ruff: noqa: F811,F401
"""person.md U2 (sixth demanding-person run, 4e86e09): a breakdown's own end told the person only
its first card ("What was agreed: REQ-...; The work, in the order it is built: …"), with nothing
said of a hand-over or decision made DURING it and still held (`breaking.wait_behind`) — no card of
its own yet. The news turn, given only those facts, read a decision the card lacked and asked the
person a yes for something already accepted, three times over the run.

On Temporal's own test server, the REAL `ProductBreakdownWorkflow` and `product_role_break_down`:
`breaking.held_note` reads the engine's own outbox record of what is still held behind THIS
breakdown, at the exact moment its own end is told — never from the person's words, and never from
a mock standing in for the engine.
"""
import asyncio
import threading

import pytest
from temporalio import activity
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.product import door as product_door
from beeverforge.roles import news
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import ProductBreakdownInput, breakdown_workflow_id
from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    AGREED,
    ROOM,
    _the_start_check_is_ready,
    card,
    git_bed,
    hand,
    handed,
    session,
    world,
)

TQ = "u2-real-engine-breakdown"


@activity.defn(name="product_breakdown_did_not_finish")
async def _not_finished(inp) -> bool:
    return True


def _blocks_until(go: threading.Event):
    """The Tech Lead's turn: it writes one card, but not until told to — so the breakdown is still
    RUNNING, on the real engine, while the hand-over below is made."""
    def plan(_turn, call):
        assert go.wait(60)
        call("write_cards", cards=[card()])
        return "Done."
    return plan


async def _status(client, wid):
    return (await client.get_workflow_handle(wid).describe()).status


@pytest.mark.owns_its_engine
async def test_the_breakdowns_own_end_names_a_change_still_held_behind_it(handed, monkeypatch):
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    target = env.client.service_client.config.target_host

    async def engine():
        return await Client.connect(target, namespace=env.client.namespace,
                                    data_converter=pydantic_data_converter)
    monkeypatch.setattr(product_door, "_engine", engine)
    told: list[str] = []
    # THE SESSION'S OWN WORDS ARE NOT WHAT THIS PROVES: what reaches it, the platform's facts, is
    monkeypatch.setattr(news, "write", lambda project, *, conversation, event_id, facts: (
        told.append(facts.needs), "told.")[1])
    go = threading.Event()
    handed.lead.plans.append(_blocks_until(go))
    wid = breakdown_workflow_id("acme", AGREED)
    try:
        async with Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                          activities=[activities.product_role_break_down, _not_finished],
                          workflow_runner=UnsandboxedWorkflowRunner()):
            await env.client.start_workflow(
                "ProductBreakdownWorkflow",
                ProductBreakdownInput(project="acme", number=AGREED, actor=ADMIN, asked_for=False,
                                      conversation=ROOM, room=ROOM, language="en", build=True),
                id=wid, task_queue=TQ)
            for _ in range(600):
                if await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING
            # A CHANGE HANDED OVER WHILE IT RUNS (person.md P3): held, no card of its own yet
            _desk, text, refused = await asyncio.to_thread(
                hand, handed, "add the bottles and food rule", requirement_number=AGREED)
            assert not refused and "ACCEPTED" in text
            go.set()
            for _ in range(600):
                if await _status(env.client, wid) != WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.COMPLETED
            # THE BREAKDOWN'S OWN END named the held change, from the engine's own record — the
            # news turn is never left to read a decision the card lacks and ask for a yes again
            assert told and "1 more change to it was accepted" in told[0]
    finally:
        go.set()
        await env.shutdown()
