"""After a wait with `read_commit`: only an approval merges, the new review is the one judged, and a Merge given during the wait is said to stand when the card's own gate is red."""
from __future__ import annotations

import asyncio
import contextlib
from datetime import timedelta

import pytest
import test_a_card_that_waited_for_main_merges_nothing_unless_a_person_does as six
import test_a_job_waits_for_a_red_main_line as line
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from test_a_job_waits_for_a_red_main_line import (  # noqa: F401
    _fresh,
    _held,
    _ours,
)

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import A_PASS_AT_THE_MERGE, FAILS_ALONE
from beeverforge.orchestrator.merge_policy import should_auto_merge
from beeverforge.runtime.temporal.io import (
    THE_NAMED_CHECK_PASSED,
    CiRepairInput,
    MergeCheckInput,
    ReviewPassInput,
)

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()
_run, GREEN = six._run, six.GREEN


def _withdraws():
    acts = []

    @activity.defn(name="withdraw_the_arming")
    async def withdraw(inp: MergeCheckInput) -> str:
        acts.append(inp.pr_url)
        return ""
    return acts, withdraw


async def test_1_an_order_in_the_wait_and_its_own_red(env):  # noqa: F811
    """They press Merge while it waits; main is green, the card's own gate is red, no pass left."""
    line._COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    acts, withdraw = _withdraws()
    async with after._worker(env, six._with(withdraw_the_arming=withdraw)):
        h = await after._start_with(env, adjust_passes=0)
        await line._waits(h)
        await answer_merge_gate(h, "merge", "", "ana")
        assert await _run(env, lambda: bool(after._ASKED))
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        for _ in range(4):
            await after._skips(env, timedelta(minutes=2, seconds=31))
        g = await after._gate(h)
        said = [n.text[:150] for n in after._NOTICES if n.kind == "needs_action"]
        print("ORDER, THEN ITS OWN RED: AUTO", g.get("auto"), "WITHDRAWN", acts, "CARD", line._CARD,
              "NOTICES", said)
        # THE ORDER DOES NOT STAND, as after a green line: it is withdrawn and said, and the merge
        # is asked of a person again; nothing says that the forge lands it
        assert "main.order.dropped" in line._CARD and acts, "the order was kept, or not said"
        assert "main.order.stands.red" not in line._CARD
        with contextlib.suppress(Exception):
            await h.terminate("done")


@pytest.mark.parametrize("read_commit", [False, True])
async def test_2_a_named_check_after_a_rejection(env, read_commit):  # noqa: F811
    unread = ReviewResult(decision="approved_with_findings", score=70, summary="not verified",
                          evidence_checked=True, acceptance=[AcceptanceCheck(
                              criterion="it works", status="passed", evidence="")])
    after._FIRST.update(review=unread, **({"read_commit": "abcdef0000000"} if read_commit else {}))
    named = six.AUTO.model_copy(update={"merge_verified_by": "e2e"})
    now = "abcdef1234567"

    @activity.defn(name="review_pr")
    async def rejects(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=False, read_at=now, read_commit=now
                         if read_commit else None, review=ReviewResult(
                             decision="rejected", score=20, summary="it does the opposite"))

    @activity.defn(name="pr_mergeable_state")
    async def settles(inp: MergeCheckInput) -> str:
        if inp.may_settle and gate._CI[0] is GREEN:
            if inp.result is None:
                return THE_NAMED_CHECK_PASSED
            return f"settled@{now}" if should_auto_merge(
                named, inp.result, check_settles=True) else "held"
        return gate._MSTATE[0]

    asked, mocks = six._read_commit(review_pr=rejects, pr_mergeable_state=settles)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked or after._ASKED or after._HEALS), n=25)
        print("READ_COMMIT", read_commit, "REJECTED AT", now, "THEN ASKED", asked,
              [m.head for m in after._ASKED], "HEALS", len(after._HEALS))
        assert not (asked or after._ASKED or after._HEALS)
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_3_read_commit_a_pass_before_the_wait_is_read_whole(env):  # noqa: F811
    after._FIRST.update(read_commit="H0", pushed_after_review=A_PASS_AT_THE_MERGE,
                        a_reading_decides=True)
    firsts = []

    @activity.defn(name="review_pr")
    async def plain(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        firsts.append(inp.first)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, review=six.MET, auto_merge=True, read_at="H1",
                         read_commit="H1", left_to_a_person=[])

    asked, mocks = six._read_commit(review_pr=plain)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        assert head._READS == [] and after._TOLD == []
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=25)
        print("FIRST HANDED", firsts, "ASKED FOR", asked)
        assert firsts == ["H0"] and asked == ["H1"]


