"""Every reading of an open pull request names the commit it read, and the merge policy decides what
the factory does with its verdict: the first, after a correction, after a wait for a red main line,
asked for by somebody. One rule: what the policy says of the decision for a first review, and a
rejection never merges, on an advisory project too; a check the project names settles nothing of a
rejected review.

The stand-in of `review_pr` answers in the shape of the real runner's result (the commit it read is
always named: `test_the_walk_names_the_commit_its_review_read` pins that on the real runner).
"""
# ruff: noqa: F811
from __future__ import annotations

import contextlib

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
from test_a_job_waits_for_a_red_main_line import _fresh, _held, _ours  # noqa: F401

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import FAILS_ALONE
from beeverforge.orchestrator.merge_policy import should_auto_merge
from beeverforge.runtime.temporal.io import (
    THE_NAMED_CHECK_PASSED,
    AdjustInput,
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


def _reads(decision="approved", commit="H1"):
    @activity.defn(name="review_pr")
    async def reads(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=True, read_commit=commit,
                         left_to_a_person=[],
                         review=six.MET.model_copy(update={"decision": decision}))
    return reads


def _needs():
    return [n.text for n in after._NOTICES if n.kind == "needs_action"]


@pytest.mark.parametrize(("decision", "lands"), [
    ("approved", True), ("approved_with_findings", True), ("rejected", False)])
async def test_a_review_asked_for_while_the_checks_run_decides_by_the_policy(env, decision, lands):
    """The factory was going to merge it; somebody asks for one more review."""
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1")
    head._AUTO[0] = True
    gate._CI[0], gate._MSTATE[0] = head.QUIET, "blocked"
    asked, mocks = six._read_commit(review_pr=_reads(decision))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)

        async def live():
            g = await after._gate(h)
            return g if g.get("gate_live") else None
        await gate._until("gate", live)
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: bool(head._READS))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=20)
        assert asked == (["H1"] if lands else [])
        with contextlib.suppress(Exception):
            await h.terminate("done")


@pytest.mark.parametrize(("decision", "lands"), [
    ("approved", True), ("approved_with_findings", True), ("rejected", False)])
async def test_a_card_held_for_a_person_by_the_first_review_is_decided_as_it_always_was(
        env, decision, lands):
    """A fresh review asked for on a card the first one left to a person: the policy merges it."""
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1")
    head._AUTO[0] = False
    gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
    asked, mocks = six._read_commit(review_pr=_reads(decision))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: bool(head._READS))
        await _run(env, lambda: bool(asked), n=10)
        assert asked == (["H1"] if lands else [])
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_change_corrected_and_approved_then_held_by_a_red_main_line_goes_in_when_read(env):
    after._FIRST.clear()
    after._FIRST.update(read_commit="H0")
    head._AUTO[0] = True
    passes = []

    @activity.defn(name="repair_ci")
    async def repair(inp: CiRepairInput) -> RunResult:
        passes.append(inp)
        gate._CI[0] = head.QUIET
        if len(passes) == 1:
            return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                             code_changed=True)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, waits_for_main=line.WAITS)

    asked, mocks = six._read_commit(repair_ci=repair, review_pr=_reads())
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        assert await _run(env, lambda: len(head._SAID) == 1)
        gate._CI[0] = gate.RED
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=25)
        assert asked == ["H1"]
        with contextlib.suppress(Exception):
            await h.terminate("done")


@pytest.mark.parametrize("commit", ["abcdef1234567", None])
async def test_a_named_check_settles_nothing_of_a_review_that_rejected(env, commit):
    unread = {"evidence_checked": True, "acceptance": [AcceptanceCheck(
        criterion="it works", status="passed", evidence="")]}
    after._FIRST.update(read_commit="H0", review=ReviewResult(
        decision="approved_with_findings", score=70, summary="nv", **unread))
    named = six.AUTO.model_copy(update={"merge_verified_by": "e2e"})

    @activity.defn(name="review_pr")
    async def rejects(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=False, read_commit=commit,
                         review=ReviewResult(decision="rejected", score=20,
                                             summary="it does the opposite", **unread))

    @activity.defn(name="pr_mergeable_state")
    async def settles(inp: MergeCheckInput) -> str:
        if inp.may_settle and gate._CI[0] is six.GREEN:
            if inp.result is None:
                return THE_NAMED_CHECK_PASSED
            return ("settled@abcdef1234567"
                    if should_auto_merge(named, inp.result, check_settles=True) else "held")
        return gate._MSTATE[0]

    asked, mocks = six._read_commit(review_pr=rejects, pr_mergeable_state=settles)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=25)
        assert asked == [], "a commit the new review rejected went in on a named check"
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_merge_given_during_the_wait_is_dropped_when_the_card_fails_alone(env):
    after._FIRST.update(read_commit="H0")
    line._COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    asked, mocks = six._read_commit()
    async with after._worker(env, mocks):
        h = await after._start_with(env, adjust_passes=0)
        await line._waits(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await _run(env, lambda: False, n=2)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        for _ in range(4):
            await _run(env, lambda: False, n=1)
        assert "main.order.stands.red" not in line._CARD
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=15)
        assert asked == [], "the order was dropped and the factory merged all the same"
        with contextlib.suppress(Exception):
            await h.terminate("done")


