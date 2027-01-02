"""On a project that takes the commit that was read (it takes the commit that was read), the job's watch asks
the forge for that commit and no other, in one place, and every way it does not go in ends in words.

WHY. An armed merge takes whatever its branch holds when its checks pass; a push the job never heard
of (a person's, a hand's, a walk that was lost) went in with nobody having read it. So nothing is
armed, and the forge, which knows the head, refuses when it is not the commit named.

PINNED HERE, on the real `JobWorkflow` in a time-skipping engine with the harness of
`test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once`:

  * the commit is asked for once the checks are green, and a request the forge took is not called a
    merge until the pull request reads merged;
  * a head that moved makes the card a person's, told, and the new head is read for them;
  * any other refusal is asked again, and the third makes it a person's with the forge's sentence;
  * a build that expired when the base moved is run again as on every project, and the commit goes
    in when it passes;
  * a base that requires no build lets the factory merge nothing;
  * a person's Merge is of the commit they were shown;
  * after a pass whose head nothing read, the merge is a person's (what a new review of a correction
    of the factory's decides is `test_a_corrected_change_goes_in_when_a_new_review_approves_it`);
  * what went in is compared with what was named.

The states a person meets are read from the wording table in both its languages.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

from datetime import timedelta

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh  # noqa: F401
from test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once import (  # noqa: F401
    _ours,
    env,
)

from beeverforge import gate_seal
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import (
    A_PASS_AT_THE_MERGE,
    NOTHING_VERIFIES_IT,
    PUSHED_SINCE_IT_WAS_READ,
    THE_FORGE_REFUSED,
)
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    THE_HEAD_MOVED,
    JobParams,
    MergeCheckInput,
    ReviewPassInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.voice import NARRATION

pytestmark = pytest.mark.owns_its_engine

READ, PUSHED, THEIRS = "a" * 40, "b" * 40, "c" * 40
GREEN = CiDecision(verdict="success", verified_on_the_forge=True)
RUNNING = CiDecision(verdict="pending", verified_on_the_forge=True)
EXPIRED = CiDecision(verdict="pending", verified_on_the_forge=True, expired=f"{READ}..merge")
NO_BUILD = CiDecision(verdict="success")
NOTHING = CiDecision(verdict="none")
REFUSAL = "PATCH pullrequests/7 → 403 Forbidden: ci must succeed to update main."

#: every request, what each is answered (then "taken"), and whether one that is taken lands
_REQUESTS: list[MergeCheckInput] = []
_RUNS: list[MergeCheckInput] = []
_ANSWERS: list[str] = []
_LANDS = [True]
#: the commit the forge says the pull request is at, each time it is asked, and the one a reading
#: of the pull request read
_AT = [READ]
_LOOKED: list[MergeCheckInput] = []
_READS = [PUSHED]


@activity.defn(name="complete_the_commit")
async def mock_complete(inp: MergeCheckInput) -> str:
    _REQUESTS.append(inp)
    said = _ANSWERS.pop(0) if _ANSWERS else ""
    if not said and _LANDS[0]:
        gate._MERGED.append(inp.pr_url)
    return said


@activity.defn(name="run_the_expired_build_again")
async def mock_run_again(inp: MergeCheckInput) -> str:
    _RUNS.append(inp)
    gate._CI[0] = RUNNING
    return ""


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    _LOOKED.append(inp)
    return _AT[0]


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    return (await after.mock_review(inp)).model_copy(update={"read_commit": _READS[0]})


_MINE = {"review_pr"}
MOCKS = [*(m for m in after.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _MINE),
         mock_complete, mock_run_again, mock_at, mock_review]


@pytest.fixture(autouse=True)
def _a_green_card_the_factory_merges(_fresh, _ours):
    for kept in (_REQUESTS, _RUNS, _ANSWERS, _LOOKED, gate._SETTLED):
        kept.clear()
    _LANDS[0], _AT[0], _READS[0] = True, READ, PUSHED
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = GREEN, "clean", True
    after._FIRST.update(read_commit=READ)


def _worker(env: WorkflowEnvironment):
    return after._worker(env, MOCKS)


def _commits() -> list[str]:
    return [r.head for r in _REQUESTS]


def _only_by_its_commit() -> bool:
    """No other merge was asked for: nothing armed, nothing completed as the branch stands."""
    return after._HEALS == [] and after._ASKED == []


async def _note(h) -> str:
    return (await after._gate(h)).get("note") or ""


async def _when(env, until) -> None:
    await after._the_clock_runs(env, until)


async def _looks_go_on(env, minutes: int = 8) -> None:
    for _ in range(minutes):
        await after._skips(env, timedelta(seconds=61))


def _notices() -> list[str]:
    """The operators' notices that ask a person for something, in whichever language."""
    return [n.text for n in after._NOTICES if n.kind == "needs_action"]


