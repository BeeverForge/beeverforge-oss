"""A breakdown the restart report named survives the restart the report called safe.

The engine, the real workflow, a restart in the middle: the report names the breakdown before the
worker goes away, the round is run again on the next worker, the person is told nothing, and the
report names none after. (The rest of the report's behaviour is in
`test_the_restart_report_names_a_running_breakdown_and_a_running_turn.py`.)
"""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime.temporal.io import (
    ProductBreakdownInput,
    breakdown_workflow_id,
)

BREAKING = re.compile(r"^breaking down: (\d+) requirement\(s\)$", re.MULTILINE)

TQ = "test-the-restart-report-names-what-runs"
FILED = [{"ok": True, "ref": "#41", "url": "", "detail": "", "existed": False,
          "nothing_to_build": False}]
BROKEN: list[int] = []
STARTED = {"event": None}


@activity.defn(name="product_role_break_down")
async def _a_round(inp: ProductBreakdownInput) -> list[dict]:
    BROKEN.append(inp.rounds_left)
    STARTED["event"].set()
    if len(BROKEN) == 1:
        await asyncio.sleep(3600)          # the first run is on the worker that goes away
    return FILED


@activity.defn(name="product_breakdown_did_not_finish")
async def _told(inp: ProductBreakdownInput) -> bool:
    raise AssertionError("the person was told a restarted breakdown did not finish")


class _Visible:
    """The engine's client, with the visibility list the test server does not implement answered
    from the workflows this test started, each described by the engine as it is listed."""

    def __init__(self, client, started: dict[str, str]) -> None:
        self._client, self._started = client, started

    def __getattr__(self, name):
        return getattr(self._client, name)

    def list_workflows(self, query: str):
        async def listed():
            for wf_id, kind in self._started.items():
                if f'"{kind}"' not in query:
                    continue
                described = await self._client.get_workflow_handle(wf_id).describe()
                if ('ExecutionStatus = "Running"' in query
                        and described.status != WorkflowExecutionStatus.RUNNING):
                    continue
                yield described

        return listed()


@pytest.fixture
async def env(monkeypatch):
    from beeverforge.runtime.temporal import workflow as wf

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(wf, "_ROUND_HEARTBEAT", timedelta(seconds=1))
    BROKEN.clear()
    STARTED["event"] = asyncio.Event()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.mark.owns_its_engine
async def test_a_breakdown_the_report_named_survives_the_restart_the_report_called_safe(
        env, monkeypatch, capsys):
    from beeverforge.cli import _say_flight
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import view
    from beeverforge.runtime.temporal.workflow import ProductBreakdownWorkflow

    monkeypatch.setattr(view, "_registered_projects", lambda: ["routing"])

    def worker(**kw):
        return Worker(env.client, task_queue=TQ, workflows=[ProductBreakdownWorkflow],
                      activities=[_a_round, _told], workflow_runner=UnsandboxedWorkflowRunner(),
                      max_cached_workflows=0, **kw)

    wf_id = breakdown_workflow_id("routing", 7)
    async with worker(graceful_shutdown_timeout=timedelta(0)):
        handle = await env.client.start_workflow(
            ProductBreakdownWorkflow.run,
            ProductBreakdownInput(project="routing", number=7, actor="bia", asked_for=True,
                                  conversation="C1", room="R1"),
            id=wf_id, task_queue=TQ)
        await asyncio.wait_for(STARTED["event"].wait(), timeout=20)
        visible = _Visible(env.client, {wf_id: "ProductBreakdownWorkflow"})
        got = await floor.gather(visible, want=("jobs", "breakdowns"))
        _say_flight([], [], got.breakdowns, [])
        said = capsys.readouterr().out
    # THE RESTART: the worker the report spoke of is gone
    assert BREAKING.search(said).group(1) == "1" and "routing REQ-7" in said, said

    async with worker():
        filed = await asyncio.wait_for(handle.result(), timeout=60)

    assert filed == FILED and len(BROKEN) == 2, BROKEN
    _say_flight([], [], await _after(visible), [])
    assert BREAKING.search(capsys.readouterr().out).group(1) == "0"


async def _after(visible):
    from beeverforge.floor import reading as floor

    return (await floor.gather(visible, want=("breakdowns",))).breakdowns
