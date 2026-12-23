"""What the Tech Lead's session pushes with its own hands is told to the job that holds the card,
and its own merge is never taken for a person's.

WHAT WAS WRONG. `hand_in` pushed to an open pull request and told nobody: the job went on showing
the review of the code before it, and the project's named check, a re-review or a person's Merge
then landed what the hand wrote as if it had been read. And the session's own `merge` reached the job
as a person's answer, which lands whatever is there, after any pass, read or not.

THE RULE, on the real `JobWorkflow` in a time-skipping engine, with the harness of
`test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once`:

  * the job is told BEFORE the push and stops merging first; what came of it is read from the forge;
    the new head is read by the reviewer and the people are told once, as after every pass;
  * a job that starts later finds the pull request open and does the same, where the Tech Lead is a
    session;
  * the Tech Lead's merge lands the commit an independent review read, when the project's policy
    leaves nothing of it to a person, and nothing else; it is no order of a person.
"""
# ruff: noqa: F811 — `env`, `_fresh` and `_ours` are fixtures, imported by name

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import _ours, env  # noqa: F401

from beeverforge.contracts import AcceptanceCheck, JobState, Manifest, ReviewResult, RunResult
from beeverforge.contracts.run import MENDED_BY_HAND, THE_PULL_REQUEST_WAS_ALREADY_OPEN
from beeverforge.contracts.tech_lead import ITSELF, answers_for_itself
from beeverforge.runtime import merge_asked
from beeverforge.runtime.temporal.io import (
    THE_HEAD_MOVED,
    MergeAskedInput,
    MergeCheckInput,
    PrEndingInput,
    PrSeen,
    ReviewPassInput,
)
from beeverforge.runtime.temporal.workflow import (
    THE_LEADS_MERGE_IS_ITS_OWN,
    THE_TECH_LEAD,
    JobWorkflow,
)

pytestmark = pytest.mark.owns_its_engine

TAKEN, PUSHED = "a" * 40, "b" * 40
#: the commit the forge says the pull request is at
_AT = [TAKEN]
_ASKED_FOR: list[MergeCheckInput] = []
_REFUSES: list[str] = []
_LANDS = [True]
_POLICY = [Manifest(merge_policy="auto")]
_POLICY_ASKED: list[MergeAskedInput] = []


_READ_BACK: list[MergeCheckInput] = []
#: who the forge says ended the pull request (`pr_ended_by`): an account that is not the factory's
_ENDED_BY = [{"who": "factory-bot", "by_the_factory": False}]


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    _READ_BACK.append(inp)
    return _AT[0]


@activity.defn(name="pr_ended_by")
async def mock_ended_by(inp: MergeCheckInput) -> dict:
    return _ENDED_BY[0]


@activity.defn(name="complete_the_commit")
async def mock_complete(inp: MergeCheckInput) -> str:
    _ASKED_FOR.append(inp)
    if _REFUSES:
        return _REFUSES.pop()
    if _LANDS[0]:
        gate._MERGED.append(inp.pr_url)
    return ""


#: A project whose board names no other repository: every card's change goes into its own.
_ONE_REPOSITORY = SimpleNamespace(name="p", forge=SimpleNamespace(repo="acme/app"), tracker=None)


@activity.defn(name="what_holds_the_merge")
async def mock_holds(inp: MergeAskedInput):
    """The real question, with the manifest the test says instead of a checkout."""
    _POLICY_ASKED.append(inp)
    return merge_asked.what_holds(_ONE_REPOSITORY, inp.result, after_a_pass=inp.after_a_pass,
                                  manifest=_POLICY[0])


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    """The reader of this file: it names the commit it read, as a session's project asks."""
    read = await after.mock_review(inp)
    return read.model_copy(update={"read_at": _AT[0]})


_MINE = {"the_commit_it_is_at", "complete_the_commit", "what_holds_the_merge", "review_pr",
         "pr_ended_by"}
MOCKS = [*(m for m in after.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _MINE),
         mock_at, mock_complete, mock_holds, mock_review, mock_ended_by]


