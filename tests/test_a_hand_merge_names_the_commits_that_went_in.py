# ruff: noqa: F811 — fixtures, imported by name
"""A pull request merged by hand after a person's push says which commit went in, which the review
read and which the checks ran on, and in plain words when they differ; the body of the pull request
says which commit its checks ran on.

Runs the REAL `JobWorkflow` on Temporal's time-skipping server, on the harness of
`test_a_merge_made_by_hand_at_the_gate_names_who`, with the forge's read-back of the commit faked.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_merge_made_by_hand_at_the_gate_names_who as hand
import test_the_requesters_loop_walks_through_the_door as loop
import test_walking_skeleton as spine
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.worker import Worker

from beeverforge.contracts import JobState, Manifest, RunResult, ValidationResult
from beeverforge.contracts.review import ReviewResult
from beeverforge.contracts.run import PassAccount
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import JobParams, MergeCheckInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead import voice as tl_voice

pytestmark = pytest.mark.owns_its_engine

# The fixtures of the neighbouring test, shared by name.
_fresh = hand._fresh
env = hand.env
deployment = loop.deployment

READ, RAN, PUSHED = "a" * 40, "b" * 40, "c" * 40
WENT: dict = {}
APPROVED = ReviewResult(decision="approved", score=90)


@activity.defn(name="run_job")
async def opens(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=WENT.get("state", JobState.PR_OPEN), pr_url=hand.PR,
                     read_commit=WENT.get("read", READ), validated_head=WENT.get("ran", RAN),
                     review=WENT.get("review", APPROVED), agent_passes=WENT.get("passes", []),
                     auto_merge=bool(hand.FORGE["auto"]))


@activity.defn(name="the_commit_it_is_at")
async def went_in(inp: MergeCheckInput) -> str:
    if WENT.get("fails"):
        raise RuntimeError("the forge did not answer")
    return WENT["at"]


@activity.defn(name="check_pr_status")
async def polled(inp: MergeCheckInput) -> str:
    """Where the ending watch is to see the merge, the job's own poll never does."""
    return "open" if hand.FORGE.get("watch") == "merged" else hand.FORGE["status"]


@pytest.fixture(autouse=True)
def _went():
    WENT.clear()
    kept = list(hand.QUIET)
    hand.QUIET[0] = opens
    hand.QUIET[hand.QUIET.index(hand.forge_status)] = polled
    hand.QUIET.append(went_in)
    yield
    hand.QUIET[:] = kept


async def test_a_merge_of_a_commit_nobody_read_names_the_three_and_the_card_event_says_by_hand(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT["at"] = PUSHED

    result = await hand._run(env)

    assert result.merged_by == "Rui Costa" and result.merged_by_hand
    for commit in (PUSHED, READ, RAN):
        assert commit[:10] in result.note, result.note
    assert "not the one the review read" in result.note, result.note
    assert "Nobody" not in result.note, "the person who merged may have read it"
    assert "Rui Costa" in result.note and "outside this job" in result.note
    assert [(t.merged_by, t.merged_by_hand) for t in hand.TOLD] == [("Rui Costa", True)]
    assert "outside this job" in hand.TOLD[0].note and PUSHED[:10] in hand.TOLD[0].note


async def test_a_merge_of_the_commit_that_was_read_says_so_and_writes_nothing_more(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=READ, ran=READ)

    result = await hand._run(env)

    assert tl_voice.say(tl_voice.NARRATION, "merge.by-hand.not-as-read", "en") not in result.note
    assert "not the one the review read" not in result.note
    assert f"{READ[:10]}, is the one the review read" in result.note, result.note


async def test_the_checks_on_another_commit_than_the_one_merged_and_read_is_said(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=READ, ran=RAN)

    result = await hand._run(env)

    assert "not the one the review read" not in result.note, result.note
    assert f"{READ[:10]}, is the one the review read, but the checks ran on {RAN[:10]}" \
        in result.note, result.note
    assert "checks ran on it too" not in result.note


async def test_a_checks_commit_nobody_knows_is_not_said_to_be_the_merged_one(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=READ, ran="")

    result = await hand._run(env)

    assert "checks ran on it too" not in result.note, result.note
    assert "the commit the checks ran on is not known" in result.note, result.note


async def test_a_review_whose_commit_is_not_known_is_not_said_to_have_read_nothing(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=PUSHED, read=None, ran="")

    result = await hand._run(env)

    assert "the commit the review read is not known" in result.note, result.note
    assert "no review read it" not in result.note and "Nobody read" not in result.note


async def test_a_card_as_a_person_merge_really_leaves_it_names_what_the_last_pass_pushed(env):
    """`read_commit` None and `read_at` "": the head a pass pushed is what the review read."""
    hand.FORGE.update(by="Rui Costa", mine=False)
    passes = [PassAccount(kind="review repair", words="fixed", head=READ)]
    WENT.update(at=PUSHED, read=None, ran="", passes=passes)

    result = await hand._run(env)

    assert f"the review read {READ[:10]}" in result.note, result.note
    assert "not the one the review read" in result.note


async def test_a_reviewed_card_with_only_the_checks_commit_names_it_as_the_one_read(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=PUSHED, read=None, ran=RAN)

    result = await hand._run(env)

    assert f"the review read {RAN[:10]}" in result.note, result.note


@pytest.mark.parametrize("went", [PUSHED, RAN])
async def test_a_card_nobody_reviewed_but_checked_does_not_say_a_review_read_the_checks_commit(
        env, went):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=went, read=None, ran=RAN, review=None)

    result = await hand._run(env)

    assert "no review read it" in result.note, result.note
    assert "the review read" not in result.note, result.note


