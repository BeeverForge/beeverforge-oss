"""A job already waiting at its merge for a person when the platform's own rule for what goes back
to a builder is installed keeps the rule it waited under, for its whole life; the person keeps
their passes. A job that reaches its gate after the install has the new rule.

The rule is read once, where the gate first opens (`workflow.patched`), and kept in a field: a
history recorded before it replays, and the job goes on under the old rule after a restart.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import pytest
import test_the_tech_lead_sends_one_pass_before_a_person_is_asked as tl
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    _hours,
    _until,
    env,
    world,
)
from test_the_tech_lead_sends_one_pass_before_a_person_is_asked import gate  # noqa: F401

from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine


def _not_settled_by_the_reviewers_word() -> None:
    """The review names a test, and the reviewing model left `settled_by` empty."""
    tl.G.first = tl._run(tl._review(settled_by=None))
    tl.G.after = tl._review(settled_by=None)


async def test_a_job_waiting_when_the_rule_arrives_keeps_its_passes_for_the_person(
        env: WorkflowEnvironment, monkeypatch):
    from temporalio import workflow as tw

    _not_settled_by_the_reviewers_word()
    real = tw.patched
    with monkeypatch.context() as m:        # the history of a job recorded before the rule
        m.setattr(tw, "patched", lambda name: False
                  if name == wf._THE_PLATFORMS_RULE_FOR_PASSES else real(name))
        async with tl._worker(env, max_cached_workflows=0):
            h = await tl._start(env)
            before = await tl._the_gate(h)
            await _hours(env, 2)
            recorded = await h.fetch_history()
    assert tl.G.asked == [] and before["adjusts_left"] == before["adjust_passes"] == 2
    replayer = Replayer(workflows=tl.ended.FLOWS, data_converter=pydantic_data_converter)
    await replayer.replay_workflow(recorded)        # it replays on this version
    async with tl._worker(env):                     # the install: a new worker, new code
        await _hours(env, 72)
        after = await h.query(JobWorkflow.awaiting_merge)
        await h.terminate()
    assert tl.G.asked == [], "a job that was waiting was sent builder passes by the new rule"
    assert after["adjusts_left"] == after["adjust_passes"] == 2, "the person lost their passes"


async def test_a_job_that_reaches_its_gate_after_the_install_has_the_new_rule(
        env: WorkflowEnvironment):
    _not_settled_by_the_reviewers_word()
    async with tl._worker(env):
        h = await tl._start(env)
        await tl._the_gate(h)
        await _hours(env, 3)
        await _until(lambda: len(tl.G.asked) >= 1, "the pass")
        recorded = await h.fetch_history()
        await h.terminate()
    assert [a.by for a in tl.G.asked][0] == wf.THE_TECH_LEAD
    await Replayer(workflows=tl.ended.FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(recorded)
