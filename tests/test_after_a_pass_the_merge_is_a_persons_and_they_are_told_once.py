"""After a pass that pushed, or may have, the job arms, completes and merges nothing by itself on
that card again: the merge is a person's, and the people are told once.

WHAT HAPPENED. A job remembered "the forge is landing this merge" from the moment it armed it and
nothing ever cleared that. A check went red, a repair pass pushed a new head, and the watch's own
self-heal merged whatever the branch held as soon as the forge read it clean, with nobody having
read it. It happened on a deployment more than once.

THE RULE PINNED HERE, on the real `JobWorkflow` in a time-skipping engine with the merge gate's
harness (`JobWorkflow._a_pass_may_push`, `_the_pass_is_back`):

  * before a repair or an adjust starts, the job stops saying a merge is landing, and only a
    measured "nothing changed" puts back what stood: a pass that pushed, was stopped half way or
    could not say leaves the merge to a person, for good;
  * while that stands, the reading of the new head decides nothing (whatever it answers), the
    project's named check settles nothing, and nothing self-merges;
  * the people are told ONCE a card: the card, the operators' notice, whoever asked for it; a card
    that was already a person's hears it in the reading's own comment;
  * AND ONCE FOR EACH ORDER A PASS TAKES BACK: a Merge a person gave, that the forge had taken, is
    said to be off whatever was said before; so is an answer that arrived while the pass ran, which
    was given to what was there before it and is not applied. A pass that changed nothing takes
    nothing back;
  * the verdict's out-of-date marker comes down only on a reading, never on a later pass that
    changed nothing;
  * a change a person asked for that the push door refused is said to them and is not one of
    their passes;
  * a person's order works as it always did, their Merge at the gate and the yes of whoever asked
    for the card on the head they tried alike;
  * a walk that says something pushed after its review (a builder pass at the merge, a pull
    request it found already open) is treated the same, and a person's Merge there works as it
    always did;
  * behind `workflow.patched`, keyed by the pass: histories the code before this recorded replay.

The probes of the review that asked for this are the tests marked W1, W2, W5, W6 and P3 below.
"""
# ruff: noqa: F811 — `_fresh` is a fixture, imported by name

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from pathlib import Path

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401

from beeverforge.contracts import AcceptanceCheck, JobState, ReviewResult, RunResult
from beeverforge.contracts.run import (
    A_CHANGE_ASKED_FOR,
    A_PASS_AT_THE_MERGE,
    A_REPAIR_PASS,
    THE_PULL_REQUEST_WAS_ALREADY_OPEN,
    ValidationResult,
)
from beeverforge.review.evidence import settle
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    CoordinatorSayInput,
    JobParams,
    MergeCheckInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import (
    A_HEAD_WITH_NO_VERDICT_IS_READ,
    A_PASS_ARMS_NOTHING,
    WHAT_WAS_GIVEN_IS_TAKEN_BACK,
    JobWorkflow,
)

pytestmark = pytest.mark.owns_its_engine

PR = "https://x/pr/1"
#: what each repair pass hands back, in turn (the last one repeats): the fields of its result, and
#: `ci` for what the checks say once it is over
_REPAIRS_SAY: list[dict] = []
#: set by a test to keep a pass running until it has sent what it sends meanwhile
_HOLD_THE_PASS: list[asyncio.Event] = []
#: what an adjust pass hands back in place of the harness's own
_ADJUST_SAYS: dict = {}
#: every merge the gate's arm asked the forge for, whether the forge then lands it, what it
#: refuses the next one with, and every merge the watch made by itself
_ASKED: list[MergeCheckInput] = []
_LANDS = [True]
_REFUSES: list[str] = []
_HEALS: list[MergeCheckInput] = []
#: what the first walk hands back besides an open pull request
_FIRST: dict = {}
#: what the reading of a head answers: `merges` | `holds` | `rejects` | `breaks`
_READING = ["merges"]
#: the operators' notices, the words to the requester, and every look at whether it can merge
_NOTICES: list = []
_TOLD: list = []
_LOOKS: list[MergeCheckInput] = []


@activity.defn(name="repair_ci")
async def mock_repair(inp: CiRepairInput) -> RunResult:
    head._REPAIRS.append(inp)
    if _HOLD_THE_PASS:
        await _HOLD_THE_PASS[0].wait()
    say = dict(_REPAIRS_SAY.pop(0) if len(_REPAIRS_SAY) > 1 else
               _REPAIRS_SAY[0] if _REPAIRS_SAY else {})
    if say.pop("dies", False):
        raise RuntimeError("the worker was restarted in the middle of the pass")
    gate._CI[0] = say.pop("ci", head.QUIET)
    return RunResult(**{"ticket_id": inp.issue, "state": JobState.PR_OPEN, "pr_url": inp.pr_url,
                        "code_changed": True, **say})


@activity.defn(name="adjust_pr")
async def mock_adjust(inp: AdjustInput) -> RunResult:
    head._ADJUSTS.append(inp)
    if _HOLD_THE_PASS:
        await _HOLD_THE_PASS[0].wait()
    return RunResult(**{"ticket_id": inp.issue, "state": JobState.PR_OPEN, "pr_url": inp.pr_url,
                        "code_changed": True, **_ADJUST_SAYS})


@activity.defn(name="merge_pr_saying_why")
async def mock_merge(inp: MergeCheckInput) -> str:
    _ASKED.append(inp)
    if _REFUSES:
        return _REFUSES.pop()
    if _LANDS[0]:
        gate._MERGED.append(inp.pr_url)
    return ""


#: the pull requests whose arming the job asked to have withdrawn, and what the forge answers
_WITHDRAWN: list[str] = []
_WITHDRAWAL_SAYS = [""]


