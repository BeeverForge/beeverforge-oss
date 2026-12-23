"""A project whose board does not answer costs that project its tech lead's look, and nobody a card.

THE DEFECT: the tech leads were woken as the first step of the poller's round, under two minutes of
their own, while the schedule ends a whole round at two. A tracker that hung took the round: the
engine ended it before `available_slots`, so no card of ANY project started, every round, for as long
as the board was slow. The look is now a schedule of its own (`schedule.ensure_techlead_wake`), one
activity per project under its own limit, and the poller knows nothing of it.
"""

# ruff: noqa: F811
from __future__ import annotations

import ast
import inspect
import uuid
from datetime import timedelta
from pathlib import Path

import pytest

from beeverforge.runtime.temporal.io import PollInput, ReadyInput, ScanInput, StartJobsInput
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
async def env():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.mark.owns_its_engine
async def test_a_round_that_starts_cards_never_waits_for_a_tech_lead_s_board(env):
    """The real `PollWorkflow` under the schedule's real cap, on a worker whose
    only tech-lead activity hangs past the cap: nothing of the round may ask for it."""
    from temporalio import activity
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal import schedule
    from beeverforge.runtime.temporal.poller import PollWorkflow

    started: list[list[str]] = []

    @activity.defn(name="scan_projects")
    async def scan_projects() -> list[dict]:
        return [{"project": "other", "board_owner": "", "board_number": "",
                 "pickup_status": "TO-DO"}]

    @activity.defn(name="tracker_budgets")
    async def budgets() -> list[dict]:
        return []

    @activity.defn(name="wake_tech_leads")
    async def old_wake() -> dict:
        await env.sleep(timedelta(seconds=121))       # a board that does not answer, if asked
        return {}

    @activity.defn(name="available_slots")
    async def slots() -> int:
        return 1

    @activity.defn(name="scan_todo")
    async def scan_todo(inp: ScanInput) -> list[str]:
        return ["11"]

    @activity.defn(name="ready_to_start")
    async def ready_to_start(inp: ReadyInput) -> list[str]:
        return list(inp.issues)

    @activity.defn(name="start_jobs")
    async def start_jobs(inp: StartJobsInput) -> list[str]:
        started.append(list(inp.issues))
        return inp.issues

    queue = f"poll-{uuid.uuid4()}"
    async with Worker(env.client, task_queue=queue, workflows=[PollWorkflow],
                      activities=[scan_projects, budgets, old_wake, slots, scan_todo, ready_to_start,
                                  start_jobs]):
        await env.client.execute_workflow(
            PollWorkflow.run, PollInput(sandbox="fargate"), id=queue, task_queue=queue,
            execution_timeout=schedule._schedule(3, None).action.execution_timeout)
    assert started == [["11"]]


@pytest.mark.owns_its_engine
async def test_a_board_that_hangs_for_an_hour_costs_its_project_the_look_and_no_other(env):
    from temporalio import activity
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.techlead_session import LOOK_LIMIT, TechLeadWakeWorkflow

    looked: list[str] = []

    @activity.defn(name="tech_lead_projects")
    async def projects() -> list[str]:
        return ["slow", "other"]

    @activity.defn(name="wake_tech_lead")
    async def look(name: str) -> str:
        if name == "slow":
            await env.sleep(timedelta(hours=1))
            return "slow-stop"
        looked.append(name)
        return f"{name}-stop"

    queue = f"wake-{uuid.uuid4()}"
    async with Worker(env.client, task_queue=queue, workflows=[TechLeadWakeWorkflow],
                      activities=[projects, look]):
        handle = await env.client.start_workflow(
            TechLeadWakeWorkflow.run, id=queue, task_queue=queue)
        told = await handle.result()
        events = (await handle.fetch_history()).events
    asked = [e.activity_task_scheduled_event_attributes for e in events
             if e.activity_task_scheduled_event_attributes.activity_type.name == "wake_tech_lead"]
    assert len(asked) == 2
    assert all(a.start_to_close_timeout.ToTimedelta() == LOOK_LIMIT for a in asked), (
        "a look with no limit of its own is a round that waits for the slowest board")
    assert sum(1 for e in events if e.HasField("activity_task_timed_out_event_attributes")) == 1, (
        "the slow one ended by its limit, nothing else did")
    assert looked == ["other"] and told == ["", "other-stop"]


def test_the_look_runs_on_a_schedule_of_its_own_and_the_worker_holds_all_of_it():
    from beeverforge.runtime.temporal import schedule
    from beeverforge.runtime.temporal.activities import tech_lead_projects, wake_tech_lead
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    built = schedule._techlead_wake_schedule(schedule.TECH_LEAD_WAKE_EVERY_MINUTES)
    assert built.action.workflow == "TechLeadWakeWorkflow"
    assert built.action.id == schedule.TECH_LEAD_WAKE_SCHEDULE_ID != schedule.SCHEDULE_ID
    assert built.policy.overlap.name == "SKIP"
    assert tech_lead_projects in WORKER_ACTIVITIES and wake_tech_lead in WORKER_ACTIVITIES
    tree = parsed(ROOT / "beeverforge/runtime/temporal/worker.py")
    named = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    assert "TechLeadWakeWorkflow" in named
    called = {n.func.id for n in ast.walk(ast.parse(inspect.getsource(schedule.ensure_all)))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "ensure_techlead_wake" in called


def test_the_poller_names_no_part_of_the_tech_lead_s_look():
    tree = parsed(ROOT / "beeverforge/runtime/temporal/poller.py")
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant)
              and isinstance(n.value, str)}
    assert not {"wake_tech_lead", "wake_tech_leads", "the-tech-lead-is-woken"} & names
