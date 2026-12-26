"""A criterion the review found unmet is sent back, at most twice, before the merge is put to a
person, by the platform's own rule.

Observed on a deployment: a change waited hours at the merge with one criterion not met. The review
had said what was missing, one more pass would have written it, and the person asked could only ask
for that pass. Later, on the same setup, one change was sent back and the next was not: the rule
asked the reviewing model who could settle it, and the model had left that empty.

What is held here: the Tech Lead asks for a pass with the review's findings as its instruction,
the new head is read, and a second pass is asked for when something is still unmet. What decides is
what the review found, never its word on who settles it. Not when nothing it found can be opened and
it calls it a decision, not when the change touched a protected path, not past the passes the
project allows, not after a person answered, and never again for a pass that pushed nothing.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import asyncio

import pytest
import test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself as ended
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker
from test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    PR,
    W,
    _hours,
    _until,
    env,
    world,
)

from beeverforge.contracts import (
    AcceptanceCheck,
    Finding,
    JobState,
    ReviewResult,
    RunResult,
    ValidationResult,
)
from beeverforge.contracts.run import NamedTest
from beeverforge.review import settles
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    AdjustedInput,
    AdjustInput,
    JobParams,
    MergeCheckInput,
    ReReviewSaidInput,
    ReviewPassInput,
    RunJobInput,
    WhoActsInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

CRITERIA = ["The export lists every row", "An empty export says so"]
WHERE = "app/export.py:40 returns before the message is written"


def _review(second: str = "failed", settled_by: str | None = "pass") -> ReviewResult:
    return ReviewResult(
        decision="rejected" if second == "failed" else "approved", score=60, summary="read",
        acceptance=[
            AcceptanceCheck(criterion=f"1. {CRITERIA[0]}", status="passed",
                            evidence="app/export.py:12"),
            AcceptanceCheck(criterion=f"2. {CRITERIA[1]}", status=second, evidence=WHERE,
                            settled_by=settled_by if second == "failed" else None)],
        findings=[Finding(severity="high", description="the empty case writes nothing",
                          file="app/export.py", criterion="2")] if second == "failed" else [])


def _run(review: ReviewResult | None = None, **more) -> RunResult:
    return RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR,
                     review=review or _review(), proofs=["reading", "reading"], criteria=CRITERIA,
                     validations=[ValidationResult(name="test", command="pytest", exit_code=0,
                                                   passed=True)], **more)


class Gate:
    def __init__(self) -> None:
        self.first = _run()
        self.after = _review("passed")
        #: what each reading hands back, in turn, before `after`
        self.then: list[ReviewResult] = []
        self.back: dict = {}
        self.commented: list[ReReviewSaidInput] = []
        self.pushes = True
        self.not_pushed = ""
        self.asked: list[AdjustInput] = []
        self.adjusted: list[AdjustedInput] = []
        self.during: list[dict] = []
        self.said: list[WhoActsInput] = []
        self.policy_merges = False
        self.orders = 0
        self.handle = None
        self.told: list = []


G = Gate()


@pytest.fixture(autouse=True)
def gate(world):
    G.__init__()
    return G


@activity.defn(name="run_job")
async def ran(inp: RunJobInput) -> RunResult:
    return G.first


@activity.defn(name="adjust_pr")
async def adjusts(inp: AdjustInput) -> RunResult:
    G.asked.append(inp)
    h = ended_client.get_workflow_handle(activity.info().workflow_id)
    G.during.append(await h.query(JobWorkflow.awaiting_merge) or {})
    return RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR, code_changed=G.pushes,
                     not_pushed=G.not_pushed)


@activity.defn(name="review_pr")
async def reads(inp: ReviewPassInput) -> RunResult:
    assert inp.asked == [], "the Tech Lead's own pass was told as what a person asked for"
    return RunResult(**{
        "ticket_id": "10", "state": JobState.PR_OPEN, "pr_url": PR, "code_changed": False,
        "review": G.then.pop(0) if G.then else G.after, "auto_merge": G.policy_merges,
        # which criterion a review's check is about is read off the card, as the reading does
        "reading_criteria": CRITERIA, **G.back})


@activity.defn(name="tell_the_requester")
async def tells(inp) -> bool:
    G.told.append(inp)
    return True


@activity.defn(name="card_adjusted")
async def adjusted(inp: AdjustedInput) -> str:
    G.adjusted.append(inp)
    return "told"


@activity.defn(name="say_the_re_review")
async def said(inp: ReReviewSaidInput) -> bool:
    G.commented.append(inp)
    return True


@activity.defn(name="say_who_acts")
async def says(inp: WhoActsInput) -> bool:
    G.said.append(inp)
    return True


@activity.defn(name="merge_pr_saying_why")
async def merges(inp) -> str:
    G.orders += 1
    W.forge.says = [(activity.info().scheduled_time, "merged")]
    return ""


def _name(fn) -> str:
    return getattr(fn, "__temporal_activity_definition").name


OURS = [ran, adjusts, reads, adjusted, said, says, merges, tells, SEAL_CHECK]
MOCKS = [*(m for m in ended.MOCKS if _name(m) not in {_name(o) for o in OURS}), *OURS]
ended_client = None


def _worker(env: WorkflowEnvironment, **kw):
    global ended_client
    ended_client = env.client
    return Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS, activities=MOCKS, **kw)


async def _start(env, **params):
    import uuid

    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="10", promote=False, **params),
        id=f"job-10-{uuid.uuid4()}", task_queue=ended.TQ)


async def _the_gate(h) -> dict:
    async def open_() -> bool:
        seen = await h.query(JobWorkflow.awaiting_merge) or {}
        return bool(seen.get("gate_live")) and not seen.get("working")
    await _until(open_, "the merge is put to a person")
    return await h.query(JobWorkflow.awaiting_merge)


# ── one pass, and then the person ───────────────────────────────────────────────────────────────

async def test_the_pass_carries_the_findings_and_the_person_is_asked_after_it(env):
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await _hours(env, 2)
        await h.terminate()
    [asked] = G.asked
    assert asked.by == wf.THE_TECH_LEAD
    assert CRITERIA[1] in asked.instruction and WHERE in asked.instruction
    assert "the empty case writes nothing" in asked.instruction
    assert CRITERIA[0] not in asked.instruction, "a criterion that was met was sent back too"
    assert gate["adjusts_left"] == gate["adjust_passes"], "the person lost a pass to the factory's"
    assert gate["factory_passes"] == 1, "the factory's pass was not said apart"
    assert G.orders == 0, "it merged what is a person's to merge"


async def test_while_it_runs_the_job_says_the_tech_lead_is_on_it_and_since_when(env):
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await h.terminate()
    [during] = G.during
    assert during["working"] is True
    assert (during["acting"]["who"], during["acting"]["doing"]) == (
        "tech_lead", "settling_the_review")
    assert during["acting"]["since"] and during["acting"]["tries"] == 0
    assert "acting" not in gate, "the review is met and the Tech Lead is still said to be on it"


async def test_a_criterion_still_unmet_after_two_is_the_person_s_with_what_was_tried(env):
    G.after = _review()
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await _hours(env, 2)
        await h.terminate()
    assert [a.by for a in G.asked] == [wf.THE_TECH_LEAD] * 2
    assert (gate["acting"]["who"], gate["acting"]["doing"], gate["acting"]["tries"]) == (
        "person", "tried", 2)
    assert gate["adjusts_left"] == gate["adjust_passes"] == 2, "the person's passes were spent"
    assert gate["factory_passes"] == 2, "the factory's two were not said apart"
    # nobody is told that it is theirs between the two, and the card is told after the second
    assert [(c.sent_back, c.after_a_pass, c.told) for c in G.commented] == [
        (True, "", False), (False, "settled", False)]


async def test_a_job_whose_first_was_sent_before_there_was_a_second_leaves_the_rest_to_them(
        env, monkeypatch):
    from temporalio import workflow as tw

    real, G.after = tw.patched, _review()
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name.startswith(wf._A_SECOND_PASS_BEFORE_A_PERSON) else real(name))
        async with _worker(env, max_cached_workflows=0):
            h = await _start(env)
            gate = await _the_gate(h)
            recorded = await h.fetch_history()
    assert len(G.asked) == 1 and gate["acting"]["tries"] == 1
    await Replayer(workflows=ended.FLOWS, data_converter=pydantic_data_converter
                   ).replay_workflow(recorded)
    async with _worker(env):
        await _hours(env, 1)
        await h.terminate()
    assert len(G.asked) == 1, "a second pass was sent in a job that had told them it was theirs"


async def test_the_second_is_sent_with_what_the_first_left(env):
    other = _review()
    other.acceptance[1].evidence = "app/export.py:51 writes it twice"
    G.then = [other]
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await h.terminate()
    first, second = G.asked
    assert WHERE in first.instruction and "app/export.py:51 writes it twice" in second.instruction
    assert first.attempt != second.attempt and "acting" not in gate


@pytest.mark.parametrize("budget,passes", [(1, 2), (3, 2)], ids=["one is theirs", "two at most"])
async def test_they_are_counted_apart_from_the_persons_and_never_more_than_two(
        env, budget, passes):
    G.after = _review()
    async with _worker(env):
        h = await _start(env, adjust_passes=budget)
        gate = await _the_gate(h)
        await _hours(env, 2)
        await h.terminate()
    assert len(G.asked) == passes and gate["acting"]["tries"] == passes


async def test_a_person_who_answers_while_the_first_is_read_is_not_followed_by_a_second(env):
    G.after = _review()
    reading, go_on = asyncio.Event(), asyncio.Event()

    @activity.defn(name="review_pr")
    async def held(inp: ReviewPassInput) -> RunResult:
        reading.set()
        await go_on.wait()
        return await reads(inp)

    global ended_client
    ended_client = env.client
    async with Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS,
                      activities=[*(m for m in MOCKS if _name(m) != "review_pr"), held]):
        h = await _start(env)
        await asyncio.wait_for(reading.wait(), timeout=60)
        await answer_merge_gate(h, "merge", "", "ana")
        go_on.set()
        result = await asyncio.wait_for(h.result(), timeout=60)     # not the watch's deadline
    assert result.state == JobState.MERGED and len(G.asked) == 1 and G.orders == 1


async def test_what_a_pass_took_from_the_tests_is_not_sent_back_for_another(env):
    """Another pass does not undo that: the merge is a person's."""
    G.after = _review()
    G.back = {"left_to_a_person": [{"why": "pass-tests", "what": ["tests/test_export.py"]}]}
    async with _worker(env):
        h = await _start(env)
        await _the_gate(h)
        await _hours(env, 1)
        await h.terminate()
    assert len(G.asked) == 1