async def test_4_a_second_wait_after_their_merge(env):  # noqa: F811
    """Wait, a person's, their Merge, main breaks again, wait, green: theirs again, withdrawn."""
    acts, withdraw = _withdraws()

    @activity.defn(name="repair_ci")
    async def finds_main_red(inp: CiRepairInput) -> RunResult:
        head._REPAIRS.append(inp)
        gate._CI[0], line._LINE[0] = head.QUIET, line.MainLook(commit="red2")
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False,
                         waits_for_main=line.WAITS.model_copy(update={"commit": "red2"}))

    async with after._worker(env, six._with(withdraw_the_arming=withdraw, repair_ci=finds_main_red,
                                            review_pr=six.as_the_box_decides)):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        # THEIR MERGE LANDS OFF THE WATCH'S OWN BEAT, for the reason `six._OFF_THE_BEAT` says
        assert await _run(env, lambda: bool(after._TOLD), step=six._OFF_THE_BEAT)
        await six._at_the_gate(env, h)
        await answer_merge_gate(h, "merge", "", "ana")
        assert await _run(env, lambda: bool(after._ASKED), step=six._OFF_THE_BEAT)
        gate._CI[0] = gate.RED
        assert await _run(env, lambda: bool(head._REPAIRS))
        await line._waits(h)
        line._LINE[0] = line.MainLook(commit="green2", go=True)
        assert await _run(env, lambda: len(head._READS) > 1)
        assert await _run(env, lambda: bool(acts))
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(15):
            await after._skips(env, timedelta(minutes=10, seconds=31))
        print("SECOND WAIT: ASKED", len(after._ASKED), "HEALS", len(after._HEALS), "WITHDRAWN",
              acts, "TOLD", len(after._TOLD))
        assert len(after._ASKED) == 1 and after._HEALS == [] and len(after._TOLD) == 2
        await h.terminate("done")


async def test_a_rejection_after_a_wait_merges_nothing_though_the_policy_would(env):  # noqa: F811
    """An advisory project's policy lets a rejection through; only an approval lifts the mark."""
    now = "abcdef1234567"
    after._FIRST.update(read_commit="abcdef0000000")

    @activity.defn(name="review_pr")
    async def rejects_and_policy_says_yes(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=True, read_at=now, read_commit=now,
                         review=ReviewResult(decision="rejected", score=20,
                                             summary="it does the opposite"))

    asked, mocks = six._read_commit(review_pr=rejects_and_policy_says_yes)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked or after._ASKED or after._HEALS), n=25)
        assert not (asked or after._ASKED or after._HEALS), "merged what the review rejected"
        with contextlib.suppress(Exception):
            await h.terminate("done")


def _rejects(unmet: bool):
    now = "abcdef1234567"
    after._FIRST.update(read_commit=now)
    criteria = [AcceptanceCheck(criterion="it works", status="failed", evidence="gate:test",
                                executed_by="test")] if unmet else []

    @activity.defn(name="review_pr")
    async def rejects(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=True, read_at=now, read_commit=now,
                         review=ReviewResult(decision="rejected", score=20, summary="not met",
                                             acceptance=criteria))
    return rejects


async def _the_reading_after_the_wait(env, unmet: bool):  # noqa: F811
    hold = asyncio.Event()
    after._HOLD_THE_PASS.append(hold)       # the pass, once sent, stays in the middle of its work
    async with after._worker(env, six._read_commit(review_pr=_rejects(unmet))[1]):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(head._ADJUSTS or after._notices()), n=25)
        told = (len(head._ADJUSTS), list(after._notices()), list(after._TOLD))
        hold.set()
        with contextlib.suppress(Exception):
            await h.terminate("done")
    return told


async def test_nobody_is_told_to_merge_while_the_factory_sends_its_own_pass(env):  # noqa: F811
    """THE REVIEW AFTER A WAIT REJECTS AND A CRITERION IS NOT MET: the factory repairs it, so the
    operators and whoever asked read nothing of "the factory will not merge" while it does."""
    sent, notices, told = await _the_reading_after_the_wait(env, unmet=True)
    assert sent == 1 and notices == [] and told == []


async def test_and_when_nothing_is_left_to_send_they_are_told_at_once(env):  # noqa: F811
    """The control: a rejection that names nothing to repair is a person's, and said."""
    sent, notices, told = await _the_reading_after_the_wait(env, unmet=False)
    assert sent == 0 and len(notices) == 1 and len(told) == 1
