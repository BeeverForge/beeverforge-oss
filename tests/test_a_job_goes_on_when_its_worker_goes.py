"""#1125, part b — a job whose worker went away goes on from its step, and does not park on it.

WHAT HAPPENED. Every install restarts the worker. The run it had in hand was ended as a stop and
reported as failed, the job parked on that as on a verdict, and a card with nothing wrong in it
waited for a person to press Resume.

WHAT IS HELD HERE, on Temporal's own test server with the real `JobWorkflow`: the step that lost its
worker is done again, with the handle and the decision it had; a second such end in a row parks and
names the cause; everything else that ends a run parks as it did; and a job that had parked on it
replays.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta

import pytest
from gate_answers import SEAL_CHECK, answer_merge_gate
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus, WorkflowFailureError
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    CancelledError,
    RetryState,
    TerminatedError,
)
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.contracts import JobState, ReviewResult, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import DeliveredDocument
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    FiledDocuments,
    FileDocumentsInput,
    GateSealInput,
    GatherVerdict,
    JobParams,
    MergeCheckInput,
    PreflightVerdict,
    RerunCheckInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

TQ = "test-a-job-goes-on"
pytestmark = pytest.mark.owns_its_engine

#: What each run answers, in order, the last one for all that follow; what each read of the pull
#: request's checks says, the same way; and what each pass over the pull request does ("gone",
#: "error" or "done"). The pull request is merged once the last read of its checks is made.
SCRIPT: list[str] = []
CHECKS: list[str] = []
PASSES: list[str] = []
RUNS: list[RunJobInput] = []
PASSED: list[object] = []
ENDED: list[str] = []  # each time the forge was asked who merged the pull request
RERUNS: list[RerunCheckInput] = []  # each time the platform re-ran a declared review check
STARTED: dict[str, asyncio.Event] = {}
READ = ReviewResult(decision="approved", score=90, summary="reads well")


def _gone() -> ApplicationError:
    """What the engine is told when a worker is shut down under an activity (measured in
    `test_a_worker_restarted_in_the_middle_of_a_run…` below, which really does it)."""
    return ApplicationError("Worker is shutting down", type="WorkerShutdown", non_retryable=True)


@activity.defn(name="run_job")
async def _run(inp: RunJobInput) -> RunResult:
    RUNS.append(inp)
    STARTED["run"].set()
    what = SCRIPT[min(len(RUNS), len(SCRIPT)) - 1]
    if what == "silent":
        while True:  # at work until it is told to stop, which an activity hears by its heartbeat
            activity.heartbeat()
            await asyncio.sleep(0.05)
    if what == "gone":
        raise _gone()
    if what == "error":
        raise ApplicationError("the harness failed", non_retryable=True)
    if what == "paused":
        return RunResult(ticket_id=inp.issue, state=JobState.PAUSED, note="usage limit",
                         resume_handle="s1", spent_turns=40)
    if what == "red":
        return RunResult(ticket_id=inp.issue, state=JobState.ON_HOLD, hold_cause="code",
                         note="validations failed after 2 repair attempt(s)")
    record = DeliveredDocument(path="decisions/0001.md", text="# Why")
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/87", review=READ if what == "reviewed" else None,
                     documents=[record] if what == "with a record" else [])


@activity.defn(name="check_pr_status")
async def _status(inp: MergeCheckInput) -> str:
    return "open" if CHECKS else "merged"


@activity.defn(name="read_ci_checks")
async def _checks(inp: MergeCheckInput) -> CiDecision:
    said = CHECKS.pop(0)
    if said == "inconclusive":
        return CiDecision(verdict="failure", action="ask", why="inconclusive",
                          checks=["review"], declared=["review"],
                          note="the review ended without a finding")
    return CiDecision(verdict=said, action="repair" if said == "failure" else "wait",
                      evidence="a test failed" if said == "failure" else "")


async def _pass_over_the_pull_request(inp) -> RunResult:
    PASSED.append(inp)
    what = PASSES.pop(0)
    if what == "gone":
        raise _gone()
    if what == "error":
        raise ApplicationError("the pass failed", non_retryable=True)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=what == "changed")


@activity.defn(name="repair_ci")
async def _repair_ci(inp: CiRepairInput) -> RunResult:
    return await _pass_over_the_pull_request(inp)


@activity.defn(name="adjust_pr")
async def _adjust(inp: AdjustInput) -> RunResult:
    return await _pass_over_the_pull_request(inp)


@activity.defn(name="merge_pr_saying_why")
async def _merge(inp: MergeCheckInput) -> str:
    return await _the_forge_is_told("merge")


@activity.defn(name="close_pr")
async def _close(inp: MergeCheckInput) -> bool:
    return not await _the_forge_is_told("close")


@activity.defn(name="review_pr")
async def _review(inp: ReviewPassInput) -> RunResult:
    read = await _pass_over_the_pull_request(inp)
    return read.model_copy(update={"review": READ})


@activity.defn(name="file_documents")
async def _file(inp: FileDocumentsInput) -> FiledDocuments:
    await _the_forge_is_told("file")
    return FiledDocuments(ok=True, commit="c0ffee", repo="x/context",
                          paths=[d.path for d in inp.documents])


@activity.defn(name="pr_ended_by")
async def _who(inp: MergeCheckInput) -> dict:
    ENDED.append(inp.pr_url)
    return {"who": "", "by_the_factory": None}


@activity.defn(name="rerun_declared_check")
async def _rerun_declared(inp: RerunCheckInput) -> str:
    RERUNS.append(inp)
    if len(RERUNS) == 1:
        raise _gone()
    return ""


async def _the_forge_is_told(what: str) -> str:
    PASSED.append(what)
    if PASSES.pop(0) == "gone":
        raise _gone()
    return ""


def _answers(name: str, answer):
    async def it(inp) -> object:
        return answer
    return activity.defn(name=name)(it)


QUIET = [SEAL_CHECK, *(_answers(name, answer) for name, answer in {
    "preflight_check": PreflightVerdict(verdict="fit"), "stop_job": 1,
    "gather_context": GatherVerdict(verdict="proceed"), "pr_mergeable_state": "blocked",
    "settle_ticket": "", "mark_needs_action": "",
    "diagnose_impediment": False, "fetch_ticket_title": "a ticket", "refresh_knowledge": "published",
    "notify_coordinator_say": None, "tell_the_requester": True, "record_outcome": "ok",
    "tell_the_requester_it_merged": True, "record_job_metrics": None}.items())]


@pytest.fixture
async def env():
    for kept in (RUNS, CHECKS, PASSES, PASSED, ENDED, RERUNS):
        kept.clear()
    STARTED["run"] = asyncio.Event()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env, seal=None, **kw) -> Worker:
    return Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                  activities=[_run, _status, _checks, _repair_ci, _adjust, _merge, _close,
                              _review, _file, _who, _rerun_declared, seal or SEAL_CHECK,
                              *QUIET[1:]],
                  workflow_runner=UnsandboxedWorkflowRunner(), max_cached_workflows=0, **kw)


async def _start(env, *script: str, **params):
    SCRIPT[:] = script
    return await env.client.start_workflow(
        JobWorkflow.run, JobParams(project="p", issue="87", promote=False, **params),
        id=f"wf-{uuid.uuid4()}", task_queue=TQ)


async def _at_its_merge(env, h) -> None:
    for _ in range(120):
        if (await h.query(JobWorkflow.awaiting_merge) or {}).get("pr_url"):
            return
        await env.sleep(timedelta(seconds=1))
    raise AssertionError("the job never waited for its merge")


async def _parked(env, h) -> dict:
    for _ in range(120):
        if said := await h.query(JobWorkflow.awaiting_action):
            return said
        assert (await h.describe()).status is WorkflowExecutionStatus.RUNNING, "it ended instead"
        assert len(RUNS) + len(PASSED) < 9, "it goes on for ever"
        await env.sleep(timedelta(seconds=10))
    raise AssertionError("the job never parked")


async def _ends(h) -> RunResult:
    return await asyncio.wait_for(h.result(), timeout=60)


# ── the step is done again ──────────────────────────────────────────────────────────────────────

async def test_a_worker_restarted_in_the_middle_of_a_run_runs_it_again_on_the_new_one(env):
    """The worker really is shut down, and another really comes up."""
    async with _worker(env, graceful_shutdown_timeout=timedelta(0)):
        h = await _start(env, "silent", "done")
        await asyncio.wait_for(STARTED["run"].wait(), timeout=30)
    async with _worker(env):
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    assert [r.attempt for r in RUNS] == [0, 1], "a launcher would take the second for the first"


async def test_every_try_of_the_pre_flight_together_holds_a_job_less_than_twenty_minutes(env):
    """Read from the order the engine was given. A job waits for its pre-flight before anything
    else, and twenty minutes is what its one try had (#1297)."""
    async with _worker(env):
        h = await _start(env, "done")
        await _ends(h)

    [asked] = [e.activity_task_scheduled_event_attributes
               for e in (await h.fetch_history()).events
               if e.activity_task_scheduled_event_attributes.activity_type.name
               == "preflight_check"]
    tries, policy = asked.retry_policy.maximum_attempts, asked.retry_policy
    waits = sum(policy.initial_interval.ToTimedelta().total_seconds()
                * policy.backoff_coefficient ** n for n in range(tries - 1))
    assert tries > 1, "a worker that goes away in that moment lets the card through ungated"
    assert asked.start_to_close_timeout.ToTimedelta() == timedelta(minutes=5), "each try's own"
    assert tries * asked.start_to_close_timeout.ToTimedelta().total_seconds() + waits < 20 * 60


async def test_a_worker_that_went_while_the_seal_was_checked_does_not_drop_the_answer(env):
    """A person's answer survives the worker that went away while its seal was checked: the next
    worker checks the same seal and acts on it, once."""
    real = SEAL_CHECK
    calls = {"made": 0}

    @activity.defn(name="verify_gate_seal")
    async def seal(inp: GateSealInput):
        calls["made"] += 1
        if calls["made"] == 1:
            raise _gone()
        return await real(inp)

    CHECKS[:], PASSES[:] = ["pending"] * 12, ["done"]
    async with _worker(env, seal=seal):
        h = await _start(env, "done")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, "merge", "", "roberta")
        result = await _ends(h)

    assert calls["made"] == 2, "the answer was dropped with the worker that went"
    assert result.state is JobState.MERGED, result
    assert PASSED == ["merge"], PASSED
    assert len(RUNS) == 1


