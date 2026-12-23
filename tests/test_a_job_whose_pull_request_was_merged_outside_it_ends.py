"""A job whose pull request a person merged or closed outside it ends at its next pass, and frees
its lane.

Observed on a deployment: the job opened its pull request, its auto-rebase hit a conflict and it
parked; a person finished the work by hand and merged the pull request. `resume` then ran the whole
job again from `spec_validation` on a closed issue, a review-repair round broke a gate and it parked
again — and `skip`, `discard` and `stop` each refused it as "delivered". The lane stayed held until
somebody cancelled the workflow in the engine.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server with mocked activities, and the
REAL catalogue row for `skip` against that engine. No sleep is in real time: the polls advance the
test server's clock (`env.sleep`).
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    KnowledgeRefreshInput,
    MergeCheckInput,
    PreflightInput,
    PreflightVerdict,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

TQ = "test-merged-outside-the-job"
PR = "https://github.com/acme/app/pull/12"
CONFLICT = f"PR {PR} conflicts with main and cannot be auto-rebased — needs a human rebase"
GATE = "review-repair 2 broke a gate"
BY = Actor(id="rob", display="Rob", via="panel", admin=True)

#: What the mocked forge answers about the pull request, and who it says merged it.
FORGE: dict[str, str] = {}
RUNS: list[int] = []
SETTLED: list[tuple[str, str]] = []
#: …and the box it named for the host to be cleared of
BOXES: list[tuple[str, str, int]] = []
MARKED: list[str] = []


@pytest.fixture(autouse=True)
def _fresh():
    FORGE.clear()
    RUNS.clear()
    SETTLED.clear()
    BOXES.clear()
    MARKED.clear()


def _hold(inp: RunJobInput, note: str, *, pr: str = "") -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, note=note, pr_url=pr or None,
                     branch=f"beeverforge/{inp.issue}")


@activity.defn(name="run_job")
async def conflict_naming_its_pr_then_a_gate(inp: RunJobInput) -> RunResult:
    """The box's rebase-conflict hold, naming the pull request it is about; a second pass parks on
    a gate a review-repair broke."""
    RUNS.append(inp.attempt)
    return _hold(inp, CONFLICT, pr=PR) if len(RUNS) == 1 else _hold(inp, GATE)


@activity.defn(name="run_job")
async def conflict_then_a_gate(inp: RunJobInput) -> RunResult:
    """The same two holds as the deployment's box handed them back: neither names the pull
    request, so the workflow cannot know which one to read — the trap as it was observed."""
    RUNS.append(inp.attempt)
    return _hold(inp, CONFLICT if len(RUNS) == 1 else GATE)


@activity.defn(name="run_job")
async def a_pull_request_opened(inp: RunJobInput) -> RunResult:
    RUNS.append(inp.attempt)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR)


@activity.defn(name="check_pr_status")
async def forge_status(inp: MergeCheckInput) -> str:
    return FORGE.get("status", "open")


@activity.defn(name="pr_ended_by")
async def forge_ended_by(inp: MergeCheckInput) -> dict:
    mine = {"yes": True, "no": False}.get(FORGE.get("mine", "no"))
    return {"who": FORGE.get("by", ""), "by_the_factory": mine}


@activity.defn(name="settle_ticket")
async def spy_settle(inp: HoldSyncInput) -> str:
    SETTLED.append((inp.state, inp.note))
    BOXES.append((inp.state, inp.sandbox, inp.change))
    return inp.state


@activity.defn(name="mark_needs_action")
async def spy_mark(inp: HoldSyncInput) -> str:
    MARKED.append(inp.note)
    return ""


@activity.defn(name="preflight_check")
async def fits(inp: PreflightInput) -> PreflightVerdict:
    return PreflightVerdict(verdict="fit")


@activity.defn(name="diagnose_impediment")
async def no_diagnosis(inp: HoldSyncInput) -> bool:
    return False


@activity.defn(name="notify_coordinator_say")
async def quiet(inp: CoordinatorSayInput) -> None:
    return None


@activity.defn(name="fetch_ticket_title")
async def a_title(inp) -> str:
    return "the card"


@activity.defn(name="record_outcome")
async def journalled(inp: HoldSyncInput) -> str:
    return "ok"


@activity.defn(name="refresh_knowledge")
async def refreshed(inp: KnowledgeRefreshInput) -> str:
    return "published"


@activity.defn(name="read_ci_checks")
async def green(inp: MergeCheckInput) -> CiDecision:
    return CiDecision(verdict="success")


@activity.defn(name="pr_mergeable_state")
async def blocked(inp: MergeCheckInput) -> str:
    return "blocked"


@activity.defn(name="stop_job")
async def stopped(inp: RunJobInput) -> int:
    return 1


QUIET = [forge_status, forge_ended_by, spy_settle, spy_mark, fits, no_diagnosis, quiet, a_title,
         journalled, refreshed, green, blocked, stopped]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _start(env, wf_id: str = ""):
    from beeverforge.runtime.temporal.io import JobParams

    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="10", promote=False),
        id=wf_id or tv.job_id("p", "10"), task_queue=TQ)


async def _parked_on(h, env, note: str) -> dict:
    """The park whose note says `note` — polled on the TEST SERVER's clock, a second at a time, so
    nothing here waits in real time and the impediment's three-day deadline is never reached."""
    seen: list[str] = []
    for _ in range(600):
        act = await h.query(JobWorkflow.awaiting_action)
        if act and note in (act.get("note") or ""):
            return act
        if act and act.get("note") not in seen:
            seen.append(act.get("note"))
        await env.sleep(timedelta(seconds=1))
    raise AssertionError(f"the job never parked on {note!r} — parks seen: {seen or 'none'}")


