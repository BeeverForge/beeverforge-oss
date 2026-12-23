# ruff: noqa: F811,F401
"""person.md U1 (sixth demanding-person run, 4e86e09): a person ordered "queue it when it's
ready" (`build=True`) for a requirement. Its own first card was queued, as asked. A change handed
over WHILE it was being prepared (`breaking.wait_behind`, person.md P3) was told "still agreed it
enters the queue" — and then came out in the backlog, because the order kept behind the breakdown
carried its OWN `build` (false, the hand-over's default), never the requirement's. The person had
to order it again.

On Temporal's own test server, the REAL `ProductBreakdownWorkflow` and `product_role_break_down`:
`breaking.release_waiting` now reads the requirement's OWN `build`, from its breakdown's own
outbox record, and carries it onto every row it releases — never the held order's own copy.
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
from beeverforge.roles import outbox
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

TQ = "u1-real-engine-breakdown"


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
async def test_a_held_change_is_queued_when_the_requirement_itself_was_ordered_queued(
        handed, monkeypatch):
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    target = env.client.service_client.config.target_host

    async def engine():
        return await Client.connect(target, namespace=env.client.namespace,
                                    data_converter=pydantic_data_converter)
    monkeypatch.setattr(product_door, "_engine", engine)
    go = threading.Event()
    handed.lead.plans.append(_blocks_until(go))
    handed.product.plans += ["The work is ready.", "The change is written."]
    wid = breakdown_workflow_id("acme", AGREED)
    try:
        async with Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                          activities=[activities.product_role_break_down, _not_finished],
                          workflow_runner=UnsandboxedWorkflowRunner()):
            # THE REQUIREMENT ITSELF IS ORDERED QUEUED ONCE READY (`build=True`), on record as
            # every door that starts a breakdown leaves it (`door_acts._the_work_is_prepared`,
            # `product_tools.prepare_the_work`) — the engine's own record `release_waiting` reads
            outbox.begin_anew(handed.project, {"kind": outbox.BREAKDOWN, "id": wid,
                                               "number": AGREED, "build": True})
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
            # A CHANGE HANDED OVER WHILE IT RUNS, with no `build` of its own asked (the default):
            # person.md says "still agreed it enters the queue" — the requirement's own word
            _desk, text, refused = await asyncio.to_thread(
                hand, handed, "add the bottles and food rule", requirement_number=AGREED)
            assert not refused and "ACCEPTED" in text and not handed.orders
            go.set()
            for _ in range(600):
                if await _status(env.client, wid) != WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.COMPLETED
            # THE HELD CHANGE'S OWN ORDER CARRIES THE REQUIREMENT'S `build` (true), never its own
            # kept copy (false) — it is queued, never left in the backlog for a second order
            [order] = handed.orders
            assert order["said"] == "add the bottles and food rule"
            assert order["build"] is True, "the held change must carry the requirement's own " \
                "queue-on-ready word, not its own kept copy"
    finally:
        go.set()
        await env.shutdown()