@activity.defn(name="withdraw_the_arming")
async def mock_withdraw(inp: MergeCheckInput) -> str:
    _WITHDRAWN.append(inp.pr_url)
    return _WITHDRAWAL_SAYS[0]


@activity.defn(name="force_merge_pr")
async def mock_self_heal(inp: MergeCheckInput) -> bool:
    """The watch's own merge of a pull request the forge reads clean: it lands at once."""
    _HEALS.append(inp)
    gate._MERGED.append(inp.pr_url)
    return True


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    return RunResult(**{
        "ticket_id": inp.issue, "state": JobState.PR_OPEN, "pr_url": PR,
        "branch": "beeverforge/12", "auto_merge": head._AUTO[0],
        "validations": head._gates(("test", True)),
        "review": ReviewResult(decision="approved_with_findings", score=86, summary="read"),
        **_FIRST})


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    head._READS.append(inp)
    said = _READING[0]
    if said == "breaks":
        raise RuntimeError("the box did not start")
    review = head.READ if said != "rejects" else ReviewResult(
        decision="rejected", score=30, summary="it does the opposite", acceptance=[
            AcceptanceCheck(criterion="it works", status="passed", executed_by="test")])
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=review, auto_merge=said == "merges")


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    _TOLD.append(inp)


@activity.defn(name="notify_coordinator_say")
async def mock_notice(inp: CoordinatorSayInput) -> None:
    _NOTICES.append(inp)


@activity.defn(name="pr_mergeable_state")
async def mock_state(inp: MergeCheckInput) -> str:
    _LOOKS.append(inp)
    return gate._MSTATE[0]


_OURS = {"repair_ci", "adjust_pr", "merge_pr_saying_why", "force_merge_pr", "run_job",
         "review_pr", "tell_the_requester", "notify_coordinator_say", "pr_mergeable_state"}
MOCKS = [*(m for m in head.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_repair, mock_adjust, mock_merge, mock_self_heal, mock_run_job, mock_review,
         mock_tell, mock_notice, mock_state, mock_withdraw]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture(autouse=True)
def _ours():
    _LANDS[0], _READING[0] = True, "merges"
    _WITHDRAWAL_SAYS[0] = ""
    for kept in (_REPAIRS_SAY, _HOLD_THE_PASS, _ASKED, _REFUSES, _HEALS, _NOTICES, _TOLD, _LOOKS,
                 _WITHDRAWN):
        kept.clear()
    _ADJUST_SAYS.clear(), _FIRST.clear()


def _worker(env, mocks=None):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                  activities=mocks or MOCKS)


async def _skips(env, by: timedelta) -> None:
    """The engine's clock moved on by `by`, within real seconds. Past the job's merge the engine
    stops skipping, and a test that then waits each of its minutes for real would hang against the
    very defect it names instead of failing."""
    try:
        await asyncio.wait_for(env.sleep(by), timeout=20)
    except TimeoutError:
        raise AssertionError("the engine's clock no longer skips: the job is past the merge it "
                             f"was to wait at (merged by itself: {_HEALS or _ASKED})") from None


#: THE STEPS ARE OFF THE WATCH'S OWN BEAT. It looks every 120 seconds from the moment its gate opened,
#: and an answer sent at the very instant that timer fires is one the time-skipping engine does not
#: always get over: it started a task it never ended, once in eighteen runs, with steps of 60.
_HALF_A_MINUTE, _A_MINUTE = timedelta(seconds=31), timedelta(seconds=61)


async def _the_clock_runs(env, until, *, rounds: int = 200) -> None:
    for _ in range(rounds):
        if until():
            return
        await _skips(env, _HALF_A_MINUTE)
    raise AssertionError("the watch never got there")


async def _it_reads_clean_for(env, minutes: int = 12) -> None:
    """The forge now reads the pull request mergeable, for long enough for a self-heal to act."""
    gate._MSTATE[0] = "clean"
    for _ in range(minutes):
        await _skips(env, _A_MINUTE)


async def _gate(h) -> dict:
    return await h.query(JobWorkflow.awaiting_merge) or {}


def _the_tellings() -> list:
    """What was said on the card that is not a reading: why the merge is a person's."""
    return [s for s in head._SAID if s.review is None and s.after_a_pass]


def _notices() -> list:
    """The operators' notices that the merge is a person's (a park sends its own besides)."""
    return [n for n in _NOTICES if n.kind == "needs_action" and "the factory will not" in n.text]


def _nothing_merged_by_itself() -> bool:
    return _HEALS == [] and _ASKED == [] and gate._MERGED == []


async def _is_stale(h) -> bool:
    return bool((await h.query(JobWorkflow.verdict) or {}).get("stale"))


async def _start_with(env, **params):
    return await env.client.start_workflow(
        JobWorkflow.run,
        JobParams(**{"project": "p", "issue": "12", "promote": False, "merge_deadline_days": 3650,
                     "impediment_deadline_days": 1, **params}),
        id=f"wf-{uuid.uuid4()}", task_queue=gate.TQ)


# ── a card the machine was landing ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("reading", ["merges", "holds", "rejects", "breaks"])
async def test_a_repair_that_pushed_leaves_the_merge_to_a_person_whatever_its_reading_says(
        env, reading):
    """The case it happened in. The reading still runs, to refresh the verdict a person reads, and
    its answer arms nothing: approve, hold, reject, or a reading that could not be made."""
    gate._CI[0], head._AUTO[0], _READING[0] = gate.RED, True, reading
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: len(head._SAID) >= 2)
        await _it_reads_clean_for(env)

        assert len(head._REPAIRS) == 1 and len(head._READS) == 1
        assert _nothing_merged_by_itself(), "a head pushed after the review was merged unattended"
        assert (await _gate(h)).get("auto") is False
        # told once, by each road: the card, the operators' notice, whoever asked for it
        [told] = _the_tellings()
        assert told.after_a_pass == A_REPAIR_PASS
        assert len(_notices()) == 1
        assert "a repair pushed to it" in _notices()[0].text
        assert len(_TOLD) == 1
        # the reading's own comment never says the policy merges it, nor again whose merge it is
        assert [(s.merges, s.told) for s in head._SAID if s.review is not None] == (
            [] if reading == "breaks" else [(False, True)])
        await h.terminate("done")


