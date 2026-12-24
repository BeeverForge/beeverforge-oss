# ruff: noqa: F811,F401
"""person.md P3, on Temporal's own test server: `ProductBreakdownWorkflow` and its real
`product_role_break_down` activity, `breaking.running_now` asking the REAL engine — not a mock.

WHY THE REAL ENGINE. `release_waiting`, called from the breakdown's own last activity, used to ask
the engine whether that very breakdown's workflow is running — and it always is, because the one
asking IS it, still mid-flight from the engine's own view. A test that sets `running_now` by hand
never sees this: it was the delta's own test (`test_the_breakdowns_own_round_releases_what_waited
_on_it_once_it_ends`) that hid the bug. This one asks nothing by hand.
"""
import asyncio
import threading
import time

import pytest
from temporalio import activity
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.product import breaking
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

TQ = "p3-real-engine-breakdown"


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
async def test_a_change_kept_behind_a_running_breakdown_is_written_when_it_truly_ends(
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
            await env.client.start_workflow(
                "ProductBreakdownWorkflow",
                ProductBreakdownInput(project="acme", number=AGREED, actor=ADMIN, asked_for=False,
                                      conversation=ROOM, room=ROOM, language="en", build=False),
                id=wid, task_queue=TQ)
            # WAIT FOR THE BREAKDOWN TO BE GENUINELY RUNNING on the real engine before handing over
            for _ in range(600):
                if await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING
            _desk, text, refused = await asyncio.to_thread(
                hand, handed, "add the bottles and food rule", requirement_number=AGREED)
            assert not refused and "ACCEPTED" in text and not handed.orders
            [row] = [r for r in outbox.rows(handed.project) if r.get("kind") == outbox.HANDED]
            assert row["held_by"] == AGREED
            # a hourly pump 5 minutes on, WHILE the breakdown still runs, must not start it beside it
            began = await asyncio.to_thread(
                outbox.pump, handed.project, now=time.time() + outbox.OWED_AFTER + 1)
            assert began == [] and not handed.orders, "the pump started it beside a running breakdown"
            go.set()
            for _ in range(600):
                if await _status(env.client, wid) != WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.COMPLETED
            # THE BREAKDOWN'S OWN LAST ROUND wrote what waited behind it — never a person asking
            # again, never the hourly pump, 5 to 60 minutes later
            assert [o["said"] for o in handed.orders] == ["add the bottles and food rule"]
    finally:
        go.set()
        await env.shutdown()