@pytest.mark.parametrize("went", [PUSHED, READ])
@pytest.mark.parametrize("watch", ["", "merged"], ids=["the-poll", "the-ending-watch"])
async def test_a_project_with_its_review_off_never_says_a_review_read_the_commit_to_merge(
        env, went, watch):
    """Where the policy merges, the run names the commit to merge whether or not a review ran."""
    hand.FORGE.update(by="Rui Costa", mine=False, watch=watch)
    WENT.update(at=went, read=READ, ran=READ, review=None)

    result = await hand._run(env)

    assert "no review read it" in result.note, result.note
    assert "the review read" not in result.note, result.note


@pytest.mark.parametrize("stopped", [
    {"did_not_complete": True, "summary": "the review did not complete"},
    {"pause_reason": "a usage limit", "summary": "the review paused"}])
@pytest.mark.parametrize("went", [PUSHED, RAN])
async def test_a_review_that_judged_nothing_is_not_said_to_have_read_the_commit(
        env, stopped, went):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=went, read=RAN, ran=RAN,
                review=ReviewResult(decision="rejected", score=0, **stopped))

    result = await hand._run(env)

    assert "no review read it" in result.note, result.note
    assert "the review read" not in result.note, result.note


async def test_a_card_nobody_reviewed_says_no_review_read_the_commit(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=PUSHED, read=None, ran="", review=None)

    result = await hand._run(env)

    assert "no review read it" in result.note, result.note


async def test_the_ending_watch_seeing_the_merge_first_names_the_commits_too(env):
    hand.FORGE.update(by="Rui Costa", mine=False, watch="merged")
    WENT["at"] = PUSHED

    result = await hand._run(env)

    assert result.merged_by_hand and result.merged_by == "Rui Costa"
    for commit in (PUSHED, READ, RAN):
        assert commit[:10] in result.note, result.note
    assert "not the one the review read" in result.note


async def test_the_note_of_a_hand_merge_is_in_the_projects_language(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT["at"] = PUSHED

    result = await hand._run(env, language="pt-BR")

    assert "foi mesclado à mão" in result.note and "was merged by hand" not in result.note
    assert "O commit que entrou" in result.note, result.note


@pytest.mark.parametrize(("who", "mine", "says"), [
    ("Rui Costa", False, {"en": "was merged by Rui Costa, outside this job, so the job ended here",
                          "pt-BR": "foi mesclado por Rui Costa, fora deste job, então o job"}),
    ("", None, {"en": "was merged by an account the forge does not name while the job waited, so",
                "pt-BR": "por uma conta que o forge não identifica enquanto o job esperava"})])
@pytest.mark.parametrize("language", ["en", "pt-BR"])
async def test_a_merge_made_while_the_job_was_parked_names_the_commits_in_the_projects_language(
        env, who, mine, says, language):
    hand.FORGE.update(by=who, mine=mine, watch="merged")
    WENT.update(at=PUSHED, state=JobState.ON_HOLD)

    result = await hand._run(env, language=language)

    assert result.merged_by_hand and says[language] in result.note, result.note
    went = {"en": "The commit that went in", "pt-BR": "O commit que entrou"}
    assert went[language] in result.note, result.note
    assert all(c[:10] in result.note for c in (PUSHED, READ, RAN)), result.note
    if language != "en":
        assert " was merged" not in result.note and "the job" not in result.note, result.note


@pytest.mark.parametrize("fails", [True, False], ids=["read-fails", "forge-says-nothing"])
async def test_a_failed_read_back_writes_the_note_without_the_commit_and_the_job_goes_on(env,
                                                                                        fails):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at="", fails=fails)

    result = await hand._run(env)

    assert result.state == JobState.MERGED and result.merged_by_hand
    assert "Rui Costa" in result.note and "commit that went in" not in result.note, result.note


@activity.defn(name="merge_pr_saying_why")
async def lands_it(inp: MergeCheckInput) -> str:
    WENT["asked_at"] = inp.head
    return ""


