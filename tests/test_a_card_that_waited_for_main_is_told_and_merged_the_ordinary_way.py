"""What the job does for a card that waited for a red main line, from the day it goes on.

SEEN BY THE LAST REVIEW OF THE MERGE, each on the real `JobWorkflow` with the box and the forge
played:

  * the only merge left after the wait was the one that goes past the forge's policies; a forge that
    refuses it was asked every two minutes for days and nobody was told. A merge the machine makes
    is now asked as any merge is (`merge_pr`, at the head the wait found), the refusals are counted
    and the third goes to a person with the forge's words;
  * a wait of a day is told to a person once, whatever the forge says of its checks, with the cause;
    a red check of its own ends the wait for the watch's road to correct; the line is asked again at
    a growing gap, not every hour;
  * a forge that does not answer when its checks are asked for keeps the watch; it does not end it
    and run the whole card again;
  * a card that waited and then ends at a person's merge tells whom the same gate tells without it;
  * after the wait no review from before it decides: the forge's commit is read anew.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
import test_a_job_waits_for_a_red_main_line as line
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from test_a_job_waits_for_a_red_main_line import (  # noqa: F401
    _fresh,
    _held,
    _ours,
)

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import FAILS_ALONE, GOES_ON, IN_CONFLICT
from beeverforge.runtime.temporal.io import (
    CiRepairInput,
    MergeCheckInput,
    ReviewPassInput,
    RunJobInput,
)

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _with(name, fn):
    return [*(m for m in line.MOCKS if getattr(
        m, "__temporal_activity_definition").name != name), fn]


# ── a forge that does not answer ────────────────────────────────────────────────────────────────

async def test_a_forge_that_does_not_answer_keeps_the_watch_and_runs_nothing_again(env):  # noqa: F811
    asked, runs = [], []

    @activity.defn(name="run_its_checks_on_todays_main")
    async def silent(inp: MergeCheckInput) -> str:
        asked.append(inp.pr_url)
        raise RuntimeError("the forge did not answer in time")

    @activity.defn(name="run_job")
    async def counted(inp: RunJobInput) -> RunResult:
        runs.append(1)
        return await after.mock_run_job(inp)

    mocks = [m for m in line.MOCKS if getattr(m, "__temporal_activity_definition").name not in (
        "run_its_checks_on_todays_main", "run_job")] + [silent, counted]
    after._READING[0] = "holds"         # the merge is a person's: the watch stays
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        line._mended()
        await after._the_clock_runs(env, lambda: len(asked) >= 4)
        for _ in range(60):
            await after._skips(env, timedelta(seconds=121))
        assert len(runs) == 1, "the whole card was run again"
        assert not await h.query("awaiting_action"), "the job left its watch"
        assert len(asked) > 4, "it asks again"
        await h.terminate("done")


# ── told at the person's merge after the wait ───────────────────────────────────────────────────

@pytest.mark.parametrize("then", [FAILS_ALONE, IN_CONFLICT])
async def test_whoever_asked_hears_that_the_merge_is_theirs_after_the_pass(env, then):  # noqa: F811
    line._COMES_TO[:] = [{"then": then, "validations": head._gates(("test", False))}]
    after._ADJUST_SAYS.update(code_changed=True)
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        line._mended()
        await after._the_clock_runs(env, lambda: head._ADJUSTS)
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(30):
            await after._skips(env, timedelta(seconds=61))
        assert (await after._gate(h)).get("auto") is False
        assert after._TOLD, "whoever asked for the card was never told"
        assert [n for n in after._NOTICES if n.kind == "needs_action"], "the operators neither"
        await h.terminate("done")


async def test_a_card_with_no_pass_left_is_told_that_the_merge_is_a_persons(env):  # noqa: F811
    line._COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    async with after._worker(env, line.MOCKS):
        h = await after._start_with(env, adjust_passes=0)
        line._mended()
        await after._the_clock_runs(env, lambda: line._AGAIN)
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(30):
            await after._skips(env, timedelta(seconds=61))
        assert (await after._gate(h)).get("auto") is False
        assert after._TOLD, "whoever asked for the card was never told"
        assert [n for n in after._NOTICES if n.kind == "needs_action"], "the operators neither"
        await h.terminate("done")


# ── a wait of more than a day ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("forge", ["pending", "red"])
async def test_a_wait_of_a_day_is_told_once_whatever_the_forge_says(env, forge):  # noqa: F811
    line._COMES_TO[:] = [{"then": ""}]
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        gate._CI[0] = head.QUIET if forge == "pending" else gate.RED
        for _ in range(13):
            await after._skips(env, timedelta(hours=24))
        told = [n.text for n in after._NOTICES if n.kind == "needs_action"]
        assert len(told) == 1 and "more than a day" in told[0], told
        assert ("have not finished" if forge == "pending" else "are red too") in told[0]
        g = await after._gate(h)
        if forge == "pending":
            assert g.get("waits_for_main"), "it goes on waiting by itself"
        else:
            assert not g.get("waits_for_main"), "its own red is the watch's to correct"
        await h.terminate("done")


async def test_a_line_that_stays_red_is_run_at_a_growing_gap_not_every_hour(env):  # noqa: F811
    line._COMES_TO[:] = [{"then": ""}]
    line._LINE[0] = line.MainLook(commit="red")
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        gate._CI[0] = head.QUIET
        for _ in range(13 * 24):
            await after._skips(env, timedelta(hours=1))
        runs = len(line._RAN)
        assert 3 <= runs <= 25, f"{runs} runs of the whole suite in thirteen days"
        await h.terminate("done")


# ── the merge after the wait ────────────────────────────────────────────────────────────────────

async def test_a_merge_the_forge_refuses_three_times_is_told_with_its_words_and_then_asked_slowly(
        env):  # noqa: F811
    """A person's Merge, given after the wait, armed on a forge that then lands none."""
    from gate_answers import answer_merge_gate

    after._READING[0], after._LANDS[0] = "holds", False
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        after._REFUSES[:] = ["the policy 'required reviewers' is not met"] * 400
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(60):
            await after._skips(env, timedelta(seconds=121))
        told = [n.text for n in after._NOTICES if n.kind == "needs_action"
                and "three times" in n.text]
        assert len(told) == 1 and "required reviewers" in told[0]
        asked = len(after._ASKED)
        for _ in range(60):
            await after._skips(env, timedelta(minutes=2))
        assert len(after._ASKED) - asked <= 3, "asked every two minutes, for days"
        assert after._HEALS == []
        await h.terminate("done")