async def test_a_second_pass_tells_nobody_again(env):
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.extend([{"ci": gate.RED}, {}])
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: len(head._REPAIRS) >= 2 and len(head._READS) >= 2)
        await _it_reads_clean_for(env, 6)

        assert len(_the_tellings()) == 1 and len(_notices()) == 1 and len(_TOLD) == 1
        assert _nothing_merged_by_itself()
        await h.terminate("done")


async def test_a_pass_that_pushed_nothing_leaves_the_merge_landing_and_tells_nobody(env):
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.append({"code_changed": False})
    gate._MSTATE[0] = "clean"
    async with _worker(env):
        h = await gate._start(env.client)
        done = await head._merged(h)

    assert done.state is JobState.MERGED and len(head._REPAIRS) == 1
    assert len(_HEALS) == 1, "the armed merge was dropped for a pass that pushed nothing"
    assert head._READS == [] and head._SAID == [] and _notices() == [] and _TOLD == []


async def test_a_pass_that_could_not_tell_whether_it_pushed_is_one_that_may_have(env):
    """W2. Unknown is a push: nothing merges by itself, nothing says there is a head to read, and
    the people are told."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.append({"code_changed": None})
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env)

        assert _nothing_merged_by_itself() and head._READS == []
        assert len(_the_tellings()) == 1 and len(_notices()) == 1 and len(_TOLD) == 1
        assert (await _gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_repair_the_usage_limit_stopped_with_work_kept_tells_the_people(env):
    """W1. Half of the pass is on the pull request, the checks then go green, and no reading
    follows a paused pass: the card became a person's and nobody was told."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.append({"state": JobState.PAUSED, "retry_at": "in an hour"})
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: _the_tellings())

        assert len(head._REPAIRS) == 1 and head._READS == []
        assert len(_notices()) == 1 and len(_TOLD) == 1
        await _it_reads_clean_for(env, 45)   # past the pause's own wait
        assert _nothing_merged_by_itself()
        await h.terminate("done")


async def test_a_later_pass_that_changed_nothing_does_not_show_the_old_verdict_as_current(env):
    """W5. Repair 1 is stopped with half its work pushed; repair 2 changes nothing. The first
    review's verdict is not of what is on the pull request, and stays marked out of date."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.extend([{"state": JobState.PAUSED, "retry_at": "in an hour", "ci": gate.RED},
                         {"code_changed": False}])
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: len(head._REPAIRS) >= 2, rounds=400)
        await _it_reads_clean_for(env, 6)

        verdict = await h.query(JobWorkflow.verdict) or {}
        assert verdict.get("stale"), "the first review is shown as current on an unread half"
        assert _nothing_merged_by_itself() and (await _gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_pass_that_died_leaves_nothing_landing_and_the_people_are_told(env):
    """A pass that never came back may have pushed: what the job said before it does not stand,
    and when somebody resumes the job it says whose merge it is, though this walk reports nothing
    (a box whose image is older than the rule hands back no such field)."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.append({"dies": True})
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0], gate._MSTATE[0] = head.QUIET, "clean"
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env, 8)

        assert _nothing_merged_by_itself(), "a pass died and the job went on landing the merge"
        assert [t.after_a_pass for t in _the_tellings()] == [A_REPAIR_PASS]
        assert len(_notices()) == 1 and (await _gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_job_with_review_off_reads_nothing_and_says_whose_merge_it_is(env):
    gate._CI[0], head._AUTO[0] = gate.RED, True
    async with _worker(env):
        h = await _start_with(env, review=False)
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env, 8)

        assert len(_the_tellings()) == 1 and head._READS == [] and _nothing_merged_by_itself()
        assert (await _gate(h)).get("auto") is False
        await h.terminate("done")


# ── a card a person already held ────────────────────────────────────────────────────────────────

async def test_an_adjust_on_a_card_a_person_holds_is_read_and_the_policy_merges_nothing(env):
    """The code before this merged such a card by itself when the reading allowed it. One comment,
    as before: the reading's, which says the merge stays theirs and what it did not look at."""
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        await _it_reads_clean_for(env, 6)

        [said] = head._SAID
        assert said.review is not None and said.merges is False and said.after_a_pass
        assert said.told is False, "the one comment this card gets does not say whose merge it is"
        assert _nothing_merged_by_itself() and _notices() == []
        await head._discard(h)


@pytest.mark.parametrize("no_reading", ["it could not say", "the limit stopped it",
                                        "the job runs with review off"])
async def test_a_card_a_person_holds_hears_it_at_once_when_no_reading_follows(env, no_reading):
    """The reading's comment is where such a card hears it; with none coming, it is told by the
    card and the operators' notice, and whoever asked for it, who knew it was theirs, not again."""
    gate._CI[0] = gate.RED
    _REPAIRS_SAY.append({"it could not say": {"code_changed": None},
                         "the limit stopped it": {"state": JobState.PAUSED},
                         "the job runs with review off": {}}[no_reading])
    async with _worker(env):
        h = await _start_with(env, review=no_reading != "the job runs with review off")
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env, 4)

        assert head._READS == [] and _nothing_merged_by_itself()
        assert len(_the_tellings()) == 1 and len(_notices()) == 1
        assert len(_TOLD) == 1, "whoever asked for the card was told it is theirs twice"
        await h.terminate("done")


