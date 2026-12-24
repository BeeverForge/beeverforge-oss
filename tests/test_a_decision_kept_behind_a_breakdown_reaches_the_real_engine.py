# ruff: noqa: F811,F401
"""person.md, finding R1 (the fifth demanding-person run, 424be83): a decision written straight
into a requirement's record (`record_decision`, not `hand_over`) is never seen by that
requirement's own breakdown once it has started — the breakdown read the requirement when it
began, and a decision arriving mid-run changes the record but not the cards. The tool answered
"Its cards: none" and said nothing of a preparation under way, so the person was told "already
taken into account" and the card came out without it.

On Temporal's own test server, the REAL `ProductBreakdownWorkflow` and `product_role_break_down`,
`breaking.running_now` asking the real engine — not a mock, for the same reason the P3 test does
not mock it: the self-check only lies from inside the breakdown's own last activity, never from
outside it while it is genuinely still running.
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
from beeverforge.roles import outbox, product_tools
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
    handed,
    session,
    world,
)

TQ = "r1-real-engine-breakdown"


@activity.defn(name="product_breakdown_did_not_finish")
async def _not_finished(inp) -> bool:
    return True


def _blocks_until(go: threading.Event):
    def plan(_turn, call):
        assert go.wait(60)
        call("write_cards", cards=[card()])
        return "Done."
    return plan


async def _status(client, wid):
    return (await client.get_workflow_handle(wid).describe()).status


@pytest.mark.owns_its_engine
async def test_a_decision_kept_behind_a_running_breakdown_is_applied_when_it_truly_ends(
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
            for _ in range(600):
                if await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING:
                    break
                await asyncio.sleep(0.1)
            assert await _status(env.client, wid) == WorkflowExecutionStatus.RUNNING
            # THE DECISION, through the requirement/decision door — never `hand_over`
            handed.session.wrote("add the bottles and food rule")
            desk = handed.session.desk(turn="r1")
            done = await asyncio.to_thread(
                product_tools.record_decision, desk, AGREED, "add the bottles and food rule")
            assert "being prepared now" in done.text and "applied when it ends" in done.text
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
            # THE BREAKDOWN'S OWN LAST ROUND carried the decision on — never a person asking
            # again, never the hourly pump, 5 to 60 minutes later
            assert [o["said"] for o in handed.orders] == ["add the bottles and food rule"]
    finally:
        go.set()
        await env.shutdown()