def _told(why: str, language: str = "en") -> object:
    """The one thing said on the card that is not a reading, which gives `why`; the operators got
    their line of it and whoever asked for the card heard it, once too."""
    [said] = after._the_tellings()
    assert said.after_a_pass == why and said.taken_back == []
    assert _notices() == [_line(why, language)] and len(after._TOLD) == 1
    return said


def _line(why: str, language: str, taken_back: bool = False) -> str:
    return JobWorkflow._the_operators_line(
        JobParams(project="p", issue="12", language=language), after.PR, why, taken_back)


def _words(key: str, language: str, **kw) -> str:
    return NARRATION[key][language].format(**kw)


LANGUAGES = pytest.mark.parametrize("language", ["en", "pt-BR"])


# ── the commit that was read goes in ────────────────────────────────────────────────────────────

async def test_the_commit_that_was_read_is_merged_once_its_checks_pass_and_nobody_is_told(env):
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))

    assert done.state is JobState.MERGED and _commits() == [READ] and _only_by_its_commit()
    assert head._SAID == [] and _notices() == [] and after._TOLD == []


@LANGUAGES
async def test_until_they_pass_nothing_is_asked_and_the_gate_says_what_will_be_merged(env, language):
    gate._CI[0], gate._MSTATE[0] = RUNNING, "blocked"
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _looks_go_on(env)
        assert _REQUESTS == [] and _only_by_its_commit()
        assert _words("merge.waits", language, commit=READ[:10]) in await _note(h)
        await h.terminate("done")


@pytest.mark.parametrize("before", [False, True], ids=["now", "a job from before they were counted"])
async def test_a_check_that_could_not_be_read_merges_nothing(env, monkeypatch, before):
    """The self-merge of a project that takes the branch goes on without it; this one may not."""
    from temporalio import workflow as tw

    real = tw.patched
    if before:
        monkeypatch.setattr(tw, "patched", lambda name: False
                            if name == wf._CHECKS_NOBODY_CAN_READ else real(name))

    @activity.defn(name="read_ci_checks")
    async def unread(inp: MergeCheckInput) -> CiDecision:
        raise RuntimeError("the forge did not answer")

    mocks = [m for m in MOCKS
             if getattr(m, "__temporal_activity_definition").name != "read_ci_checks"]
    async with after._worker(env, [*mocks, unread]):
        h = await gate._start(env.client)
        await _looks_go_on(env)
        assert _REQUESTS == [] and _only_by_its_commit() and gate._MERGED == []
        await h.terminate("done")


# ── a request the forge took is not a merge ─────────────────────────────────────────────────────

@LANGUAGES
async def test_a_request_the_forge_took_is_said_as_that_until_the_pull_request_reads_merged(
        env, language):
    _LANDS[0] = False
    async with _worker(env):
        h = await after._start_with(env, language=language)

        async def taken():
            return _REQUESTS and await _note(h)
        await gate._until("the request", taken)
        words = _words("merge.taken", language, commit=READ[:10])

        async def says_so():
            return words in await _note(h)
        await gate._until("the gate saying that it was taken", says_so)
        assert "merging it now" not in await _note(h)

        # it never landed (a push arrived first): asked again at the next looks, then a person's
        await _when(env, after._the_tellings)
        assert _commits() == [READ] * 3
        assert _told(THE_FORGE_REFUSED, language).detail == _words("merge.not-landed", language)
        assert (await after._gate(h)).get("auto") is False
        await h.terminate("done")