@pytest.mark.parametrize("decision", ["approved", "approved_with_findings"])
async def test_a_push_by_somebody_else_stays_a_persons_even_when_a_later_review_approves_it(
        env, decision):
    """The job held H1; the review that comes after a wait reads another commit nobody of the
    factory wrote (ADR-0003, point 4)."""
    after._FIRST.update(read_commit="H1", auto_merge=False)
    asked, mocks = six._read_commit(review_pr=_reads(decision, commit="H2"))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=20)
        assert asked == []
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_the_first_pass_after_a_wait_for_a_red_main_line_takes_main_in_and_no_other(env):
    """The card waited for a red main; main is mended; its own gate is red: the pass sent begins
    by taking today's main in. The one after it does not."""
    passes: list = []
    after._FIRST.clear()
    head._AUTO[0] = True

    @activity.defn(name="repair_ci")
    async def repairs(inp: CiRepairInput) -> RunResult:
        passes.append(inp)
        if len(passes) == 1:    # the first finds the main line red: the card waits
            return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                             code_changed=False, waits_for_main=line.WAITS)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True)

    @activity.defn(name="adjust_pr")
    async def adjusts(inp: AdjustInput) -> RunResult:
        passes.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True)

    _, mocks = six._read_commit(repair_ci=repairs, adjust_pr=adjusts)
    async with after._worker(env, mocks):
        h = await after._start_with(env, adjust_passes=2)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))   # its build runs again, and is green
        gate._CI[0] = gate.RED      # …then red on the card's own account
        await _run(env, lambda: len(passes) >= 2, n=80)
        assert [p.main_in for p in passes[:2]] == [False, True], passes
        if len(passes) > 2:
            assert passes[2].main_in is False
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_push_by_somebody_else_stays_a_persons_at_every_reading_after(env):
    """It is theirs for good until they merge: a review asked for once more, reading the commit that
    was pushed and approving it, merges nothing either."""
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1", auto_merge=False)
    head._AUTO[0] = False
    gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
    asked, mocks = six._read_commit(review_pr=_reads("approved", commit="H2"))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: len(head._READS) == 1)
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: len(head._READS) == 2)
        await _run(env, lambda: bool(asked), n=10)
        assert asked == [], "somebody's push went in on a later review"
        # …and no criterion goes to another card for it: at first only at the commit that was read
        # before, and never again once somebody pushed (#965)
        assert [r.decided_from["defers_at"] for r in head._READS] == [["H1"], []]
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_rejection_takes_back_that_only_the_look_holds_the_card(env):
    """Where the requester's yes to the preview is all that holds a card, a review asked for that
    rejects ends it: their acceptance is no longer enough."""
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1", auto_merge=False, auto_but_for_the_look=True)
    head._AUTO[0] = False
    gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
    asked, mocks = six._read_commit(review_pr=_reads("rejected", commit="H1"))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        assert (await after._gate(h)).get("auto_but_for_the_look") is True
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: len(head._READS) == 1)
        await _run(env, lambda: False, n=3)
        assert (await after._gate(h)).get("auto_but_for_the_look") is False
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_pass_that_began_from_another_commit_than_the_one_read_is_a_persons(env):
    """The pass that takes main in says which commit it began from: if somebody pushed between the
    review and the pass, what it repaired is theirs, and no review of the factory's decides it."""
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1")
    head._AUTO[0] = True

    @activity.defn(name="repair_ci")
    async def repairs(inp: CiRepairInput) -> RunResult:
        head._REPAIRS.append(inp)
        if len(head._REPAIRS) == 1:
            return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                             code_changed=False, waits_for_main=line.WAITS)
        gate._CI[0] = head.QUIET
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True, pass_began_at="H9")

    first, then = _reads("approved", commit="H1"), _reads("approved", commit="H9")

    @activity.defn(name="review_pr")
    async def reads(inp: ReviewPassInput) -> RunResult:
        return await (first if not head._READS else then)(inp)

    asked, mocks = six._read_commit(repair_ci=repairs, review_pr=reads)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(after._TOLD) or bool(line._AGAIN))
        gate._CI[0] = gate.RED
        await _run(env, lambda: len(head._REPAIRS) >= 2, n=40)
        assert len(head._REPAIRS) >= 2, "no pass was sent after the wait"
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=25)
        assert asked == [], "a push by somebody else, repaired by the factory, went in"
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_a_review_asked_for_at_a_persons_gate_that_rejects_is_kept_and_a_check_cannot_merge_it(env):
    unread = {"evidence_checked": True, "acceptance": [AcceptanceCheck(
        criterion="it works", status="passed", evidence="")]}
    after._FIRST.clear()
    after._FIRST.update(read_commit="H1", auto_merge=False, review=ReviewResult(
        decision="approved_with_findings", score=70, summary="nv", **unread))
    head._AUTO[0] = False
    gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
    named = six.AUTO.model_copy(update={"merge_verified_by": "e2e"})

    @activity.defn(name="review_pr")
    async def rejects(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, auto_merge=False, read_commit="H1",
                         review=ReviewResult(decision="rejected", score=20,
                                             summary="it does the opposite", **unread))

    @activity.defn(name="pr_mergeable_state")
    async def settles(inp: MergeCheckInput) -> str:
        if inp.may_settle and gate._CI[0] is six.GREEN:
            if inp.result is None:
                return THE_NAMED_CHECK_PASSED
            return ("settled@H1"
                    if should_auto_merge(named, inp.result, check_settles=True) else "held")
        return gate._MSTATE[0]

    asked, mocks = six._read_commit(review_pr=rejects, pr_mergeable_state=settles)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: bool(head._READS))
        await _run(env, lambda: bool(asked), n=15)
        assert asked == [], "a named check merged what the new review rejected"
        with contextlib.suppress(Exception):
            await h.terminate("done")
