"""A re-review at the merge gate ends in a written outcome, and the policy decides again (K8, live).

WHAT HAPPENED. An operator asked a job waiting at its merge gate for a fresh review. It showed
"repairing" for under a minute and went back to "waiting for your merge", and nothing anywhere said
what the reading found: the watch kept the `auto_merge` decided when the pull request opened, and a
re-review that came back without a verdict said why only in the gate's note, which the watch
rebuilds on its next round.

THE RULE PINNED HERE, on the real `JobWorkflow` in a time-skipping engine with the merge gate's own
harness (`test_the_merge_gate_is_heard_on_every_path`):

  · the re-review is handed what the first decision read (`RunResult.decision_inputs`);
  · it ALWAYS ends in one of two outcomes said on the card (`say_the_re_review`): the new verdict,
    or the reason nothing was read again — a refusal included;
  · a verdict the policy now merges is merged, through the gate's own merge arm; one it does not
    leaves the gate open; the reason nothing was read stays in the gate's note until the next
    answer, round after round;
  · it is behind `workflow.patched`, keyed by the pass: a history recorded before it replays, a job
    started after it takes the new arm, and a job already waiting takes it on its NEXT re-review.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import ValidationResult
from beeverforge.runtime.temporal.io import ReReviewSaidInput, ReviewPassInput, RunJobInput
from beeverforge.runtime.temporal.workflow import RE_REVIEW_DECIDES, JobWorkflow

pytestmark = pytest.mark.owns_its_engine

QUIET = CiDecision(verdict="pending", action=WAIT)
UNREAD = "the pull request's diff could not be read — nothing was re-reviewed"
READ = ReviewResult(decision="approved", score=90, summary="read against the card")


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_READS: list[ReviewPassInput] = []
_SAID: list[ReReviewSaidInput] = []
#: what the next re-reviews hand back, in order; the last one repeats
_ANSWERS: list[RunResult] = []


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/12", auto_merge=False,
                     validations=[ValidationResult(name="test", command="true", exit_code=0,
                                                   passed=True)],
                     review=ReviewResult(decision="approved", score=80, summary="read only"))


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    _READS.append(inp)
    answer = _ANSWERS.pop(0) if len(_ANSWERS) > 1 else _ANSWERS[0]
    return answer.model_copy(update={"ticket_id": inp.issue, "pr_url": inp.pr_url})


@activity.defn(name="say_the_re_review")
async def mock_said(inp: ReReviewSaidInput) -> bool:
    _SAID.append(inp)
    return True


@activity.defn(name="tell_the_requester_it_merged")
async def mock_merged_told(inp) -> bool:
    return True


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    return None


@activity.defn(name="notify_coordinator")
async def mock_notify(inp) -> None:
    return None


_OURS = {"run_job"}
MOCKS = [*(m for m in gate.MOCKS if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_run_job, mock_review, mock_said, mock_merged_told, mock_tell, mock_notify]


@pytest.fixture(autouse=True)
def _fresh():
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._READS[0] = 0
    gate._CI[0], gate._MSTATE[0] = QUIET, "blocked"
    gate._UPDATES.clear(), gate._AT.clear(), gate._FORCED.clear()
    gate._AUTO[0] = False
    _READS.clear(), _SAID.clear(), _ANSWERS.clear()


def _verdict(*, merges: bool) -> RunResult:
    return RunResult(ticket_id="12", state=JobState.PR_OPEN, review=READ, auto_merge=merges,
                     code_changed=False, document="the card names `docs/a.md`", prose_only=True,
                     reading_criteria=["the document lists every rule"])


def _nothing_read() -> RunResult:
    return RunResult(ticket_id="12", state=JobState.PR_OPEN, code_changed=False, note=UNREAD)


async def _at_the_gate(h, *, reads: int = 0) -> dict:
    async def look():
        g = await h.query(JobWorkflow.awaiting_merge)
        return g if (g and g.get("gate_live") and not g.get("working")
                     and len(_READS) >= reads) else None
    return await gate._until("the gate open", look)


async def _said(n: int) -> None:
    await gate._until(f"{n} outcome(s) said on the card", lambda: _async_true(len(_SAID) >= n))


async def _async_true(value: bool) -> bool:
    return value


async def _merged(h):
    """The job's end, within a real minute: a job that never merges runs the watch to its deadline
    on the engine's clock, which a broken merge would turn into a test that hangs instead of
    failing."""
    import asyncio

    return await asyncio.wait_for(h.result(), timeout=60)


async def _discard(h) -> None:
    await answer_merge_gate(h, "discard", "", "ana")
    await h.result()


# ── a verdict, and the policy asked again ──────────────────────────────────────────────────────

async def test_a_verdict_the_policy_now_merges_is_said_and_merged(env):
    _ANSWERS.append(_verdict(merges=True))
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")

        done = await _merged(h)

    assert gate._MERGED == ["https://x/pr/1"], "the policy's merge did not go through the gate's arm"
    assert done.state is JobState.MERGED
    [said] = _SAID
    assert said.review is not None and said.review.decision == "approved" and said.merges is True
    [asked] = _READS
    assert asked.decided_from is not None
    assert asked.decided_from["validations"][0]["passed"] is True, (
        "the re-review was not handed what the first decision read")


async def test_a_verdict_that_still_holds_is_said_and_the_gate_opens_again(env):
    _ANSWERS.append(_verdict(merges=False))
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _said(1)
        await _at_the_gate(h, reads=1)

        assert gate._MERGED == []
        assert _SAID[0].merges is False and _SAID[0].review is not None
        assert (await h.query(JobWorkflow.verdict) or {}).get("decision") == "approved"
        await _discard(h)


# ── nothing read, and why ──────────────────────────────────────────────────────────────────────

async def test_a_re_review_that_read_nothing_says_why_and_the_gate_keeps_it(env):
    _ANSWERS.append(_nothing_read())
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _said(1)

        [said] = _SAID
        assert said.review is None and UNREAD in said.reason
        reads = gate._READS[0]
        for _ in range(200):  # the watch's next rounds: the note is rebuilt on each
            await env.sleep(timedelta(seconds=30))
            if gate._READS[0] >= reads + 2:
                break
        assert gate._READS[0] >= reads + 2, "the watch did not go round again"
        g = await h.query(JobWorkflow.awaiting_merge)
        assert UNREAD in (g or {}).get("note", ""), (
            f"the reason was lost on the next round of the watch: {g}")
        await _discard(h)


async def test_the_next_answer_clears_the_reason(env):
    _ANSWERS.extend([_nothing_read(), _verdict(merges=False)])
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _said(1)
        await answer_merge_gate(h, "review", "", "ana")
        await _said(2)
        await _at_the_gate(h, reads=2)

        g = await h.query(JobWorkflow.awaiting_merge)
        assert UNREAD not in (g or {}).get("note", ""), g
        await _discard(h)


async def test_a_refused_re_review_says_why_on_the_card(env):
    @activity.defn(name="run_job")
    async def unreviewed(inp: RunJobInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                         branch="beeverforge/12")

    mocks = [m for m in MOCKS if getattr(m, "__temporal_activity_definition").name != "run_job"]
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=[*mocks, unreviewed]):
        h = await gate._start(env.client)
        await _at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _said(1)

        assert _READS == [], "a refused re-review read the pull request"
        assert _SAID[0].review is None and "nothing has reviewed" in _SAID[0].reason
        await _discard(h)


# ── replay ─────────────────────────────────────────────────────────────────────────────────────

def _patched_as(monkeypatch, answer):
    """`workflow.patched`, answering `answer(name, real)` for this change's markers and the truth
    for every other; `real` is the engine's own, which records the marker it answers True for."""
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: answer(name, real) if name.startswith(
        RE_REVIEW_DECIDES) else real(name))


