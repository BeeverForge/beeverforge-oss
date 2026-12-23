"""A repair that changed nothing for a failure is not paid for again when the same failure comes back.

WHAT A DEPLOYMENT SAW. A required check was red; the repair pass read it, changed nothing and said
why ("I can't make this check pass without breaking the card"). The check was run again and was red
in the same step, with the same log. A second pass was paid for, and gave the same answer.

THE RULE, in the merge watch (the real `JobWorkflow` on a real engine, the mocks of
`test_a_failing_check_is_read_for_what_it_is`): the card goes at once where the spent repairs send
it, with what the pass answered. Every other second pass is paid for as it was: another failure, a
first attempt that only ran the jobs again, a pass that pushed, one that could not say whether it
did, a log that cannot be compared. A job that recorded the second pass replays it.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer, Worker

import tests.test_a_failing_check_is_read_for_what_it_is as ci
from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult
from beeverforge.contracts.checks import CiDecision, decide
from beeverforge.runtime import ci_park
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.classify import CODE
from tests import test_a_pass_that_changed_nothing as passes
from tests import test_walking_skeleton as spine

env, repo, engine = ci.env, passes.repo, ci.engine

MARKER = "a-failure-a-pass-changed-nothing-for-is-answered-once"
ANSWER = "I can't make this check pass without breaking the card."


def _red(log: str, name: str = "build") -> CiDecision:
    return decide([ci._check(name, evidence=log)])


def _log(*, at: str = "2026-01-02T03:04:05.678Z", took: str = "0.12", run: str = "0a1b2c3d",
         says: str = "backend/app/db.py:7: # FIXME later") -> str:
    """One step's log as a pipeline writes it: the clock on each line, the run's own ids."""
    return (f"### No FIXME left in the code\n{at} /work/_temp/{run}-0a0b-4c4d-8e8f-0123456789ab.sh\n"
            f"{at} {says}\n{at} 1 failed in {took}s\n{at} ##[error]exited with code '1'.")


FIRST = _red(_log())
AGAIN = _red(_log(at="2026-01-02T03:09:59.001Z", took="1.4", run="ffeeddcc"))
ANOTHER = _red(_log(says="backend/app/api.py:9: # FIXME soon"))


def _answers(*results: dict):
    """`repair_ci`, answering each pass in turn; the last one repeats."""
    left = list(results)

    @activity.defn(name="repair_ci")
    async def repair(inp: ci.CiRepairInput) -> RunResult:
        ci._REPAIRS.append(inp)
        said = left.pop(0) if len(left) > 1 else left[0]
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url, **said)

    return [m for m in ci.MOCKS if m is not ci.mock_repair] + [repair]


NOTHING = {"code_changed": False, "repair_answer": ANSWER}


async def _parked(env, *reads: CiDecision, repairs):
    """Run the job until a person is asked: the park, how many passes were paid, the history."""
    ci._reset(*reads, open_for=99)
    async with Worker(env.client, task_queue=ci.TQ, workflows=[JobWorkflow],
                      activities=_answers(*repairs)):
        h = await ci._start(env.client)
        for _ in range(40):  # the watch rests minutes between two looks
            if (parked := await h.query(JobWorkflow.awaiting_action)):
                break
            await env.sleep(timedelta(minutes=5))
        assert parked, "the job never asked a person"
        paid = len(ci._REPAIRS)
        await h.signal(JobWorkflow.act_on_impediment, args=["skip", "skip"])
        await h.result()
        return parked, paid, await h.fetch_history()


@engine
async def test_the_same_failure_after_a_pass_that_changed_nothing_goes_to_a_person_at_once(env):
    """The live case."""
    parked, paid, _ = await _parked(env, FIRST, AGAIN, repairs=[NOTHING])

    assert paid == 1, f"{paid} passes were paid for one answer"
    assert parked["kind"] == "impediment" and parked["cause"] == CODE
    note = parked["note"]
    assert note.startswith("CI still failing after 1 repair attempt(s) — needs a human\n"), note
    assert "'build' — step 'No FIXME left in the code'" in note
    assert note.endswith(f"The last repair pass changed nothing, and said: {ANSWER}"), note


@engine
@pytest.mark.parametrize(("then", "first"), [
    (ANOTHER, NOTHING),
    (_red(_log(), "lint"), NOTHING),
    (AGAIN, {"code_changed": False}),
    (AGAIN, {"code_changed": True, "repair_answer": "fixed it"}),
    (AGAIN, {"code_changed": None, "repair_answer": ANSWER}),
], ids=["another failure", "another check", "the jobs were only run again", "a pass that pushed",
        "a pass that could not say"])
async def test_every_other_second_pass_is_paid_for_as_it_was(env, then, first):
    parked, paid, _ = await _parked(env, FIRST, then, repairs=[first, {"code_changed": True}])

    assert paid == 2
    assert "CI still failing after 2 repair attempt(s)" in parked["note"]
    assert "changed nothing" not in parked["note"]


@engine
async def test_a_job_that_paid_the_second_pass_before_the_marker_replays_it(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    replayer = Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter)
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: name != MARKER and real(name))
        _, paid, history = await _parked(env, FIRST, AGAIN, repairs=[NOTHING])
    assert paid == 2, "the recording did not take the arm from before the marker"

    await replayer.replay_workflow(history)

    # VERIFY THE VERIFIER: through the new arm the same history is a non-deterministic replay
    monkeypatch.setattr(tw, "patched", lambda name: name == MARKER or real(name))
    with pytest.raises(Exception) as caught:
        await replayer.replay_workflow(history)
    assert "determinis" in str(caught.value).lower() or "TMPRL1100" in str(caught.value)


# ── what is the same failure ────────────────────────────────────────────────────────────────────

def test_the_clock_the_duration_the_ids_and_the_order_are_not_the_failure():
    turned = _red("\n".join(reversed(_log(took="9.9").split("\n"))))

    assert ci_park.same_failure(FIRST, AGAIN) and ci_park.same_failure(FIRST, turned)


@pytest.mark.parametrize(("then", "now"), [
    (FIRST, ANOTHER), (FIRST, _red(_log(), "lint")), (FIRST, None), (None, FIRST), (None, None),
    (CiDecision(checks=["build"]), CiDecision(checks=["build"])), (CiDecision(), CiDecision()),
], ids=["another line", "another check", "untyped now", "untyped then", "untyped", "no log",
        "nothing"])
def test_what_differs_or_cannot_be_compared_is_not_the_same_failure(then, now):
    assert not ci_park.same_failure(then, now)


# ── the pass hands its answer back ──────────────────────────────────────────────────────────────

class _Declines(passes._IdleAgent):
    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True, summary=ANSWER, cost_usd=0.02)


@pytest.mark.parametrize("human", [False, True], ids=["a repair", "a change asked for"])
def test_a_repair_hands_back_what_it_answered_and_a_change_asked_for_answers_no_failure(
        repo: Path, tmp_path: Path, human):  # noqa: F811
    passes._pr_branch(repo, "beeverforge/9")
    runner = spine._runner(repo, spine.FakeTracker(spine._sizing_ticket_id("#9")),
                           Manifest(validate={"test": "true"}), tmp_path, agent=_Declines())

    result = runner.repair_ci("#9", "FIXME found", human=human)

    assert result.code_changed is False
    assert result.repair_answer == ("" if human else ANSWER)
