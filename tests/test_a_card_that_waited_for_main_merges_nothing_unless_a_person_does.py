"""With the commit that was read cannot be taken a card that waited ends at a person, whatever else is asked of the job.

SEEN BY THE REVIEW. The rule that stopped a merge after the wait lived in the first reading after it
only: a person's "review again", a check named in `merge_verified_by`, the watch a day later and a red
gate with no pass left each asked for a merge on a review from before, or armed again what the box had
withdrawn. When a wait begins the job's own state now says the merge is a person's (`auto_merge` False
and `_after_a_pass` = after-the-wait) and only a person's Merge passes it. With `read_commit` only the
new review's yes, of the commit it read, arms it again. A person's Merge given during the wait that is
said not to stand is withdrawn on the forge as well.
"""
from __future__ import annotations

import contextlib
from datetime import timedelta

import pytest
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

from beeverforge.contracts import JobState, Manifest, ReviewResult, RunResult
from beeverforge.contracts.review import AcceptanceCheck
from beeverforge.contracts.run import FAILS_ALONE, GOES_ON
from beeverforge.orchestrator.merge_policy import should_auto_merge
from beeverforge.runtime.temporal.io import (
    THE_NAMED_CHECK_PASSED,
    AfterMainInput,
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


LOOKS: list = []
AUTO = Manifest(validate={"test": "true"}, merge_policy="auto", review_mode="advisory")
MET = ReviewResult(decision="approved", score=95, summary="read", evidence_checked=True,
                   acceptance=[AcceptanceCheck(criterion="it works", status="passed",
                                               evidence="gate:test", executed_by="test")])


def _with(**fns):
    return [*(m for m in line.MOCKS if getattr(
        m, "__temporal_activity_definition").name not in fns), *fns.values()]


@activity.defn(name="review_pr")
async def as_the_box_decides(inp: ReviewPassInput) -> RunResult:
    """The reading with the policy's own function, as `JobRunner._merges_again` asks it."""
    head._READS.append(inp)
    first = RunResult.model_validate({**(inp.decided_from or {}), "state": JobState.PR_OPEN})
    merges = should_auto_merge(AUTO, first.model_copy(update={
        "review": MET, "touched_components": [], "undeclared_paths": []}))
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=MET, auto_merge=merges, read_at="H1")


#: OFF THE WATCH'S OWN BEAT, which is 120 seconds: an answer sent at the very instant that timer fires
#: is one the time-skipping engine does not always get over (`after._HALF_A_MINUTE` says it too), and
#: a step of two minutes landed every answer there.
_OFF_THE_BEAT = timedelta(seconds=137)


async def _run(env, until, n=40, step=timedelta(minutes=2)):  # noqa: F811
    for _ in range(n):
        if until():
            return True
        try:
            await after._skips(env, step)
        except AssertionError:
            return until()
    return until()


async def _types(h) -> list[str]:
    return [e.activity_task_scheduled_event_attributes.activity_type.name
            for e in (await h.fetch_history()).events
            if e.HasField("activity_task_scheduled_event_attributes")]


async def _at_the_gate(env, h):  # noqa: F811
    for _ in range(40):
        g = await after._gate(h)
        if g.get("gate_live") and not g.get("working") and not g.get("waits_for_main"):
            return g
        await after._skips(env, _OFF_THE_BEAT)
    raise AssertionError("the gate never opened")


async def test_1_after_a_wait_the_review_merges_nothing(env):  # noqa: F811
    async with after._worker(env, _with(review_pr=as_the_box_decides)):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(after._TOLD))
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        for _ in range(20):
            await after._skips(env, timedelta(minutes=10))
        print("ASKED", after._ASKED, "HEALS", after._HEALS, "TOLD", len(after._TOLD))
        assert after._ASKED == [] and after._HEALS == []
        await h.terminate("done")


