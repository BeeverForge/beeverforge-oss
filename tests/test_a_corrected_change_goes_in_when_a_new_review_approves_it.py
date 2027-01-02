"""On a project that merges by itself and takes the commit that was read (it takes the commit that was read),
a change the factory itself corrected after its review is read again, and that new review decides: if
it approves it, the commit it read goes in with no person; nothing else does.

WHY. After any pass the merge was a person's, so every red build that was repaired, every conflict
that was mended and every unmet criterion that was settled waited for somebody, hours at times, to
do what a second reading does in minutes. The rule this replaces was right about one thing: what
merged then was read by nobody. So what goes in here is named by the reading, and the forge refuses
any other commit.

PINNED HERE, on the real `JobWorkflow` in a time-skipping engine with the harness of
`test_the_watch_merges_the_commit_that_was_read`:

  * a repaired build, a pass at the merge and the Tech Lead's pass: the new review approves, its
    commit goes in, nobody is asked; it leaves something to a person: they are told once, with why;
  * EVERY WAY A COMMIT NOBODY READ COULD GO IN that was thought of, each with its test (section 2;
    the list is in the mutation plan `1303_a_corrected_change_is_read_again`);
  * a change somebody asks for in words at the gate is made by the factory too, and its review
    decides the same way; what was asked for and not made, a pass on the pull request's comments,
    and anything else a person does at the gate, makes the merge theirs;
  * a project that takes the branch is as it was, and so is a job whose pass began before the rule.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
import test_the_watch_merges_the_commit_that_was_read as watch
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import (  # noqa: F401
    _ours,
    env,
)
from test_the_watch_merges_the_commit_that_was_read import (  # noqa: F401
    GREEN,
    PUSHED,
    READ,
    THEIRS,
    _a_green_card_the_factory_merges,
    _commits,
    _looks_go_on,
    _note,
    _notices,
    _only_by_its_commit,
    _when,
)

from beeverforge.contracts import AcceptanceCheck, JobState, ReviewResult, RunResult
from beeverforge.contracts.run import (
    A_PASS_AT_THE_MERGE,
    A_REPAIR_PASS,
    PUSHED_SINCE_IT_WAS_READ,
    THE_NEW_REVIEW_LEFT_IT,
    THE_PULL_REQUEST_WAS_ALREADY_OPEN,
    DeliveredDocument,
    LeftToAPerson,
    NamedTest,
    PassAccount,
)
from beeverforge.contracts.tech_lead import ITSELF
from beeverforge.review import left as what_is_left
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    REVIEW_THREAD,
    THE_HEAD_MOVED,
    FiledDocuments,
    FileDocumentsInput,
    MergeCheckInput,
    ReviewPassInput,
    RunJobInput,
    WhoseCommitsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.voice import NARRATION

pytestmark = pytest.mark.owns_its_engine

AGAIN = "d" * 40
A_TEST = LeftToAPerson(why="pass-tests", what=["tests/test_rates.py"])
#: what each new review of a corrected change hands back, in turn (the last one repeats), and the
#: events a test holds one open with
_ANSWERS: list[dict] = []
_HOLD: list[asyncio.Event] = []
_BEGAN: list[ReviewPassInput] = []


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    head._READS.append(inp)
    _BEGAN.append(inp)
    if _HOLD:
        await _HOLD[0].wait()
    say = dict(_ANSWERS.pop(0) if len(_ANSWERS) > 1 else _ANSWERS[0])
    if say.pop("breaks", False):
        raise RuntimeError("the worker was restarted in the middle of the reading")
    merges = say.get("left_to_a_person", []) == []
    return RunResult(**{"ticket_id": inp.issue, "state": JobState.PR_OPEN, "pr_url": inp.pr_url,
                        "code_changed": False, "review": head.READ, "read_commit": PUSHED,
                        "auto_merge": merges, "left_to_a_person": [], **say})


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    """The commit that went in, once one did; before that, the one a test says the forge shows."""
    watch._LOOKED.append(inp)
    return _commits()[-1] if gate._MERGED and _commits() else watch._AT[0]


#: Whether the commits after the one first read are the factory's (#1303, F2), as a test says:
#: the head it answers for (#1303 sixth reading, G1 — a string, truthy), `False`, or `None`
#: ("could not be told", the same as `False`). Defaults to the one the new review reads (PUSHED),
#: so the two mocks agree on which commit this walk is about. What the job asked is kept beside it.
_WHOSE: list[str | bool | None] = [PUSHED]
_WHOSE_ASKED: list[WhoseCommitsInput] = []


@activity.defn(name="only_the_factorys")
async def mock_whose(inp: WhoseCommitsInput) -> str | bool | None:
    _WHOSE_ASKED.append(inp)
    if _WHOSE[0] == "raises":
        raise RuntimeError("the forge could not be reached")
    return _WHOSE[0]


#: What was filed into the context repository (#1303, F1): a cut pass's document never lost.
_FILINGS: list[FileDocumentsInput] = []


@activity.defn(name="file_documents")
async def mock_filed(inp: FileDocumentsInput) -> FiledDocuments:
    _FILINGS.append(inp)
    return FiledDocuments(ok=True, repo="acme/shop-context", commit="c0ffee" * 6 + "c0ff",
                          paths=[d.path for d in inp.documents],
                          links=[f"/documents/{d.path}" for d in inp.documents])


MOCKS = [*(m for m in watch.MOCKS if getattr(m, "__temporal_activity_definition").name
           not in ("review_pr", "the_commit_it_is_at")), mock_review, mock_at, mock_whose,
         mock_filed]


@pytest.fixture(autouse=True)
def _a_red_build_the_factory_repairs(_a_green_card_the_factory_merges):
    _ANSWERS[:] = [{}]
    _HOLD.clear(), _BEGAN.clear()
    _WHOSE[:] = [PUSHED]
    _WHOSE_ASKED.clear()
    _FILINGS.clear()
    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({"ci": GREEN})


def _worker(env: WorkflowEnvironment, mocks=None, **kw):
    return after._worker(env, mocks or MOCKS, **kw)


def _tellings() -> list:
    """What was said on the card that is not a reading."""
    return after._the_tellings()


def _readings() -> list:
    return [s for s in head._SAID if s.review is not None]


def _words(key: str, language: str, **kw) -> str:
    return NARRATION[key][language].format(**kw)


class _Reads:
    """True once the heads read are `times`."""

    def __init__(self, times: int) -> None:
        self.times = times

    def __bool__(self) -> bool:
        return len(head._READS) >= self.times


async def _begins(what: str, of) -> None:
    """In real time: the engine's clock does not skip while a step of the job is running."""
    async def begun():
        return bool(of)
    await gate._until(what, begun)


LANGUAGES = pytest.mark.parametrize("language", ["en", "pt-BR"])


# ── 1. the factory corrected it, and a new review decides ───────────────────────────────────────