async def test_one_that_landed_is_seen_at_once_and_not_called_a_refusal(env):
    """The job ends within the minute of its request, on the engine's own clock: a landed merge that
    is counted as one that did not holds the project's line until the next look."""
    async with _worker(env):
        h = await gate._start(env.client)
        await head._merged(h)
        events = (await h.fetch_history()).events
    asked = [e for e in events if e.activity_task_scheduled_event_attributes.activity_type.name
             == "complete_the_commit"]
    ended = events[-1].event_time.ToDatetime() - asked[0].event_time.ToDatetime()
    assert len(asked) == 1 and ended < timedelta(minutes=1)


async def test_one_that_lands_late_is_merged_and_nobody_is_told(env):
    """The first request did not land in its time; the pull request reads merged at a later look."""
    _LANDS[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(_REQUESTS) == 1)
        await _looks_go_on(env, 1)
        gate._MERGED.append(after.PR)
        done = await head._merged(h)
    assert done.state is JobState.MERGED and after._the_tellings() == []


# ── the head moved ──────────────────────────────────────────────────────────────────────────────

@LANGUAGES
async def test_a_push_nobody_told_the_job_of_makes_it_a_persons_and_the_new_head_is_read(
        env, language):
    _ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, lambda: len(head._READS) == 1 and len(head._SAID) == 2)
        await _looks_go_on(env)

        assert _commits() == [READ] and _only_by_its_commit(), "it was asked for again"
        assert _told(PUSHED_SINCE_IT_WAS_READ, language).detail == READ[:10]
        words = _words(f"job.after-a-pass.because.{PUSHED_SINCE_IT_WAS_READ}", language,
                       detail=READ[:10])
        assert words in await _note(h)
        assert (await after._gate(h)).get("auto") is False
        # the reading is of the new head, and decides nothing
        assert [s.merges for s in head._SAID if s.review is not None] == [False]
        assert not await after._is_stale(h)

        # their Merge is of the commit that reading read
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [READ, PUSHED]
    assert _LOOKED[:-1] == [], "the forge was asked for a commit the job already knew"


async def test_with_no_review_the_old_verdict_is_marked_and_the_card_still_says_it(env):
    _ANSWERS.append(THE_HEAD_MOVED)
    async with _worker(env):
        h = await after._start_with(env, review=False)
        await _when(env, after._the_tellings)
        await _looks_go_on(env, 3)
        assert head._READS == [] and await after._is_stale(h)
        _told(PUSHED_SINCE_IT_WAS_READ)
        await h.terminate("done")


# ── a person's Merge ────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("sent", "commit"), [("", READ), (THEIRS, THEIRS)],
                         ids=["the one they were shown", "the one their answer names"])
async def test_a_persons_merge_is_of_a_commit_and_arms_nothing(env, sent, commit):
    head._AUTO[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        assert _REQUESTS == []
        seal = gate_seal.seal(gate_seal.MERGE_GATE, h.id, "merge", "", "ana",
                              *([sent] if sent else []))
        await h.signal(JobWorkflow.human_merge_gate,
                       args=["merge", "", "ana", seal, *([sent] if sent else [])])
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [commit] and _only_by_its_commit()


async def test_a_merge_given_before_the_checks_pass_waits_for_them(env):
    head._AUTO[0], gate._CI[0], gate._MSTATE[0] = False, RUNNING, "blocked"
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        await _looks_go_on(env, 4)
        waits = await after._gate(h)
        assert _REQUESTS == [] and waits.get("auto") is True
        # G (5158013): ana's own Merge is recorded as hers, even while the checks still run — not
        # read back as "auto: the factory merges", which is the policy's own wording, never a
        # person's
        assert waits.get("by") == "ana" and "ana" in (waits.get("note") or "")
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await head._merged(h)
    assert _commits() == [READ]


@LANGUAGES
async def test_a_yes_overtaken_by_a_push_is_asked_for_again_even_on_a_card_already_told(
        env, language):
    _ANSWERS.extend([THE_HEAD_MOVED, THE_HEAD_MOVED])
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, lambda: len(head._READS) == 1 and len(head._SAID) == 2)
        _READS[0] = THEIRS
        await answer_merge_gate(h, "merge", "", "ana")
        await _when(env, lambda: len(after._the_tellings()) == 2)

        first, second = after._the_tellings()
        assert first.after_a_pass == second.after_a_pass == PUSHED_SINCE_IT_WAS_READ
        # the card says that the Merge they gave no longer stands, and of which commit it was
        assert (first.taken_back, second.taken_back) == ([], ["order"])
        assert second.detail == PUSHED[:10]
        assert _notices() == [_line(PUSHED_SINCE_IT_WAS_READ, language, taken) for taken in
                              (False, True)]
        assert _words(f"job.after-a-pass.because.{PUSHED_SINCE_IT_WAS_READ}", language,
                      detail=PUSHED[:10]) in await _note(h)
        await h.terminate("done")


