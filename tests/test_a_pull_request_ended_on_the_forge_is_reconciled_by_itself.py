"""A pull request a person completes or abandons on the forge is reconciled without a second command.

Observed on a deployment: a human-gated pull request was approved one evening and completed the next
morning, on the forge. The watch over it had long slowed to one look every fifteen minutes, and each
look was three reads of a forge that was slow that day: minutes each, one after another, with the
one that says "completed" behind them. And a job parked on a question read nothing at all: it waited
for somebody to say `resume` about a pull request already merged.

Runs the REAL `JobWorkflow` and the REAL activity that asks for the ending, on Temporal's
time-skipping test server, over a forge each test drives. Every time below is the ENGINE's clock.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.service import RPCError
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.manifest import PostMergeDeploy
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    DeployStatusInput,
    HoldSyncInput,
    JobParams,
    KnowledgeRefreshInput,
    MergeCheckInput,
    MergedInput,
    PreflightInput,
    PreflightVerdict,
    PrEndingInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import (
    DeployWatchWorkflow,
    JobWorkflow,
    KnowledgeRefreshWorkflow,
)

pytestmark = pytest.mark.owns_its_engine

TQ = "test-ended-on-the-forge"
PR = "https://dev.example.com/acme/shop/_git/web/pullrequest/12"
#: what the issue asks for on a healthy project
PROMPTLY = timedelta(minutes=2)


class Forge:
    """What the forge says about the pull request, by the engine's clock."""

    def __init__(self) -> None:
        #: `(from when, what it says)`; an exception is raised
        self.says: list[tuple[datetime, object]] = []
        self.asked = 0

    def pr_status(self, *, pr: str, repo: str = "") -> str:
        self.asked += 1
        now = activity.info().current_attempt_scheduled_time
        said: object = "open"
        for since, word in self.says:
            if now >= since:
                said = word
        if isinstance(said, Exception):
            raise said
        return str(said)


class World:
    def __init__(self) -> None:
        self.forge = Forge()
        self.settled: list[tuple[str, str]] = []
        self.told: list[datetime] = []
        self.refreshed: list[str] = []
        self.runs: list[int] = []
        self.marked: list[str] = []
        self.ci = CiDecision(verdict="pending")
        self.mergeable = "blocked"
        self.hang: asyncio.Event | None = None
        self.hanging = False
        self.result: dict = {}
        self.hold: str = ""
        self.ended_at: list[datetime] = []


W = World()


@pytest.fixture(autouse=True)
def world(monkeypatch):
    W.__init__()
    monkeypatch.setattr(acts, "_forge_for", lambda project: W.forge)
    monkeypatch.setattr(acts.ProjectRegistry, "get", lambda self, name: name)
    monkeypatch.setattr(acts, "_ASK_THE_FORGE_AGAIN_SECONDS", 0.0)
    return W


@activity.defn(name="run_job")
async def ran(inp: RunJobInput) -> RunResult:
    W.runs.append(inp.attempt)
    state = JobState.ON_HOLD if W.hold else JobState.PR_OPEN
    return RunResult(ticket_id=inp.issue, state=state, pr_url=PR, note=W.hold or None, **W.result)


@activity.defn(name="check_pr_status")
async def status(inp: MergeCheckInput) -> str:
    return W.forge.pr_status(pr=inp.pr_url)


@activity.defn(name="pr_ended_by")
async def who(inp: MergeCheckInput) -> dict:
    return {"who": "ana", "by_the_factory": False}


@activity.defn(name="read_ci_checks")
async def checks(inp: MergeCheckInput) -> CiDecision:
    if W.hang is not None:
        W.hanging = True
        await W.hang.wait()
    return W.ci


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp: MergeCheckInput) -> str:
    return W.mergeable


@activity.defn(name="settle_ticket")
async def settle(inp: HoldSyncInput) -> str:
    W.settled.append((inp.state, inp.note))
    W.ended_at.append(activity.info().scheduled_time)
    return inp.state


@activity.defn(name="tell_the_requester_it_merged")
async def tell(inp: MergedInput) -> bool:
    W.told.append(activity.info().scheduled_time)
    return True


@activity.defn(name="refresh_knowledge")
async def refresh(inp: KnowledgeRefreshInput) -> str:
    W.refreshed.append(inp.issue)
    return "unchanged"


@activity.defn(name="mark_needs_action")
async def mark(inp: HoldSyncInput) -> str:
    W.marked.append(inp.note)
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


@activity.defn(name="check_deploy_status")
async def deploying(inp: DeployStatusInput) -> dict:
    return {"status": "pending"}


MOCKS = [ran, status, who, checks, mergeable, settle, tell, refresh, mark, fits, no_diagnosis,
         quiet, a_title, journalled, deploying, acts.the_pr_ending]