async def test_an_activity_cancelled_while_the_job_goes_on_is_run_again(env, monkeypatch):
    """The fake run activity itself is cancelled, and the job is not: it runs the next step and
    does not park."""
    from temporalio import workflow as tw

    real = tw.execute_activity
    cancelled = {"once": False}

    async def cancel_the_first_attempt(*args, **kwargs):
        name = getattr(args[0], "__name__", "")
        attempt = getattr(args[1] if len(args) > 1 else None, "attempt", None)
        if name != "run_job" or attempt != 0:
            return await real(*args, **kwargs)
        task = asyncio.create_task(real(*args, **kwargs))
        await tw.sleep(timedelta(seconds=1))
        task.cancel()
        cancelled["once"] = True
        return await task

    monkeypatch.setattr(tw, "execute_activity", cancel_the_first_attempt)
    async with _worker(env):
        result = await _ends(await _start(env, "silent", "done"))

    assert cancelled["once"], "no activity was cancelled"
    assert result.state is JobState.MERGED, result
    assert [r.attempt for r in RUNS] == [0, 1]


async def test_a_declared_check_rerun_that_lost_its_worker_does_not_ask_a_person(env):
    """The platform's own re-run of a declared review check lost its worker: the next worker
    asks the forge again and goes on, rather than reading the outage as a refusal and parking."""
    CHECKS[:] = ["inconclusive", "inconclusive", "pending"]
    async with _worker(env):
        h = await _start(env, "done")
        try:
            result = await asyncio.wait_for(h.result(), timeout=15)
        except TimeoutError:
            parked = await h.query(JobWorkflow.awaiting_action)
            raise AssertionError(f"the lost re-run did not go on; parked: {parked}") from None

    assert result.state is JobState.MERGED, result
    assert [r.name for r in RERUNS] == ["review", "review"], RERUNS
    assert len(RUNS) == 1, "the builder ran again"