async def test_a_commit_the_job_does_not_know_is_the_one_the_forge_shows_when_they_say_yes(env):
    """A pull request found already open: no review of this job's, so no commit to name."""
    after._FIRST.update(read_commit="")
    head._AUTO[0], _AT[0] = False, THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        assert _LOOKED == []
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [THEIRS]


@LANGUAGES
async def test_a_forge_that_names_no_commit_is_asked_for_no_merge_and_the_person_is_told(
        env, language):
    after._FIRST.update(read_commit="")
    head._AUTO[0], _AT[0] = False, ""
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await head._at_the_gate(h)
        told = len(after._TOLD)
        await answer_merge_gate(h, "merge", "", "ana")
        await _when(env, after._the_tellings)
        [said] = after._the_tellings()
        assert said.after_a_pass == THE_FORGE_REFUSED
        assert said.detail == _words("merge.no-commit", language)
        assert _REQUESTS == [] and len(after._TOLD) == told + 1
        await h.terminate("done")


# ── any other refusal ───────────────────────────────────────────────────────────────────────────

@LANGUAGES
async def test_a_refusal_is_asked_again_and_the_third_is_a_persons_in_the_forges_words(
        env, language):
    _ANSWERS.extend([REFUSAL] * 4)
    async with _worker(env):
        h = await after._start_with(env, language=language)

        async def refused_once():
            return _words("merge.asks-again", language, commit=READ[:10],
                          why=REFUSAL) in await _note(h)
        await gate._until("the first refusal said at the gate", refused_once)
        assert (await after._gate(h)).get("auto") is True and after._the_tellings() == []

        await _when(env, after._the_tellings)
        await _looks_go_on(env)
        assert _commits() == [READ] * 3, "a refused merge was asked for for ever"
        assert _told(THE_FORGE_REFUSED, language).detail == REFUSAL
        assert REFUSAL in await _note(h)
        assert head._READS == [], "nothing was pushed, and a reading was paid for"
        assert not await after._is_stale(h), "nothing was pushed, and the verdict was dropped"

        # their Merge asks afresh: one more refusal is the first of theirs
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert done.state is JobState.MERGED and len(_REQUESTS) == 5
    assert len(after._the_tellings()) == 1


# ── a build that expired under a base that moved ────────────────────────────────────────────────

async def test_an_expired_build_is_run_again_and_the_commit_goes_in_when_it_passes(env):
    """`test_a_build_that_expired_when_the_base_moved_is_run_again` pins the rule, for every project;
    here nothing is armed, so what follows the build is this watch's request."""
    gate._CI[0], gate._MSTATE[0] = EXPIRED, "blocked"
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: _RUNS)
        assert _REQUESTS == [] and (await after._gate(h)).get("auto") is True
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        done = await head._merged(h)
    assert done.state is JobState.MERGED and len(_RUNS) == 1 and _commits() == [READ]


async def test_another_order_has_an_expired_build_asked_for_afresh(env):
    """Their Merge on this road asks nothing of the forge itself, so it must say so here too."""
    gate._CI[0], gate._MSTATE[0] = EXPIRED, "blocked"

    @activity.defn(name="run_the_expired_build_again")
    async def starts_nothing(inp: MergeCheckInput) -> str:
        _RUNS.append(inp)
        return ""

    mocks = [m for m in MOCKS if getattr(m, "__temporal_activity_definition").name
             != "run_the_expired_build_again"]
    async with after._worker(env, [*mocks, starts_nothing]):
        h = await gate._start(env.client)
        await _when(env, _notices)
        assert len(_RUNS) == 3
        await answer_merge_gate(h, "merge", "", "ana")
        await _when(env, lambda: len(_RUNS) == 6)
        await h.terminate("done")


