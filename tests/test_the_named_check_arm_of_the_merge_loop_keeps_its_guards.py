"""#1200 — the merge loop's named-check arm, guard by guard.

`pr_mergeable_state` answers `settled` when the project's named check passed on the head and the
forge calls the pull request mergeable. What the loop does with that word is proven here, with the
merge-watch activities faked at the activity boundary:

  - the pull request's description is brought up to date BEFORE the merge the policy makes;
  - a job on the machine-merge path (`result.auto_merge`) is not taken by this arm: the self-heal
    merges it, and says so;
  - a pull request no check has reported on (`unverified`) is not merged on the word of a check.

Platform actions faked: head statuses (inside `pr_mergeable_state`), merge the pull request
(`force_merge_pr`), read the head after a refusal (`pr_head_sha`), update the description
(`refresh_pr_description`).
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal.io import JobParams, MergeCheckInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.a_job_workflow_on_a_test_queue import TQ
from tests.test_a_named_check_on_the_head_settles_not_verified_in_the_merge_loop import (
    _mocks,
    _quiet_notifiers,
    _run_job_that_opens_a_pull_request_nobody_verified,
)

pytestmark = pytest.mark.owns_its_engine

GREEN = CiDecision(verdict="success")
NOTHING_REPORTED = CiDecision()  # `none`, and the forge expects checks: `unverified`
HEAD = "b" * 40
#: what `pr_mergeable_state` answers when the named check settles the change: with the head
SETTLED = f"settled@{HEAD}"


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _watch(*, mstate, ci=GREEN, lands=True, takes_effect=True):
    """The merge-watch activities: what happened, in order, and the activities to hand a worker."""
    seen: list[str] = []

    @activity.defn(name="check_pr_status")
    async def status(inp) -> str:
        return "merged" if "merge" in seen and takes_effect and lands else "open"

    @activity.defn(name="read_ci_checks")
    async def read(inp) -> CiDecision:
        return ci

    @activity.defn(name="pr_mergeable_state")
    async def mergeable(inp) -> str:
        return mstate

    @activity.defn(name="force_merge_pr")
    async def force(inp: MergeCheckInput) -> bool:
        seen.append("merge")
        seen.append(f"at {inp.head}")
        return lands

    @activity.defn(name="pr_head_sha")
    async def head(inp) -> str:
        return "c" * 40

    @activity.defn(name="merge_cannot_be_pinned")
    async def can_pin(inp) -> str:
        return ""

    @activity.defn(name="refresh_pr_description")
    async def describe(inp) -> bool:
        seen.append("describe")
        return True

    return seen, [status, read, mergeable, force, head, can_pin, describe]


def _start(env, activities, run_job):
    worker = Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                    activities=[*_mocks(run_job), *activities, *_quiet_notifiers()])
    return worker


async def test_the_description_is_made_current_before_the_merge_the_named_check_settles(env):
    seen, acts_ = _watch(mstate=SETTLED)
    async with _start(env, acts_, _run_job_that_opens_a_pull_request_nobody_verified()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()
    assert got.state == JobState.MERGED, seen
    assert seen == ["describe", "merge", f"at {HEAD}"], seen


async def _waiting(env, activities, run_job, until):
    """Start the job, read where it waits in real time, stop it. `until(waiting)` says when."""
    async with _start(env, activities, run_job):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=30),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        waiting = None
        for _ in range(200):
            waiting = await h.query(JobWorkflow.awaiting_merge)
            if waiting and until(waiting):
                break
            await asyncio.sleep(0.05)
        await h.terminate("done")
    return waiting


async def test_a_job_on_the_machine_merge_path_is_the_self_heals_not_the_named_checks(env):
    """With the pinned merge refused the job holds, and what it says it tried names the arm that
    ran: the self-heal's, because the named check settles what a PERSON would merge."""
    seen, acts_ = _watch(mstate=SETTLED, lands=False)
    async with _start(env, acts_,
                      _run_job_that_opens_a_pull_request_nobody_verified(auto_merge=True)):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=30),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()
    assert seen == ["describe", "merge", f"at {HEAD}"], seen
    assert got.state is JobState.ON_HOLD
    assert "mergeable but not landing" in (got.note or ""), got.note


async def test_a_pull_request_no_check_has_reported_on_is_not_merged_on_a_named_pass(env):
    seen, acts_ = _watch(mstate=SETTLED, ci=NOTHING_REPORTED)
    waiting = await _waiting(
        env, acts_, _run_job_that_opens_a_pull_request_nobody_verified(),
        until=lambda w: bool(w.get("note")))
    assert waiting, "the job did not wait"
    assert "merge" not in seen, seen


async def test_the_named_arm_does_merge_when_both_guards_are_clear(env):
    """The control for the two above: the same job, the same word, a pull request checks have
    reported on and a job a person would merge — lands."""
    seen, acts_ = _watch(mstate=SETTLED, lands=False)
    waiting = await _waiting(
        env, acts_, _run_job_that_opens_a_pull_request_nobody_verified(),
        until=lambda w: "merge" in seen and "note" in w)
    assert "merge" in seen
    assert waiting and "named verifying check" in waiting["note"], waiting


async def test_a_merge_the_forge_accepted_is_not_a_merge_until_the_pull_request_reads_merged(env):
    """Accepted is not merged (#180): the order was taken, the forge still says `open`."""
    seen, acts_ = _watch(mstate=SETTLED, takes_effect=False)
    async with _start(env, acts_, _run_job_that_opens_a_pull_request_nobody_verified()):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="9", promote=False,
                                       merge_deadline_days=1),
            id=f"wf-{uuid.uuid4()}", task_queue=TQ)
        got = await h.result()
    assert "merge" in seen and got.state != JobState.MERGED, (seen, got.state)


@pytest.mark.parametrize("word", ["settled", "settled@", "settled@not-a-sha", "settledx@" + HEAD])
async def test_a_settled_word_with_no_head_to_pin_is_not_a_merge(env, word):
    """A merge the watch cannot pin to the head the check passed on is not made."""
    seen, acts_ = _watch(mstate=word)
    waiting = await _waiting(
        env, acts_, _run_job_that_opens_a_pull_request_nobody_verified(),
        until=lambda w: bool(w.get("note")))
    assert waiting, "the job did not wait"
    assert "merge" not in seen, seen
