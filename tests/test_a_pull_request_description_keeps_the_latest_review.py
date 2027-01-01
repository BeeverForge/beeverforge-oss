"""The description of a pull request never goes back to what was read first.

Seen on a deployment. After a pass a person asked for, the new review scored lower than the first
and the description said so; just before the merge it said the first score again, and the pull
request merged like that. And a criterion the description had called proven, with its test, was
called "not proven: whether this change adds a test could not be read": the pass handed over the
names of its tests, nobody had looked for them yet, and the refresh was composed from those rows
while the reading that followed had found every one.

THE RULE: a refresh that names no review names the latest one the job has; the criteria are composed
from the tests as they were last looked for; and what could not be looked at again keeps what was
read before, saying so.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.client import WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import NamedTest, ValidationResult
from beeverforge.orchestrator.machine import _plan_lines
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    PrDescriptionInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

FIRST = ReviewResult(decision="approved", score=100, summary="the first head, read")
LATER = ReviewResult(decision="approved_with_findings", score=73, summary="after the pass, read")
TEST = "tests/test_totals.py::test_adds"

_ASKED: list[PrDescriptionInput] = []


def _gates() -> list[ValidationResult]:
    return [ValidationResult(name="test", command="pytest -q", exit_code=0, passed=True)]


def _named(found: bool | None) -> list[NamedTest]:
    return [NamedTest(criterion=1, test=TEST, found=found)]


@activity.defn(name="run_job")
async def opens(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/12", auto_merge=head._AUTO[0], validations=_gates(),
                     validated_head="a" * 40, review=FIRST, proofs=["test"],
                     criteria=["it adds the totals"], named_tests=_named(True))


@activity.defn(name="adjust_pr")
async def adjusts(inp: AdjustInput) -> RunResult:
    # a pass hands over the names of its tests and looks for none of them
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True, validations=_gates(), validated_head="b" * 40,
                     named_tests=_named(None))


@activity.defn(name="review_pr")
async def reads(inp: ReviewPassInput) -> RunResult:
    head._READS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=LATER, named_tests=_named(True))


@activity.defn(name="repair_ci")
async def repairs_and_changes_nothing(inp: CiRepairInput) -> RunResult:
    """The red check is settled with nothing pushed, and the pass read the change again."""
    gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="success"), "clean"
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=LATER, repair_answer="the check ran again")


@activity.defn(name="refresh_pr_description")
async def spy_description(inp: PrDescriptionInput) -> bool:
    _ASKED.append(inp)
    return True


def _mocks(*ours):
    names = {getattr(m, "__temporal_activity_definition").name for m in ours}
    return [*(m for m in head.MOCKS
              if getattr(m, "__temporal_activity_definition").name not in names), *ours]


@pytest.fixture(autouse=True)
def _fresh():
    gate._CLOSED.clear(), gate._MERGED.clear(), gate._FORCED.clear(), gate._AT.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._CI[0], gate._MSTATE[0], gate._AUTO[0] = head.QUIET, "blocked", False
    head._READS.clear(), head._SAID.clear(), head._ADJUSTS.clear(), _ASKED.clear()
    head._AUTO[0] = False


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _adjusted_then_merged(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=_mocks(opens, adjusts, reads, spy_description)):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        await answer_merge_gate(h, "merge", "", "ana")
        done = await head._merged(h)
    return done, await h.fetch_history()


def _proof(asked: PrDescriptionInput) -> str:
    return "\n".join(_plan_lines(asked.proof_of.model_copy(update={"review": asked.review})))


async def test_a_person_who_merges_after_a_pass_leaves_the_latest_review_in_the_description(env):
    done, history = await _adjusted_then_merged(env)

    assert done.state is JobState.MERGED
    assert _ASKED, "nothing was said of the description"
    assert [a.review.score for a in _ASKED][-1] == LATER.score, [a.review.score for a in _ASKED]
    assert FIRST.score not in [a.review.score for a in _ASKED], "it went back to the first review"
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_the_policys_own_merge_leaves_the_latest_review_in_the_description(env):
    head._AUTO[0] = True
    gate._CI[0] = gate.RED
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=_mocks(opens, repairs_and_changes_nothing, spy_description)):
        h = await gate._start(env.client)
        done = await head._merged(h)

    assert done.state is JobState.MERGED and gate._FORCED, "the policy did not merge it itself"
    assert _ASKED and _ASKED[-1].review == LATER, [a.review.score for a in _ASKED]


async def test_the_criteria_are_composed_from_the_tests_the_reading_looked_for(env):
    await _adjusted_then_merged(env)

    for asked in _ASKED:
        said = _proof(asked)
        assert "proven — " in said and "NOT PROVEN" not in said, said


# ── a job already past this replays as it recorded ─────────────────────────────────────────────

async def test_a_job_that_passed_the_merge_on_the_old_choice_replays_it(env, monkeypatch):
    """The history the code before this change records: no marker, and the merge asks for the
    description again with the first review."""
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name.startswith(
            "the-description-names-the-latest-review") else real(name))
        _done, history = await _adjusted_then_merged(env)
    assert [a.review.score for a in _ASKED][-1] == FIRST.score, "not the old choice"

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


#: a pass, its reading and a person's merge, recorded on the workflow as it was: the merge asked
#: for the description again, naming the first review
_BEFORE = (Path(__file__).parent / "fixtures" / "a_description_named_the_first_review"
           / "adjusted_read_and_merged.json")


async def test_a_history_recorded_before_this_replays():
    kept = json.loads(_BEFORE.read_text())

    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(WorkflowHistory.from_json(kept["workflow_id"],
                                                               kept["history"]))


# ── at the activity's door ─────────────────────────────────────────────────────────────────────

class _Forge:
    def __init__(self, body: str):
        self.body = body

    def pr_body(self, *, pr, repo=""):
        return self.body

    def pr_diff(self, *, pr, repo="", max_chars=0):
        return ""

    def set_pr_body(self, *, pr, body, repo=""):
        self.body = body
        return True


def _card(found: bool | None) -> RunResult:
    return RunResult(ticket_id="12", state=JobState.PR_OPEN, proofs=["test"],
                     criteria=["it adds the totals"], validations=_gates(), review=FIRST,
                     named_tests=_named(found))


async def _refreshed(monkeypatch, forge: _Forge, found: bool | None) -> str:
    monkeypatch.setattr(activities, "_forge_for", lambda _project: forge)
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda n: n))
    await ActivityEnvironment().run(activities.refresh_pr_description, PrDescriptionInput(
        project="p", issue="12", pr_url="https://x/pr/1", review=LATER, proof_of=_card(found)))
    return forge.body


def _opened() -> _Forge:
    return _Forge("\n".join(["Closes card 12.", "", "## Validations", "- ✅ `test`",
                             *_plan_lines(_card(True)), "", "Cost: $0.4200"]))


def _criterion(body: str) -> str:
    return next(r for r in body.splitlines() if r.startswith("- 1. `test`"))


def _the_hold(body: str) -> str:
    return next(r for r in body.splitlines() if "The plan holds" in r)


@pytest.mark.parametrize("handed", [(None, None), (TEST, "tests/test_other.py::test_adds"),
                                    (TEST, None), (None, TEST)],
                         ids=["no names", "another test", "only the first", "only the second"])
async def test_a_second_pass_nobody_read_says_the_criterion_could_not_be_read_again(
        env, monkeypatch, handed):
    """The first pass is read and its tests found; the second changes the head and its reading comes
    back with nothing; a person merges."""
    @activity.defn(name="adjust_pr")
    async def passes(inp: AdjustInput) -> RunResult:
        name = handed[len(head._READS)]
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=True, validations=_gates(), validated_head="b" * 40,
                         named_tests=[NamedTest(criterion=1, test=name)] if name else None)

    @activity.defn(name="review_pr")
    async def reads_once(inp: ReviewPassInput) -> RunResult:
        head._READS.append(inp)
        read = len(head._READS) == 1
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                         code_changed=False, review=LATER if read else None,
                         named_tests=_named(True) if read else None)

    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow],
                      activities=_mocks(opens, passes, reads_once, spy_description)):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        for reads in (1, 2):
            await head._one_more_pass(h)
            await head._at_the_gate(h, after=reads, of=head._READS)
        await answer_merge_gate(h, "merge", "", "ana")
        await head._merged(h)

    forge = _opened()
    monkeypatch.setattr(activities, "_forge_for", lambda _project: forge)
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))
    for asked in _ASKED:    # what the job asked, written by the activity itself, in order
        await ActivityEnvironment().run(activities.refresh_pr_description, asked)
    said = _criterion(forge.body)
    assert "proven — " in said and "NOT PROVEN" not in said, said
    assert "could not be read again" in said, said
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


async def test_a_proven_criterion_nobody_could_look_at_again_keeps_what_was_read(monkeypatch):
    forge = _opened()

    said = _criterion(await _refreshed(monkeypatch, forge, None))

    assert "proven — " in said and TEST in said and "NOT PROVEN" not in said, said
    assert "could not be read again" in said, said
    assert _criterion(await _refreshed(monkeypatch, forge, None)) == said, "it grew"
    assert "could not be read again" in _the_hold(forge.body), (
        "the plan holds the merge for what the rows above call proven")


async def test_a_criterion_read_again_says_what_was_read_this_time(monkeypatch):
    forge = _opened()
    await _refreshed(monkeypatch, forge, None)

    body = await _refreshed(monkeypatch, forge, True)
    assert "could not be read again" not in body, body
    assert "NOT PROVEN" in _criterion(await _refreshed(monkeypatch, forge, False)), (
        "a test that is gone is not carried over")


async def test_a_criterion_never_read_still_says_it_could_not_be_read(monkeypatch):
    forge = _Forge("\n".join(["## Validations", "- ✅ `test`", *_plan_lines(_card(None)), ""]))
    assert "NOT PROVEN" in _criterion(forge.body)

    said = _criterion(await _refreshed(monkeypatch, forge, None))

    assert "NOT PROVEN" in said and "again" not in said, said