# ── a base that requires no build ───────────────────────────────────────────────────────────────

@LANGUAGES
async def test_with_no_build_required_the_factory_merges_nothing_and_a_person_can(env, language):
    """The setting is refused there (`beeverforge doctor`); a policy taken away later is met here."""
    gate._CI[0] = NO_BUILD
    async with _worker(env):
        h = await after._start_with(env, language=language)
        await _when(env, after._the_tellings)
        await _looks_go_on(env)
        assert _REQUESTS == [] and _only_by_its_commit()
        _told(NOTHING_VERIFIES_IT, language)
        assert _words(f"job.after-a-pass.because.{NOTHING_VERIFIES_IT}",
                      language) in await _note(h)

        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert done.state is JobState.MERGED and _commits() == [READ]


async def test_a_pull_request_no_check_has_looked_at_yet_is_given_its_time(env):
    gate._CI[0] = NOTHING
    async with _worker(env):
        h = await gate._start(env.client)
        await _looks_go_on(env, 9)
        assert after._the_tellings() == [] and _REQUESTS == []
        await _when(env, after._the_tellings)
        assert _told(NOTHING_VERIFIES_IT) and _REQUESTS == []
        await h.terminate("done")


# ── after a pass, and on a reading ──────────────────────────────────────────────────────────────

async def test_a_pass_whose_head_nothing_read_is_merged_at_the_commit_the_forge_shows(env):
    """With no review, the commit read before the pass is not what the person is looking at."""
    gate._CI[0], _AT[0] = gate.RED, THEIRS
    after._REPAIRS_SAY.append({"ci": GREEN})
    async with _worker(env):
        h = await after._start_with(env, review=False)
        await _when(env, after._the_tellings)
        await _looks_go_on(env, 3)
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert _commits() == [THEIRS]
    # …and the card says that the commit they merged is not the one a review read
    assert done.merged_by == "ana" and not done.merged_by_hand
    assert f"{THEIRS[:10]}, and it is not the one the review read" in done.note, done.note


async def test_a_persons_merge_of_the_commit_the_review_read_says_nothing_more(env):
    head._AUTO[0], gate._CI[0] = False, GREEN
    async with _worker(env):
        h = await gate._start(env.client)
        await _looks_go_on(env)
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    assert _commits() == [READ] and "the review read" not in (done.note or ""), done.note


async def test_a_pass_that_pushed_nothing_leaves_the_commit_to_be_merged(env):
    gate._CI[0] = gate.RED
    after._REPAIRS_SAY.append({"code_changed": False, "ci": GREEN})
    async with _worker(env):
        done = await head._merged(await gate._start(env.client))
    assert done.state is JobState.MERGED and _commits() == [READ] and head._SAID == []


async def test_a_yes_given_while_a_check_is_red_is_not_used_for_the_repair_that_follows(env):
    """E2: the person pressed Merge, and a repair pushed another head."""
    head._AUTO[0], gate._CI[0], gate._MSTATE[0] = False, RUNNING, "blocked"
    after._REPAIRS_SAY.append({"ci": GREEN})
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "merge", "", "ana")
        gate._CI[0] = gate.RED
        await _when(env, after._the_tellings)
        gate._MSTATE[0] = "clean"
        await _looks_go_on(env)
        assert _REQUESTS == [] and _only_by_its_commit()
        assert (await after._gate(h)).get("auto") is False
        await h.terminate("done")


async def test_a_pass_at_the_merge_of_the_walk_is_read_and_is_a_persons(env):
    after._FIRST.update(pushed_after_review=A_PASS_AT_THE_MERGE)
    head._AUTO[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(head._READS) == 1)
        await _looks_go_on(env, 4)
        assert _REQUESTS == []
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [PUSHED]


async def test_the_policy_merges_the_commit_a_re_review_read_and_only_behind_a_required_build(env):
    head._AUTO[0], gate._MSTATE[0], gate._CI[0] = False, "blocked", RUNNING
    _READS[0] = READ    # the commit the job held: a push by somebody else is a person's
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, lambda: len(head._READS) == 1)
        gate._CI[0], gate._MSTATE[0] = NO_BUILD, "clean"
        await _when(env, after._the_tellings)
        assert _REQUESTS == [], "the policy merged where nothing on the forge verifies it"
        assert [t.after_a_pass for t in after._the_tellings()] == [NOTHING_VERIFIES_IT]
        await h.terminate("done")