async def test_a_card_a_person_holds_hears_it_though_its_new_head_could_not_be_read(env):
    """The reading that was to say it came to nothing: the card says why it did, and whose merge it
    is from here. A later reading says it in its own comment and tells nobody again."""
    gate._CI[0], _READING[0] = head.QUIET, "breaks"
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=2, of=head._SAID)

        [unread, told] = head._SAID
        assert "could not be read" in unread.reason and unread.review is None
        assert told.after_a_pass == A_CHANGE_ASKED_FOR and len(_notices()) == 1
        assert await _is_stale(h), "a head nothing read is shown with the old verdict as current"

        _READING[0] = "merges"
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=3, of=head._SAID)
        assert len(_the_tellings()) == 1 and len(_notices()) == 1 and _nothing_merged_by_itself()
        await head._discard(h)


async def test_a_card_told_by_its_reading_is_not_told_again(env):
    """The first pass was said in the reading's comment; the second cannot say whether it pushed."""
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        _ADJUST_SAYS.update(code_changed=None)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=2, of=head._ADJUSTS)
        await _it_reads_clean_for(env, 4)

        assert _the_tellings() == [] and _notices() == [] and _nothing_merged_by_itself()
        await head._discard(h)


async def test_a_reading_after_a_pass_lowers_the_marker_for_the_passes_that_follow(env):
    """The verdict is of the new head once it was read. A later pass that changed nothing raises
    the marker on its way in, and it comes down again: nothing has gone unread since."""
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        assert not await _is_stale(h)
        _ADJUST_SAYS.update(code_changed=False)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=2, of=head._ADJUSTS)

        assert not await _is_stale(h), "a verdict that was read of this head is shown out of date"
        await head._discard(h)


async def test_the_yes_of_whoever_asked_for_the_card_still_gives_its_merge_after_a_pass(env):
    """They ask for a change, try the preview of the new head and say "that is it": that yes is a
    PERSON'S order, of the very head they tried (`product/accept.py`), and it reaches the gate only
    while the job publishes that the look is all that holds the merge. A build of this rule stopped
    publishing it after a pass, and the yes was recorded and passed on to nobody."""
    _FIRST.update(auto_but_for_the_look=True, preview_required=True)
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        assert (await head._at_the_gate(h))["auto_but_for_the_look"] is True, "no such case"
        await head._one_more_pass(h)
        after = await head._at_the_gate(h, after=1, of=head._READS)
        assert after["auto_but_for_the_look"] is True, "their yes would be passed on to nobody"

        await answer_merge_gate(h, "merge", "", "ana")     # what `accept.merge` sends
        done = await head._merged(h)

    assert done.state is JobState.MERGED and len(_ASKED) == 1 and _HEALS == []


@pytest.mark.parametrize("first, last, flagged", [
    ("rejected", "holds", False), ("approved", "rejects", True)])
async def test_what_the_operators_read_at_the_merge_is_the_last_reading_of_the_head(
        env, first, last, flagged):
    """A change its first review rejected was mended by a pass, read again and approved; a person
    merged it, and the operators read "merged, but the review REJECTED it", of code that was no
    longer there. The other way round they read nothing at all."""
    _FIRST.update(review=ReviewResult(decision=first, score=15, summary="the first reading"))
    gate._CI[0], _READING[0] = head.QUIET, last
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)

        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)

    assert done.state is JobState.MERGED
    said = [n.text for n in _NOTICES if n.kind == "review_finding"]
    assert bool(said) is flagged, said
    assert not flagged or "it does the opposite" in said[0], said


async def test_a_merge_a_person_gave_before_a_repair_is_asked_of_them_again(env):
    """The forge accepted their Merge and waits on a check; the check goes red, the repair pushes.
    Their yes was to the head the repair replaced."""
    gate._CI[0], _LANDS[0] = head.QUIET, False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await _the_clock_runs(env, lambda: _ASKED)
        assert (await _gate(h)).get("auto") is True

        gate._CI[0] = gate.RED
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env, 6)

        assert len(head._REPAIRS) == 1
        assert [t.taken_back for t in _the_tellings()] == [["order"]], "not told it was their Merge"
        assert _HEALS == [] and len(_ASKED) == 1, "the repair landed on a yes given before it"
        assert (await head._at_the_gate(h)).get("auto") is False
        await head._discard(h)


async def _open(env, h) -> None:
    """The gate open for an answer. After a pass the watch rests before it looks again, and only
    the engine's clock ends that rest."""
    for _ in range(160):
        g = await _gate(h)
        if g.get("gate_live") and not g.get("working") and g.get("auto") is False:
            return
        await _skips(env, _HALF_A_MINUTE)
    raise AssertionError("the gate never opened for an answer")


_SECOND = {"it pushed": {}, "it could not say": {"code_changed": None},
           "the limit stopped it": {"state": JobState.PAUSED, "retry_at": "in an hour"},
           "the job runs with review off": {}, "its reading broke": {}, "it died": {"dies": True}}