@pytest.fixture(autouse=True)
def _mine(_ours):  # after the harness's own, which clears what the first walk hands back
    _AT[0], _LANDS[0], _POLICY[0] = TAKEN, True, Manifest(merge_policy="auto")
    _ASKED_FOR.clear(), _REFUSES.clear(), _POLICY_ASKED.clear(), _READ_BACK.clear()
    after._FIRST["read_at"] = TAKEN


def _worker(env: WorkflowEnvironment):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _hand_on(h, was: str = TAKEN) -> None:
    await h.signal(JobWorkflow.a_hand_is_on_the_change, was)

    async def look():
        return await h.query(JobWorkflow.the_hand_may_push, was)
    await gate._until("the job letting the hand push", look)


async def _hand_off(h, was: str = TAKEN, tried: bool = True) -> None:
    await h.signal(JobWorkflow.the_hand_is_off, args=[was, tried])


async def _a_hand_pushed(h, to: str = PUSHED, was: str = TAKEN, tried: bool = True) -> None:
    await _hand_on(h, was)
    _AT[0] = to
    await _hand_off(h, was, tried)


async def _open(h) -> dict:
    return await head._at_the_gate(h)


async def _until_read(h, times: int = 1) -> None:
    await head._at_the_gate(h, after=times, of=head._READS)


async def _the_lead_merges(h, at: str = PUSHED) -> None:
    from beeverforge import gate_seal

    seal = gate_seal.seal(gate_seal.MERGE_GATE, h.id, "merge", "", ITSELF,
                          *([at] if at else []))
    await h.signal(JobWorkflow.human_merge_gate, args=["merge", "", ITSELF, seal, at])


# ── the push, told to the job ───────────────────────────────────────────────────────────────────

async def test_the_job_stops_before_the_hand_pushes_and_has_the_new_head_read(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        assert not await h.query(JobWorkflow.the_hand_may_push, TAKEN), "nobody asked yet"

        await _hand_on(h)
        during = await after._gate(h)
        assert during.get("working") is True and during.get("auto") is False
        assert "by hand" in during["note"] and await after._is_stale(h)
        assert head._READS == [], "the old head was read again"
        await _hand_off(h, "another commit")            # the end of a push that is not this one
        await after._skips(env, timedelta(minutes=1))
        assert await h.query(JobWorkflow.the_hand_may_push, TAKEN), "another push's end ended it"
        _AT[0] = PUSHED
        await _hand_off(h)
        await _until_read(h)

        [read] = head._READS
        assert read.decided_from is not None
        verdict = await h.query(JobWorkflow.verdict)
        assert verdict["summary"] == head.READ.summary and not verdict.get("stale")
        # the people hear whose merge it is in the reading's own comment, once, and nothing merged
        [said] = head._SAID
        assert (said.after_a_pass, said.merges, said.told) == (MENDED_BY_HAND, False, False)
        assert after._nothing_merged_by_itself() and _ASKED_FOR == []
        facts = await h.query(JobWorkflow.the_change_as_read)
        assert (facts["read_at"], facts["unread"], facts["after_a_pass"]) == (PUSHED, False, True)
        # …and what holds its merge is said as what it is, not as the project's policy
        assert verdict["held_by"] == {"kind": "after-a-pass", "what": [MENDED_BY_HAND, ""],
                                      "n": 0, "total": 0}
        await h.terminate("done")


async def test_a_merge_the_machine_was_landing_becomes_a_persons_and_they_are_told_once(env):
    head._AUTO[0] = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        await after._it_reads_clean_for(env)

        assert after._nothing_merged_by_itself(), "what the hand wrote was merged unattended"
        [told] = after._the_tellings()
        assert told.after_a_pass == MENDED_BY_HAND
        assert len(after._notices()) == 1 and "mended it by hand" in after._notices()[0].text
        assert len(after._TOLD) == 1
        await h.terminate("done")


async def test_a_hand_that_pushed_nothing_leaves_everything_as_it_was(env):
    """The forge says it is at the commit the hand took, whatever the hand says it tried."""
    head._AUTO[0] = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h, to=TAKEN, tried=False)
        await _open(h)

        assert (await after._gate(h))["auto"] is True
        assert head._READS == [] and head._SAID == [] and after._notices() == []
        assert not await after._is_stale(h)
        gate._MSTATE[0] = "clean"       # …and the machine lands what it was landing
        await after._the_clock_runs(env, lambda: bool(after._HEALS))