async def test_a_repaired_build_goes_in_at_the_commit_the_new_review_approved_and_nobody_is_asked(
        env):
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))

    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()
    [read] = head._READS
    assert read.first == READ, "the new review was not told what the change was first read at"
    assert read.decided_from.get("defers_at") != [], "a review that decides may defer (#965)"
    [said] = head._SAID
    assert (said.merges, said.left, said.commit, said.sent_back) == (True, [], PUSHED, False)
    assert _notices() == [] and after._TOLD == [], "somebody was asked for a merge that was not theirs"


async def test_a_pass_the_walk_made_at_the_merge_is_read_and_goes_in_the_same_way(env):
    """A conflict with the base, mended by the walk that opens the pull request."""
    gate._CI[0], head._AUTO[0] = GREEN, False
    after._FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE, a_reading_decides=True)
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()
    assert [r.first for r in head._READS] == [READ]
    assert _notices() == [] and after._TOLD == [] and _tellings() == []


async def test_a_correction_that_ends_at_a_persons_merge_is_told_to_who_asked_even_if_it_was_theirs(
        env):
    """They were told "ready for you" when the pull request opened, the factory then changed it
    under them, and the new review left it to them: they hear it then, once."""
    head._AUTO[0] = False
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    async with _worker(env):
        await after._start_with(env)
        await _when(env, lambda: _notices() and len(after._TOLD) >= 2)
        await _looks_go_on(env)
        # "ready for you" at the opening, and once more when the correction ended at their merge
        assert len(after._TOLD) == 2 and len(_notices()) == 1


@LANGUAGES
async def test_what_the_new_review_leaves_to_a_person_is_said_once_with_why_and_waits(
        env, language):
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)

        assert _commits() == [] and _only_by_its_commit() and gate._MERGED == []
        [said] = head._SAID
        assert (said.merges, said.left, said.commit) == (False, [A_TEST], PUSHED)
        # the operators' line and whoever asked for the card, once each
        assert _notices() == [JobWorkflow._the_operators_line(
            after.JobParams(project="p", issue="12", language=language), after.PR,
            THE_NEW_REVIEW_LEFT_IT, False)]
        assert len(after._TOLD) == 1
        # …and the gate goes on saying who decides and why, at every look
        why = what_is_left.said([A_TEST], language)
        assert "tests/test_rates.py" in why
        assert _words("gate.corrected.yours", language, why=why) in await _note(h)
        assert (await after._gate(h)).get("auto") is False

        # their Merge is of the commit that was read
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [PUSHED]


async def test_a_pass_at_the_merge_the_new_review_leaves_to_a_person_is_told_to_each_once(env):
    gate._CI[0], head._AUTO[0] = GREEN, False
    after._FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE, a_reading_decides=True)
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)
        assert _commits() == [] and len(_notices()) == 1 and len(after._TOLD) == 1
        assert _tellings() == [], "the walk and the review had told the card already"
        await h.terminate("done")


async def test_what_a_repair_left_unmet_is_sent_back_before_anybody_is_told(env):
    """The new review of the repair finds a criterion not met: the Tech Lead's pass is next, and its
    own review approves what it left."""
    unmet = ReviewResult(decision="rejected", score=40, summary="no", acceptance=[AcceptanceCheck(
        criterion="1. the rate is rounded", status="failed", evidence="rates.py:3 truncates it")])
    _ANSWERS[:] = [{"review": unmet, "left_to_a_person": [LeftToAPerson(why="not-met")]},
                   {"read_commit": AGAIN}]
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [AGAIN]
    assert [a.by for a in head._ADJUSTS] == [wf.THE_TECH_LEAD]
    assert "rates.py:3 truncates it" in head._ADJUSTS[0].instruction
    assert [(s.sent_back, s.merges) for s in _readings()] == [(True, False), (False, True)]
    assert _notices() == [] and after._TOLD == [] and _tellings() == []


@LANGUAGES
@pytest.mark.parametrize("pushed", [False, None], ids=["changed nothing", "cannot say"])
async def test_what_the_tech_leads_pass_could_not_settle_is_told_to_each_with_why(
        env, language, pushed):
    """The pass is not paid for twice, and those who were not told while it was sent back hear it
    now."""
    unmet = ReviewResult(decision="rejected", score=40, summary="no", acceptance=[AcceptanceCheck(
        criterion="1. the rate is rounded", status="failed", evidence="rates.py:3 truncates it")])
    left = [LeftToAPerson(why="not-met", what=["1"])]
    _ANSWERS[:] = [{"review": unmet, "left_to_a_person": left}]
    after._ADJUST_SAYS.update(code_changed=pushed)
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)
        assert len(head._ADJUSTS) == 1 and _commits() == []
        assert len(_notices()) == 1 and len(after._TOLD) == 1
        assert _words("gate.corrected.yours", language,
                      why=what_is_left.said(left, language)) in await _note(h)
        await h.terminate("done")


@pytest.mark.parametrize("pushed", [False, None], ids=["changed nothing", "cannot say"])
async def test_a_correction_that_follows_an_unsettled_pass_decides_and_tells_nobody(
        env, pushed):
    """#1303, rehearsal merge-3, card #230 (424be83, correcting an earlier, wrong brief on card
    #214): the FIRST review found a criterion not met and the Tech Lead's own pass did not
    settle it — but ADR-0003 holds the telling, not the merge: "nobody is told before the new
    review has read", and a correction's new review that approves decides (the 2026-12-19
    amendment). A build unrelated to that criterion went red within the second the pass ended
    (measured on 424be83), the factory repaired it on its own, and the fresh review of the
    repair approved with nothing left: that reading decides, the change goes in with nobody, and
    whoever asked for the card is never told the merge was theirs — it never came to that."""
    gate._CI[0] = GREEN                 # clean while the first pass runs: no repair precedes it
    unmet = ReviewResult(decision="rejected", score=40, summary="no", acceptance=[AcceptanceCheck(
        criterion="1. the rate is rounded", status="failed", evidence="rates.py:3 truncates it")])
    left = [LeftToAPerson(why="not-met", what=["1"])]
    after._FIRST.update(review=unmet, left_to_a_person=left, auto_merge=False)
    after._ADJUST_SAYS.update(code_changed=pushed)
    _ANSWERS[:] = [{"read_commit": AGAIN}]          # the later repair's own review: approves
    after._HOLD_THE_PASS.append(asyncio.Event())    # held until the test sets up what follows

    async with _worker(env):
        h = await gate._start(env.client)

        async def running():
            return head._ADJUSTS and (await after._gate(h)).get("working")
        await gate._until("the Tech Lead's pass running", running)
        assert after._TOLD == [], "told before the pass even ended"

        # A BUILD UNRELATED TO CRITERION 1 GOES RED, within the second this pass ends (#230):
        # set and queued before the pass is let go, so no real gap lets the watch's own next
        # look find it clean in between.
        gate._CI[0] = gate.RED
        after._REPAIRS_SAY.append({"ci": GREEN})
        after._HOLD_THE_PASS.pop().set()
        await head._merged(h)

        assert _commits() == [AGAIN], (
            "a correction's new review approved it with nothing left, and it did not merge")
        assert after._TOLD == [], (
            "it merged with nobody, and the requester was told anyway")