async def test_the_run_goes_on_with_the_handle_it_had(env):
    """A resumed run that lost its worker is the same resumed run: its session and its effort."""
    async with _worker(env):
        result = await _ends(await _start(env, "paused", "gone", "done"))

    assert result.state is JobState.MERGED, result
    assert [(r.resume_handle, r.spent_turns) for r in RUNS] == [(None, 0), ("s1", 40), ("s1", 40)]


async def test_a_watch_that_lost_its_worker_goes_back_to_the_pull_request(env):
    """The work is done and its pull request is open: the builder is not run again."""
    CHECKS[:], PASSES[:] = ["failure", "failure", "pending"], ["gone", "done"]
    async with _worker(env):
        result = await _ends(await _start(env, "done"))

    assert result.state is JobState.MERGED, result
    assert len(RUNS) == 1 and len(PASSED) == 2
    assert [(p.attempt, p.done_again) for p in PASSED] == [(1, 0), (1, 1)], (
        "one pass is counted as two, or a launcher would answer it with the stopped task")


@pytest.mark.parametrize("kind, pass_", [("r", CiRepairInput), ("a", AdjustInput),
                                         ("v", ReviewPassInput)])
def test_a_launcher_knows_the_pass_done_again_from_the_one_that_was_lost(monkeypatch, kind, pass_):
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import activities

    monkeypatch.setattr(activities.activity, "info", lambda: SimpleNamespace(workflow_run_id="j"))
    first = pass_(project="p", issue="87", pr_url="https://x/pr/1", attempt=2)
    again = first.model_copy(update={"done_again": 1})

    assert activities._the_pass_is_called(kind, first) == f"j-{kind}2", "a pass in flight is renamed"
    assert activities._the_pass_is_called(kind, again) == f"j-{kind}2-w1"