async def test_on_a_project_that_takes_the_commit_that_was_read_what_it_settled_goes_in(env):
    """The person was never asked: the review found one criterion unmet, the pass settled it, and the
    new review approved that commit."""
    G.first = _run().model_copy(update={"read_commit": "a" * 40})
    G.then = [_review()]
    G.policy_merges, merged = True, []
    G.back = {"read_commit": "b" * 40, "left_to_a_person": []}

    @activity.defn(name="review_pr")
    async def whole(inp: ReviewPassInput) -> RunResult:
        assert inp.first == "a" * 40
        got = await reads(inp)
        unmet = got.review.decision == "rejected"
        return got.model_copy(update={"auto_merge": not unmet, "left_to_a_person": [
            wf.LeftToAPerson(why="not-met", what=["2"])] if unmet else []})

    @activity.defn(name="read_ci_checks")
    async def green(inp: MergeCheckInput):
        from beeverforge.contracts.checks import CiDecision

        return CiDecision(verdict="success", verified_on_the_forge=True)

    @activity.defn(name="pr_mergeable_state")
    async def clean(inp: MergeCheckInput) -> str:
        return "clean"

    @activity.defn(name="complete_the_commit")
    async def completes(inp: MergeCheckInput) -> str:
        merged.append(inp.head)
        W.forge.says = [(activity.info().scheduled_time, "merged")]
        return ""

    @activity.defn(name="the_commit_it_is_at")
    async def at(inp: MergeCheckInput) -> str:
        return merged[-1] if merged else ""

    ours = [whole, green, clean, completes, at]
    global ended_client
    ended_client = env.client
    async with Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS, activities=[
            *(m for m in MOCKS if _name(m) not in {_name(o) for o in ours}), *ours]):
        h = await _start(env)
        result = await asyncio.wait_for(h.result(), timeout=60)     # not the watch's deadline
    assert result.state == JobState.MERGED, result.note
    assert merged == ["b" * 40] and G.orders == 0
    assert len(G.asked) == 2
    assert [(c.sent_back, c.merges) for c in G.commented] == [(True, False), (False, True)]