@LANGUAGES
async def test_while_it_is_read_the_gate_says_what_happens_next_and_takes_no_answer(env, language):
    _HOLD.append(asyncio.Event())
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _begins("the new review", _BEGAN)
        seen = await after._gate(h)
        assert seen["working"] is True and seen["note"] == NARRATION[
            "gate.corrected.reading"][language]
        assert _notices() == [] and _tellings() == [], "people were told before the review had read"
        _HOLD[0].set()
        await head._merged(h)


async def test_a_second_correction_is_read_again_and_measured_from_the_first_reading(env):
    """The build is red again: the commit the first new review approved is not the one that goes in,
    and what both passes wrote is measured from the commit first read."""
    after._REPAIRS_SAY[:] = [{"ci": gate.RED}, {"ci": GREEN}]
    _ANSWERS[:] = [{"read_commit": PUSHED}, {"read_commit": AGAIN}]
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [AGAIN]
    assert [r.first for r in head._READS] == [READ, READ]
    assert after._TOLD == [] and _notices() == []


async def test_a_second_correction_can_clear_what_the_first_one_was_held_for(env):
    """A person was told, did nothing, and the next correction's review approves it: it goes in, and
    the card says so."""
    after._REPAIRS_SAY[:] = [{"ci": gate.RED}, {"ci": GREEN}]
    _ANSWERS[:] = [{"left_to_a_person": [LeftToAPerson(why="not-approved")]},
                   {"read_commit": AGAIN}]
    async with _worker(env):
        await head._merged(await gate._start(env.client))
    assert _commits() == [AGAIN]
    assert [s.merges for s in _readings()] == [False, True]


async def test_what_the_tech_leads_hand_wrote_on_a_corrected_change_is_a_persons_whatever_is_read(
        env):
    """The session's own hand is no correction of the factory's, though one was made before it: the
    review reads what it pushed, and its yes is said to the person."""
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}, {"read_commit": AGAIN}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: _notices() and after._TOLD)
        await _looks_go_on(env)
        await h.signal(JobWorkflow.a_hand_is_on_the_change, PUSHED)

        async def may_push():
            return await h.query(JobWorkflow.the_hand_may_push, PUSHED)
        await gate._until("the job letting the hand push", may_push)
        watch._AT[0] = AGAIN
        await h.signal(JobWorkflow.the_hand_is_off, args=[PUSHED, True])
        await _begins("the hand's push being read", _Reads(2))
        await _looks_go_on(env)

        assert len(head._READS) == 2 and head._READS[1].first == "", "it was read as a correction"
        assert _commits() == [] and gate._MERGED == [], "what the hand wrote went in by itself"
        assert (await after._gate(h)).get("auto") is False
        # …and it stays the person's: their Merge is of what was read last
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [AGAIN]


async def test_a_hand_that_wrote_nothing_leaves_the_next_correction_to_its_review(env):
    gate._CI[0], head._AUTO[0] = head.QUIET, False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await h.signal(JobWorkflow.a_hand_is_on_the_change, watch._AT[0])
        await h.signal(JobWorkflow.the_hand_is_off, args=[watch._AT[0], False])
        await head._at_the_gate(h)
        assert head._READS == [], "nothing was written and it was read"
        gate._CI[0] = gate.RED
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()


async def test_a_hand_that_tried_and_left_the_same_commit_is_read_again(env):
    """Its own word that it wrote nothing is what lets the commit stand without a new reading: a
    hand that tried may have pushed, and the forge may show it late."""
    gate._CI[0], head._AUTO[0] = head.QUIET, False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await h.signal(JobWorkflow.a_hand_is_on_the_change, watch._AT[0])
        await h.signal(JobWorkflow.the_hand_is_off, args=[watch._AT[0], True])
        await _when(env, lambda: head._READS)
        await h.terminate("done")
    assert len(head._READS) >= 1


# ── 2. every way a commit nobody read could go in ───────────────────────────────────────────────

async def test_a_push_after_the_reading_is_refused_and_the_merge_is_a_persons(env):
    watch._ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await gate._start(env.client)
        _ANSWERS[:] = [{}, {"read_commit": THEIRS}]
        await _when(env, _tellings)
        await _when(env, lambda: len(head._READS) == 2)
        await _looks_go_on(env)
        assert _commits() == [PUSHED], "what was pushed after the reading was asked for"
        assert [t.after_a_pass for t in _tellings()] == [PUSHED_SINCE_IT_WAS_READ]
        # it is read for them, and that reading, whatever it answers, merges nothing
        assert [r.first for r in head._READS] == [READ, ""]
        assert (await after._gate(h)).get("auto") is False
        await h.terminate("done")


async def test_with_no_review_their_merge_after_a_push_is_of_what_the_forge_shows_them(env):
    """Nothing reads the new head, and the commit read before it would be refused each time."""
    gate._CI[0], watch._AT[0] = GREEN, THEIRS
    watch._ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await after._start_with(env, review=False)
        await _when(env, _tellings)
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [READ, THEIRS] and head._READS == []


async def test_a_correction_made_after_somebody_elses_push_decides_nothing(env):
    watch._ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _tellings)
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._REPAIRS) == 2 and len(head._READS) == 3)
        await _looks_go_on(env)
        assert _commits() == [PUSHED] and [r.first for r in head._READS] == [READ, "", ""]
        await h.terminate("done")


async def test_a_pass_while_a_merge_is_in_flight_ends_with_the_commit_its_own_review_read(env):
    """The forge took the request for the first commit and has not landed it; the build goes red and
    a repair pushes. Only what its review reads is asked for after that."""
    gate._CI[0] = GREEN
    watch._LANDS[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(watch._REQUESTS) == 1)
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._READS) == 1)
        watch._LANDS[0] = True
        await head._merged(h)
    assert _commits()[0] == READ and _commits()[-1] == PUSHED
    assert set(_commits()) == {READ, PUSHED}
    assert READ not in _commits()[_commits().index(PUSHED):], "the commit before was asked for again"


@pytest.mark.parametrize("named", ["", None], ids=["an empty name", "no name at all"])
async def test_a_reading_that_names_no_commit_merges_nothing(env, named):
    _ANSWERS[:] = [{"read_commit": named}]
    watch._AT[0] = THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _readings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "a commit no reading named went in"
        assert [s.merges for s in _readings()] == [False] and len(_notices()) == 1
        await h.terminate("done")


async def test_a_reading_of_another_commit_is_refused_by_the_forge(env):
    """The checkout it read was not at the pull request's head."""
    _ANSWERS[:] = [{"read_commit": THEIRS}]
    watch._ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _tellings)
        assert _commits() == [THEIRS] and gate._MERGED == []
        await h.terminate("done")