@activity.defn(name="pr_mergeable_state")
async def clean(inp: MergeCheckInput) -> str:
    return "clean" if "asked_at" in WENT else "blocked"


@activity.defn(name="force_merge_pr")
async def the_watch_lands_it(inp: MergeCheckInput) -> bool:
    WENT["by_the_watch"], hand.FORGE["status"] = True, "merged"
    return True


async def _merge_at_the_gate(env, language: str = "") -> RunResult:
    """A person presses Merge at the job's own gate, and it lands a moment later: the forge lands
    it, or the watch does when the forge calls it clean and leaves it there."""
    hand.QUIET.extend([lands_it, SEAL_CHECK, the_watch_lands_it])
    if hand.FORGE["watch"] == "completes":
        hand.QUIET[hand.QUIET.index(hand.blocked)] = clean
    async with Worker(env.client, task_queue=hand.TQ, workflows=[JobWorkflow],
                      activities=hand.QUIET):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="10", promote=False, language=language),
            id=tv.job_id("p", "10"), task_queue=hand.TQ)
        await env.sleep(timedelta(minutes=5))
        await answer_merge_gate(h, "merge", by="ana")
        if hand.FORGE["watch"] != "completes":
            await env.sleep(timedelta(minutes=5))
            hand.FORGE["status"] = "merged"
        done = await h.result()
    if WENT["read"] is None:
        assert WENT["asked_at"] == ""   # nothing held the merge to a commit
    assert bool(WENT.get("by_the_watch")) is (hand.FORGE["watch"] == "completes")
    return done


@pytest.mark.parametrize("watch", ["", "merged", "completes"])
@pytest.mark.parametrize(("at", "says"), [
    (PUSHED, {"en": "not the one the review read", "pt-BR": "não é o que a revisão leu"}),
    (RAN, {"en": "is the one the review read", "pt-BR": "é o que a revisão leu"})])
@pytest.mark.parametrize("language", ["en", "pt-BR"])
async def test_a_persons_merge_at_the_gate_of_a_project_people_merge_names_the_commits_too(
        env, watch, at, says, language):
    """Where the policy leaves every merge to a person the run names no commit to merge, so the
    branch goes in as it stands: a commit pushed after the review goes in, and the card says it."""
    hand.FORGE.update(by="the factory", mine=True, watch=watch)
    WENT.update(at=at, read=None, ran=RAN)

    result = await _merge_at_the_gate(env, language)

    assert result.state == JobState.MERGED and not result.merged_by_hand
    assert at[:10] in result.note and says[language] in result.note, result.note


@pytest.mark.parametrize("fails", [True, False], ids=["read-fails", "forge-says-nothing"])
async def test_a_merge_at_the_gate_whose_commit_cannot_be_read_back_still_says_who_asked(
        env, fails):
    hand.FORGE.update(by="the factory", mine=True, watch="")
    WENT.update(at="", read=None, ran=RAN, fails=fails)

    result = await _merge_at_the_gate(env)

    assert result.state == JobState.MERGED and "commit that went in" not in (result.note or "")
    assert result.merged_by == "ana" and {t.merged_by for t in hand.TOLD} == {"ana"}


async def test_a_merge_somebody_else_made_after_one_was_asked_for_at_the_gate_is_theirs(env):
    """ana's order waits for the checks; Rui completes the pull request on the forge meanwhile."""
    hand.FORGE.update(by="Rui Costa", mine=False, watch="")
    WENT.update(at=PUSHED, read=None, ran=RAN)

    result = await _merge_at_the_gate(env)

    assert (result.merged_by, result.merged_by_hand) == ("Rui Costa", True)
    assert "by hand" in result.note and "ana" not in result.note, result.note
    assert PUSHED[:10] in result.note
    [told] = hand.TOLD
    assert (told.merged_by, told.merged_by_hand, told.note) == ("Rui Costa", True, result.note)


async def test_a_merge_the_forge_cannot_place_stays_the_one_that_was_asked_for(env):
    hand.FORGE.update(by="Rui Costa", mine=None, watch="")
    WENT.update(at=PUSHED, read=None, ran=RAN)

    result = await _merge_at_the_gate(env)

    assert (result.merged_by, result.merged_by_hand) == ("ana", False)
    assert "ana" in result.note and PUSHED[:10] in result.note, result.note


@pytest.mark.parametrize("went", [READ, PUSHED], ids=["the-named-commit", "another-commit"])
async def test_somebody_elses_merge_is_theirs_where_the_order_named_the_reviewed_commit_too(
        env, went):
    """On a project whose merges name their commit, ana's Merge of the commit the review read
    waits for the checks, and Rui completes the pull request on the forge meanwhile."""
    hand.FORGE.update(by="Rui Costa", mine=False, watch="")
    WENT.update(at=went, read=READ, ran=READ)

    result = await _merge_at_the_gate(env)

    assert (result.merged_by, result.merged_by_hand) == ("Rui Costa", True)
    assert "by hand" in result.note and "ana" not in result.note, result.note
    assert went[:10] in result.note, result.note
    [told] = hand.TOLD
    assert (told.merged_by, told.merged_by_hand, told.note) == ("Rui Costa", True, result.note)