@pytest.mark.parametrize("second", list(_SECOND))
async def test_a_merge_given_after_the_card_was_told_is_said_to_be_off_when_a_repair_takes_it_back(
        env, second):
    """The card is told once; somebody reads it and presses Merge; the forge takes the order and
    waits on the build; the build goes red and a second repair runs. The order no longer stood, and
    "told once a card" left them believing they had merged it."""
    review = second != "the job runs with review off"
    gate._CI[0], head._AUTO[0], _LANDS[0] = gate.RED, True, False
    _REPAIRS_SAY.extend([{}, _SECOND[second]])
    async with _worker(env):
        h = await _start_with(env, review=review)
        await _the_clock_runs(env, lambda: _the_tellings() and len(head._READS) >= int(review))
        await _open(env, h)
        assert (len(_the_tellings()), len(_notices())) == (1, 1)
        assert _the_tellings()[0].taken_back == [], "nobody had given anything yet"

        await answer_merge_gate(h, "merge", "", "ana")
        await _the_clock_runs(env, lambda: _ASKED)
        assert (await _gate(h)).get("auto") is True
        _READING[0] = "breaks" if second == "its reading broke" else "merges"
        gate._CI[0] = gate.RED
        await _the_clock_runs(env, lambda: len(head._REPAIRS) >= 2)
        gate._CI[0] = head.QUIET
        if second == "it died":
            async def parked():
                return await h.query(JobWorkflow.awaiting_action)
            await gate._until("the job parked on the pass that died", parked)
            await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _the_clock_runs(env, lambda: len(_the_tellings()) >= 2)
        await _it_reads_clean_for(env, 8)

        assert [t.taken_back for t in _the_tellings()] == [[], ["order"]]
        assert len(_notices()) == 2 and "no longer stands" in _notices()[1].text
        assert _HEALS == [] and len(_ASKED) == 1 and (await _gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_merge_the_policy_gave_is_not_said_to_be_somebodys(env):
    """A re-review a person asked for, on a card no pass had touched, and the policy merges it; the
    repair that follows takes that back like any merge of the machine's."""
    gate._CI[0], _LANDS[0] = head.QUIET, False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _the_clock_runs(env, lambda: _ASKED)
        gate._CI[0] = gate.RED
        await _the_clock_runs(env, lambda: _the_tellings())

        assert [t.taken_back for t in _the_tellings()] == [[]] and len(_notices()) == 1
        await h.terminate("done")


# ── an answer that arrives while a pass runs ────────────────────────────────────────────────────

async def _in_the_middle_of_a_pass(env, which: str):
    """A job on a card a person holds, with a pass running that waits for the test. ON EVENTS, NEVER
    ON THE CLOCK: the engine skips no time while an activity runs, so a clock moved here raced the
    pass's own start, and on a busy machine waited each of its seconds for real."""
    _HOLD_THE_PASS.append(asyncio.Event())
    gate._CI[0] = gate.RED if which == "repair" else head.QUIET
    h = await gate._start(env.client)
    if which == "adjust":
        await head._at_the_gate(h)
        await head._one_more_pass(h)

    async def running():
        return (head._REPAIRS or head._ADJUSTS) and (await _gate(h)).get("working")
    await gate._until("the pass running", running)
    return h


async def _arrives_meanwhile(h, answer: str, by: str) -> None:
    """The panel asks the gate and then signals: this one passed the first before the pass began."""
    await answer_merge_gate(h, answer, "", by)
    _HOLD_THE_PASS.pop().set()


async def _seen(what: str, check) -> None:
    async def now():
        return check()
    await gate._until(what, now)


@pytest.mark.parametrize("which", ["repair", "adjust"])
@pytest.mark.parametrize("answer", ["merge", "discard"])
async def test_an_answer_that_arrives_while_a_pass_runs_is_not_applied_and_that_is_said(
        env, which, answer):
    """It was acted on once the pass had pushed: the one road on which what an agent wrote after a
    person's yes landed on that yes."""
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, which)
        await _arrives_meanwhile(h, answer, "ben")
        await _seen("it said, and the new head read", lambda: _the_tellings() and head._READS)
        await _it_reads_clean_for(env, 8)

        assert _nothing_merged_by_itself() and gate._CLOSED == [], "an answer to another head landed"
        assert [t.taken_back for t in _the_tellings()] == [["answer"]]
        assert len(_notices()) == 1 and "no longer stands" in _notices()[0].text
        # it is gone from the job too: left there, the open gate took it for a second click and told
        # them that an answer already used was refused
        assert await h.query(JobWorkflow.gate_refused) == ""
        await _open(env, h)
        await answer_merge_gate(h, "merge", "", "ben")      # given again, to what is there now
        assert (await head._merged(h)).state is JobState.MERGED
    assert len(_ASKED) == 1


async def test_an_answer_that_arrives_while_a_pass_changes_nothing_is_applied(env):
    """What it was given to is still what is there."""
    _REPAIRS_SAY.append({"code_changed": False})
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, "repair")
        await _arrives_meanwhile(h, "merge", "ben")
        done = await head._merged(h)

    assert done.state is JobState.MERGED and len(_ASKED) == 1 and _the_tellings() == []


@pytest.mark.parametrize("forged", ["a copy of a seal already spent", "no seal at all"])
async def test_an_answer_the_panel_did_not_send_is_refused_though_a_pass_was_running(env, forged):
    """Set aside like any other, it was dropped with its seal unread: a copy was no longer refused,
    nor said to be. The people are told nothing of it: nobody had answered."""
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, "adjust")
        [spent] = [a["seal"] async for a in _answers(h)]
        answer = ["adjust", "add the two other documents and their tests", "ana", spent]
        if forged == "no seal at all":
            answer = ["merge", "", "mallory"]
        await h.signal(JobWorkflow.human_merge_gate, args=answer)
        _HOLD_THE_PASS.pop().set()

        async def refused():
            return await h.query(JobWorkflow.gate_refused)
        why = await gate._until("the answer refused", refused)
        assert ("already acted on" if "copy" in forged else "carries no seal") in why
        await _seen("the new head read", lambda: head._READS)
        assert _the_tellings() == [] and _nothing_merged_by_itself() and len(head._ADJUSTS) == 1
        await h.terminate("done")


