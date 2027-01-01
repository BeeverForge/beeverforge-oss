"""#1279 — a stop of the run on an open pull request takes words for the builder too.

A rebase that could not be made, a merge refused or a push held back stops the run itself, with its
pull request open and no watch behind it. A resume ran the job again, which found the pull request
open and went back to its merge: no builder read anything. The words are now one pass on that pull
request, made once the run has found it open.

On the real `JobWorkflow` in a time-skipping engine, with the merge gate's harness.
"""

from __future__ import annotations

import time
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge import gate_seal
from beeverforge.contracts import JobState, RunResult, stop
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.runtime.temporal.io import AdjustInput, GateSealInput, JobParams, RunJobInput
from beeverforge.runtime.temporal.vocabulary import LEAD_HAS_IT
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

MARKER = "a-stop-the-run-left-on-a-pull-request-hears-adjust"
PR = "https://x/pr/1"
QUIET = CiDecision(verdict="pending", action=WAIT)

_RUNS: list[RunJobInput] = []
_ADJUSTS: list[AdjustInput] = []
_STANDS = [True]        # whether what stopped the run still stands
_END_TO_END = [False]
_UNFILED = [False]      # the run stops with documents still to be filed
_PATCH: list = [None]
_LATER = [0]            # seconds the next run of the job takes, on the clock a seal is read by


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@activity.defn(name="run_job")
async def run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    if _UNFILED[0]:
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=PR,
                         branch="beeverforge/12", note="the documents were not filed",
                         documents_unfiled=True,
                         stop=stop.of(stop.MERGE_REFUSED, pull_request=PR))
    if _END_TO_END[0]:
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url="https://x/run/7",
                         note="e2e suite is RED",
                         stop=stop.of(stop.END_TO_END_RED, run="https://x/run/7"))
    if _STANDS[0]:
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=PR,
                         branch="beeverforge/12", note="PR could not be merged — needs a human",
                         stop=stop.of(stop.MERGE_REFUSED, pull_request=PR))
    if _LATER[0]:
        then = time.time() + _LATER[0]
        _PATCH[0].setattr(gate_seal, "time", SimpleNamespace(time=lambda: then))
    # …what a run makes of a pull request it finds open
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                     branch="beeverforge/12", auto_merge=False)


@activity.defn(name="adjust_pr")
async def adjust_pr(inp: AdjustInput) -> RunResult:
    _ADJUSTS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True)


@activity.defn(name="card_adjusted")
async def card_adjusted(inp) -> str:
    return "told"


@activity.defn(name="tell_the_requester")
async def tell(inp) -> None:
    return None


@activity.defn(name="notify_coordinator")
async def notify(inp) -> None:
    return None


@activity.defn(name="wake_tech_lead")
async def wake(project: str) -> str:
    return ""


@activity.defn(name="say_who_acts")
async def who_acts(inp) -> bool:
    return True


MOCKS = [*(m for m in gate.MOCKS
           if getattr(m, "__temporal_activity_definition").name != "run_job"),
         run_job, adjust_pr, card_adjusted, tell, notify, wake, who_acts]


async def _a_session_s(client):
    """A job whose stops are the Tech Lead's session's before any person's."""
    return await client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                                   impediment_deadline_days=1, lead_is_a_session=True),
        id=f"wf-{uuid.uuid4()}", task_queue=gate.TQ)


async def _passed_and_waiting(h, env) -> None:
    for _ in range(200):
        waits = await h.query(JobWorkflow.awaiting_merge)
        if waits and not waits.get("working") and (
                _ADJUSTS or await h.query(JobWorkflow.gate_refused)):
            return
        await env.sleep(timedelta(seconds=1))


@pytest.fixture(autouse=True)
def _fresh():
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._READS[0] = 0
    gate._CI[0], gate._MSTATE[0] = QUIET, "blocked"
    gate._UPDATES.clear(), gate._AT.clear(), gate._FORCED.clear()
    gate._AUTO[0] = False
    _RUNS.clear(), _ADJUSTS.clear()
    _STANDS[0], _END_TO_END[0], _LATER[0] = True, False, 0
    _UNFILED[0] = False