@pytest.mark.parametrize("answers", [
    [{"review": None, "auto_merge": False, "note": "nothing was re-reviewed"}],
    [{"breaks": True}],
    [{"review": ReviewResult(decision="rejected", score=0, did_not_complete=True),
      "left_to_a_person": [LeftToAPerson(why="review-unread")]}],
], ids=["no verdict", "it broke", "a review that judged nothing"])
async def test_a_reading_with_no_verdict_merges_nothing_and_they_are_told(env, answers):
    _ANSWERS[:] = answers
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: after._TOLD)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        assert len(_notices()) == 1 and len(after._TOLD) == 1
        await h.terminate("done")


async def test_a_reading_that_does_not_say_it_looked_at_everything_merges_nothing(env):
    """An older worker or box approves, and does not know what it was to look at."""
    _ANSWERS[:] = [{"left_to_a_person": None, "auto_merge": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _readings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        assert [x.why for x in _readings()[0].left] == ["part"]
        await h.terminate("done")


async def test_a_pass_that_died_is_a_correction_and_its_reading_decides_when_the_job_comes_back(
        env):
    """The worker was restarted in the middle of the repair, which may have pushed: the job finds
    its pull request open, and — nobody but the factory having touched it meanwhile — the reading
    after it is the whole one, from the commit first read (ADR-0003, "One exception,
    2026-12-20")."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await head._merged(h)
    assert _commits() == [PUSHED], "a reading that approved the whole change did not merge it"
    assert [s.first for s in head._READS] == [READ], "the reading was not of the whole change"
    assert _tellings() == [], "somebody was told that a merge is theirs"
    [asked] = _WHOSE_ASKED
    assert (asked.first_read, asked.known) == (READ, []), "the wrong commits were asked about"


_WALKS: list[RunJobInput] = []


@activity.defn(name="run_job")
async def mock_walk(inp: RunJobInput) -> RunResult:
    _WALKS.append(inp)
    return await after.mock_run_job(inp)


async def test_the_job_says_to_its_walk_that_a_pass_of_its_own_is_out(env):
    """Seen live three times: the walk that finds the pull request open hands the card back as a
    person's, and its door tells whoever asked for it, before the job can say anything. So the job
    says it has a pass out (`test_a_request_found_open_while_a_pass_is_out_calls_nobody_yet`)."""
    _WALKS.clear()
    after._REPAIRS_SAY[:] = [{"dies": True}]
    mocks = [*(m for m in MOCKS if getattr(m, "__temporal_activity_definition").name != "run_job"),
             mock_walk]
    async with _worker(env, mocks):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await head._merged(h)
    assert [w.a_pass_is_out for w in _WALKS] == [False, True]


async def test_a_cut_passes_reading_is_not_told_generically_once_it_settles(env):
    """#1303, rehearsal merge-10b, card #222, delta reading 2 (424be831d, J1/J2): the worker
    restarted mid-repair; on resume the cut is read whole (ADR-0003), and that reading leaves it
    to a person — whoever asked for the card hears it, but only ONCE, and only AFTER that reading
    came back: the generic "ready for you" that the watch says on every other path into a human
    gate must not fire while the reading is still the only word on it (ADR-0003: nobody is told
    before the new review has READ). The found-open road owes this telling itself; it is not the
    generic fallthrough's to make, and not nobody's either."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        _ANSWERS[:] = [{"left_to_a_person": [LeftToAPerson(why="not-approved")]}]
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, lambda: after._TOLD)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "it merged what a person was left to decide"
        assert len(after._TOLD) == 1, (
            f"told {len(after._TOLD)} times instead of once, after the reading settled it: "
            f"{after._TOLD}")
        await h.terminate("done")


async def test_a_cut_settled_by_somebody_else_tells_the_requester_once_by_its_own_road(env):
    """#1303, delta reading 2 (424be831d, J1): the branch turns out to be somebody else's, so the
    cut settles as a person's at once, with no reading to wait for — the found-open road still
    owes the requester its own telling, exactly once, since nothing else did."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    _WHOSE[:] = [False]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, lambda: after._TOLD)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "it merged what it could not answer for"
        assert len(after._TOLD) == 1, (
            f"told {len(after._TOLD)} times instead of once: {after._TOLD}")
        await h.terminate("done")


async def test_a_completed_repairs_own_push_is_known_without_asking_the_forge_about_it(env):
    """A repair that pushed and said what it pushed is never asked about again (#1303, F2, tier
    one): a restart that cuts a LATER pass hands `only_the_factorys` the head the earlier one
    already recorded, from `JobWorkflow._pushed_heads`."""
    first_head = "f" * 40
    after._REPAIRS_SAY[:] = [
        {"ci": gate.RED, "agent_passes": [
            PassAccount(kind="setup repair", words="prepared the workspace", head=""),
            PassAccount(kind="CI repair", words="fixed it", head=first_head)]},
        {"dies": True},
    ]
    # THE FIRST READING IS OF THE FIRST REPAIR'S OWN CORRECTION (still red, so it is read again
    # before the second attempt even starts); the second is of what the cut pass's resume reads.
    _ANSWERS[:] = [{"read_commit": first_head}, {}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(head._REPAIRS) == 2)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await head._merged(h)
    [asked] = _WHOSE_ASKED
    assert first_head in asked.known and "" not in asked.known


async def test_a_pass_that_died_stays_a_persons_when_somebody_else_touched_the_branch(env):
    """The same restart, but the forge says a commit after the one first read is not the
    factory's: the factory answers only for what it did itself (ADR-0003), and the merge is a
    person's, exactly as it was before this rule existed."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    _WHOSE[:] = [False]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "it merged what it could not answer for"
        assert head._READS == [], "a change nobody but the factory may answer for was read again"
        await h.terminate("done")


async def test_a_pass_that_died_cannot_tell_whose_the_commits_are_and_stays_a_persons(env):
    """The forge could not say (`only_the_factorys` answers `None`): unknown is a person's, the
    same rule an unreadable branch always got."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    _WHOSE[:] = [None]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        await h.terminate("done")


async def test_only_the_factorys_failing_every_attempt_is_a_persons_not_a_crash(env):
    """A call that fails on every attempt is "can't tell" too (#1303, delta reading): the job
    ends with a person at the merge, never on hold with "errored after retries"."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    _WHOSE[:] = ["raises"]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        await h.terminate("done")


async def test_a_pass_that_died_is_handed_what_the_first_decision_named(env):
    """The walk that finds the pull request open knows no test named for a criterion and no
    document the card also delivers — so the correction's reading is handed what the pass began
    from, and a card that also delivers a document never loses it (fifth reading, F1)."""
    doc = DeliveredDocument(path="docs/rates.md", text="how rates are rounded")
    named = [NamedTest(criterion=1, test="tests/test_rates.py::test_rounds", found=True,
                       collected=True)]
    plan = {"proofs": ["gate:e2e"], "criteria": ["a rate is rounded"],
            "gates": ["test: true", "e2e: npx playwright test"]}
    after._FIRST.update(documents=[doc], delivers="both", named_tests=named, **plan)
    after._REPAIRS_SAY[:] = [{"dies": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        # THE SECOND WALK KNOWS NONE OF THIS ITSELF, as `_already_delivered` never does either
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN,
                            documents=[], delivers="", named_tests=None, proofs=[], criteria=[],
                            gates=None)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        done = await head._merged(h)
    assert {f: getattr(done, f) for f in plan} == plan, "the plan, and the gates it is read over"
    [read] = head._READS
    assert read.decided_from["named_tests"] == [n.model_dump(mode="json") for n in named]
    assert read.decided_from["delivers"] == "both"
    assert _commits() == [PUSHED]
    # …AND THE DOCUMENT IS FILED, not dropped when the second walk came back without it
    [filed] = _FILINGS
    assert [d.path for d in filed.documents] == [doc.path]


async def test_a_pass_that_died_on_a_project_that_takes_the_branch_still_leaves_it_to_a_person(
        env):
    """The exception is of a project that takes the commit that was read (ADR-0003's amendment of
    the 19th still holds it): one that takes the branch names no commit for a reading to measure
    from, and a restart that cuts a pass there is a person's exactly as it was."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit=None, pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        assert head._READS == [], "a project that takes the branch had its pass read again"
        assert _WHOSE_ASKED == [], "whose the commits are was asked of a project that takes the branch"
        await h.terminate("done")


async def test_a_push_after_the_forge_was_asked_whose_the_commits_are_is_still_a_persons(env):
    """#1303 sixth reading, G1(a): `only_the_factorys` answers once, for the head it saw at that
    moment — nothing compares it with what the new review actually reads. Somebody pushes between
    the two: the reading reads their commit, not the one answered for, and the merge is a
    person's, told once, rather than going in on a yes that was never about it."""
    after._REPAIRS_SAY[:] = [{"dies": True}]
    _WHOSE[:] = [PUSHED]      # the branch as the forge showed it when the question was asked
    _ANSWERS[:] = [{"read_commit": THEIRS}]   # …and this is what the reading checks out instead
    watch._AT[0] = THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: head._REPAIRS)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked on the pass that died", parked)
        gate._CI[0] = GREEN
        after._FIRST.update(read_commit="", pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN)
        head._AUTO[0] = False
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _when(env, _notices)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "a push the forge never answered for merged"
        await h.terminate("done")


async def test_a_push_after_an_ordinary_repair_and_before_the_reading_is_still_a_persons(env):
    """#1303 sixth reading, G1(b): the SAME gap on a project that takes the commit read, with no
    restart at all — an ordinary repair pushes B, somebody pushes C, and the reading that follows
    checks out C. `_pushed_heads` (tier one, #1303 F2) already has B from the repair's own report;
    C is not in it, so this is caught as pushed-since, exactly as a cut pass's push is."""
    after._REPAIRS_SAY[:] = [{"ci": GREEN, "agent_passes": [
        PassAccount(kind="CI repair", words="fixed it", head=PUSHED)]}]
    _ANSWERS[:] = [{"read_commit": THEIRS}]
    watch._AT[0] = THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _notices)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "a push the repair never made merged"
        await h.terminate("done")


async def test_the_job_restarted_at_every_step_ends_at_the_same_commit(env):
    """No state of the job lives outside its history: a worker that keeps nothing replays every step
    of it, the readings and the answer about the merge included."""
    watch._ANSWERS.append("the forge is busy")
    after._REPAIRS_SAY[:] = [{"ci": gate.RED}, {"ci": GREEN}]
    _ANSWERS[:] = [{"read_commit": PUSHED}, {"read_commit": AGAIN}]
    from temporalio.worker import Worker

    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS,
                      max_cached_workflows=0):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [AGAIN, AGAIN]