async def test_the_policy_merges_the_commit_a_re_review_read(env):
    head._AUTO[0], gate._MSTATE[0], gate._CI[0] = False, "blocked", RUNNING
    _READS[0] = READ    # the commit the job held: a push by somebody else is a person's
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, lambda: len(head._READS) == 1)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        _ANSWERS.append(THE_HEAD_MOVED)
        await _when(env, after._the_tellings)
        assert _commits() == [READ]
        # the policy's, not a person's yes: nobody's Merge is said to be taken back
        assert [(t.after_a_pass, t.taken_back) for t in after._the_tellings()] == [
            (PUSHED_SINCE_IT_WAS_READ, [])]
        await h.terminate("done")


@pytest.mark.parametrize("named", ["", None], ids=["an empty name", "no name at all"])
async def test_a_reading_that_names_no_commit_lets_the_policy_merge_nothing(env, named):
    """The box could not say which commit it read, and somebody had pushed in between: the policy
    asked for the commit the forge showed then, which nobody had read. A person's Merge still does:
    theirs is of what they see."""
    head._AUTO[0], gate._MSTATE[0], gate._CI[0] = False, "blocked", RUNNING
    _READS[0], _AT[0] = named, THEIRS
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await answer_merge_gate(h, "review", "", "ana")
        await _when(env, lambda: len(head._READS) == 1)
        gate._CI[0], gate._MSTATE[0] = GREEN, "clean"
        await _looks_go_on(env)
        assert _REQUESTS == [], "a commit no reading named was merged by the policy"
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    assert _commits() == [THEIRS]


# ── the project's named check ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("passed_on", "asked"), [(READ, [READ]), (PUSHED, [])],
                         ids=["the commit that was read", "another commit"])
async def test_the_named_check_decides_for_the_commit_it_passed_on(env, monkeypatch, passed_on,
                                                                  asked):
    head._AUTO[0], gate._MSTATE[0] = False, f"settled@{passed_on}"
    async with _worker(env):
        h = await gate._start(env.client)
        if asked:
            await head._merged(h)
        else:
            await _looks_go_on(env)
            await h.terminate("done")
    assert _commits() == asked and _only_by_its_commit()


# ── what went in is compared with what was named ────────────────────────────────────────────────

@LANGUAGES
async def test_a_merge_of_another_commit_is_said_at_once(env, language):
    _AT[0] = PUSHED
    async with _worker(env):
        done = await head._merged(await after._start_with(env, language=language))
    said = _words("merge.another-commit", language, issue="12", pr=after.PR, went=PUSHED[:10],
                  named=READ[:10])
    assert done.state is JobState.MERGED and len(_LOOKED) == 1
    assert _notices() == [said]
    assert any(said in note for _, note in gate._SETTLED), "the card does not say it"


@pytest.mark.parametrize("at", [READ, ""], ids=["the same", "not said by the forge"])
async def test_a_merge_of_the_commit_named_or_one_nobody_can_read_alarms_nobody(env, at):
    _AT[0] = at
    async with _worker(env):
        await head._merged(await gate._start(env.client))
    assert len(_LOOKED) == 1
    assert _notices() == []


async def test_a_merge_a_person_makes_on_the_forge_is_not_compared(env):
    """Nothing was asked for by the job, so there is no commit it answers for: the commit that went
    in is read back once, to be named on the card, and no alarm is raised for a difference."""
    head._AUTO[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        gate._MERGED.append(after.PR)
        await head._merged(h)
    assert len(_LOOKED) == 1 and _notices() == []


# ── replay ──────────────────────────────────────────────────────────────────────────────────────

async def test_a_job_on_this_road_replays_its_own_history(env):
    _ANSWERS.extend([REFUSAL, THE_HEAD_MOVED])
    async with _worker(env):
        h = await gate._start(env.client)
        await _when(env, lambda: len(head._READS) == 1 and len(head._SAID) == 2)
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)
    history = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
