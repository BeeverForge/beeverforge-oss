"""A job whose merge waits for a person shows the Tech Lead's question beside its gate, and ends when
the Tech Lead sets its card aside; in neither case is the gate answered.

On the real `JobWorkflow` in a time-skipping engine, with the harness of
`test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once`. What the session's tools send is
`test_the_tech_lead_may_ask_and_set_aside_at_a_persons_merge`.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import _ours, env  # noqa: F401

from beeverforge.contracts import JobState
from beeverforge.contracts.tech_lead import ITSELF
from beeverforge.runtime.temporal.io import HoldSyncInput
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

_SETTLED: list[HoldSyncInput] = []


@activity.defn(name="settle_ticket")
async def mock_settle(inp: HoldSyncInput) -> None:
    _SETTLED.append(inp)


MOCKS = [*(m for m in after.MOCKS
           if getattr(m, "__temporal_activity_definition").name != "settle_ticket"), mock_settle]


def _worker(env: WorkflowEnvironment):
    _SETTLED.clear()
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def test_a_card_set_aside_at_its_merge_ends_its_job_and_leaves_the_change_open(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await h.signal(JobWorkflow.set_aside_at_the_gate, ITSELF)
        done = await head._merged(h)
        history = await h.fetch_history()

    assert done.state is JobState.SKIPPED and done.pr_url == after.PR
    assert gate._CLOSED == [] and after._nothing_merged_by_itself(), "the gate was answered"
    [settled] = [s for s in _SETTLED if s.state == "skipped"]
    assert f"{ITSELF} set it aside" in settled.note
    assert f"{after.PR} stays open as it is" in settled.note
    # the watch rests for minutes between two looks, and the card does not wait for its rest to end
    said = next(n for n, e in enumerate(history.events)
                if e.HasField("workflow_execution_signaled_event_attributes"))
    assert not [e for e in history.events[said:] if e.HasField("timer_fired_event_attributes")]
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(history)


async def test_a_merge_the_machine_is_landing_is_not_set_aside(env):
    head._AUTO[0] = True
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await h.signal(JobWorkflow.set_aside_at_the_gate, ITSELF)
        await after._skips(env, timedelta(minutes=5))
        assert (await after._gate(h))["auto"] is True and _SETTLED == []
        await h.terminate("done")


async def test_a_merge_a_person_gave_first_is_not_set_aside(env):
    after._LANDS[0] = False
    gate._HOLD_READ.append(asyncio.Event())     # both arrive while the checks are read
    async with _worker(env):
        h = await gate._start(env.client)

        async def reading():
            return gate._READS[0] >= 1 and await h.query(JobWorkflow.awaiting_merge)
        await gate._until("the watch reading the checks", reading)
        await answer_merge_gate(h, "merge", "", "ana")
        await h.signal(JobWorkflow.set_aside_at_the_gate, ITSELF)
        gate._HOLD_READ[0].set()

        async def given():
            return after._ASKED
        await gate._until("the person's merge", given)
        await after._skips(env, timedelta(minutes=5))
        assert (await after._gate(h))["auto"] is True and _SETTLED == []
        await h.terminate("done")


async def test_the_question_stands_beside_the_gate_until_somebody_answers(env):
    # a reading somebody asks for on a card no pass touched merges by the policy when it allows it,
    # as it always did (`test_a_re_review_at_the_gate_ends_in_a_written_outcome`): here it holds
    after._READING[0] = "holds"
    async with _worker(env):
        h = await gate._start(env.client)
        before = await head._at_the_gate(h)
        await h.signal(JobWorkflow.ask_at_the_gate, "Carry the tax? I would pick: yes")
        now = await after._gate(h)
        assert now["asked"] == "Carry the tax? I would pick: yes"
        assert now["note"] == f"{before['note']} — {now['asked']}"
        assert now["auto"] is False and after._nothing_merged_by_itself()
        await after._skips(env, timedelta(minutes=20))
        assert (await after._gate(h))["asked"], "the next look took it away"

        # an answer no pass follows: the one below is about a pass
        await answer_merge_gate(h, "review", "", "ana")
        await head._at_the_gate(h, after=1, of=head._READS)
        assert "asked" not in await after._gate(h)
        await h.terminate("done")


async def test_a_question_about_what_a_pass_replaced_is_taken_down(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await h.signal(JobWorkflow.ask_at_the_gate, "Carry the tax?")
        gate._CI[0] = gate.RED
        await after._the_clock_runs(env, lambda: bool(head._READS))
        assert "asked" not in await after._gate(h)
        await h.terminate("done")