async def test_a_push_by_the_factory_to_bring_the_branch_up_to_date_is_not_merged_on_the_old_word(
        env):
    """The forge calls it behind, and the watch's own update makes a commit nobody read."""
    gate._CI[0], gate._MSTATE[0] = GREEN, "behind"
    watch._ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: gate._UPDATES)
        gate._MSTATE[0] = "clean"
        await _when(env, _tellings)
        assert _commits() == [READ] and gate._MERGED == []
        assert [t.after_a_pass for t in _tellings()] == [PUSHED_SINCE_IT_WAS_READ]
        await h.terminate("done")


async def test_a_branch_a_person_forces_in_is_the_commit_they_ordered(env):
    """The park of a branch that keeps falling behind offers "merge it now", past the policies: it
    named no commit, so a push after their word went in on it."""
    gate._CI[0], gate._MSTATE[0], watch._AT[0] = GREEN, "behind", THEIRS
    async with _worker(env):
        h = await gate._start(env.client)

        async def asked():
            await after._skips(env, after._A_MINUTE)
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the park of a branch that keeps falling behind", asked)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", "merge"])
        await head._merged(h)
    assert [m.head for m in after._HEALS] == [THEIRS]


async def test_a_commit_the_forge_cannot_name_is_not_forced_in(env):
    gate._CI[0], gate._MSTATE[0], watch._AT[0] = GREEN, "behind", ""
    async with _worker(env):
        h = await gate._start(env.client)

        async def asked():
            await after._skips(env, after._A_MINUTE)
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the park of a branch that keeps falling behind", asked)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", "merge"])
        await _when(env, lambda: watch._LOOKED)
        await _looks_go_on(env, 3)
        assert after._HEALS == []
        await h.terminate("done")


async def test_a_reading_that_rejects_what_was_pushed_ends_the_merge_decided_before(env):
    """The factory was landing the commit first read. Somebody pushed, and a person asked for a fresh
    review, which did not approve it: the job kept the earlier decision and the new commit."""
    gate._CI[0], gate._MSTATE[0] = watch.RUNNING, "blocked"
    _ANSWERS[:] = [{"read_commit": THEIRS, "auto_merge": False, "left_to_a_person": None,
                    "review": ReviewResult(decision="rejected", score=20, summary="no")}]
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, _readings)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == [], "a commit its only review rejected went in"
        assert (await after._gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_merge_a_person_ordered_stands_when_a_review_of_the_same_commit_holds(env):
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = watch.RUNNING, "blocked", False
    _ANSWERS[:] = [{"read_commit": READ, "auto_merge": False, "left_to_a_person": None}]
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")

        async def ordered():
            return (await after._gate(h)).get("auto")
        await gate._until("their merge taken", ordered)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, _readings)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await head._merged(h)
    assert _commits() == [READ]


async def test_after_a_correction_went_to_the_factory_a_review_somebody_asks_for_merges_nothing(env):
    """It looks at the diff alone, and what is there now may be somebody's push."""
    gate._MSTATE[0] = "blocked"
    after._REPAIRS_SAY[:] = [{"ci": watch.RUNNING}]
    _ANSWERS[:] = [{}, {"read_commit": THEIRS, "left_to_a_person": None, "auto_merge": True}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: [s.merges for s in _readings()] == [True])
        await _looks_go_on(env, 4)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, lambda: len(_readings()) == 2)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _looks_go_on(env)
        assert [s.merges for s in _readings()] == [True, False] and _commits() == []
        await h.terminate("done")