async def test_a_pass_that_changed_nothing_is_said_on_the_card(env):
    G.pushes = False
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await h.terminate()
    assert [s.said for s in G.said] == ["review.unsettled"]
    assert gate["acting"]["who"] == "person" and G.adjusted == []


async def test_a_project_whose_policy_merges_leaves_it_to_the_person_after_the_pass(env):
    """The policy merged what the Tech Lead's pass left, until a pass left the merge to a person."""
    G.policy_merges = True
    async with _worker(env):
        h = await _start(env)
        await _the_gate(h)
        await _hours(env, 1)
        assert len(G.asked) == 1 and G.orders == 0

        await answer_merge_gate(h, "merge", "", "ana")
        result = await h.result()
    assert result.state == JobState.MERGED and G.orders == 1


# ── when nobody but a person can settle it ──────────────────────────────────────────────────────

def _a_decision() -> ReviewResult:
    """Called a decision, and nothing found about it names anything a pass could open."""
    review = _review(settled_by="decision")
    review.acceptance[1].evidence = "the card and the agreed rule disagree on what empty means"
    return review.model_copy(update={"findings": []})


@pytest.mark.parametrize("first,params", [
    (_run(_a_decision()), {}),
    (_run(_review("passed")), {}),
    (_run(protected_hits=[".beeverforge/project.yaml"]), {}),
    (_run(floor_unreadable=True), {}),
    (_run(diff_unreadable=True), {}),
    (_run(), {"adjust_passes": 0}),
    (_run(), {"review": False}),
], ids=["a decision", "nothing unmet", "a protected path",
        "a floor nobody could read", "a diff nobody could read", "no pass left", "no reviewer"])