async def test_what_a_person_asked_for_is_done_by_the_next_worker(env):
    """The pass they asked for went with the worker, and the asking did not: their words are acted
    on again, and it counts as the one pass it is."""
    CHECKS[:], PASSES[:] = ["pending"] * 12, ["gone", "done"]
    async with _worker(env):
        h = await _start(env, "done")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, "adjust", "make the button blue", "roberta")
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    assert [(p.instruction, p.by, p.attempt) for p in PASSED] == [
        ("make the button blue", "roberta", 1)] * 2
    assert len(RUNS) == 1


@pytest.mark.parametrize("answer, told, ending", [
    ("merge", "merge", JobState.MERGED), ("discard", "close", JobState.SKIPPED)])
async def test_a_merge_and_a_discard_are_done_by_the_next_worker_too(env, answer, told, ending):
    CHECKS[:], PASSES[:] = ["pending"] * 8, ["gone", "done"]
    async with _worker(env):
        h = await _start(env, "done")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, answer, "", "roberta")
        result = await _ends(h)

    assert PASSED == [told, told] and len(RUNS) == 1
    assert result.state is ending and "went away" not in (result.note or ""), result


async def test_a_new_head_read_that_lost_its_worker_reads_the_same_head_on_the_next(env):
    """A pass pushed a new head and the platform's read of it lost its worker: the next worker
    reads that head, rather than reporting it unread to the person for the outage."""
    CHECKS[:], PASSES[:] = ["pending"] * 12, ["changed", "gone", "done"]
    async with _worker(env):
        h = await _start(env, "reviewed")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, "adjust", "make the button blue", "roberta")
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    reviews = [p for p in PASSED if isinstance(p, ReviewPassInput)]
    assert len(reviews) == 2, "the new head was left unread"
    assert len(RUNS) == 1, "the builder ran again"