async def test_an_answer_set_aside_is_spent_and_a_copy_of_it_lands_nothing(env):
    """Dropped unspent, its seal was good for ten minutes more: a copy taken from the history would
    have merged the very head the answer was set aside for."""
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, "repair")
        await _arrives_meanwhile(h, "merge", "ben")
        await _seen("it said, and the new head read", lambda: _the_tellings() and head._READS)
        [sent] = [a async for a in _answers(h)]
        await h.signal(JobWorkflow.human_merge_gate,
                       args=[sent["answer"], sent["instruction"], sent["by"], sent["seal"]])

        async def refused():
            return "already acted on" in await h.query(JobWorkflow.gate_refused)
        await gate._until("the copy refused", refused)
        assert _nothing_merged_by_itself()
        await h.terminate("done")


async def _answers(h):
    """The answers of the gate the job's history holds, as anybody who reads it finds them."""
    import json

    async for event in h.fetch_history_events():
        sent = event.workflow_execution_signaled_event_attributes
        if sent.signal_name == "human_merge_gate":
            yield dict(zip(("answer", "instruction", "by", "seal"),
                           [json.loads(p.data) for p in sent.input.payloads], strict=False))


async def test_an_answer_that_arrives_while_a_pass_dies_is_not_applied_after_the_resume(env):
    _REPAIRS_SAY.append({"dies": True})
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, "repair")
        await _arrives_meanwhile(h, "merge", "ben")

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = head.QUIET
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _the_clock_runs(env, lambda: _the_tellings())
        await _it_reads_clean_for(env, 8)

        assert _nothing_merged_by_itself(), "a yes to the head before the pass landed after it"
        assert [t.taken_back for t in _the_tellings()] == [["answer"]]
        await h.terminate("done")


# ── the gate is open as soon as nothing runs ────────────────────────────────────────────────────

@pytest.mark.parametrize("how", ["it was read", "its reading broke", "nothing reads it"])
@pytest.mark.parametrize("card", ["a person's", "the machine was landing it"])
async def test_an_answer_given_while_the_watch_rests_after_a_repair_is_taken(env, card, how):
    """Seen twice in a rehearsal: the repair's head was read and its comment on the card, nothing
    ran, and for the two minutes the watch rests a person was refused with "a repair pass is
    rewriting this pull request right now". THE ENGINE'S CLOCK IS NEVER MOVED HERE, so the rest
    cannot have ended: the gate is open during it, and the answer is acted on during it."""
    gate._CI[0], head._AUTO[0] = gate.RED, card != "a person's"
    _READING[0] = "breaks" if how == "its reading broke" else "merges"
    async with _worker(env):
        h = await _start_with(env, review=how != "nothing reads it")

        async def rests():
            g = await _gate(h)
            return g if head._REPAIRS and not g.get("working") and (
                how == "nothing reads it" or head._READS) else None
        g = await gate._until("the gate open while the watch rests", rests)
        assert view.gate_cannot_hear(g) == "" and g.get("auto") is False, g
        assert how != "it was read" or (g["can_review"] is True and g["adjusts_left"] == 2), g

        await answer_merge_gate(h, "merge", "", "ana")

        async def asked():
            return _ASKED
        await gate._until("their Merge reaching the forge with the clock standing", asked)
        assert (await head._merged(h)).state is JobState.MERGED
    assert len(head._REPAIRS) == 1 and len(_ASKED) == 1


async def test_the_gate_says_it_is_working_for_as_long_as_the_new_head_is_read(env):
    """The other side of it: while the reading runs there is no gate to answer."""
    async with _worker(env):
        h = await _in_the_middle_of_a_pass(env, "adjust")
        assert "rewriting this pull request" in view.gate_cannot_hear(await _gate(h))
        _HOLD_THE_PASS.pop().set()
        await head._at_the_gate(h, after=1, of=head._READS)
        assert view.gate_cannot_hear(await _gate(h)) == ""
        await head._discard(h)


async def test_a_change_the_push_door_refused_is_said_to_the_person_and_is_not_spent(env):
    """W6. Somebody armed the pull request themselves, so the pass pushed nothing: the gate opened
    again with one pass fewer and not a word."""
    gate._CI[0] = head.QUIET
    _ADJUST_SAYS.update(code_changed=False,
                        not_pushed="Ana Souza set it to merge by itself, so nothing was pushed.")
    async with _worker(env):
        h = await gate._start(env.client)
        before = (await head._at_the_gate(h)).get("adjusts_left")
        await head._one_more_pass(h)
        await _the_clock_runs(env, lambda: head._SAID)
        after = await head._at_the_gate(h, after=1, of=head._ADJUSTS)

        [said] = head._SAID
        assert "Ana Souza set it to merge by itself" in said.not_pushed and said.review is None
        assert after.get("adjusts_left") == before, "a pass that pushed nothing was spent"
        assert head._READS == [] and _the_tellings() == []
        await head._discard(h)


def _not_verified() -> ReviewResult:
    return settle(
        ReviewResult(decision="approved_with_findings", score=80, summary="read only",
                     acceptance=[AcceptanceCheck(criterion="it works", status="unknown",
                                                 evidence="nothing ran it")]),
        [ValidationResult(name="test", command="t", exit_code=0, passed=True)])


async def test_the_projects_named_check_settles_nothing_after_a_pass(env):
    """The first decision could not verify the change, which the project's named check may settle.
    After a pass it may not: the check then passes on a head nobody read."""
    _FIRST.update(review=_not_verified())
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        assert _LOOKS and all(look.may_settle for look in _LOOKS), "the case does not arise"
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        seen = len(_LOOKS)
        for _ in range(12):
            await _skips(env, _A_MINUTE)

        later = _LOOKS[seen:]
        assert later and not any(look.may_settle for look in later)
        await head._discard(h)