async def test_a_review_somebody_asks_for_that_reads_nothing_leaves_the_factorys_merge_standing(env):
    """The commit the new review approved is still the one that goes in, and nobody is told that the
    merge is theirs."""
    gate._MSTATE[0] = "blocked"
    after._REPAIRS_SAY[:] = [{"ci": watch.RUNNING}]
    _ANSWERS[:] = [{}, {"review": None, "auto_merge": False, "note": "nothing was re-reviewed"}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: [s.merges for s in _readings()] == [True])
        await _looks_go_on(env, 4)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, lambda: len(head._SAID) == 2)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await head._merged(h)
    assert _commits() == [PUSHED] and _tellings() == [] and _notices() == []


async def test_an_answer_given_while_the_review_reads_is_acted_on_before_anything_merges(env):
    _HOLD.append(asyncio.Event())
    async with _worker(env):
        h = await gate._start(env.client)
        await _begins("the new review", _BEGAN)
        await answer_merge_gate(h, "discard", "", "ana")
        _HOLD[0].set()
        await head._merged(h)
    assert gate._CLOSED == [after.PR] and _commits() == [] and gate._MERGED == []


async def test_a_merge_given_while_the_review_reads_is_of_the_commit_it_read(env):
    """…whatever it leaves to a person: they said yes to what the correction had left."""
    _HOLD.append(asyncio.Event())
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    watch._AT[0] = THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await _begins("the new review", _BEGAN)
        await answer_merge_gate(h, "merge", "", "ana")
        _HOLD[0].set()
        await head._merged(h)
    assert _commits() == [PUSHED]


async def test_a_merge_somebody_armed_on_the_forge_stops_the_pass_at_the_push(env):
    """The push door lets nothing into it (`JobRunner._publish`), so there is nothing new to read;
    what the job says is that it waits."""
    after._REPAIRS_SAY[:] = [{"state": JobState.ON_HOLD, "code_changed": False,
                              "merge_refused": True, "not_pushed": "a merge is armed on it"}]
    async with _worker(env):
        h = await gate._start(env.client)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the job parked", parked)
        assert head._READS == [] and _commits() == []
        await h.terminate("done")


# ── 3. a change somebody asks for at the gate is the factory's work too ─────────────────────────

ASKED = "add the two other documents and their tests"
WHO_ASKS = pytest.mark.parametrize("who", ["ana", ITSELF],
                                   ids=["a person", "the Tech Lead's session"])


async def _asked_for_a_change(env, who: str = "ana", through: str = "adjust"):
    """A change at a person's merge, with its checks green, that `who` asks one more change of: in
    words (`adjust`), or as the comments left on its pull request (`address`)."""
    gate._CI[0], head._AUTO[0] = GREEN, False
    h = await gate._start(env.client)
    await head._at_the_gate(h)
    await answer_merge_gate(h, through, ASKED if through == "adjust" else "", who)
    return h


@WHO_ASKS
async def test_a_change_asked_for_at_the_merge_goes_in_when_the_new_review_approves_it(env, who):
    """It waited for a person whoever had asked: days, with the cards behind it, for a click that
    added nothing to what the review had read."""
    async with _worker(env):
        done = await head._merged(await _asked_for_a_change(env, who))

    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()
    [read] = head._READS
    assert read.first == READ, "the new review did not read all of it again"
    assert read.asked == [ASKED], "the review was not told what the change was asked for"
    [said] = _readings()
    assert (said.merges, said.left, said.commit) == (True, [], PUSHED)
    assert _notices() == [] and _tellings() == [], "somebody was told that the merge is theirs"


async def test_a_pass_on_the_comments_of_the_pull_request_leaves_the_merge_theirs(env):
    """`address`: the pass takes its words from the comments on the pull request, which are
    whoever's wrote them, and the review is not told them. What it leaves is read for a person and
    decides nothing, as before the rule, and neither does the review of a repair after it."""
    async with _worker(env):
        h = await _asked_for_a_change(env, through="address")
        await _when(env, _readings)
        await _looks_go_on(env)
        [passed] = head._ADJUSTS
        assert (passed.source, passed.instruction) == (REVIEW_THREAD, "")
        [read] = head._READS
        assert (read.first, read.asked) == ("", []), "a review nobody told what was asked decided"
        assert _commits() == [] and gate._MERGED == []
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._READS) == 2)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", ""] and _commits() == []
        await h.terminate("done")


@WHO_ASKS
async def test_a_change_asked_for_in_words_that_also_carried_the_comments_leaves_the_merge_theirs(
        env, who):
    """A pass asked for in words is also handed the comments still open on the pull request. They
    are whoever's wrote them and the review is told the words alone, so what such a pass leaves is
    read for a person and decides nothing, as a pass on the comments does. For good: neither the
    review of a repair after it decides, nor that of the next change asked for in words, although
    that one carried no comment."""
    after._ADJUST_SAYS.update(threads=[{"id": "thread-1"}])    # one answer per thread it was given
    async with _worker(env):
        h = await _asked_for_a_change(env, who)
        await _when(env, _readings)
        await _looks_go_on(env)
        [passed] = head._ADJUSTS
        assert (passed.source, passed.instruction) != (REVIEW_THREAD, ""), "not asked in words"
        [read] = head._READS
        assert read.first == "", "a review that was not told the comments decided"
        assert _commits() == [] and gate._MERGED == []
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._READS) == 2)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", ""] and _commits() == []
        after._ADJUST_SAYS.clear()      # the next change asked for carries no comment
        gate._CI[0] = GREEN
        await head._at_the_gate(h)
        await answer_merge_gate(h, "adjust", "the two documents are still missing", "ana")
        await _when(env, lambda: len(head._READS) == 3)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", "", ""]
        assert _commits() == [] and gate._MERGED == []
        await h.terminate("done")


@WHO_ASKS
async def test_what_the_review_of_a_change_asked_for_leaves_to_a_person_is_said_with_why(env, who):
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    async with _worker(env):
        h = await _asked_for_a_change(env, who)
        await _when(env, _readings)
        await _looks_go_on(env)
        [said] = _readings()
        assert (said.merges, said.left, said.commit) == (False, [A_TEST], PUSHED)
        assert [r.first for r in head._READS] == [READ] and _commits() == []
        assert what_is_left.said([A_TEST], "en") in await _note(h)
        await h.terminate("done")


@pytest.mark.parametrize("says", [
    {"code_changed": False}, {"code_changed": None},
    {"code_changed": True, "not_pushed": "Ana Souza set it to merge by itself, so nothing was pushed."},
], ids=["changed nothing", "cannot say", "pushed nothing"])
async def test_a_change_asked_for_that_was_not_made_leaves_the_merge_theirs(env, says):
    """They still wait for what they asked: no review of a later correction decides it for them."""
    after._ADJUST_SAYS.update(says)
    async with _worker(env):
        h = await _asked_for_a_change(env)
        await _looks_go_on(env)
        assert head._READS == [] and _commits() == []
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._READS) == 1)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == [""] and _commits() == []
        await h.terminate("done")