FLOWS = [JobWorkflow, KnowledgeRefreshWorkflow, DeployWatchWorkflow]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env, **kw):
    return Worker(env.client, task_queue=TQ, workflows=FLOWS, activities=MOCKS, **kw)


async def _start(env, issue: str = "10"):
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue=issue, promote=False),
        id=f"job-{issue}-{uuid.uuid4()}", task_queue=TQ)


async def _hours(env, hours: int) -> None:
    """`hours` of the engine's clock, five minutes at a time: the engine answers one long sleep only
    when everything in it ran (a job at its gate asks after its pull request every minute), which on
    a busy machine outlives the call that asked. A step that did is asked again: a task a stopped
    worker held keeps the clock still until it times out. So is one whose connection broke."""
    for _ in range(hours * 12):
        for left in (2, 1, 0):
            try:
                await env.sleep(timedelta(minutes=5))
                break
            except RPCError as exc:
                if not left or not any(said in str(exc) for said in (
                        "Timeout expired", "h2 protocol error")):
                    raise


async def _until(said, what: str) -> None:
    for _ in range(600):
        got = said()
        if asyncio.iscoroutine(got):
            got = await got
        if got:
            return
        await asyncio.sleep(0.02)
    raise AssertionError(f"never happened: {what}")


# ── completed outside, in every place a job can be waiting ──────────────────────────────────────

async def test_a_completion_is_reconciled_within_two_minutes_hours_into_the_watch(env):
    """The slow watch looks every fifteen minutes; the ending is asked about on its own."""
    done_at = (await env.get_current_time()) + timedelta(hours=5, minutes=7)
    W.forge.says = [(done_at, "merged")]
    async with _worker(env):
        h = await _start(env)
        result = await h.result()
    assert result.state == JobState.MERGED
    [told] = W.told
    assert timedelta(0) <= told - done_at <= PROMPTLY, told - done_at


async def test_an_abandonment_is_reconciled_as_one_and_never_as_a_merge(env):
    gone_at = (await env.get_current_time()) + timedelta(hours=5, minutes=7)
    W.forge.says = [(gone_at, "closed")]
    async with _worker(env):
        h = await _start(env)
        result = await h.result()
        assert (await h.describe()).status == WorkflowExecutionStatus.COMPLETED
    assert result.state == JobState.SKIPPED
    [(state, note)] = W.settled
    assert state == JobState.SKIPPED.value and "closed without merging" in note
    assert W.ended_at[0] - gone_at <= PROMPTLY
    assert W.told == [] and W.refreshed == [], "an abandoned change was told or mapped as a merge"


async def test_the_ending_does_not_wait_for_the_reads_that_are_slow(env, monkeypatch):
    """Three reads in one look, minutes each on a slow day: the ending is seen past them."""
    W.hang = asyncio.Event()
    monkeypatch.setattr(wf, "_UNTIL_THE_ANSWER_CHANGES", _every(milliseconds=50))
    async with _worker(env, workflow_runner=UnsandboxedWorkflowRunner()):
        h = await _start(env)
        await _until(lambda: W.hanging, "the checks are being read")
        W.forge.says = [(datetime.min.replace(tzinfo=(await env.get_current_time()).tzinfo),
                         "merged")]
        result = await asyncio.wait_for(h.result(), timeout=20)
        W.hang.set()
    assert result.state == JobState.MERGED and len(W.told) == 1


def _every(**kw):
    from temporalio.common import RetryPolicy

    real = wf._UNTIL_THE_ANSWER_CHANGES
    return RetryPolicy(initial_interval=timedelta(**kw), backoff_coefficient=1.0,
                       maximum_interval=timedelta(**kw),
                       non_retryable_error_types=real.non_retryable_error_types)


@pytest.mark.parametrize("where", ["a question in the watch", "an impediment"])
async def test_a_parked_job_sees_its_pull_request_merged_without_a_command(env, where):
    """Parked on a question about the merge, or on a hold that names the pull request: nobody says
    `resume`, and the job ends at the merge."""
    if where == "an impediment":
        W.hold = "the branch conflicts with main and needs a person"
    else:
        W.mergeable = "dirty"
    done_at = (await env.get_current_time()) + timedelta(hours=3)
    W.forge.says = [(done_at, "merged")]
    async with _worker(env):
        h = await _start(env)
        result = await h.result()
    assert result.state == JobState.MERGED, (result.state, result.note)
    # THE FACTORY'S OWN TRY, ten minutes into an impediment and hours before the merge (ADR-0065)
    ran = [0, 1] if where == "an impediment" else [0]
    assert W.runs == ran, "the builder ran again on a pull request already merged"
    assert W.marked, "the job was never parked, so this proves nothing"
    assert W.told[0] - done_at <= PROMPTLY
    assert [s for s, _ in W.settled] == [JobState.DONE.value]