async def test_2_review_again_after_a_wait_merges_nothing(env):  # noqa: F811
    """The person it was left to asks for one more reading, and not for a merge."""
    async with after._worker(env, _with(review_pr=as_the_box_decides)):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(after._TOLD))
        gate._CI[0] = head.QUIET
        g = await _at_the_gate(env, h)
        assert g["can_review"] and after._ASKED == []
        await answer_merge_gate(h, "review", "", "ana")
        assert await _run(env, lambda: len(head._READS) > 1, step=_OFF_THE_BEAT)
        await _run(env, lambda: bool(after._ASKED), n=6)
        print("AFTER REVIEW AGAIN: MERGE ASKED", [(m.pr_url, m.head) for m in after._ASKED],
              "SAID", [(s.merges, s.after_a_pass) for s in head._SAID])
        assert after._ASKED == [], "the factory merged a card that waited"
        await h.terminate("done")


async def test_3_a_named_check_after_a_wait(env):  # noqa: F811
    """`merge_verified_by` is set. The walk's review could not verify; the new one rejects."""
    unread = ReviewResult(decision="approved_with_findings", score=70, summary="not verified", evidence_checked=True,
                          acceptance=[AcceptanceCheck(criterion="it works", status="passed",
                                                      evidence="")])
    after._FIRST.update(review=unread)
    after._READING[0] = "rejects"
    named = AUTO.model_copy(update={"merge_verified_by": "e2e"})

    @activity.defn(name="pr_mergeable_state")
    async def settles(inp: MergeCheckInput) -> str:
        LOOKS.append((inp.may_settle, inp.result is not None, gate._CI[0] is line.GREEN))
        if inp.may_settle and gate._CI[0] is line.GREEN:
            if inp.result is None:
                return THE_NAMED_CHECK_PASSED
            if should_auto_merge(named, inp.result, check_settles=True):
                return "settled@abcdef1234567"
            return "held"
        return gate._MSTATE[0]

    async with after._worker(env, _with(pr_mergeable_state=settles)):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(after._TOLD))
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        await _run(env, lambda: bool(after._ASKED or after._HEALS), n=30)
        print("LOOKS", sorted(set(LOOKS)), "WAIT", await after._gate(h))
        print("THE NEW REVIEW REJECTED; ASKED", [m.head for m in after._ASKED], "HEALS",
              [m.head for m in after._HEALS])
        assert after._ASKED == [] and after._HEALS == []
        with contextlib.suppress(Exception):
            await h.terminate("done")


def _armed():
    after._FIRST.clear()
    head._AUTO[0] = True

    @activity.defn(name="repair_ci")
    async def finds_main_red(inp: CiRepairInput) -> RunResult:
        head._REPAIRS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, waits_for_main=line.WAITS)
    return finds_main_red


async def test_4_its_own_red_with_no_pass_left_is_not_merged(env):  # noqa: F811
    """Armed, main breaks (the box withdraws the arming), main is green, its own gate is red."""
    line._COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    async with after._worker(env, _with(repair_ci=_armed())):
        h = await after._start_with(env, adjust_passes=0)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(after._TOLD) or bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        await _run(env, lambda: bool(after._ASKED or after._HEALS), n=30)
        print("ITS OWN GATE RED; TOLD", len(after._TOLD), "NOTICES",
              [n.text[:150] for n in after._NOTICES if n.kind == "needs_action"], "ASKED",
              [m.head for m in after._ASKED], "HEALS", len(after._HEALS))
        assert after._ASKED == [] and after._HEALS == []
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_5_the_day_is_over_and_the_box_alone_is_red(env):  # noqa: F811
    """Armed, waits (the arming is withdrawn), a day later the forge is green and the box is not."""
    line._COMES_TO[:] = [{"then": ""}]
    async with after._worker(env, _with(repair_ci=_armed())):
        h = await gate._start(env.client)
        await line._waits(h)
        gate._CI[0], gate._MSTATE[0] = line.GREEN, "clean"
        await _run(env, lambda: bool(after._ASKED or after._HEALS), n=40, step=timedelta(hours=1))
        print("AFTER A DAY: ASKED", [m.head for m in after._ASKED], "HEALS", len(after._HEALS),
              "READS", len(head._READS), "TOLD", len(after._TOLD))
        assert after._ASKED == [] and after._HEALS == []
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_6_an_order_that_does_not_stand_is_withdrawn(env):  # noqa: F811
    after._READING[0] = "rejects"
    asked_of_the_box = []

    @activity.defn(name="go_on_after_main")
    async def goes_on(inp: AfterMainInput) -> RunResult:
        asked_of_the_box.append(dict(inp.decided))
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, code_changed=False,
                         validations=head._gates(("test", True)),
                         waits_for_main=line.WAITS.model_copy(update={
                             "commit": "green", "then": GOES_ON}))

    async with after._worker(env, _with(go_on_after_main=goes_on)):
        h = await gate._start(env.client)
        await line._waits(h)
        await answer_merge_gate(h, "merge", "", "ana")
        assert await _run(env, lambda: bool(after._ASKED))
        line._mended()
        assert await _run(env, lambda: "main.order.dropped" in line._CARD)
        types = await _types(h)
        after_order = types[len(types) - types[::-1].index("merge_pr_saying_why"):]
        print("SAID", line._CARD, "ACTS SINCE THE ORDER", sorted(set(after_order)))
        assert any("withdraw" in t or "disarm" in t or "disable" in t for t in after_order), (
            "the card says the Merge does not stand, and it is still armed on the forge")
        await h.terminate("done")


