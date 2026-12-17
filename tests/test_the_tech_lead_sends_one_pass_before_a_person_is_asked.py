"""A criterion the review found unmet is sent back once, before the merge is put to a person.

Observed on a deployment: a change waited hours at the merge with one criterion not met. The review
had said what was missing, one more pass would have written it, and the person asked could only ask
for that pass.

What is held here: the Tech Lead asks for ONE pass with the review's findings as its instruction,
the new head is read, and the merge is decided as before. Not when what is missing is a decision or
a matter of scope, not when the change touched a protected path, not past the passes the project
allows, and never twice. Who merges does not change.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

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
        self.pushes = True
        self.asked: list[AdjustInput] = []
        self.adjusted: list[AdjustedInput] = []
        self.during: list[dict] = []
        self.said: list[WhoActsInput] = []
        self.policy_merges = False
        self.orders = 0
        self.handle = None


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
    return RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR, code_changed=G.pushes)


@activity.defn(name="review_pr")
async def reads(inp: ReviewPassInput) -> RunResult:
    return RunResult(ticket_id="10", state=JobState.PR_OPEN, pr_url=PR, code_changed=False,
                     review=G.after, auto_merge=G.policy_merges)


@activity.defn(name="card_adjusted")
async def adjusted(inp: AdjustedInput) -> str:
    G.adjusted.append(inp)
    return "told"


@activity.defn(name="say_the_re_review")
async def said(inp: ReReviewSaidInput) -> bool:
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


OURS = [ran, adjusts, reads, adjusted, said, says, merges, SEAL_CHECK]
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
    assert gate["adjusts_left"] == gate["adjust_passes"] - 1, "the pass was not counted"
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


async def test_a_criterion_still_unmet_after_it_is_the_person_s_with_what_was_tried(env):
    G.after = _review()
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await _hours(env, 2)
        await h.terminate()
    assert len(G.asked) == 1, "a second pass was sent on the same finding"
    assert (gate["acting"]["who"], gate["acting"]["doing"], gate["acting"]["tries"]) == (
        "person", "tried", 1)


async def test_a_pass_that_changed_nothing_is_said_on_the_card(env):
    G.pushes = False
    async with _worker(env):
        h = await _start(env)
        gate = await _the_gate(h)
        await h.terminate()
    assert [s.said for s in G.said] == ["review.unsettled"]
    assert gate["acting"]["who"] == "person" and G.adjusted == []


async def test_a_project_whose_policy_merges_is_merged_by_it_after_the_pass(env):
    G.policy_merges = True
    async with _worker(env):
        result = await (await _start(env)).result()
    assert result.state == JobState.MERGED and len(G.asked) == 1 and G.orders == 1


# ── when nobody but a person can settle it ──────────────────────────────────────────────────────

@pytest.mark.parametrize("first,params", [
    (_run(_review(settled_by="decision")), {}),
    (_run(_review(settled_by=None)), {}),
    (_run(_review("passed")), {}),
    (_run(protected_hits=[".beeverforge/project.yaml"]), {}),
    (_run(floor_unreadable=True), {}),
    (_run(diff_unreadable=True), {}),
    (_run(), {"adjust_passes": 0}),
    (_run(), {"review": False}),
], ids=["a decision", "the review did not say", "nothing unmet", "a protected path",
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