async def test_a_change_asked_for_again_and_made_is_read_whole_and_goes_in(env):
    """The first one changed nothing and left the merge theirs. The one they ask for next is what
    the factory acts on: made, it is read whole and its review decides."""
    after._ADJUST_SAYS.update(code_changed=False)
    async with _worker(env):
        h = await _asked_for_a_change(env)
        await _looks_go_on(env)
        assert head._READS == [] and _commits() == []
        after._ADJUST_SAYS.update(code_changed=True)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "adjust", "the two documents are still missing", "ana")
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()
    assert [r.first for r in head._READS] == [READ]
    assert _notices() == [] and _tellings() == [], "somebody was told that the merge is theirs"


async def test_a_change_asked_for_again_whose_review_leaves_it_is_said_once_with_why(env):
    """Whether it was made is known before anybody is told: the first one changed nothing and said
    nothing; the second was made, so nobody hears until its review has read, and then they hear
    that the review left it, once."""
    after._ADJUST_SAYS.update(code_changed=False)
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}]
    async with _worker(env):
        h = await _asked_for_a_change(env)
        await _looks_go_on(env)
        assert head._READS == [] and _notices() == []
        after._ADJUST_SAYS.update(code_changed=True)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "adjust", "the two documents are still missing", "ana")
        opening = len(after._TOLD)      # whoever asked for the card heard "ready for you" there
        await _when(env, _notices)
        await _looks_go_on(env)
        assert _commits() == [] and gate._MERGED == []
        assert [r.first for r in head._READS] == [READ]
        assert _notices() == [JobWorkflow._the_operators_line(
            after.JobParams(project="p", issue="12", language="en"), after.PR,
            THE_NEW_REVIEW_LEFT_IT, False)]
        assert len(after._TOLD) == opening + 1, "whoever asked for the card did not hear it once"
        await h.terminate("done")


async def test_a_change_asked_for_that_a_working_tree_held_is_made_on_resume_and_goes_in(env):
    """The card's branch was checked out in another working tree, so the pass did not run and the
    job parked. They still wait for what they asked: nothing is read and nothing goes in until the
    resume runs that same pass, and what it leaves is read whole."""
    after._ADJUST_SAYS.update(state=JobState.ON_HOLD, hold_cause="tree", merge_refused=True,
                              code_changed=False, note="its branch is in another working tree")
    async with _worker(env):
        h = await _asked_for_a_change(env)

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)

        await gate._until("the job parked on the tree that holds its branch", parked)
        assert head._READS == [] and _commits() == [] and gate._MERGED == []
        after._ADJUST_SAYS.clear()      # the tree is freed
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        done = await head._merged(h)

    assert done.state is JobState.MERGED and _commits() == [PUSHED] and _only_by_its_commit()
    assert len(head._ADJUSTS) == 2, "the resume did not run the pass that was asked for again"
    assert [r.first for r in head._READS] == [READ]


async def test_a_correction_after_a_change_asked_for_is_read_whole_too(env):
    """The review left the asked change to a person; the build then turned red and was repaired."""
    _ANSWERS[:] = [{"left_to_a_person": [A_TEST]}, {}]
    async with _worker(env):
        h = await _asked_for_a_change(env)
        await _when(env, _readings)
        gate._CI[0] = gate.RED
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [PUSHED]
    assert [r.first for r in head._READS] == [READ, READ]


async def test_a_change_asked_for_before_the_rule_keeps_the_merge_theirs_to_the_jobs_end(
        env, monkeypatch):
    """Its people were told that the merge is theirs. A change asked for later, on the code that
    has the rule, does not take it back, and both histories replay."""
    from temporalio import workflow as tw
    from temporalio.worker import Worker

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name.startswith(wf.AN_ASKED_CHANGE_IS_READ_WHOLE) else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS, max_cached_workflows=0):
            h = await _asked_for_a_change(env)
            await _when(env, _readings)
            await _looks_go_on(env, 3)
            assert [r.first for r in head._READS] == [""] and _commits() == []
            before = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(before)
    async with _worker(env):
        await head._at_the_gate(h)
        await answer_merge_gate(h, "adjust", "and the index", "ana")
        await _when(env, lambda: len(head._READS) == 2)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", ""] and _commits() == []
        assert gate._MERGED == []
        then = await h.fetch_history()
        await h.terminate("done")
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(then)


#: A change at its merge that the Tech Lead's session asked one more change of, and then a person
#: another, each read for them and left to them: recorded on 8e5cca692, BEFORE a change asked for
#: was read whole. A job that stood there when the rule was installed goes on as it was.
ASKED_BEFORE_THE_RULE = sorted((Path(__file__).parent / "fixtures"
                                / "a_change_asked_for_before_the_rule").glob("*.json"))


@pytest.mark.parametrize("path", ASKED_BEFORE_THE_RULE,
                         ids=[p.stem for p in ASKED_BEFORE_THE_RULE])
async def test_a_job_asked_for_a_change_before_the_rule_replays(path):
    history = WorkflowHistory.from_json(path.stem, path.read_text())
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


def test_the_histories_recorded_before_the_rule_are_there():
    assert [p.stem for p in ASKED_BEFORE_THE_RULE] == [
        "the_tech_leads_session_then_a_person_asked"]


# ── 3b. anything else a person does at the gate makes the merge theirs ──────────────────────────


async def test_a_merge_they_gave_before_the_repair_is_asked_for_again(env):
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = watch.RUNNING, "blocked", False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        gate._CI[0] = gate.RED
        await _when(env, _tellings)
        gate._MSTATE[0] = "clean"
        await _looks_go_on(env)
        assert _commits() == [] and [t.taken_back for t in _tellings()] == [["order"]]
        assert [r.first for r in head._READS] == [""]
        await h.terminate("done")


async def test_a_review_a_person_asked_for_at_the_gate_makes_what_comes_after_it_theirs(env):
    """They gave no Merge and asked for no change: they are deciding on it, all the same."""
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = watch.RUNNING, "blocked", False
    _ANSWERS[:] = [{"read_commit": READ, "auto_merge": False, "left_to_a_person": None}]
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, _readings)
        gate._CI[0] = gate.RED
        await _when(env, lambda: len(head._READS) == 2)
        gate._MSTATE[0] = "clean"
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", ""] and _commits() == []
        await h.terminate("done")


async def test_an_answer_that_came_while_the_pass_ran_makes_the_merge_theirs(env):
    after._HOLD_THE_PASS.append(asyncio.Event())
    async with _worker(env):
        h = await gate._start(env.client)
        await _begins("the repair", head._REPAIRS)
        await answer_merge_gate(h, "merge", "", "ana")
        after._HOLD_THE_PASS[0].set()
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert _commits() == [] and [t.taken_back for t in _tellings()] == [["answer"]]
        assert [r.first for r in head._READS] == [""]
        await h.terminate("done")


# ── 4. before anybody is called, it is read once more ───────────────────────────────────────────

