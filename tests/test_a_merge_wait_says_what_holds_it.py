"""A merge that waits for a person says in its standing note what holds it, so the note, the card
and the Tech Lead name the same reason. Runs the real `JobWorkflow` on the time-skipping engine."""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import asyncio
import uuid

import pytest
import test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself as ended
from test_a_criterion_another_card_builds_is_deferred_to_it import _walk
from test_a_service_that_did_not_answer_is_tried_again_by_the_factory import (  # noqa: F401
    PR,
    S,
    W,
    _gate_open,
    _start,
    _until,
    _worker,
    env,
    repo,
    services,
    world,
)
from test_walking_skeleton import repo as walk_repo  # noqa: F401 — a second repository

from beeverforge.contracts import JobState, RunResult, ValidationResult
from beeverforge.contracts.checks import ADVISORY, Check, CiDecision, decide
from beeverforge.contracts.run import MergeHold
from beeverforge.review import holds
from beeverforge.roles.wakes import the_hold_of
from beeverforge.runtime.temporal.io import JobParams
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine


async def test_the_note_of_a_held_merge_names_what_holds_it(env):
    held = MergeHold(kind="not-met", what=["2"], n=1, total=3)
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                                    held_by=held, validations=[ValidationResult(
                                        name="test", command="true", exit_code=0, passed=True)])
    async with _worker(env):
        h = await _start(env)
        await _gate_open(h)
        note = (await h.query(JobWorkflow.awaiting_merge))["note"]
        await h.terminate()
    assert holds.said(held, "en") in note


async def test_the_note_the_card_and_the_tech_lead_name_one_reason_and_no_advisory_check(
        env, walk_repo, tmp_path):
    # a real run whose second criterion nothing executed: what it returns, and writes on its card
    walked, _forge, tracker = await asyncio.to_thread(
        _walk, walk_repo, tmp_path / "walk", needs_card=None)
    criterion = holds.said(walked.held_by, "en")
    assert (walked.held_by.kind, walked.held_by.what) == ("not-proven", ["2"])
    S.fails = lambda inp: walked.model_copy(update={"ticket_id": inp.issue, "pr_url": PR})
    W.ci = CiDecision(verdict=ADVISORY, advisory=["Work item linking"])
    async with _worker(env):
        # a project that sends no pass of its own: the merge goes to a person at once
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="10", promote=False, adjust_passes=0),
            id=f"job-10-{uuid.uuid4()}", task_queue=ended.TQ)
        await _gate_open(h)

        async def named():
            return "Work item linking" in (await h.query(JobWorkflow.awaiting_merge))["note"]

        await _until(named, "the note names the advisory check")
        note = (await h.query(JobWorkflow.awaiting_merge))["note"]
        told = the_hold_of({"verdict": await h.query(JobWorkflow.verdict)})
        await h.terminate()

    [card] = [said for said in tracker.said if criterion in said]
    assert criterion in note and criterion in told
    assert "Work item linking" not in card + told
    assert "cannot stop this merge" in note.split("Work item linking", 1)[1]


async def test_the_note_says_that_an_advisory_check_never_started_and_why(env):
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR)
    W.ci = decide([Check(name="e2e", bucket="fail", blocking=False, never_started=True,
                         reason="the account is locked")])
    assert W.ci.verdict == ADVISORY
    async with _worker(env):
        h = await _start(env)
        await _gate_open(h)

        async def named():
            return "'e2e'" in (await h.query(JobWorkflow.awaiting_merge))["note"]

        await _until(named, "the note names the advisory check")
        note = (await h.query(JobWorkflow.awaiting_merge))["note"]
        await h.terminate()
    assert '\'e2e\' did not start ("the account is locked") and cannot stop this merge' in note
    assert "failing" not in note

