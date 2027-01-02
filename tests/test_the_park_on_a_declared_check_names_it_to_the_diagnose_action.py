"""BOSS-167 — the diagnose action learns which declared review checks to read only from the
`declared_checks` a park publishes on `awaiting_action`. The action's own test writes that key by
hand; this one parks a REAL `JobWorkflow` on a declared check and reads what the query says."""

from __future__ import annotations

from datetime import timedelta

import pytest
import test_a_failing_check_is_read_for_what_it_is as watch
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from test_a_person_gated_pull_request_hears_an_adjust import MOCKS

from beeverforge.contracts.checks import ASK, FINDINGS_HEADING, Check, CiDecision, decide
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

NAMES = ["BVL OSS Review", "Second Review"]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _parked(h, env) -> dict:
    for _ in range(400):
        parked = await h.query(JobWorkflow.awaiting_action)
        if parked and parked.get("kind") == "impediment":
            return parked
        await env.sleep(timedelta(minutes=1))
    raise AssertionError("the job never stopped")


async def test_a_park_on_declared_checks_publishes_their_names(env):
    gate._CI[0] = CiDecision(verdict="failure", action=ASK, why="process", checks=NAMES,
                             declared=NAMES, note="the reviews need a person")
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        parked = await _parked(h, env)
        await h.terminate()
    assert parked.get("declared_checks") == NAMES, parked


async def test_a_park_with_its_repairs_spent_publishes_the_names_too(env):
    """The main case: the review failed with findings, two repairs did not settle it, and the park
    is made from the job's result, not from what the table asked."""
    spent = decide([Check(name=name, bucket="fail", kind="code", declared=True,
                          evidence=f"{FINDINGS_HEADING} '{name}':\n\n1. the sum is wrong")
                    for name in NAMES])
    assert spent.declared == NAMES
    watch._reset(*[spent] * 20, open_for=99)
    async with Worker(env.client, task_queue=watch.TQ, workflows=[JobWorkflow],
                      activities=watch.MOCKS):
        h = await watch._start(env.client)
        parked = await _parked(h, env)
        await h.terminate()
    assert "after 2 repair attempt(s)" in parked["note"]
    assert parked.get("declared_checks") == NAMES, parked


async def test_a_park_on_an_undeclared_check_publishes_no_names(env):
    gate._CI[0] = CiDecision(verdict="failure", action=ASK, why="process", checks=["build"],
                             note="needs a person")
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        parked = await _parked(h, env)
        await h.terminate()
    assert "declared_checks" not in parked, parked