def _read_commit(**more):
    """the commit that was read is taken: what the forge is asked for, and at which commit."""
    asked = []

    @activity.defn(name="complete_the_commit")
    async def completes(inp: MergeCheckInput) -> str:
        asked.append(inp.head)
        gate._MERGED.append(inp.pr_url)
        return ""

    @activity.defn(name="the_commit_it_is_at")
    async def at(inp: MergeCheckInput) -> str:
        return "H2"

    return asked, _with(complete_the_commit=completes, the_commit_it_is_at=at, **more)


GREEN = line.GREEN.model_copy(update={"verified_on_the_forge": True})


async def test_7_read_commit_takes_the_commit_the_new_review_read(env):  # noqa: F811
    after._FIRST.update(read_commit="H1", auto_merge=False)
    firsts = []

    @activity.defn(name="review_pr")
    async def reads(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        firsts.append(inp.first)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, review=MET, auto_merge=True, read_at="H1",
                         read_commit="H1")

    asked, mocks = _read_commit(review_pr=reads)
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=20)
        print("READ H1, THE BRANCH AT H2: ASKED FOR", asked, "FIRST HANDED", firsts)
        assert asked == ["H1"]
        with contextlib.suppress(Exception):
            await h.terminate("done")


def _a_reading_of(review, commit="H1"):
    """What a reading of an open pull request hands back, shaped as the real runner's own result of
    `review_pr`: it names the commit it read whatever the project, and says what the policy merges
    (the policy of an advisory project merges a rejection too)."""
    @activity.defn(name="review_pr")
    async def reads(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, review=review, auto_merge=True, read_at=commit,
                         read_commit=commit)
    return reads


@pytest.mark.parametrize(("decision", "lands"), [
    ("approved", True), ("approved_with_findings", True), ("rejected", False)])
async def test_9_after_a_red_main_line_every_decision_is_the_policys_and_a_rejection_never_merges(
        env, decision, lands):  # noqa: F811
    after._FIRST.update(read_commit="H1", auto_merge=False)
    asked, mocks = _read_commit(review_pr=_a_reading_of(MET.model_copy(update={"decision": decision})))
    async with after._worker(env, mocks):
        h = await gate._start(env.client)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=20)
        assert asked == (["H1"] if lands else [])
        with contextlib.suppress(Exception):
            await h.terminate("done")


async def test_8_read_commit_its_own_red_with_no_pass_left(env):  # noqa: F811
    line._COMES_TO[:] = [{"then": FAILS_ALONE, "validations": head._gates(("test", False))}]
    finds = _armed()
    after._FIRST.update(read_commit="H0")
    asked, mocks = _read_commit(repair_ci=finds)
    async with after._worker(env, mocks):
        h = await after._start_with(env, adjust_passes=0)
        await line._waits(h)
        line._mended()
        assert await _run(env, lambda: bool(line._AGAIN))
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _run(env, lambda: bool(asked), n=30)
        print("READ_COMMIT, ITS OWN GATE RED: ASKED FOR", asked, "TOLD", len(after._TOLD),
              [n.text[:130] for n in after._NOTICES if n.kind == "needs_action"])
        assert asked == []
        with contextlib.suppress(Exception):
            await h.terminate("done")