async def _stopped(h, env) -> dict:
    for _ in range(200):
        parked = await h.query(JobWorkflow.awaiting_action)
        if parked and parked.get("kind") == "impediment":
            return parked
        await env.sleep(timedelta(minutes=1))
    raise AssertionError("the job never stopped")


async def test_words_at_it_are_one_pass_on_that_pull_request(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert parked.get("hears_adjust") is True and parked.get("pr_url") == PR, parked

        stopped_after = len(_RUNS)
        _STANDS[0] = False      # the next run gets as far as the open pull request
        await answer_merge_gate(h, "adjust", "keep both columns", "ana")
        for _ in range(200):
            waits = await h.query(JobWorkflow.awaiting_merge)
            if _ADJUSTS and waits and not waits.get("working"):
                break
            await env.sleep(timedelta(seconds=1))

        assert [(a.instruction, a.pr_url) for a in _ADJUSTS] == [("keep both columns", PR)]
        assert len(_RUNS) == stopped_after + 1, "the run finds the pull request open before the pass is made"
        assert await h.query(JobWorkflow.gate_refused) == ""
        # counted with the card's other passes: a number of its own, and one pass less left
        waits = await h.query(JobWorkflow.awaiting_merge)
        assert _ADJUSTS[0].attempt == 1, _ADJUSTS
        assert waits["adjusts_left"] == waits["adjust_passes"] - 1, waits
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()


async def test_words_are_still_good_after_a_run_longer_than_their_seal(env, monkeypatch):
    """A seal is good for ten minutes, and a run comes between the stop and the pass."""
    _PATCH[0], _LATER[0] = monkeypatch, 3600
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _stopped(h, env)
        _STANDS[0] = False
        await answer_merge_gate(h, "adjust", "keep both columns", "ana")
        for _ in range(200):
            waits = await h.query(JobWorkflow.awaiting_merge)
            if waits and not waits.get("working") and (
                    _ADJUSTS or await h.query(JobWorkflow.gate_refused)):
                break
            await env.sleep(timedelta(seconds=1))

        assert await h.query(JobWorkflow.gate_refused) == ""
        assert [a.instruction for a in _ADJUSTS] == ["keep both columns"]
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()


async def test_words_the_panel_never_sealed_leave_the_job_at_its_stop(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _stopped(h, env)
        ran = len(_RUNS)
        await h.signal(JobWorkflow.human_merge_gate, args=["adjust", "do it", "ana", "not a seal"])
        for _ in range(60):
            if await h.query(JobWorkflow.gate_refused):
                break
            await env.sleep(timedelta(seconds=1))

        assert await h.query(JobWorkflow.gate_refused)
        parked = await _stopped(h, env)
        assert parked.get("hears_adjust") is True and len(_RUNS) == ran and not _ADJUSTS
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
        await h.result()


async def test_a_red_end_to_end_run_offers_no_pass_and_says_no_builder_runs(env):
    """Its stop names the run's url and no branch: there is no change to hand words to."""
    _END_TO_END[0] = True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert "hears_adjust" not in parked and parked.get("builds_nothing") is True, parked
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
        await h.result()


async def test_documents_to_be_filed_again_offer_no_pass_and_say_no_builder_runs(env):
    _UNFILED[0] = True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert "hears_adjust" not in parked and parked.get("builds_nothing") is True, parked
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
        await h.result()


async def test_words_are_kept_when_the_worker_goes_while_their_seal_is_checked(env):
    checked: list[str] = []

    @activity.defn(name="verify_gate_seal")
    async def seal(inp: GateSealInput):
        checked.append(inp.kind)
        if len(checked) == 1:
            raise ApplicationError("Worker is shutting down", type="WorkerShutdown",
                                   non_retryable=True)
        return await SEAL_CHECK(inp)

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "verify_gate_seal"]
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=[*mocks, seal]):
        h = await gate._start(env.client)
        await _stopped(h, env)
        _STANDS[0] = False
        await answer_merge_gate(h, "adjust", "keep both columns", "ana")
        await _passed_and_waiting(h, env)

        assert [a.instruction for a in _ADJUSTS] == ["keep both columns"]
        assert len(checked) == 2, "the words were dropped with the worker that went"
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()