async def test_a_resume_after_the_pull_request_merged_outside_ends_the_job(env):
    """The next pass ends it: the job does not run again, the card is settled with a note naming
    the merge and who made it, and the workflow completes — its lane is free."""
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[conflict_naming_its_pr_then_a_gate, *QUIET]):
        h = await _start(env)
        await _parked_on(h, env, "cannot be auto-rebased")
        FORGE.update(status="merged", by="hermes")      # a person finished it by hand
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        result = await h.result()

    assert RUNS == [0], "the job ran again on a pull request already merged"
    assert result.state == JobState.MERGED, (result.state, result.note)
    assert PR in result.note and "hermes" in result.note, result.note
    [(state, note)] = [s for s in SETTLED if s[0] == JobState.DONE.value]
    assert PR in note and "hermes" in note and "merged" in note, note
    assert (await h.describe()).status == WorkflowExecutionStatus.COMPLETED


@pytest.mark.parametrize(("mine", "said", "unsaid"), [
    ("yes", "the factory's own account", "outside this job"),
    ("unknown", "while the job waited", "outside this job"),
    ("no", "outside this job", "the factory's own account"),
])
async def test_the_merged_note_says_outside_the_job_only_when_it_was(env, mine, said, unsaid):
    """An auto-merge armed earlier lands under the factory's own account: that merge is not one
    made outside the job, and an account nobody can place is said as neither (review of #834)."""
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[conflict_naming_its_pr_then_a_gate, *QUIET]):
        h = await _start(env)
        await _parked_on(h, env, "cannot be auto-rebased")
        FORGE.update(status="merged", by="beever[bot]", mine=mine)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        result = await h.result()

    assert result.state == JobState.MERGED
    assert "beever[bot]" in result.note and said in result.note, result.note
    assert unsaid not in result.note, result.note


async def test_a_resume_after_the_pull_request_was_closed_outside_ends_the_job(env):
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[conflict_naming_its_pr_then_a_gate, *QUIET]):
        h = await _start(env)
        await _parked_on(h, env, "cannot be auto-rebased")
        FORGE.update(status="closed")
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        result = await h.result()

    assert RUNS == [0], "the job ran again on a pull request a person closed"
    assert result.state == JobState.SKIPPED, (result.state, result.note)
    [(state, note)] = [s for s in SETTLED if s[0] == JobState.SKIPPED.value]
    assert PR in note and "closed without merging" in note, note


async def test_a_resume_while_the_pull_request_is_open_runs_the_job_again(env):
    """The read decides nothing on an open pull request: the resume re-runs, as before."""
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[conflict_naming_its_pr_then_a_gate, *QUIET]):
        h = await _start(env)
        await _parked_on(h, env, "cannot be auto-rebased")
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _parked_on(h, env, GATE)
        await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
        result = await h.result()

    assert RUNS == [0, 1]
    assert result.state == JobState.SKIPPED
    # a skipped job names its box, so one a dead worker left goes with the card
    [(_state, box, change)] = [b for b in BOXES if b[0] == JobState.SKIPPED.value]
    assert box and change == 0, BOXES


async def test_a_pull_request_closed_during_the_merge_watch_ends_the_job_without_a_park(env):
    """ADR-0007 stopped the watch at a close; it then PARKED the job for a person, holding the lane
    for a pull request nobody will merge. The close is a person's decision: the job ends."""
    FORGE.update(status="closed")
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[a_pull_request_opened, *QUIET]):
        h = await _start(env)
        result = await h.result()

    assert result.state == JobState.SKIPPED, (result.state, result.note)
    assert MARKED == [], "the job parked for a person on a pull request already closed"
    [(state, note)] = [s for s in SETTLED if s[0] == JobState.SKIPPED.value]
    assert PR in note and "closed without merging" in note, note


class _Tracker:
    """The card as the deployment left it: its issue closed by the merge, or still open in Done."""

    def __init__(self, closed: bool) -> None:
        self.closed = closed
        self.states: list[tuple[str, object]] = []

    def get_ticket(self, ref):
        return SimpleNamespace(state="closed" if self.closed else "open",
                               state_reason="completed" if self.closed else "",
                               title="the card", raw="", id=ref, labels=[])

    def set_state(self, ref, state, reason=None, **_kw):
        self.states.append((ref, state))

    def comment(self, ref, body):
        pass


class _Board:
    def columns(self):
        return {"10": "Done"}


@pytest.mark.parametrize("closed", [True, False], ids=["issue-closed", "card-open-in-done"])
async def test_the_whole_trap_ends_with_skip_and_frees_the_lane(env, monkeypatch, closed):
    """The sequence the issue reports, as its box handed it back (no hold names the pull request):
    merged outside the job, a rebase conflict, a resume, a parked gate failure — then `skip`, the
    catalogue's own row, against the engine. The job ends and nothing holds the lane."""
    tracker = _Tracker(closed)

    async def connected():
        return env.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (
        SimpleNamespace(name="p", language="en"), tracker, _Board(), None))

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[conflict_then_a_gate, *QUIET]):
        h = await _start(env)
        await _parked_on(h, env, "cannot be auto-rebased")
        FORGE.update(status="merged", by="hermes")
        await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
        await _parked_on(h, env, GATE)

        out = await catalog._skip(project="p", issue="10", by=BY)
        assert out.ok, out.message
        result = await h.result()

    assert result.state == JobState.SKIPPED
    assert (await h.describe()).status == WorkflowExecutionStatus.COMPLETED
    assert tracker.states == [], "a delivered card was moved back by a skip"
