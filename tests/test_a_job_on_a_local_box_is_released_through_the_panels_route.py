"""A job on a local box is merged, parked at production and released through the panel's route
(#1438, the third thing its issue asks).

WHAT IS REAL. The job's workflow (`JobWorkflow`, on Temporal's time-skipping test environment), the
two promotion activities (`promote_staging`, `release_prod`: the same `_run_promotion` that sends a
local box to the worker), the card's door, the local tracker and forge, a git repository holding a
manifest whose chain is production alone, an HTTP answer at its `health_url`, and the panel's own
route, `POST /api/temporal/approve/{project}/{issue}`, with its approver store and the seal the
route puts on the signal.

WHAT IS NOT. The job's own pass (`run_job` hands back an open pull request), the merge watch
(`check_pr_status` says merged), and the rest of what the workflow asks around them. There is no
GitHub and no agent in this suite.

WHY IT IS THE ONE THAT MATTERS. `test_a_local_box_walks_the_promotion_chain.py` calls the
promotion directly, and `_the_worker_applies` NEVER RAISES: a walk whose outcomes the card's door
refused would still read green there. Here the route that approves refuses unless the card is at
its last gate, so staging has to have been applied to the card for the approval to be accepted, and
the release has to have ended it Done for the job to end `done`.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from gate_answers import SEAL_CHECK
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.api import app as app_module
from beeverforge.approvals import hash_password
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import HandedBack
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import JobParams, MergeCheckInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow
from tests import a_local_deployment_with_a_production_chain, the_git_bed
from tests.a_job_workflow_on_a_test_queue import (
    _POLL_SLEEP,
    _POLL_TRIES,
    TQ,
    mock_refresh_knowledge,
    mock_status_merged,
    mock_stop_job,
)

#: This file starts its own engine (`conftest._no_live_durable_engine`), as `test_temporal_workflow.py`
#: does, and the integration job is what runs it.
pytestmark = pytest.mark.owns_its_engine

git_bed = the_git_bed.git_bed
world = a_local_deployment_with_a_production_chain.world
_git = a_local_deployment_with_a_production_chain.git

VERSION = "1.0.0"
PASSWORD = "s3cret"


@activity.defn(name="run_job")
async def _the_job_opens_its_pull_request(inp: RunJobInput) -> RunResult:
    """What the real `run_job` returns when its box opened a pull request: the outcome handed back
    and applied through the card's door by the worker (`_the_worker_applies`), which is how the
    card leaves the backlog."""
    opened = RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN,
                       pr_url="https://forge.test/pr/1",
                       handed_back=[HandedBack(state=JobState.PR_OPEN)])
    return await asyncio.to_thread(activities._the_worker_applies, inp.project, inp.issue,
                                   "run-1", opened)


@activity.defn(name="fetch_ticket_title")
async def _the_title(inp) -> str:
    return "a change"


@activity.defn(name="read_ci_checks")
async def _the_checks_are_green(inp: MergeCheckInput) -> CiDecision:
    return CiDecision(verdict="success")


def _the_card_is_picked_up(world) -> None:
    """The card as the job finds it when its pass starts: taken from the backlog, which the real
    start of a job does through the same door. The door refuses a pull request for a card in the
    backlog, and `_the_worker_applies` does not raise on a refusal."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.lifecycle.card import transition
    from beeverforge.lifecycle.table import CardEvent

    tracker = build_tracker(world.project)
    for event in (CardEvent.PROMOTED, CardEvent.PICKED_UP):
        moved = transition(world.project, world.issue, event, by="ana", tracker=tracker)
        assert not moved.refused, f"{event.value}: {moved.refused}"


@pytest.fixture
async def engine():
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield env
    finally:
        await env.shutdown()


@pytest.fixture
def the_panel(engine, world, monkeypatch, tmp_path):
    """The panel's app, asked in this event loop (the engine's client is bound to it), reaching the
    test engine, with one approver, `ana`, whom the project's manifest names."""
    for name in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PROD_APPROVERS"):
        monkeypatch.delenv(name, raising=False)
    # the card's record, on the SQLite a local deployment runs: with the test default (`null`) the
    # door cannot tell a card at its production gate from one merely under review
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_APPROVERS_FILE", str(tmp_path / "no-approvers.json"))
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", json.dumps({"ana": hash_password(PASSWORD)}))

    async def connect():
        return engine.client

    monkeypatch.setattr(tv, "connect", connect)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app_module.app),
                             base_url="http://panel.test")


async def test_a_job_on_a_local_box_merges_parks_at_production_and_is_released_on_an_approval(
        engine, world, the_panel):
    mocks = [SEAL_CHECK, _the_job_opens_its_pull_request, mock_status_merged, mock_stop_job,
             mock_refresh_knowledge, _the_title, _the_checks_are_green,
             activities.tell_the_requester_it_merged,  # the one that moves the card to merged
             activities.promote_staging, activities.release_prod]
    _the_card_is_picked_up(world)
    async with Worker(engine.client, task_queue=TQ, activities=mocks,
                      workflows=[JobWorkflow, KnowledgeRefreshWorkflow]):
        job = await engine.client.start_workflow(
            JobWorkflow.run, JobParams(project="acme", issue=world.issue, promote=True),
            id=tv.job_id("acme", world.issue), task_queue=TQ)

        for _ in range(_POLL_TRIES * 4):  # the walk is real, so the wait is longer than a mock's
            if await job.query(JobWorkflow.awaiting_approval):
                break
            await asyncio.sleep(_POLL_SLEEP)
        else:
            pytest.fail(f"the job never parked at the production gate: {await job.describe()}")
        assert _git(world.repo, "tag", "--list").strip() == "", "tagged before an approval"

        answer = await the_panel.post(
            f"/api/temporal/approve/acme/{world.issue}",
            json={"approver": "ana", "password": PASSWORD, "version": VERSION,
                  "comment": "ship it"})
        assert answer.status_code == 200, answer.text
        assert answer.json()["signaled"] is True

        released = await job.result()

    assert released.state is JobState.DONE, released
    assert _git(world.repo, "tag", "--list").split() == [f"v{VERSION}"]
    assert _what_happened_to_the_card(world) == [
        "promoted", "picked_up", "pr_opened", "merged", "staged", "released", "delivered"]


def _what_happened_to_the_card(world) -> list[str]:
    """The card's own record, in order: what the door applied. The walk handed each of these back,
    and a refusal of any would be logged and not raised."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record

    rows = record.read(record.keyed_sink(), "acme", canonical_ref(world.issue)).rows
    events = [str(getattr(row.event, "value", row.event)) for row in rows]
    # `merged` is applied by two hands, the pass's own and the job's telling (`handed_back`)
    return [event for i, event in enumerate(events) if i == 0 or event != events[i - 1]]