async def test_the_same_commit_after_a_hand_that_tried_is_a_push_that_may_have_been_made(env):
    """THE FORGE MAY SHOW A PUSH LATE (a pull request's head is the source of its last computed
    merge): "the same commit" after a hand that said it tried is not "nothing was pushed". The
    verdict stays out of date and the head is read; only the hand's own "nothing" restores it."""
    head._AUTO[0] = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h, to=TAKEN, tried=True)
        await _until_read(h)
        assert [t.after_a_pass for t in after._the_tellings()] == [MENDED_BY_HAND]
        assert (await after._gate(h))["auto"] is False
        await h.terminate("done")


async def test_a_forge_that_cannot_say_leaves_the_change_read_and_a_persons(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _hand_on(h)
        _AT[0] = ""
        await _hand_off(h)
        await _until_read(h)
        assert len(head._READS) == 1
        assert [t.after_a_pass for t in after._the_tellings()] == [MENDED_BY_HAND]
        await h.terminate("done")


async def test_a_hand_whose_process_died_is_waited_for_no_longer_than_a_push(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _hand_on(h)
        _AT[0] = PUSHED
        await after._skips(env, timedelta(minutes=10))
        assert head._READS == [], "the forge was asked while the push could still be running"
        await after._the_clock_runs(env, lambda: bool(head._READS))
        await h.terminate("done")


async def test_a_hand_that_never_tried_before_the_job_stopped_is_as_if_never_said(env):
    """The job is in the middle of a pass when it is told; the hand gives up waiting."""
    gate._CI[0] = gate.RED
    after._HOLD_THE_PASS.append(asyncio.Event())
    after._REPAIRS_SAY.append({"code_changed": False})
    async with _worker(env):
        h = await gate._start(env.client)
        await gate._until("the repair running", lambda: _some(head._REPAIRS))
        await h.signal(JobWorkflow.a_hand_is_on_the_change, TAKEN)
        assert not await h.query(JobWorkflow.the_hand_may_push, TAKEN)
        await _hand_off(h, "another commit", tried=False)
        await _hand_off(h, tried=False)
        after._HOLD_THE_PASS[0].set()
        await after._it_reads_clean_for(env, 6)
        assert (await after._gate(h)).get("working") is None, "the watch waits for that hand"
        assert head._READS == [] and not await after._is_stale(h)
        await h.terminate("done")


async def _some(rows):
    return rows


async def test_a_hand_on_a_parked_job_may_push_at_once_and_is_met_when_it_goes_on(env):
    """The stop it is used for most: the change conflicts with its base and the job asks."""
    gate._MSTATE[0] = "dirty"
    async with _worker(env):
        h = await gate._start(env.client)

        async def asking():
            return await h.query(JobWorkflow.awaiting_action)
        await gate._until("the question about the conflict", asking)
        # the builder had its one pass at the conflict first, and what it left was read
        assert [a.by for a in head._ADJUSTS] == [THE_TECH_LEAD] and len(head._READS) == 1
        assert not await after._is_stale(h)
        await _a_hand_pushed(h)
        assert await after._is_stale(h), "the verdict shown is of code that is gone"
        assert len(head._READS) == 1, "the push was read while the job was parked"

        gate._MSTATE[0] = "blocked"
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", "resume"])
        await _until_read(h, 2)

        assert len(head._READS) == 2 and not await after._is_stale(h)
        assert after._nothing_merged_by_itself()
        await h.terminate("done")


async def test_a_persons_answer_that_came_first_is_acted_on_first(env):
    """…and the Merge it gave is then taken back, told, like by any pass."""
    after._LANDS[0] = False
    gate._HOLD_READ.append(asyncio.Event())     # both arrive while the checks are read
    async with _worker(env):
        h = await gate._start(env.client)

        async def reading():
            return gate._READS[0] >= 1 and await h.query(JobWorkflow.awaiting_merge)
        await gate._until("the watch reading the checks", reading)
        await answer_merge_gate(h, "merge", "", "ana")
        await h.signal(JobWorkflow.a_hand_is_on_the_change, TAKEN)
        gate._HOLD_READ[0].set()
        await gate._until("the merge asked of the forge", lambda: _some(after._ASKED))
        await _a_hand_pushed(h)
        await _until_read(h)
        [told] = after._the_tellings()
        assert told.taken_back == ["order"]
        assert (await after._gate(h))["auto"] is False
        await h.terminate("done")


@pytest.mark.parametrize("to,merges", [(PUSHED, False), (TAKEN, True)],
                         ids=["it pushed", "it pushed nothing"])
async def test_a_merge_the_forge_never_answered_is_not_given_again_over_what_the_hand_pushed(
        env, to, merges):
    """The job keeps the order and gives it again by itself once the forge answers, with nobody
    asked: it was given to what was there before the hand."""
    after._REFUSES.append("502 Bad Gateway")
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await answer_merge_gate(h, "merge", "", "ana")

        async def waiting():
            return (await h.query(JobWorkflow.awaiting_action) or {}).get("kind") == "self_healing"
        await gate._until("the job waiting for the forge", waiting)
        await _a_hand_pushed(h, to=to, tried=to != TAKEN)
        if merges:
            assert (await head._merged(h)).state is JobState.MERGED and len(after._ASKED) == 2
            return
        await after._the_clock_runs(env, lambda: bool(head._READS))
        assert len(after._ASKED) == 1 and gate._MERGED == [], "the old order landed unread code"
        assert [t.taken_back for t in after._the_tellings()] == [["order"]]
        await h.terminate("done")


# ── no job was alive ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("session", [True, False], ids=["a session", "any other tech lead"])
async def test_the_next_job_finds_it_open_and_has_it_read_where_the_lead_is_a_session(env, session):
    after._FIRST.update(pushed_after_review=THE_PULL_REQUEST_WAS_ALREADY_OPEN, review=None,
                        validations=[], read_at="")
    async with _worker(env):
        h = await after._start_with(env, lead_is_a_session=session)
        await head._at_the_gate(h, after=1 if session else 0, of=head._READS)

        assert len(head._READS) == (1 if session else 0)
        if session:
            # CHANGED ON PURPOSE (#1294): the session looks at the merge before its people hear
            assert after._the_tellings() == [] and after._notices() == []
            assert (await h.query(JobWorkflow.awaiting_merge))["lead"] == "has_it"
        else:
            [told] = after._the_tellings()
            assert told.after_a_pass == THE_PULL_REQUEST_WAS_ALREADY_OPEN
            assert len(after._notices()) == 1
        facts = await h.query(JobWorkflow.the_change_as_read)
        assert facts["read_at"] == (TAKEN if session else "")
        await h.terminate("done")


# ── the Tech Lead's own merge ──────────────────────────────────────────────────────────────────

async def test_the_leads_merge_lands_the_commit_that_was_read_and_arms_nothing(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        await _the_lead_merges(h)
        done = await head._merged(h)

    assert done.state is JobState.MERGED
    assert [(a.pr_url, a.head) for a in _ASKED_FOR] == [(after.PR, PUSHED)]
    assert after._ASKED == [] and after._HEALS == [], "it went by a person's road"
    [asked] = _POLICY_ASKED
    assert asked.after_a_pass is True and asked.result.review.summary == head.READ.summary


@pytest.mark.parametrize("language", ["en", "pt-BR"])
async def test_the_leads_merge_is_said_as_the_jobs_own_whatever_name_the_forge_gives(
        env, language):
    """M (0b19ad2, DANGEROUS): the Tech Lead's own merge through the job left `auto_merge` False,
    so the merge watch asked the forge who ended it and, the name not being the factory's login,
    wrote "merged by hand on the forge by <name>, outside this job … nothing here merged it" on
    the card and in its record — and skipped the read-back of the commit that went in. Once the
    forge took the commit the job asked for, the merge is the job's, on its own word."""
    from beeverforge.techlead import voice as tl_voice

    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        before = len(_READ_BACK)
        await _the_lead_merges(h)
        done = await head._merged(h)

    assert done.state is JobState.MERGED
    assert not done.merged_by_hand and done.merged_by == "the Tech Lead", done
    assert "factory-bot" not in done.note and "nothing here merged it" not in done.note
    assert done.note == tl_voice.say(tl_voice.NARRATION, "merge.by-the-lead", "en",
                                     pr=after.PR, commit=PUSHED[:10]) or language != "en"
    assert len(_READ_BACK) == before + 1, "the commit that went in is read back, once"


async def test_the_leads_merge_is_said_as_the_jobs_own_when_the_ending_watch_sees_it_first(env):
    """M, the other look (0b19ad2): the poll of the merge watch is not the only one that sees a
    merge. The ending watch asked the forge who ended it as well, and the Tech Lead's own merge
    read as an outside hand's there too."""
    from beeverforge.techlead import voice as tl_voice

    @activity.defn(name="check_pr_status")
    async def poll_sees_nothing(inp: MergeCheckInput) -> str:
        return "open"

    @activity.defn(name="the_pr_ending")
    async def the_ending_watch_sees_it(inp: PrEndingInput) -> PrSeen:
        if gate._MERGED:
            return PrSeen(status="merged")
        raise RuntimeError("still open")

    mine = {"check_pr_status", "the_pr_ending"}
    ours = [poll_sees_nothing, the_ending_watch_sees_it]
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=[
            *(m for m in MOCKS
              if getattr(m, "__temporal_activity_definition").name not in mine), *ours]):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        before = len(_READ_BACK)
        await _the_lead_merges(h)
        done = await head._merged(h)

    assert done.state is JobState.MERGED
    assert not done.merged_by_hand and done.merged_by == "the Tech Lead", done
    assert "factory-bot" not in done.note and "outside this job" not in done.note
    assert done.note == tl_voice.say(tl_voice.NARRATION, "merge.by-the-lead", "en", pr=after.PR,
                                     commit=PUSHED[:10]), done.note
    assert len(_READ_BACK) == before + 1, "the commit that went in is read back, once"


async def test_a_merge_the_job_did_not_ask_for_still_names_the_person(env):
    """`pr_ended_by` stays for the merges the job did not ask for: a person's, by hand."""
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        gate._MERGED.append(after.PR)           # somebody completes it on the forge, nobody asked
        done = await head._merged(h)

    assert done.state is JobState.MERGED and done.merged_by_hand
    assert "factory-bot" in done.note and "nothing here merged it" in done.note


@pytest.mark.parametrize("at,why", [
    (PUSHED, "no independent review has read bbbbbbbbbb"),       # pushed by somebody since
    ("", "no independent review has read ?")])
async def test_a_commit_no_review_read_is_not_merged_and_the_card_says_so(env, at, why):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _the_lead_merges(h, at)
        await gate._until("the card told", lambda: _some(
            [s for s in head._SAID if s.not_merged]))

        [said] = head._SAID
        assert why in said.not_merged and said.review is None
        assert _ASKED_FOR == [] and _POLICY_ASKED == [] and after._nothing_merged_by_itself()
        open_again = await _open(h)
        assert open_again["auto"] is False and why in open_again["note"]

        # …and the gate is the person's as it was
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert done.state is JobState.MERGED and len(after._ASKED) == 1


async def test_what_a_reading_could_not_read_is_not_merged_by_the_lead(env):
    after._READING[0] = "breaks"
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        await _the_lead_merges(h, TAKEN)            # the commit the first review did read
        await gate._until("the card told", lambda: _some([s for s in head._SAID if s.not_merged]))
        assert _ASKED_FOR == [] and (await h.query(JobWorkflow.the_change_as_read))["unread"]
        await h.terminate("done")


async def test_what_the_policy_leaves_to_a_person_is_not_merged_whatever_the_tool_saw(env):
    _POLICY[0] = Manifest(merge_policy="human")
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _the_lead_merges(h, TAKEN)
        await gate._until("the card told", lambda: _some([s for s in head._SAID if s.not_merged]))
        assert head._SAID[0].not_merged == (
            "the project's merge policy leaves every merge to a person")
        assert _POLICY_ASKED[0].after_a_pass is False and _ASKED_FOR == []
        await h.terminate("done")


@pytest.mark.parametrize("refusal,why", [
    (THE_HEAD_MOVED, "moved past aaaaaaaaaa"), ("a build is missing", "a build is missing")])
async def test_a_merge_the_forge_did_not_make_is_said_and_asked_once(env, refusal, why):
    _REFUSES.append(refusal)
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _the_lead_merges(h, TAKEN)
        await gate._until("the card told", lambda: _some([s for s in head._SAID if s.not_merged]))
        assert why in head._SAID[0].not_merged and len(_ASKED_FOR) == 1
        assert (await _open(h))["auto"] is False
        await h.terminate("done")


async def test_the_leads_merge_is_no_order_a_later_pass_takes_back(env):
    """Taken by the forge and not landed yet: it arms nothing, and nobody is told to give again a
    Merge nobody gave."""
    _LANDS[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _the_lead_merges(h, TAKEN)
        await gate._until("the forge asked", lambda: _some(_ASKED_FOR))
        assert "took the request to merge aaaaaaaaaa" in (await after._gate(h))["note"]
        gate._CI[0] = gate.RED
        await after._the_clock_runs(env, lambda: len(head._READS) >= 1)
        assert all(not t.taken_back for t in after._the_tellings())
        assert not [s for s in head._SAID if s.not_merged], "it was said not to have been made"
        assert after._nothing_merged_by_itself()
        await h.terminate("done")


async def test_the_leads_merge_does_not_end_the_pass_it_owes_before_a_person_is_asked(
        env, monkeypatch):
    """`_the_tech_leads_pass` is sent once, unless a person answered: this was no person."""
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _the_lead_merges(h, "")
        await gate._until("the card told", lambda: _some([s for s in head._SAID if s.not_merged]))
        monkeypatch.setattr(head, "READ", ReviewResult(
            decision="rejected", score=20, summary="no", acceptance=[AcceptanceCheck(
                criterion="it adds up", status="failed", evidence="it does not",
                settled_by="pass")]))
        await _a_hand_pushed(h)
        await gate._until("the pass sent", lambda: _some(head._ADJUSTS))
        assert "it does not" in head._ADJUSTS[0].instruction
        await h.terminate("done")


# ── replay ─────────────────────────────────────────────────────────────────────────────────────

async def _replays(history) -> None:
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_job_that_met_both_replays_its_own_history(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _open(h)
        await _a_hand_pushed(h)
        await _until_read(h)
        await _the_lead_merges(h)
        await head._merged(h)
    await _replays(await h.fetch_history())


async def test_a_merge_of_the_lead_recorded_before_this_replays_as_it_ran(env, monkeypatch):
    """It went by a person's road then, and a job in flight must find the commands it recorded."""
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name.startswith(
            THE_LEADS_MERGE_IS_ITS_OWN) else real(name))
        async with _worker(env):
            h = await gate._start(env.client)
            await _open(h)
            await _the_lead_merges(h, TAKEN)
            await head._merged(h)
        assert len(after._ASKED) == 1 and _ASKED_FOR == []
    await _replays(await h.fetch_history())


def test_the_leads_name_at_a_gate_is_the_one_its_tools_and_its_loop_sign_with():
    from beeverforge.roles import techlead_tools
    from beeverforge.techlead.loop import tech_lead_actor

    assert str(techlead_tools._actor()) == str(tech_lead_actor()) == ITSELF
    # …and what a person asks of the Tech Lead goes in the person's name, and is theirs
    assert answers_for_itself(ITSELF)
    for by in ("Ana, through the Tech Lead (via card)", "ana (via card)", "the Tech Lead", ""):
        assert not answers_for_itself(by), by