async def test_a_parked_job_whose_pull_request_was_abandoned_ends_and_delivers_nothing(env):
    W.hold = "the branch conflicts with main and needs a person"
    gone_at = (await env.get_current_time()) + timedelta(hours=3)
    W.forge.says = [(gone_at, "closed")]
    async with _worker(env):
        result = await (await _start(env)).result()
    assert result.state == JobState.SKIPPED and W.told == []
    assert [s for s, _ in W.settled] == [JobState.SKIPPED.value]


async def test_a_merge_a_parked_job_sees_is_not_a_delivery_where_a_deploy_is_watched(env):
    """The normal path after a merge: the card waits in review for its deploy. It used to be
    settled as delivered here, with the deploy still to run and nobody watching it."""
    W.hold = "the branch conflicts with main and needs a person"
    W.result = {"post_merge_deploy": PostMergeDeploy(workflow="deploy.yml", env="dev")}
    W.forge.says = [((await env.get_current_time()) + timedelta(hours=3), "merged")]
    async with _worker(env):
        h = await _start(env)
        result = await h.result()
        watch = env.client.get_workflow_handle("beeverforge-deploy-p-10")
        assert (await watch.describe()).status == WorkflowExecutionStatus.RUNNING
        await watch.terminate()
    assert result.state == JobState.MERGED
    [(state, note)] = W.settled
    assert state == JobState.MERGED.value, (state, note)
    assert PR in note and "ana" in note, "the card does not say who merged it"


async def test_one_ending_seen_twice_has_one_effect(env):
    """The watch's own look and the ending's both see the merge in the same minute."""
    W.forge.says = [(datetime.min.replace(tzinfo=(await env.get_current_time()).tzinfo),
                     "merged")]
    async with _worker(env):
        h = await _start(env)
        await h.result()
        flight = env.client.get_workflow_handle(wf.knowledge_after_merge_id("p"))
        await flight.result()
    assert len(W.told) == 1 and W.refreshed == ["10"]
    assert [s for s, _ in W.settled] == [JobState.DONE.value]


# ── an approval is not a completion ─────────────────────────────────────────────────────────────

async def test_an_approval_alone_leaves_the_pull_request_open_and_the_gate_standing(
        env, monkeypatch):
    """Through the Azure DevOps row: every reviewer voted yes, the pull request is `active`, and a
    few hours later the job still waits for a person, having merged and settled nothing."""
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge.__new__(AzureReposForge)
    answers = {"status": "active", "reviewers": [{"vote": 10, "isRequired": True}]}
    monkeypatch.setattr(forge, "_pr", lambda pr, repo="": dict(answers), raising=False)
    assert forge.pr_status(pr=PR) == "open" and forge.pr_merged(pr=PR) is False
    monkeypatch.setattr(W.forge, "pr_status", lambda *, pr, repo="": forge.pr_status(pr=pr))
    async with _worker(env):
        h = await _start(env)
        await _hours(env, 4)
        assert (await h.describe()).status == WorkflowExecutionStatus.RUNNING
        gate = await h.query(JobWorkflow.awaiting_merge)
        assert gate and gate["auto"] is False and gate["pr_url"] == PR
        assert W.settled == [] and W.told == []
        answers["status"] = "completed"
        result = await h.result()
    assert result.state == JobState.MERGED


@pytest.mark.parametrize(("language", "words"), [
    ("en", ("approval", "complete")), ("pt-BR", ("aprovação", "conclu"))])
def test_the_card_says_an_approval_does_not_complete_it(language, words):
    from beeverforge.techlead import voice

    said = voice.say(voice.NARRATION, "job.pr-ready", language, pr=PR, review="")
    assert all(w in said for w in words), said


# ── a forge that cannot be read ─────────────────────────────────────────────────────────────────

async def test_a_forge_that_cannot_be_read_is_said_and_asked_again_and_nothing_is_declared(env):
    start = await env.get_current_time()
    W.forge.says = [(start + timedelta(hours=2), RuntimeError("503 from the forge")),
                    (start + timedelta(hours=4), "open"),
                    (start + timedelta(hours=6), "merged")]
    async with _worker(env):
        h = await _start(env)

        async def gate() -> dict:
            return await h.query(JobWorkflow.awaiting_merge) or {}

        await _hours(env, 1)
        assert "unverified" not in await gate()
        await _hours(env, 2)
        seen = await gate()
        assert "503 from the forge" in seen.get("unverified", ""), seen
        assert "could not be verified" in seen["note"], seen["note"]
        assert W.settled == [] and W.told == [], "something was declared of an unread pull request"
        assert (await h.describe()).status == WorkflowExecutionStatus.RUNNING
        await _hours(env, 2)
        seen = await gate()
        assert "unverified" not in seen and "could not be verified" not in seen["note"], seen
        result = await h.result()
    assert result.state == JobState.MERGED
    assert W.told[0] - (start + timedelta(hours=6)) <= PROMPTLY