@pytest.mark.parametrize("answer, pass_", [("review", ReviewPassInput), ("address", AdjustInput)])
async def test_a_fresh_review_and_the_comments_on_it_are_done_again_and_counted_once(
        env, answer, pass_):
    """The re-review a person asked for, and the pass on what people wrote on the pull request."""
    CHECKS[:], PASSES[:] = ["pending"] * 12, ["gone", "done", "done"]
    async with _worker(env):
        h = await _start(env, "reviewed")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, answer, "", "roberta")
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    assert [type(p) for p in PASSED] == [pass_, pass_] and len(RUNS) == 1
    assert [(p.attempt, p.done_again) for p in PASSED] == [(1, 0), (1, 1)]


@pytest.mark.parametrize("checks, passes", [(["pending"], []),
                                            (["failure", "pending"], ["gone"])])
async def test_a_filing_that_lost_its_worker_is_a_filing_to_do_and_not_a_merge_to_watch(
        env, checks, passes):
    """The pull request merged, and the worker went while the card's documents were filed: in the
    watch that followed the run, and in one a lost worker had already sent the job back to. The
    job does not watch a merged pull request: it parks on the filing, and a resume files again."""
    CHECKS[:], PASSES[:] = checks, [*passes, "gone", "done"]
    async with _worker(env):
        h = await _start(env, "with a record")
        parked = await _parked(env, h)
        assert ENDED == ["https://x/pr/1"] and PASSED[len(passes):] == ["file"], (
            "the merge was settled twice")
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await _ends(h)

    assert "decisions/0001.md" in parked["note"] and "twice in a row" not in parked["note"]
    assert result.state is JobState.MERGED, result
    assert PASSED[len(passes):] == ["file", "file"] and len(ENDED) == len(RUNS) == 1


async def test_an_answer_whose_watch_has_ended_is_not_acted_on_again(env):
    """The pass a person asked for failed, the job parked, and they resumed it. The run that
    follows loses its worker: only the run is done again, not the pass from before the park."""
    CHECKS[:], PASSES[:] = ["pending"] * 12, ["error", "done"]
    async with _worker(env):
        h = await _start(env, "done", "gone", "done")
        await _at_its_merge(env, h)
        await answer_merge_gate(h, "adjust", "make the button blue", "roberta")
        assert "the pass failed" in (await _parked(env, h))["note"]
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    assert len(RUNS) == 3 and len(PASSED) == 1, "an earlier answer was acted on a second time"


async def test_a_watch_that_goes_on_has_the_repairs_it_had_left(env):
    """Two repairs, and one lost with its worker between them: a third would be one for each
    install, for as long as the pull request is open."""
    CHECKS[:], PASSES[:] = ["failure"] * 6, ["done", "gone", "done", "done", "done"]
    async with _worker(env):
        h = await _start(env, "done")
        parked = await _parked(env, h)
        await h.terminate()

    assert [(p.attempt, p.done_again) for p in PASSED] == [(1, 0), (2, 0), (2, 1)]
    assert "went away" not in parked["note"], parked


async def test_a_watch_that_goes_on_keeps_its_deadline(env, monkeypatch):
    """A day, with a look every three hours and the worker lost at the sixth: eight looks, and the
    one made again."""
    for pace in ("_CI_POLL", "_CI_SLOW_POLL"):
        monkeypatch.setattr(wf, pace, timedelta(hours=3))
    CHECKS[:], PASSES[:] = [*["pending"] * 5, "failure", *["pending"] * 60], ["gone", "done"]
    async with _worker(env):
        result = await _ends(await _start(env, "done", merge_deadline_days=1))

    assert "PR not merged within 1d" in result.note and len(PASSED) == 1, result
    assert 66 - len(CHECKS) in (8, 9, 10), "the day began again with the new worker"


