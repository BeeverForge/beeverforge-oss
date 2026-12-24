"""#746 — a pull request that went to people hears an `adjust` where it waits on them.

WHAT WAS WRONG. A job whose pull request went to people (`auto_merge` False) and whose checks hold
it on something only a person settles parks in the merge watch on a question: `resume` or `skip`.
The merge gate's `adjust` did not reach it — its signal was dropped because no merge gate was open
— so a reviewer's findings on such a pull request could only be applied by skipping the job and
finishing the branch by hand.

WHAT IS PROVEN HERE, on the real `JobWorkflow` in a time-skipping engine with the merge gate's own
harness (`test_the_merge_gate_is_heard_on_every_path`) and its sealed answers (`gate_answers`):

  · the park says it hears `adjust`, with its pull request and the passes left;
  · an adjust there runs ONE pass on the same pull request with the person's words, and the job
    parks again on the same question, with one pass fewer;
  · a pass at the merge gate and one at this park are counted against one budget;
  · a history recorded before the marker replays, and its park still refuses the adjust.

Waits poll the job with `env.sleep` (engine time) in bounded loops; nothing sleeps in real time.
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

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import ASK, WAIT, CiDecision
from beeverforge.runtime.temporal.io import THE_BASE_MOVED, AdjustInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

MARKER = "a-pull-request-that-went-to-people-hears-adjust"
PR = "https://x/pr/1"
HELD = CiDecision(verdict="failure", action=ASK, why="process", checks=["required review"],
                  note="'required review' needs a person's approval on the forge.")
QUIET = CiDecision(verdict="pending", action=WAIT)


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_RUNS: list[RunJobInput] = []
_ADJUSTS: list[AdjustInput] = []


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                     branch="beeverforge/12", auto_merge=False)


@activity.defn(name="adjust_pr")
async def mock_adjust(inp: AdjustInput) -> RunResult:
    _ADJUSTS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True)


@activity.defn(name="card_adjusted")
async def mock_adjusted(inp) -> str:
    return "told"


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    return None


@activity.defn(name="notify_coordinator")
async def mock_notify(inp) -> None:
    return None


_OURS = {"run_job"}
MOCKS = [*(m for m in gate.MOCKS if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_run_job, mock_adjust, mock_adjusted, mock_tell, mock_notify]


@pytest.fixture(autouse=True)
def _fresh():
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._READS[0] = 0
    gate._CI[0], gate._MSTATE[0] = HELD, "blocked"
    gate._UPDATES.clear(), gate._AT.clear(), gate._FORCED.clear()
    gate._AUTO[0] = False
    _RUNS.clear(), _ADJUSTS.clear()


async def _parked(h, env, *, after: int = 0, step: timedelta = timedelta(seconds=1)) -> dict:
    """The job parked on its question, once `after` adjust passes have run."""
    for _ in range(200):
        parked = await h.query(JobWorkflow.awaiting_action)
        if parked and parked.get("decision") and len(_ADJUSTS) >= after:
            return parked
        await env.sleep(step)
    raise AssertionError(f"never parked after {after} pass(es); {len(_ADJUSTS)} ran")


async def _at_the_gate(h, env) -> dict:
    for _ in range(200):
        g = await h.query(JobWorkflow.awaiting_merge)
        if g and g.get("gate_live") and not g.get("working"):
            return g
        await env.sleep(timedelta(seconds=1))
    raise AssertionError("the merge gate never opened")


def _options(parked: dict) -> list[str]:
    return [o["key"] for o in (parked.get("decision") or {}).get("options") or []]


async def _skip(h) -> None:
    await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
    await h.result()


async def test_an_adjust_on_a_person_gated_park_runs_one_pass_on_the_same_pull_request_and_parks_again(
        env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        first = await _parked(h, env)
        assert _options(first) == ["resume", "skip"], first
        assert first.get("hears_adjust") is True, f"the park does not say it hears adjust: {first}"
        assert first.get("pr_url") == PR, first
        assert await h.query(JobWorkflow.awaiting_merge) is None

        await answer_merge_gate(h, "adjust", "move the button", "ana")
        again = await _parked(h, env, after=1)

        assert [(a.instruction, a.pr_url) for a in _ADJUSTS] == [("move the button", PR)], (
            [(a.instruction, a.pr_url) for a in _ADJUSTS])
        assert len(_RUNS) == 1, "the adjust ran the agent's first pass again"
        assert _options(again) == ["resume", "skip"], again
        assert again.get("adjusts_left") == first["adjusts_left"] - 1, (first, again)
        assert await h.query(JobWorkflow.gate_refused) == "", "the sealed answer was refused"
        await _skip(h)


@pytest.mark.parametrize("mstate, options", [("dirty", ["resume", "skip"]),
                                             ("behind", ["wait", "merge", "skip"])])
async def test_the_other_merge_watch_questions_hear_an_adjust_too(env, mstate, options):
    """The pull request that cannot merge as it stands, and the one that keeps falling behind a
    busy base, park on the same kind of question — and the same adjust reaches them. On the one
    that keeps falling behind, the adjust is not read as "merge it now"."""
    gate._CI[0], gate._MSTATE[0] = QUIET, mstate
    step = timedelta(minutes=1)  # the branch updates rest one poll each before the question
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        first = await _parked(h, env, step=step)
        assert _options(first) == options and first.get("hears_adjust") is True, first
        # A CONFLICT HAD ITS ONE PASS BEFORE ANYBODY WAS ASKED (ADR-0065)
        assert [a.source for a in _ADJUSTS] == ([THE_BASE_MOVED] if mstate == "dirty" else [])

        before = len(_ADJUSTS)
        await answer_merge_gate(h, "adjust", "move the button", "ana")
        again = await _parked(h, env, after=before + 1, step=step)
        assert [a.instruction for a in _ADJUSTS[before:]] == ["move the button"]
        assert _options(again) == options, again
        assert again.get("adjusts_left") == first["adjusts_left"] - 1, (first, again)
        assert gate._FORCED == [], "an adjust was read as 'merge it now'"
        await _skip(h)


async def test_a_pass_at_the_merge_gate_and_one_at_the_person_gated_park_share_one_budget(env):
    gate._CI[0] = QUIET
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await _at_the_gate(h, env)
        gate._CI[0] = HELD  # the next read of the checks parks on a person's question
        await answer_merge_gate(h, "adjust", "first", "ana")

        parked = await _parked(h, env, after=1)
        assert (parked.get("adjust_passes"), parked.get("adjusts_left")) == (2, 1), parked
        await answer_merge_gate(h, "adjust", "second", "ana")

        spent = await _parked(h, env, after=2)
        assert [a.attempt for a in _ADJUSTS] == [1, 2], [a.attempt for a in _ADJUSTS]
        assert spent.get("adjusts_left") == 0, spent
        await _skip(h)


async def test_a_decision_park_recorded_before_the_marker_replays(env, monkeypatch):
    """Recorded with `patched` answering False for this marker — the arm a job parked before this
    change replays: its park does not say it hears an adjust, so the seam refuses one and the
    handler drops one sent straight to it. Replayed through the real `patched()`, the history
    must replay."""
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == MARKER else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS):
            h = await gate._start(env.client)
            parked = await _parked(h, env)
            assert "hears_adjust" not in parked, parked
            await answer_merge_gate(h, "adjust", "x", "ana")
            await _skip(h)
        history = await h.fetch_history()
    assert _ADJUSTS == [], "a park that never said it hears an adjust ran one"

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_stop_after_the_repairs_were_spent_takes_words_for_the_builder(env):
    """#1279: not only the watch's questions. A stop with its pull request open offered `resume`
    alone, which ran again what had failed with nothing changed."""
    gate._CI[0] = gate.RED
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)

        async def stopped() -> dict:
            for _ in range(400):
                parked = await h.query(JobWorkflow.awaiting_action)
                if parked and parked.get("kind") == "impediment":
                    return parked
                await env.sleep(timedelta(minutes=1))
            raise AssertionError("the job never stopped")

        parked = await stopped()
        assert parked.get("hears_adjust") is True and parked.get("pr_url") == PR, parked

        gate._CI[0] = QUIET
        await answer_merge_gate(h, "adjust", "the export needs one more commit", "ana")
        await _at_the_gate(h, env)

        assert [a.instruction for a in _ADJUSTS] == ["the export needs one more commit"]
        assert len(_RUNS) == 1, "the words went to a new first run, not to a pass on the branch"
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()