async def test_asking_for_the_ending_costs_the_history_nothing_while_nothing_changes(env):
    """A watch lasts up to fourteen days and a history has a ceiling: ten hours of asking every
    minute are one question in it."""
    W.forge.says = [((await env.get_current_time()) + timedelta(hours=10), "merged")]
    async with _worker(env):
        h = await _start(env)
        await h.result()
        history = await h.fetch_history()
    assert W.forge.asked > 10 * 60 * 0.9, W.forge.asked
    put = [e for e in history.events if e.HasField("activity_task_scheduled_event_attributes")
           and e.activity_task_scheduled_event_attributes.activity_type.name == "the_pr_ending"]
    assert len(put) == 1


# ── the question itself ─────────────────────────────────────────────────────────────────────────

def _ask(known: str = "open", **kw):
    class Once:
        def pr_status(self, *, pr, repo=""):
            said = W.forge.says[0]
            if isinstance(said, Exception):
                raise said
            return said

    W.forge, says = Once(), W.forge.says
    W.forge.says = says
    return ActivityEnvironment().run(
        acts.the_pr_ending, PrEndingInput(project="p", pr_url=PR, known=known, **kw))


async def test_the_question_is_asked_again_until_the_answer_changes():
    from temporalio.exceptions import ApplicationError

    W.forge.says = ["open"]
    with pytest.raises(ApplicationError) as again:
        await _ask()
    assert not again.value.non_retryable
    W.forge.says = ["merged"]
    assert (await _ask()).status == "merged"
    W.forge.says = ["open"]
    assert (await _ask(known="unreadable")).status == "open"


async def test_a_word_no_forge_should_say_is_unreadable_never_an_ending():
    W.forge.says = ["locked"]
    seen = await _ask()
    assert seen.status == "unreadable" and "locked" in seen.why


async def test_a_forge_that_flaps_stops_being_said_and_its_ending_still_is():
    from temporalio.exceptions import ApplicationError

    W.forge.says = [RuntimeError("503")]
    assert (await _ask()).status == "unreadable"
    with pytest.raises(ApplicationError):
        await _ask(only_the_end=True)
    W.forge.says = ["closed"]
    assert (await _ask(only_the_end=True)).status == "closed"


# ── jobs already running ────────────────────────────────────────────────────────────────────────

def _before(monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    later = (wf._THE_ENDING_IS_WATCHED, wf._A_STOP_IS_RUN_ONCE_MORE)
    monkeypatch.setattr(tw, "patched", lambda name: False
                        if name.startswith(later) else real(name))


async def test_a_job_begun_before_this_replays_and_is_watched_from_its_next_look(env, monkeypatch):
    """The job has been waiting an hour when the worker is replaced: what it recorded replays, and
    its next look begins to ask for the ending."""
    with monkeypatch.context() as m:
        _before(m)
        # nothing cached, so the job is not kept for a worker that is gone
        async with _worker(env, max_cached_workflows=0):
            h = await _start(env)
            await _hours(env, 1)
        before = await h.fetch_history()
    assert W.forge.asked < 40, "the recording already asks for the ending"
    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(before)

    now = await env.get_current_time()
    done_at = now + timedelta(hours=1, minutes=3)
    W.forge.says = [(done_at, "merged")]
    async with _worker(env):            # a worker that never saw the job: it replays it whole
        result = await h.result()
        after = await h.fetch_history()
    assert result.state == JobState.MERGED
    assert W.told[0] - done_at <= PROMPTLY, W.told[0] - done_at
    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(after)


async def test_a_park_recorded_before_this_replays_to_its_old_ending(env, monkeypatch):
    W.hold = "the branch conflicts with main and needs a person"
    W.forge.says = [((await env.get_current_time()) + timedelta(hours=1), "merged")]
    with monkeypatch.context() as m:
        _before(m)
        async with _worker(env):
            h = await _start(env)
            await _until(lambda: bool(W.marked), "the park")
            await _hours(env, 2)
            assert (await h.describe()).status == WorkflowExecutionStatus.RUNNING
            await h.signal(JobWorkflow.act_on_impediment, args=["resume"])
            assert (await h.result()).state == JobState.MERGED
        history = await h.fetch_history()
    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(history)


def test_the_worker_registers_the_question():
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert acts.the_pr_ending in WORKER_ACTIVITIES