async def test_two_runs_that_lost_their_worker_with_one_that_finished_between_are_not_a_row(env):
    async with _worker(env):
        result = await _ends(await _start(env, "gone", "paused", "gone", "done"))

    assert result.state is JobState.MERGED, result
    assert len(RUNS) == 4


async def test_an_open_pull_request_outlives_an_install_each_day(env, monkeypatch):
    """A watch lasts days, and each install ends one: they are not two in a row."""
    monkeypatch.setattr(wf, "_A_WATCH_THAT_HELD", timedelta(minutes=10))
    a_while = ["pending"] * 7  # a look every two minutes
    CHECKS[:] = ["failure", *a_while, "failure", *a_while, "failure", "pending"]
    PASSES[:] = ["gone", "gone", "done"]
    async with _worker(env):
        result = await _ends(await _start(env, "done"))

    assert result.state is JobState.MERGED, result
    assert len(RUNS) == 1 and len(PASSED) == 3


async def test_a_watch_that_ended_by_itself_ends_the_row(env):
    """A repair lost its worker, and the watch went on and parked on its red checks. The run a
    person's resume starts loses its worker: the first time since they acted, not the second."""
    CHECKS[:] = [*["failure"] * 4, *["pending"] * 4]
    PASSES[:] = ["gone", "done", "done"]
    async with _worker(env):
        h = await _start(env, "done", "gone", "done")
        await _parked(env, h)
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await _ends(h)

    assert result.state is JobState.MERGED, result
    assert len(RUNS) == 3 and len(PASSED) == 3


# ── the second in a row ─────────────────────────────────────────────────────────────────────────

async def test_the_second_end_in_a_row_parks_and_names_the_cause(env):
    async with _worker(env):
        h = await _start(env, "gone")
        parked = await _parked(env, h)
        await h.terminate()

    assert len(RUNS) == 2, "it was run a third time, or not a second"
    assert "went away twice in a row" in parked["note"]
    assert "Worker is shutting down" in parked["note"]
    assert parked["cause"] == "environment"


async def test_two_lost_passes_over_one_pull_request_park_the_same_way(env):
    CHECKS[:], PASSES[:] = ["failure", "failure", "failure"], ["gone", "gone", "done"]
    async with _worker(env):
        h = await _start(env, "done")
        parked = await _parked(env, h)
        await h.terminate()

    assert len(RUNS) == 1 and len(PASSED) == 2
    assert "went away twice in a row" in parked["note"]


# ── what ends a run as it did ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("what, says", [("error", "the harness failed"),
                                        ("red", "validations failed after 2")])
async def test_an_error_and_a_red_gate_park_at_once(env, what, says):
    async with _worker(env):
        h = await _start(env, what)
        parked = await _parked(env, h)
        await h.terminate()

    assert len(RUNS) == 1 and says in parked["note"], parked


async def test_a_job_a_person_cancelled_is_not_run_again(env):
    # a heartbeat is sent at once, and the cancel comes back with its answer: no wait in real time
    at_once = {f"{which}_heartbeat_throttle_interval": timedelta(milliseconds=20)
               for which in ("max", "default")}
    async with _worker(env, **at_once):
        h = await _start(env, "silent")
        await asyncio.wait_for(STARTED["run"].wait(), timeout=30)
        await h.cancel()
        result = await _ends(h)

    assert len(RUNS) == 1, "a job somebody cancelled was run again"
    assert result.state is JobState.ON_HOLD
    assert "Activity cancelled" in result.note and "twice in a row" not in result.note


async def test_a_job_a_person_stopped_is_not_run_again(env):
    """`stop` terminates the job (`actions.catalog._stop`), and nothing of it runs after that."""
    async with _worker(env):
        h = await _start(env, "silent", "done")
        await asyncio.wait_for(STARTED["run"].wait(), timeout=30)
        await h.terminate(reason="stopped by roberta")
        with pytest.raises(WorkflowFailureError) as ended:
            await _ends(h)

    assert isinstance(ended.value.cause, TerminatedError), ended.value.cause
    assert (await h.describe()).status is WorkflowExecutionStatus.TERMINATED
    assert len(RUNS) == 1, "a job somebody stopped was run again"