async def test_no_pass_is_sent(env, first, params):
    G.first = first
    async with _worker(env):
        h = await _start(env, **params)
        gate = await _the_gate(h)
        await _hours(env, 1)
        await h.terminate()
    assert G.asked == [] and "acting" not in gate


async def test_a_person_who_answered_first_is_not_followed_by_a_pass_nobody_asked_for(env):
    """The person asked for their own pass, and what it left unmet is theirs: the passes are
    the project's budget, and the Tech Lead's comes before the question, never after it."""
    G.first, G.after = _run(_review("passed")), _review()
    async with _worker(env):
        h = await _start(env)
        await _the_gate(h)
        await answer_merge_gate(h, "adjust", "say it in the header", "ana")
        await _until(lambda: len(G.asked) == 1, "the person's pass")
        await _the_gate(h)
        await _hours(env, 1)
        await h.terminate()
    assert [a.by for a in G.asked] == ["ana"]


async def test_a_job_already_at_its_gate_replays_and_is_settled_from_then_on(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False
                  if name.startswith(wf._ONE_PASS_BEFORE_A_PERSON) else real(name))
        async with _worker(env, max_cached_workflows=0):
            h = await _start(env)
            await _the_gate(h)
            await _hours(env, 2)
            before = await h.fetch_history()
    assert G.asked == [], "the recording is not of a job from before"
    replayer = Replayer(workflows=ended.FLOWS, data_converter=pydantic_data_converter)
    await replayer.replay_workflow(before)
    async with _worker(env):
        await _hours(env, 1)
        await _until(lambda: len(G.asked) == 1, "the pass")
        await _the_gate(h)
        after = await h.fetch_history()
        await h.terminate()
    await replayer.replay_workflow(after)


# ── what a pass can settle: pure ────────────────────────────────────────────────────────────────

def test_a_missing_test_is_a_pass_s_without_the_review_saying_so():
    """The platform looked for the test and it is not there (`review/plan.py`): no opinion."""
    result = _run(_review("passed")).model_copy(update={
        "proofs": ["reading", "test"], "named_tests": []})
    got = settles.by_a_pass(result)
    assert got is not None and CRITERIA[1] in got.instruction and "test" in got.instruction


def test_a_named_test_that_is_not_there_is_named_in_the_instruction():
    result = _run(_review("passed")).model_copy(update={
        "proofs": ["reading", "test"],
        "named_tests": [NamedTest(criterion=2, test="tests/test_export.py::test_empty",
                                  found=False)]})
    assert "tests/test_export.py::test_empty" in settles.by_a_pass(result).instruction


def test_one_decision_among_what_is_unmet_leaves_it_all_to_the_person():
    review = _review()
    review.acceptance[0] = AcceptanceCheck(criterion=f"1. {CRITERIA[0]}", status="failed",
                                           evidence="two records disagree", settled_by="decision")
    assert settles.by_a_pass(_run(review)) is None


@pytest.mark.parametrize("word", ["pass", "decision", None])
def test_who_settles_it_is_the_platforms_rule_and_not_the_reviews_word(word):
    """The same finding, with each thing a reviewing model may write beside it or leave out."""
    got = settles.by_a_pass(_run(_review(settled_by=word)))
    assert got is not None and WHERE in got.instruction