async def test_a_stop_recorded_before_the_marker_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == MARKER else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            parked = await _stopped(h, env)
            assert "hears_adjust" not in parked, parked
            # WORDS ARE ANSWERED ALL THE SAME: a replay that listened to them would go another way
            await answer_merge_gate(h, "adjust", "keep both columns", "ana")
            for _ in range(5):
                await env.sleep(timedelta(seconds=1))
            assert await _stopped(h, env) and not _ADJUSTS
            await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
            await h.result()
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_words_a_job_took_before_they_were_checked_at_the_stop_replay(env, monkeypatch):
    """…and make their pass all the same: the watch checks them, as it did."""
    from temporalio import workflow as tw

    checked_here = "words-at-a-stop-are-checked-at-the-park"
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == checked_here else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            await _stopped(h, env)
            _STANDS[0] = False
            await answer_merge_gate(h, "adjust", "keep both columns", "ana")
            for _ in range(200):
                waits = await h.query(JobWorkflow.awaiting_merge)
                if _ADJUSTS and waits and not waits.get("working"):
                    break
                await env.sleep(timedelta(seconds=1))
            assert [a.instruction for a in _ADJUSTS] == ["keep both columns"]
            await answer_merge_gate(h, "discard", "", "ana")
            await h.result()
        history = await h.fetch_history()

    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    await replayer.replay_workflow(history)

    # THE TWO WAYS WRITE DIFFERENT HISTORIES, so the replay above proves something
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: True if name == checked_here else real(name))
        with pytest.raises(Exception, match="(?i)nondeterminism"):
            await replayer.replay_workflow(history)


async def test_words_given_while_the_stop_is_the_sessions_are_good_after_a_long_run(env, monkeypatch):
    _PATCH[0], _LATER[0] = monkeypatch, 3600
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _a_session_s(env.client)
        parked = await _stopped(h, env)
        assert parked.get("lead") == LEAD_HAS_IT and parked.get("hears_adjust") is True, parked
        _STANDS[0] = False
        await answer_merge_gate(h, "adjust", "keep both columns", "ana")
        await _passed_and_waiting(h, env)

        assert await h.query(JobWorkflow.gate_refused) == ""
        assert [a.instruction for a in _ADJUSTS] == ["keep both columns"]
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()


async def test_unsealed_words_while_the_stop_is_the_sessions_leave_it_to_people(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _a_session_s(env.client)
        await _stopped(h, env)
        ran = len(_RUNS)
        await h.signal(JobWorkflow.human_merge_gate, args=["adjust", "do it", "ana", "not a seal"])
        for _ in range(60):
            parked = await h.query(JobWorkflow.awaiting_action)
            if await h.query(JobWorkflow.gate_refused) and parked and "lead" not in parked:
                break
            await env.sleep(timedelta(seconds=1))

        assert await h.query(JobWorkflow.gate_refused) and "lead" not in parked, parked
        assert len(_RUNS) == ran and not _ADJUSTS
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
        await h.result()


async def test_the_sessions_words_taken_before_they_were_checked_at_the_stop_replay(env, monkeypatch):
    from temporalio import workflow as tw

    checked_here = "words-at-a-stop-of-the-tech-leads-are-checked-when-given"
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == checked_here else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await _a_session_s(env.client)
            await _stopped(h, env)
            _STANDS[0] = False
            await answer_merge_gate(h, "adjust", "keep both columns", "ana")
            await _passed_and_waiting(h, env)
            assert [a.instruction for a in _ADJUSTS] == ["keep both columns"]
            await answer_merge_gate(h, "discard", "", "ana")
            await h.result()
        history = await h.fetch_history()

    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    await replayer.replay_workflow(history)

    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: True if name == checked_here else real(name))
        with pytest.raises(Exception, match="(?i)nondeterminism"):
            await replayer.replay_workflow(history)