async def test_a_forge_that_takes_a_merge_and_never_lands_it_is_asked_slowly_too(env):  # noqa: F811
    from gate_answers import answer_merge_gate

    after._READING[0], after._LANDS[0] = "holds", False
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(120):
            await after._skips(env, timedelta(minutes=2))
        asked = len(after._ASKED)
        for _ in range(120):
            await after._skips(env, timedelta(minutes=2))
        assert len(after._ASKED) - asked <= 6, "asked every two minutes, for ever"
        await h.terminate("done")


async def test_after_the_wait_where_the_commit_cannot_be_taken_the_review_is_read_and_the_merge_is_a_persons(
        env):  # noqa: F811
    """A project that takes the branch is not worse than when a red main line was always a person's:
    even a review that approves arms nothing, and who asked and the operators are told once."""
    after._READING[0] = "merges"
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        for _ in range(20):
            await after._skips(env, timedelta(seconds=61))
        assert len(head._READS) == 1 and line._RAN[0].decided["read_after"] is True
        assert after._ASKED == [] and after._HEALS == [], "the factory armed a merge"
        assert (await after._gate(h)).get("auto") is False
        assert len(after._TOLD) == 1 and len(
            [n for n in after._NOTICES if n.kind == "needs_action"]) == 1
        await h.terminate("done")


async def test_after_the_wait_with_read_commit_the_merge_is_asked_at_the_commit_the_review_read(
        env):  # noqa: F811
    import test_the_watch_merges_the_commit_that_was_read as watch

    @activity.defn(name="review_pr")
    async def reads_a_commit(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, review=head.READ, read_commit="b" * 40,
                         auto_merge=True)

    after._FIRST.update(read_commit="b" * 40)
    mocks = [*(m for m in line.MOCKS if getattr(m, "__temporal_activity_definition").name not in
               ("review_pr",)), reads_a_commit, watch.mock_complete, watch.mock_at]
    watch._REQUESTS.clear()
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: gate._CI[0] is head.QUIET)
        gate._CI[0], gate._MSTATE[0] = watch.GREEN, "clean"
        await after._the_clock_runs(env, lambda: watch._REQUESTS)
        assert watch._REQUESTS[0].head == "b" * 40, "asked for the commit the review read"
        assert after._ASKED == [] and after._HEALS == []
        await h.terminate("done")


async def test_after_the_wait_a_review_that_leaves_it_to_a_person_is_told_once(env):  # noqa: F811
    after._READING[0] = "holds"
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        for _ in range(20):
            await after._skips(env, timedelta(seconds=61))
        assert after._ASKED == [] and after._HEALS == [], "a merge was asked for"
        assert (await after._gate(h)).get("auto") is False
        assert len(after._TOLD) == 1 and len(
            [n for n in after._NOTICES if n.kind == "needs_action"]) == 1
        await h.terminate("done")