# ── what the walk itself reports ────────────────────────────────────────────────────────────────

async def test_a_pass_at_the_merge_is_read_once_and_the_merge_stays_a_persons(env):
    """The walk published its conflict pass unarmed and told the card. The watch reads that head,
    tells the operators and the requester, and merges nothing on a reading that would."""
    _FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE)
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h, after=1, of=head._READS)
        await _it_reads_clean_for(env, 6)

        assert len(head._READS) == 1 and _nothing_merged_by_itself()
        assert _the_tellings() == [], "the walk had told the card of its own pass"
        assert len(_notices()) == 1 and len(_TOLD) == 1
        [said] = head._SAID
        assert said.merges is False and said.after_a_pass == A_PASS_AT_THE_MERGE
        assert said.told is True, "the walk had told the card, and it reads it twice"
        await head._discard(h)


async def test_a_head_the_walk_left_unread_shows_no_verdict_as_current(env):
    """The walk's conflict pass wrote after the review, and its head could not be read. The review
    of the tree before it stays marked out of date, after a pass that changed nothing as well."""
    _FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE)
    gate._CI[0], _READING[0] = head.QUIET, "breaks"
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h, after=1, of=head._READS)
        assert await _is_stale(h)
        _ADJUST_SAYS.update(code_changed=False)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._ADJUSTS)

        assert await _is_stale(h), "the first review is shown as current on a head nothing read"
        await head._discard(h)


@pytest.mark.parametrize("mark", [A_PASS_AT_THE_MERGE, THE_PULL_REQUEST_WAS_ALREADY_OPEN])
async def test_what_the_walk_reports_is_never_landed_whatever_else_it_says(env, mark):
    """The mark wins over the result's own word that a merge was armed."""
    _FIRST.update(pushed_after_review=mark, auto_merge=True)
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await _it_reads_clean_for(env, 6)

        assert _nothing_merged_by_itself() and (await _gate(h)).get("auto") is False
        await head._discard(h)


async def test_a_refused_merge_resumed_into_the_watch_reads_and_tells_nothing_again(env):
    """The walk's mark is spent the first time: a person's Merge the forge refused comes back to
    this watch with the same result."""
    _FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE)
    gate._CI[0] = head.QUIET
    _REFUSES.append("a required review is missing")
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h, after=1, of=head._READS)
        await answer_merge_gate(h, "merge", "", "ana")

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the refused merge parked", parked)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await head._at_the_gate(h)

        assert len(_ASKED) == 1 and len(head._READS) == 1 and len(_notices()) == 1
        await head._discard(h)


async def test_a_pull_request_found_already_open_is_never_merged_by_the_policy(env):
    """P3. A resume after a park, a worker restart, a job started again: the walk hands back the
    pull request without the first decision's readings. A person's re-review used to end in the
    policy merging it on those; now the person is told once why it will not."""
    _FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        [told] = _the_tellings()
        assert told.after_a_pass == THE_PULL_REQUEST_WAS_ALREADY_OPEN and head._READS == []

        await answer_merge_gate(h, "review", "", "ana")
        await _the_clock_runs(env, lambda: head._READS)
        await head._at_the_gate(h, after=1, of=head._READS)
        await _it_reads_clean_for(env, 6)

        assert _nothing_merged_by_itself(), "the policy merged a card whose pushes it cannot know"
        assert len(_the_tellings()) == 1
        await head._discard(h)


async def test_a_person_sent_to_a_pull_request_this_job_never_read_can_have_it_read(env):
    """Seen in a rehearsal: a job resumed with its pull request open told somebody that what is on
    it may not be what was reviewed, and answered their re-review with "nothing has reviewed this
    pull request yet", about one that had been."""
    _FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN, review=None,
                  validations=[])
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        assert (await head._at_the_gate(h))["can_review"] is True, "the button is not offered"
        await answer_merge_gate(h, "review", "", "ana")
        await _the_clock_runs(env, lambda: head._READS)
        await head._at_the_gate(h, after=1, of=head._READS)

        read = head._SAID[-1]
        assert read.review is not None and read.merges is False and read.told is True
        assert _nothing_merged_by_itself() and len(_the_tellings()) == 1
        await head._discard(h)


async def test_a_pull_request_nothing_reviewed_and_no_pass_touched_is_still_refused(env):
    """There the sentence is true, and it names no verdict that stands: there is none."""
    _FIRST.update(review=None, validations=[])
    gate._CI[0] = head.QUIET
    async with _worker(env):
        h = await gate._start(env.client)
        assert (await head._at_the_gate(h))["can_review"] is False
        await answer_merge_gate(h, "review", "", "ana")
        await head._at_the_gate(h, after=1, of=head._SAID)

        [said] = head._SAID
        assert "nothing has reviewed" in said.reason and said.no_verdict is True
        assert head._READS == []
        await head._discard(h)


async def test_a_persons_merge_on_such_a_card_works_as_it_always_did(env):
    """Their Merge is asked of the forge as before, and a pull request that then reads clean and
    does not land is completed by the watch, as before: it is their order."""
    _FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
    gate._CI[0], _LANDS[0] = head.QUIET, False
    gate._MSTATE[0] = "clean"
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)

    assert done.state is JobState.MERGED
    assert [(a.pr_url, a.head) for a in _ASKED] == [(PR, "")] and len(_HEALS) == 1


# ── replay ──────────────────────────────────────────────────────────────────────────────────────