def _ended_by(cause: BaseException) -> ActivityError:
    error = ActivityError("the run ended", scheduled_event_id=1, started_event_id=2, identity="w",
                          activity_type="run_job", activity_id="1",
                          retry_state=RetryState.MAXIMUM_ATTEMPTS_REACHED)
    error.__cause__ = cause
    return error


async def test_the_cause_alone_says_whether_the_job_lost_its_worker():
    """An activity cancelled while its job was not counts too. A heartbeat that stopped does not:
    that worker may still be writing, and `engine-interrupted` waits before it runs again."""
    from temporalio.exceptions import TimeoutError as EngineTimeout
    from temporalio.exceptions import TimeoutType

    def timed_out(kind):
        return EngineTimeout("gone", type=kind, last_heartbeat_details=[])

    assert wf._the_job_lost_its_worker(_ended_by(_gone()))
    assert wf._the_job_lost_its_worker(_ended_by(CancelledError("cancelled")))
    assert not wf._the_job_lost_its_worker(_ended_by(timed_out(TimeoutType.HEARTBEAT)))
    assert not wf._the_job_lost_its_worker(_ended_by(timed_out(TimeoutType.START_TO_CLOSE)))
    assert not wf._the_job_lost_its_worker(_ended_by(ApplicationError("broke", type="OSError")))
    assert not wf._the_job_lost_its_worker(_gone()), "not an activity's end at all"


def test_no_post_merge_step_runs_inside_the_lost_worker_handler():
    """The merge watch's loop breaks before the post-merge tail: promotion, the deploy watch, the
    refresh and the merge's own steps run outside the handler that sends a job back to its watch,
    so a merged job is never sent back to watching (#1125)."""
    import ast

    from tests.the_tree_read_once import parsed

    tree = parsed(wf.__file__)
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "JobWorkflow")
    lifecycle = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef)
                     and n.name == "_lifecycle")
    handlers = [n for n in ast.walk(lifecycle) if isinstance(n, ast.Try)
                and any("_the_job_lost_its_worker" in ast.unparse(h) for h in n.handlers)]
    assert len(handlers) == 1, "the lost-worker handler is not one try"

    def referenced(node: ast.AST) -> set[str]:
        names: set[str] = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                names.add(n.id)
            elif isinstance(n, ast.Attribute):
                names.add(n.attr)
        return names

    caught, called = referenced(handlers[0]), referenced(lifecycle)
    watch_loop = next(n for n in ast.walk(lifecycle) if isinstance(n, ast.While)
                      and "_watch_to_merge" in ast.unparse(n))
    assert any(isinstance(n, ast.Break) for n in watch_loop.body), (
        "the watch loop has no direct break before the post-merge tail")
    for name in ("promote_staging", "release_prod", "_spawn_deploy_watch",
                 "_finish_at_the_merge", "_refresh_the_map_on_its_own",
                 "_tell_the_requester_it_merged", "_flag_review_findings"):
        assert name in called, f"{name} is not called in _lifecycle"
        assert name not in caught, f"{name} runs inside the lost-worker handler"


# ── a job in flight when this is installed ──────────────────────────────────────────────────────

async def test_a_job_that_parked_on_it_before_this_replays(env, monkeypatch):
    """A recording made without the marker, as a worker before this one wrote it."""
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched",
                  lambda name: False if name == wf._A_JOB_GOES_ON else real(name))
        async with _worker(env):
            h = await _start(env, "gone")
            parked = await _parked(env, h)
            old = await h.fetch_history()
            await h.terminate()
    assert len(RUNS) == 1 and "job errored after retries" in parked["note"], (
        "the recording is not of the old way")

    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter,
                   workflow_runner=UnsandboxedWorkflowRunner()).replay_workflow(old)