async def test_a_job_recorded_before_the_change_replays_and_the_new_arm_diverges(env, monkeypatch):
    _ANSWERS.append(_verdict(merges=False))
    with monkeypatch.context() as m:
        _patched_as(m, lambda name, real: False)
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            await _at_the_gate(h)
            await answer_merge_gate(h, "review", "", "ana")
            await _at_the_gate(h, reads=1)
            assert _SAID == [], "the old arm said something it never said"
            await _discard(h)
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)

    _patched_as(monkeypatch, lambda name, real: True)
    with pytest.raises(Exception) as caught:
        await Replayer(workflows=[JobWorkflow],
                       data_converter=pydantic_data_converter).replay_workflow(history)
    said = str(caught.value)
    assert "determinis" in said.lower() or "TMPRL1100" in said or "Nondeterminism" in said, (
        f"the new arm failed the replay for another reason: {said[:400]}")


async def test_a_job_already_waiting_takes_the_new_arm_on_its_next_re_review(env, monkeypatch):
    """The marker is the pass's: a job whose first re-review ran before the change replays it as
    it was, and its NEXT one — asked after the deploy — is said and decided."""
    _ANSWERS.extend([_verdict(merges=False), _verdict(merges=True)])
    with monkeypatch.context() as m:
        _patched_as(m, lambda name, real: False if name == f"{RE_REVIEW_DECIDES}-1"
                    else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            await _at_the_gate(h)
            await answer_merge_gate(h, "review", "", "ana")
            await _at_the_gate(h, reads=1)
            assert _SAID == []
            await answer_merge_gate(h, "review", "", "ana")
            done = await _merged(h)
        history = await h.fetch_history()

    assert done.state is JobState.MERGED and [s.merges for s in _SAID] == [True]
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