async def test_after_the_wait_with_no_review_to_be_had_the_merge_is_a_persons(env):  # noqa: F811
    async with after._worker(env, line.MOCKS):
        h = await after._start_with(env, review=False)
        await line._waits(h)
        line._mended()
        await after._the_clock_runs(env, lambda: line._RAN)
        for _ in range(20):
            await after._skips(env, timedelta(seconds=61))
        assert head._READS == [] and after._ASKED == []
        assert (await after._gate(h)).get("auto") is False
        assert after._TOLD, "whoever asked was not told that the merge is theirs"
        await h.terminate("done")


async def test_a_second_wait_after_a_day_still_ends_in_a_new_review_of_what_the_forge_holds(
        env):  # noqa: F811
    """Main red for more than a day, the forge red too, so the wait is dropped and the repair begins
    another one: nothing of the first review is carried over, and a push made meanwhile is read."""
    @activity.defn(name="repair_ci")
    async def finds_main_red_again(inp: CiRepairInput) -> RunResult:
        head._REPAIRS.append(inp)
        gate._CI[0] = head.QUIET
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, waits_for_main=line.WAITS)

    after._READING[0] = "holds"
    line._COMES_TO[:] = [{"then": ""}]
    async with after._worker(env, _with("repair_ci", finds_main_red_again)):
        h = await gate._start(env.client)
        await line._waits(h)
        gate._CI[0] = gate.RED
        for _ in range(2):
            await after._skips(env, timedelta(hours=24))
        await after._the_clock_runs(env, lambda: head._REPAIRS)
        await line._waits(h)
        assert head._READS == [], "nothing is read while main is red"
        line._COMES_TO[:] = [{"then": GOES_ON, "auto_merge": True}]
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        assert after._ASKED == [], "merged on a review from before the waits"
        await h.terminate("done")


async def test_a_wait_that_ends_with_no_check_on_the_forge_does_not_say_that_the_checks_pass(
        env):  # noqa: F811
    from beeverforge.contracts.checks import NOTHING_RAN, CiDecision

    line._COMES_TO[:] = [{"then": ""}]
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        gate._CI[0] = CiDecision(verdict=NOTHING_RAN)
        for _ in range(2):
            await after._skips(env, timedelta(hours=24))
        await after._the_clock_runs(env, lambda: any(
            "its merge is yours" in n.text for n in after._NOTICES))
        told = " ".join(n.text for n in after._NOTICES if n.kind == "needs_action")
        assert "no check ran" in told and "checks of this pull request pass" not in told
        await h.terminate("done")


async def test_a_persons_merge_given_during_the_wait_that_does_not_stand_is_withdrawn_on_the_forge(
        env):  # noqa: F811
    from gate_answers import answer_merge_gate

    after._READING[0] = "holds"
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        await after._the_clock_runs(env, lambda: after._WITHDRAWN)
        assert after._WITHDRAWN == [after.PR] and "main.order.dropped" in line._CARD
        assert (await after._gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_withdrawal_the_forge_will_not_make_is_told_to_the_operators(env):  # noqa: F811
    from gate_answers import answer_merge_gate

    after._READING[0] = "holds"
    after._WITHDRAWAL_SAYS[0] = "the forge refused"
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await after._the_clock_runs(env, lambda: after._ASKED)
        line._mended()
        await after._the_clock_runs(env, lambda: after._WITHDRAWN)
        await after._the_clock_runs(env, lambda: any(
            "the forge refused" in n.text for n in after._NOTICES))
        await h.terminate("done")


async def test_a_pass_made_before_the_wait_is_read_after_it_and_not_while_main_is_red(
        env):  # noqa: F811
    from beeverforge.contracts.run import A_PASS_AT_THE_MERGE

    after._READING[0] = "holds"
    after._FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE, a_reading_decides=True,
                        read_commit="a" * 40)
    async with after._worker(env, line.MOCKS):
        h = await gate._start(env.client)
        await line._waits(h)
        for _ in range(20):
            await after._skips(env, timedelta(seconds=61))
        assert head._READS == [], "the pass was read while main is red"
        assert after._TOLD == [] and not [
            n for n in after._NOTICES if n.kind == "needs_action"], "told a merge that is not yet"
        line._mended()
        await after._the_clock_runs(env, lambda: head._READS)
        assert len(head._READS) == 1 and head._READS[0].first == "a" * 40, (
            "read as a plain change, not measured from the commit first read")
        await h.terminate("done")