@pytest.mark.parametrize("evidence", [
    "src/app/export.py returns too early", "export.py:40 returns too early", "see Export.cs",
    "gate:test fails on it", "tests::test_empty is red", "test_empty does not cover it"])
def test_a_finding_that_names_something_a_pass_can_open_is_sent_back(evidence):
    review = _review(settled_by="decision").model_copy(update={"findings": []})
    review.acceptance[1].evidence = evidence
    assert settles.names_something(evidence)
    assert settles.by_a_pass(_run(review)) is not None


@pytest.mark.parametrize("finding", [
    Finding(severity="high", description="it writes nothing", file="app/export.py", criterion="2"),
    Finding(severity="high", description="app/export.py writes nothing", criterion="2")])
def test_what_a_finding_about_it_names_counts_too(finding):
    review = _a_decision().model_copy(update={"findings": [finding]})
    assert settles.by_a_pass(_run(review)) is not None
    of_another = finding.model_copy(update={"criterion": "1"})
    assert settles.by_a_pass(_run(review.model_copy(update={"findings": [of_another]}))) is None


@pytest.mark.parametrize("evidence", [
    "the requester says one thing, e.g. a message, and the rule says another", "it is unclear",
    "nobody agreed on 3.5 or 4.0"])
def test_a_sentence_that_names_nothing_is_not_read_as_a_file(evidence):
    assert not settles.names_something(evidence)


def test_something_simply_missing_has_no_file_to_name_and_is_sent_back():
    review = _review(settled_by=None).model_copy(update={"findings": []})
    review.acceptance[1].evidence = "nothing in the change does it"
    assert settles.by_a_pass(_run(review)) is not None


def test_a_criterion_a_person_verifies_by_hand_is_not_sent_and_stops_nothing_else():
    review = _review()
    review.acceptance[0] = AcceptanceCheck(criterion=f"1. {CRITERIA[0]}", status="failed",
                                           evidence="app/export.py:12", settled_by="decision")
    got = settles.by_a_pass(_run(review).model_copy(update={"proofs": ["manual-verify", "reading"]}))
    assert got is not None and CRITERIA[1] in got.instruction
    assert CRITERIA[0] not in got.instruction


def test_the_pass_is_told_to_leave_the_tests_that_are_there():
    assert "already there" in settles.by_a_pass(_run()).instruction


def test_a_review_that_judged_nothing_is_no_finding():
    assert settles.by_a_pass(_run(_review().model_copy(update={"did_not_complete": True}))) is None


def test_a_word_the_contract_does_not_know_is_no_answer_and_loses_no_review():
    """A model's own word in that field must not cost the whole verdict its reading."""
    read = AcceptanceCheck.model_validate({"criterion": "1. x", "status": "failed",
                                           "settled_by": "somebody"})
    assert read.settled_by is None


def test_the_reviewer_is_asked_who_can_settle_what_is_not_met():
    from beeverforge.adapters.reviewer.base import ACCEPTANCE_SHAPE, EVIDENCE_RULE

    assert '"settled_by": "pass"|"decision"|null' in ACCEPTANCE_SHAPE
    assert "`settled_by`" in EVIDENCE_RULE


# ── nobody is called while a pass of the factory's is due ────────────────────────────────────────

async def test_nobody_is_called_while_the_first_review_is_being_settled(env):
    """The first review found a criterion not met and the factory sends its own pass: whoever
    asked for the card is told nothing while it runs. Where the merge is a person's anyway they
    hear when the pass ends, whatever it pushed, and the reviewers are asked then."""
    G.policy_merges = True
    async with _worker(env):
        h = await _start(env)
        await _the_gate(h)
        await _hours(env, 3)
        await h.terminate()
    assert len(G.asked) == 1
    assert len(G.told) == 1 and G.told[0]["ask_reviewers"] is True, G.told
    assert G.asked and G.told, "told before the pass was made"


async def test_a_pass_that_pushes_nothing_ends_with_the_person_it_is_left_to_told(env):
    G.pushes = False
    async with _worker(env):
        h = await _start(env)
        await _the_gate(h)
        await _hours(env, 2)
        await h.terminate()
    assert len(G.told) == 1 and G.told[0]["ask_reviewers"] is True


async def test_where_the_project_allows_no_pass_they_are_told_at_the_opening(env):
    async with _worker(env):
        h = await _start(env, adjust_passes=0)
        await _the_gate(h)
        await _hours(env, 1)
        await h.terminate()
    assert G.asked == [] and len(G.told) == 1
