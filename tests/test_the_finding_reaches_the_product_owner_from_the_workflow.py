"""The builder's finding reaches the product owner from the workflow as data, and a park about the
run carries it for whoever repairs the deployment.

A run that ends because the builder said what material it lacked hands back a `RunResult` whose
`refinement_finding` holds the builder's words and whose `refinement_cause` says whose the end is.
What the workflow does with it turns on that cause, never on the note's prose — the lesson
`attempts_spent` and `hold_cause` taught (#124):

  * THE PRODUCT OWNER'S (the card's content; a builder that gave no reason): the job ENDS and
    holds nothing, and the end's one activity is handed the finding part by part and the cause, so
    the card's record keeps them and the product owner's question is built from them;
  * THE OPERATORS' (the product's documents could not be read; the box cannot be lent them): the
    job PARKS as an impediment about the run — the product owner is not asked — and the park's
    payload (`JobWorkflow.awaiting_action`) carries the finding whole, and None for a park that
    has none.

THIS FILE STARTS ITS OWN ENGINE (`owns_its_engine`), like every test of the real `JobWorkflow`.
"""

from __future__ import annotations

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, RunResult, parse_missing_material, refinement
from beeverforge.runtime.temporal.io import HoldSyncInput, JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.a_job_workflow_on_a_test_queue import (
    TQ,
    _start,
    _wait_parked,
    mock_promote_staging,
    mock_refresh_knowledge,
    mock_release_prod,
    mock_status_merged,
    mock_stop_job,
)

pytestmark = pytest.mark.owns_its_engine

FINDING = parse_missing_material(
    '```json\n{"missing_material": {"needed": "the input rule R3 reads", '
    '"looked": ["documents/decision-package.md"], '
    '"unblocks": "the pricing team names it"}}\n```')
NOTE = f"the agent finished its pass and changed nothing: {FINDING.text}"


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


routed: list[HoldSyncInput] = []


@activity.defn(name="end_for_refinement")
async def records_the_end(inp: HoldSyncInput) -> str:
    routed.append(inp)
    return "asked"


@activity.defn(name="mark_needs_action")
async def marks_the_park(inp: HoldSyncInput) -> str:
    return "ok"


@activity.defn(name="diagnose_impediment")
async def diagnoses_nothing(inp: HoldSyncInput) -> bool:
    return False


def _a_run_that_ends(**said):
    @activity.defn(name="run_job")
    async def run(inp: RunJobInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, **said)

    return run


_AROUND = [mock_status_merged, mock_stop_job, mock_refresh_knowledge, mock_promote_staging,
           mock_release_prod, marks_the_park, diagnoses_nothing, records_the_end]


async def _ended(env, run) -> RunResult:
    routed.clear()
    worker = Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=[run, *_AROUND])
    async with worker:
        h = await _start(env.client, JobParams(project="p", issue="21", promote=False))
        return await h.result()


async def _parked_with(env, run) -> dict:
    routed.clear()
    worker = Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=[run, *_AROUND])
    async with worker:
        h = await _start(env.client, JobParams(project="p", issue="21", promote=False))
        await _wait_parked(h)
        parked = await h.query(JobWorkflow.awaiting_action)
        await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
        await h.result()
    return parked


async def test_the_builders_finding_ends_the_job_and_travels_to_the_product_owner_as_data(env):
    result = await _ended(env, _a_run_that_ends(
        state=JobState.NEEDS_REFINEMENT, note=NOTE, refinement_finding=FINDING,
        refinement_cause=refinement.CARD_CONTENT, hold_cause="requirement"))

    assert result.state is JobState.NEEDS_REFINEMENT and result.hold_cause == "refinement-ended"
    [handed] = routed
    assert handed.finding == FINDING.parts(), "the question would be built from the note's prose"
    assert handed.cause == refinement.CARD_CONTENT and handed.note == NOTE
    assert result.refinement_finding == FINDING and result.refinement_cause == "card-content"


async def test_a_builder_that_gave_no_reason_ends_the_job_and_is_said_as_that(env):
    result = await _ended(env, _a_run_that_ends(
        state=JobState.NEEDS_REFINEMENT, note="the builder gave no reason",
        refinement_cause=refinement.NO_REASON))

    assert result.hold_cause == "refinement-ended"
    [handed] = routed
    assert handed.finding is None and handed.cause == refinement.NO_REASON


async def test_an_end_that_declares_no_cause_is_the_cards_content_as_it_always_was(env):
    await _ended(env, _a_run_that_ends(state=JobState.NEEDS_REFINEMENT, note="ticket too large"))

    [handed] = routed
    assert handed.cause == refinement.CARD_CONTENT and handed.finding is None


async def test_a_run_that_was_not_lent_the_documents_parks_and_its_park_carries_the_finding(env):
    parked = await _parked_with(env, _a_run_that_ends(
        state=JobState.ON_HOLD, note=f"{NOTE} This is not the card's to fix.",
        refinement_finding=FINDING, refinement_cause=refinement.ENVIRONMENT,
        hold_cause="environment"))

    assert parked["state"] == "on_hold" and parked["cause"] == "environment"
    assert parked["refinement_finding"] == FINDING.model_dump(), parked
    assert parked["refinement_cause"] == refinement.ENVIRONMENT
    assert routed == [], "the product owner was asked to rewrite a card that was never the problem"


@pytest.mark.parametrize("cause", [refinement.ENVIRONMENT, refinement.PLATFORM_CAPABILITY])
async def test_whatever_state_names_it_an_end_the_operators_own_is_never_the_product_owners(
        env, cause):
    parked = await _parked_with(env, _a_run_that_ends(
        state=JobState.NEEDS_REFINEMENT, note=NOTE, refinement_finding=FINDING,
        refinement_cause=cause))

    assert parked and parked["refinement_finding"] == FINDING.model_dump()
    assert routed == []


async def test_a_park_without_a_finding_carries_none(env):
    parked = await _parked_with(env, _a_run_that_ends(
        state=JobState.ON_HOLD, note="validations failed after 2 repair attempt(s)"))

    assert "refinement_finding" in parked and parked["refinement_finding"] is None
    assert parked["refinement_cause"] == ""