@pytest.mark.parametrize("mine", [True, None], ids=["the-factory", "cannot-be-placed"])
async def test_a_merge_of_the_reviewed_commit_somebody_asked_for_keeps_its_wording(env, mine):
    hand.FORGE.update(by="the factory", mine=mine, watch="")
    WENT.update(at=READ, read=READ, ran=READ)

    result = await _merge_at_the_gate(env)

    assert not result.merged_by_hand and "commit that went in" not in (result.note or "")
    assert [(t.merged_by, t.merged_by_hand, t.note) for t in hand.TOLD] == [("ana", False, "")]


@pytest.mark.parametrize("marked", [True, False], ids=["new-job", "job-from-before"])
async def test_a_merge_a_pass_took_back_is_credited_to_nobody(monkeypatch, marked):
    """A later merge of the project's own policy is not said to be as that person asked."""
    monkeypatch.setattr(wf.workflow, "patched", lambda _marker: marked)
    job = JobWorkflow()
    job._asked_at_the_gate, job._order_in_doubt = "ana", True

    await job._what_was_given_before()

    assert job._asked_at_the_gate == ""


async def test_a_merge_dropped_after_the_wait_for_main_is_credited_to_nobody(monkeypatch):
    async def nothing(*_args, **_kwargs) -> str:
        return ""

    job = JobWorkflow()
    monkeypatch.setattr(job, "_the_arming_is_withdrawn", nothing)
    monkeypatch.setattr(job, "_say_who_acts", nothing)
    job._asked_at_the_gate = "ana"

    await job._the_order_is_dropped(JobParams(project="p", issue="10"), RunResult(
        ticket_id="10", state=JobState.PR_OPEN), "https://x/pr/1")

    assert job._asked_at_the_gate == ""


async def test_a_pass_that_took_no_order_back_keeps_who_asked(monkeypatch):
    monkeypatch.setattr(wf.workflow, "patched", lambda _marker: True)
    job = JobWorkflow()
    job._asked_at_the_gate = "ana"

    await job._what_was_given_before()

    assert job._asked_at_the_gate == "ana"


async def test_the_jobs_own_merge_keeps_its_wording_and_asks_nothing(env):
    hand.FORGE.update(auto=True, by="Rui Costa", mine=False)
    WENT["at"] = PUSHED

    result = await hand._run(env)

    assert not result.merged_by_hand and "commit that went in" not in (result.note or "")
    assert all(not t.merged_by_hand and not t.note for t in hand.TOLD)


def test_the_pull_request_says_which_commit_its_checks_ran_on():
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9", validated_head=RAN,
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)])
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None)

    body = JobRunner._pr_body(holder, spine._sizing_ticket_id("#9"), result)

    assert body.split("## Validations")[1].lstrip().startswith(f"Checks ran on commit `{RAN[:10]}`")


async def test_the_event_of_a_hand_merge_is_written_once_however_often_the_activity_replays(
        deployment):
    """The card's door keys the `merged` row by the pull request: the activity run twice (a retry,
    a replay) leaves one row, carrying who merged and that it was by hand."""
    from temporalio.testing import ActivityEnvironment

    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.runtime.temporal import activities as acts
    from beeverforge.runtime.temporal.activities import _tracker_for
    from beeverforge.runtime.temporal.io import MergedInput

    ref = loop._filed(deployment)
    build_board(deployment).set_column(issue=ref, issue_url="", name="TO-DO")
    build_tracker(deployment).set_state(ref, JobState.IMPLEMENTING)
    transition(deployment, ref, CardEvent.PR_OPENED, by="the workflow", tracker=_tracker_for(deployment),
               facts={"pr_url": hand.PR, "review": "", "needs_person": True, "note": "",
                      "preview_url": ""})
    said = "https://github.com/acme/app/pull/31 was merged by hand, outside this job"
    merged = MergedInput(project=deployment.name, issue=ref, pr_url=hand.PR, merged_by="Rui Costa",
                         merged_by_hand=True, note=said)

    for _ in range(2):
        await ActivityEnvironment().run(acts.tell_the_requester_it_merged, merged)

    rows = [r for r in loop._history(deployment, ref).rows if r.event == "merged"]
    assert len(rows) == 1, [r.event for r in loop._history(deployment, ref).rows]
    assert "Rui Costa" in str(rows[0]) and "outside this job" in str(rows[0])
    assert rows[0].facts["merged_by_hand"] is True