RECORDED = sorted((Path(__file__).parent / "fixtures"
                   / "merge_watch_histories_recorded_at_the_base").glob("*.json"))


@pytest.mark.parametrize("path", RECORDED, ids=[p.stem for p in RECORDED])
async def test_a_history_the_code_before_this_recorded_replays(path):
    """Recorded by the code before the rule (not by this code with the rule switched off): an armed
    card repaired and self-healed, a person's Merge then a repair, a repair the limit paused, an
    adjust the policy merged."""
    history = WorkflowHistory.from_json(path.stem, path.read_text())
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


def test_the_recorded_histories_are_there():
    assert len(RECORDED) == 4


def _patched_as(monkeypatch, answer, marker: str = A_PASS_ARMS_NOTHING):
    """The rule's marker answers `answer`, or what `answer` says of its name."""
    from temporalio import workflow as tw

    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: real(name) if not name.startswith(
        marker) else answer(name) if callable(answer) else answer)


async def _a_late_answer_is_applied(env):
    h = await _in_the_middle_of_a_pass(env, "repair")
    await _arrives_meanwhile(h, "merge", "ben")
    await head._merged(h)
    assert len(_ASKED) == 1 and len(_the_tellings()) == 0
    return h


async def _an_order_is_taken_back_in_silence(env):
    gate._CI[0], head._AUTO[0], _LANDS[0] = gate.RED, True, False
    h = await gate._start(env.client)
    await _the_clock_runs(env, lambda: _the_tellings() and head._READS)
    await _open(env, h)
    await answer_merge_gate(h, "merge", "", "ana")
    await _the_clock_runs(env, lambda: _ASKED)
    gate._CI[0] = gate.RED
    await _the_clock_runs(env, lambda: len(head._REPAIRS) >= 2)
    await _open(env, h)
    assert len(_the_tellings()) == 1
    await head._discard(h)
    return h


async def _a_re_review_is_refused(env):
    _FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN, review=None,
                  validations=[])
    h = await gate._start(env.client)
    await head._at_the_gate(h)
    await answer_merge_gate(h, "review", "", "ana")
    await head._at_the_gate(h, after=2, of=head._SAID)
    assert head._READS == []
    await head._discard(h)
    return h


@pytest.mark.parametrize("marker, what", [
    (WHAT_WAS_GIVEN_IS_TAKEN_BACK, _a_late_answer_is_applied),
    (WHAT_WAS_GIVEN_IS_TAKEN_BACK, _an_order_is_taken_back_in_silence),
    (A_HEAD_WITH_NO_VERDICT_IS_READ, _a_re_review_is_refused),
], ids=["a late answer", "an order taken back", "a re-review refused"])
async def test_a_job_that_met_it_before_these_rules_replays_as_it_ran(
        env, monkeypatch, marker, what):
    """And with the marker answered True over that history the replay fails: the rule is behind it."""
    with monkeypatch.context() as m:
        _patched_as(m, False, marker)
        async with _worker(env):
            h = await what(env)
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
    _patched_as(monkeypatch, True, marker)
    with pytest.raises(Exception) as caught:
        await Replayer(workflows=[JobWorkflow],
                       data_converter=pydantic_data_converter).replay_workflow(history)
    said = str(caught.value)
    assert "determinis" in said.lower() or "TMPRL1100" in said, said[:400]


async def test_a_job_whose_first_pass_began_before_the_rule_is_under_it_from_the_second(
        env, monkeypatch):
    """The marker is the pass's own. A job in flight replays the pass it made before as it ran, and
    an engine that remembered that one answer for every pass would leave it outside for good."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    _REPAIRS_SAY.extend([{"ci": gate.RED}, {}])
    _patched_as(monkeypatch, lambda name: not name.endswith("-1"))
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: len(head._REPAIRS) >= 2 and _the_tellings())
        await _it_reads_clean_for(env, 6)

        assert len(_the_tellings()) == 1 and _nothing_merged_by_itself()
        await h.terminate("done")


async def test_a_walk_reported_before_the_rule_replays_as_it_ran(env, monkeypatch):
    _FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
    gate._CI[0] = head.QUIET
    with monkeypatch.context() as m:
        _patched_as(m, False)
        async with _worker(env):
            h = await gate._start(env.client)
            await head._at_the_gate(h)
            assert _the_tellings() == []
            await head._discard(h)
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_history_without_the_rule_does_not_replay_with_it_forced_on(env, monkeypatch):
    """The marker is what keeps the two apart: with it answered True over a history that never
    recorded it, the replay must fail as non-deterministic, or the rule is not behind it."""
    gate._CI[0], head._AUTO[0] = gate.RED, True
    gate._MSTATE[0] = "clean"
    with monkeypatch.context() as m:
        _patched_as(m, False)
        async with _worker(env):
            h = await gate._start(env.client)
            done = await head._merged(h)
        history = await h.fetch_history()
    # as it ran before: the repair pushed, nothing read it, and the self-heal merged it
    assert done.state is JobState.MERGED and len(_HEALS) == 1 and _the_tellings() == []

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
    _patched_as(monkeypatch, True)
    with pytest.raises(Exception) as caught:
        await Replayer(workflows=[JobWorkflow],
                       data_converter=pydantic_data_converter).replay_workflow(history)
    said = str(caught.value)
    assert "determinis" in said.lower() or "TMPRL1100" in said, said[:400]


async def test_a_job_under_the_rule_replays_its_own_history(env):
    gate._CI[0], head._AUTO[0] = gate.RED, True
    async with _worker(env):
        h = await gate._start(env.client)
        await _the_clock_runs(env, lambda: len(head._SAID) >= 2)
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    history = await h.fetch_history()

    assert len(_the_tellings()) == 1 and len(_ASKED) == 1
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