@pytest.mark.parametrize("first", [{"breaks": True}, {"review": None, "auto_merge": False}],
                         ids=["it broke", "no verdict"])
async def test_a_reading_that_came_to_nothing_is_made_once_more_before_anybody_is_told(env, first):
    _ANSWERS[:] = [first, {}]
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [PUSHED]
    assert len(head._READS) == 2 and after._TOLD == [] and _notices() == []
    one, two = head._READS
    assert one.attempt != two.attempt, "the second would be answered from the first's box"


LIMIT = ReviewResult(decision="rejected", score=0, pause_reason="rate_limit")


@LANGUAGES
async def test_a_reading_the_usage_limit_stopped_is_made_again_when_the_limit_had_its_time(
        env, language):
    _ANSWERS[:] = [{"review": LIMIT, "left_to_a_person": [LeftToAPerson(why="review-unread")]}, {}]
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, lambda: len(head._READS) == 1)

        async def waits():
            return (await after._gate(h)).get("note") or ""
        said = await gate._until("the gate", waits)
        assert said.startswith(NARRATION["gate.corrected.limit"][language].partition("{at}")[0])
        assert not (await after._gate(h)).get("working"), "nobody may decide while it waits"
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [PUSHED] and after._TOLD == []


async def test_whoever_decides_while_the_limit_is_waited_for_is_heard_at_once(env):
    _ANSWERS[:] = [{"review": LIMIT, "left_to_a_person": [LeftToAPerson(why="review-unread")]}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(head._READS) == 1)

        async def waits():
            return not (await after._gate(h)).get("working")
        await gate._until("the gate open", waits)
        await answer_merge_gate(h, "discard", "", "ana")
        await head._merged(h)
    assert gate._CLOSED == [after.PR] and len(head._READS) == 1


# ── 5. what does not change ─────────────────────────────────────────────────────────────────────

async def test_a_project_that_takes_the_branch_has_a_person_merge_after_a_pass(env):
    """An armed merge takes whatever the branch holds when its checks pass."""
    after._FIRST.pop("read_commit")
    _ANSWERS[:] = [{"read_commit": None}]
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: _readings() and _tellings())
        await after._it_reads_clean_for(env)
        assert _commits() == [] and after._nothing_merged_by_itself()
        assert [r.first for r in head._READS] == [""]
        assert [t.after_a_pass for t in _tellings()] == [A_REPAIR_PASS]
        assert [s.left for s in _readings()] == [None]
        await h.terminate("done")


async def test_a_job_whose_pass_began_under_the_older_rule_keeps_it_to_its_end(env, monkeypatch):
    """Its people were told that the merge is theirs. A later pass of the same job does not take it
    back, and the history it recorded replays."""
    from temporalio import workflow as tw
    from temporalio.worker import Worker

    real = tw.patched
    after._REPAIRS_SAY[:] = [{"ci": watch.RUNNING}, {"ci": GREEN}]
    gate._MSTATE[0] = "blocked"
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name.startswith(wf.A_NEW_REVIEW_DECIDES) else real(name))
        async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                          activities=MOCKS, max_cached_workflows=0):
            h = await gate._start(env.client)
            await _when(env, lambda: _readings() and _tellings())
            await _looks_go_on(env, 3)
            before = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(before)
    async with _worker(env):
        gate._CI[0], gate._MSTATE[0] = gate.RED, "clean"
        await _when(env, lambda: len(head._READS) == 2)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == ["", ""] and _commits() == []
        assert gate._MERGED == []
        then = await h.fetch_history()
        await h.terminate("done")
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(then)


async def test_a_walk_from_before_the_rule_leaves_its_pass_to_a_person(env):
    """It told the card so, and does not say that a new review decides."""
    gate._CI[0], head._AUTO[0] = GREEN, False
    after._FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE)
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, _readings)
        await _looks_go_on(env)
        assert [r.first for r in head._READS] == [""] and _commits() == []
        await h.terminate("done")


async def test_with_review_off_there_is_nobody_to_read_it_and_the_merge_is_a_persons(env):
    async with _worker(env):
        h = await after._start_with(env, review=False)
        await _when(env, _tellings)
        await _looks_go_on(env)
        assert head._READS == [] and _commits() == []
        await h.terminate("done")


# ── 6. what the watch says when it cannot go on ─────────────────────────────────────────────────

@LANGUAGES
async def test_checks_nobody_can_read_are_told_and_the_merge_is_a_persons(env, language):
    """The job waited for them for days with nobody told."""
    @activity.defn(name="read_ci_checks")
    async def unread(inp):
        raise RuntimeError("the forge did not answer")

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "read_ci_checks"]
    async with _worker(env, [*mocks, unread]):
        h = await after._start_with(env, language=language)
        await _when(env, _tellings)
        assert _commits() == [] and [t.after_a_pass for t in _tellings()] == ["checks-unread"]
        assert NARRATION["job.after-a-pass.because.checks-unread"][language] in await _note(h)
        # a person's Merge is the forge's to answer
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [READ]


async def test_a_merge_that_cannot_be_read_back_is_still_a_merge(env):
    """The forge merged it, and the job ended on hold with its card settled as nothing."""
    @activity.defn(name="the_commit_it_is_at")
    async def unread(inp):
        raise RuntimeError("the forge did not answer")

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "the_commit_it_is_at"]
    async with _worker(env, [*mocks, unread]):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [PUSHED]


# ── replay ──────────────────────────────────────────────────────────────────────────────────────

async def test_a_job_on_this_road_replays_its_own_history(env):
    after._REPAIRS_SAY[:] = [{"ci": gate.RED}, {"ci": GREEN}]
    _ANSWERS[:] = [{"breaks": True}, {}, {"read_commit": AGAIN}]
    async with _worker(env):
        h = await gate._start(env.client)
        await head._merged(h)
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


#: #1303, delta reading 2 (424be831d), J2: a pull request found open after a cut, read, and left
#: to a person — one whose reading settled it as a person's, one whose branch turned out to be
#: somebody else's — recorded ON ac3940509, BEFORE the found-open road owed its own telling; and
#: a third (the TL reviewer's own finding, their finding 10), recorded on 8d0c87332, where the
#: cut's reading left it to a person and the requester WAS told. The skip that road used to take
#: had no `workflow.patched` marker, so a job recorded mid-flight on that road and resumed on
#: code carrying the mend would diverge: committed here so that gap is never again unseen.
FOUND_OPEN_RECORDED = sorted((Path(__file__).parent / "fixtures"
                             / "a_pull_request_found_open_after_a_cut_is_told_once").glob("*.json"))


@pytest.mark.parametrize("path", FOUND_OPEN_RECORDED, ids=[p.stem for p in FOUND_OPEN_RECORDED])
async def test_a_pull_request_found_open_after_a_cut_recorded_before_the_mend_replays(path):
    history = WorkflowHistory.from_json(path.stem, path.read_text())
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


def test_the_found_open_histories_are_there():
    assert len(FOUND_OPEN_RECORDED) == 3
