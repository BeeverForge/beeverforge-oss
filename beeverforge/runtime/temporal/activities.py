"""Activities — the side-effecting steps, each a durable, retryable unit.

An activity is where the framework touches the outside world (clone, run the
agent, tests, open a PR, tag, observe an environment). Temporal records each
one's result in history, so a crash resumes from the last completed activity
instead of restarting the job.

Every job runs in the deployment's box (run_job, promote_staging, release_prod): the
`worktree` or `container` box the core ships, or a remote runner an add-on declares on the
`box_runner` axis (`fargate` comes with `beeverforge-aws`). The side-effecting work happens
where gh + credentials + the cloned repo live, and the launcher's job-tag idempotency
(re-attach / reconcile) makes retries safe. The forge
operations themselves are find-or-create idempotent. Each activity offloads its
blocking launcher call to a thread so the event loop stays free to heartbeat.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import dataclasses
import json
import logging
import re as _re_module
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, NamedTuple
from urllib.parse import quote

from temporalio import activity
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory

from beeverforge import gitpin, namespace
from beeverforge.adapters.abilities import FORGE, TRACKER
from beeverforge.adapters.board.columns import CANONICAL_COLUMNS
from beeverforge.adapters.channel.registry import channel_destination
from beeverforge.adapters.forge.base import (
    RerunRefused,
    can_pin_a_merge,
    force_merge_at,
    head_sha_of,
    log_cut_from,
    merge_pr_at,
    rerun_check_of,
)
from beeverforge.adapters.sandbox.registry import installed_box_traits, remote_box
from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.adapters.sandbox.timeouts import LAUNCHER_TIMEOUT
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts import stop as stops
from beeverforge.contracts.checks import (
    NOTHING_RAN,
    STALE,
    CiDecision,
    carries_findings,
    decide,
    declares_no_checks,
    for_the_history,
    tell_declared_checks,
)
from beeverforge.contracts.checks import read as read_checks
from beeverforge.contracts.forge_capabilities import asked, can, cannot
from beeverforge.contracts.refs import (
    SPLIT_CHILD_MARK,
    canonical_ref,
    project_keys,
    read_entries,
    ref_label,
    ref_sort_key,
)
from beeverforge.contracts.review_threads import GivenThread, ThreadAnswer
from beeverforge.contracts.run import WHY_IT_WAS_NOT_MERGED, MergeHold
from beeverforge.credentials import box_launch_credentials, box_options
from beeverforge.factory import build_runner, resolve_box_image
from beeverforge.locks import Waited, lock_for
from beeverforge.observability import limits, logs
from beeverforge.orchestrator import child_criteria
from beeverforge.registry import ProjectRegistry
from beeverforge.review import threads
from beeverforge.runtime import job_branch
from beeverforge.runtime.card_repo import (
    _checkout_key,
    _ref_repo,
    _runner_view,
    _without_userinfo,
    branch_id_of_a_job,
    branch_of,
)
from beeverforge.runtime.pass_room import around_a_pass
from beeverforge.runtime.repairable import changed_paths, log_names_the_change, what_to_repair
from beeverforge.runtime.temporal.io import (
    HELD_WHATEVER_A_CHECK_SAYS,
    REVIEW_THREAD,
    SETTLED_BY_THE_NAMED_CHECK,
    THE_BASE_MOVED,
    THE_HEAD_MOVED,
    THE_NAMED_CHECK_PASSED,
    THE_TECH_LEAD,
    AdjustedInput,
    AdjustInput,
    AfterMainInput,
    AnswerThreadsInput,
    AskInput,
    BoxProveInput,
    CiRepairInput,
    ClaimId,
    ClaimInput,
    ConflictPassInput,
    CoordinatorInput,
    CoordinatorItem,
    CoordinatorSayInput,
    DeployFailureInput,
    DeployNotifyInput,
    DeployStatusInput,
    FiledDocuments,
    FileDocumentsInput,
    GateSealInput,
    GatherInput,
    GatherVerdict,
    HoldSyncInput,
    JobMetricsInput,
    JobParams,
    KnowledgeBehindInput,
    KnowledgeRefreshInput,
    MainLook,
    MainLookInput,
    MergeAskedInput,
    MergeCheckInput,
    MergedInput,
    OnboardInput,
    OutsideCommit,
    OverheardInput,
    PassGrantedInput,
    PlaceInput,
    PrDescriptionInput,
    PreflightInput,
    PreflightVerdict,
    PrEndingInput,
    PreviewPlanInput,
    PreviewStepInput,
    PreviewStepResult,
    PreviewUpInput,
    ProductAnswerInput,
    ProductAskInput,
    ProductBaselineInput,
    ProductBreakdownInput,
    ProductCardInput,
    ProductNeedsActionInput,
    ProductQueueInput,
    ProductSayInput,
    PromoteInput,
    PrSeen,
    RatePauseInput,
    ReadyForYouInput,
    ReadyInput,
    ReleaseInput,
    ReportInput,
    ReReviewSaidInput,
    RerunCheckInput,
    ReviewLoopInput,
    ReviewPassInput,
    RunContentsInput,
    RunJobInput,
    ScanInput,
    SplitInput,
    StartJobsInput,
    StopEndsInput,
    TechLeadCardsInput,
    TechLeadStopInput,
    TicketRef,
    TurnInput,
    TurnProgress,
    WhoActsInput,
    WhoseCommitsInput,
    mergeable_state_at,
    settled_at,
)
from beeverforge.runtime.temporal.job_life import JOB_EXECUTION_CEILING_DAYS, job_ends_by
from beeverforge.runtime.temporal.vocabulary import (
    ITS_TURN,
    LOOKED,
    LOOKING,
    SILENT,
    the_lead_has_it,
)
from beeverforge.util import yaml_io
from beeverforge.util.bounded import BoundedDict
from beeverforge.util.cut import line_of

if TYPE_CHECKING:
    from beeverforge.contracts.run import FinishedChange
    from beeverforge.runtime.boxed_job import BoxConfig


def _resolved_image(project, *, sandbox: str, explicit: str | None = None) -> str:
    """`resolve_box_image`, made NON-RETRYABLE at the activity boundary (#66).

    `resolve_box_image` raising means a project declares `box.image` for a sandbox that cannot
    honour it (ADR-0037 D4) — a DECLARATION, not a transient condition. Repeating the identical
    call cannot change the answer; the fix is a person editing the registry. Left as a plain
    `ValueError`, the SDK's default retry policy burns the activity's whole budget (3–5 attempts,
    seconds to low minutes of backoff) re-asking a question that will not change, and only THEN
    reaches a human — with the retries having bought nothing but delay before the (now correctly
    diagnosable, thanks to `describe`) park note is written.

    Every OTHER config refusal this function's callers might raise (an unknown project, an
    unreadable manifest) is a `KeyError`/`FileNotFoundError` from a DIFFERENT layer and is left
    to retry as before — narrowing this to the one call proven non-retryable rather than wrapping
    the whole activity body, which would silently swallow genuinely transient failures nearby."""
    try:
        return resolve_box_image(project, sandbox=sandbox, explicit=explicit)
    except ValueError as exc:
        raise ApplicationError(str(exc), non_retryable=True) from exc


def _image_of_the_pass(project, inp: RunJobInput) -> str:
    """The image this pass's box runs: the one stamped on the job at its launch, or, once the job
    waited, the one this deployment uses now (#694).

    A RESUME REPEATED THE FAILURE IT WAS RESUMED FROM. Measured: a job parked for two tools its box
    lacked, the deployment was given an image that has them, and the resumed job ran a whole new
    pipeline in the old one. HERE AND NOT IN THE WORKFLOW, because the answer reads the environment
    and would replay differently; nor in the resume act, because the panel that performs it is not
    given the worker's `BEEVERFORGE_SANDBOX_IMAGE` in the shipped stack, and would answer for the
    framework's default. No job is launched with an `--image` of its own, so no one-run choice is
    lost by asking again.

    AND A JOB STARTED OUTSIDE THE WORKER CARRIES NONE (#1467), for the same reason: its first pass
    asks here (`stamp.image_the_registry_names`)."""
    if inp.resumed or not inp.image:
        return _resolved_image(project, sandbox=inp.sandbox)
    return inp.image


class NoEngineClientHere(ApplicationError):
    """`engine_client()` was asked somewhere no worker is holding a client for it.

    NON-RETRYABLE, for the reason `_resolved_image` is: every cause is a fact about the code that
    asked — not an activity, or the wrong kind of one — and the SDK's default policy would spend
    the whole retry budget re-asking a question about a function's signature. ITS OWN TYPE so the
    engine's history names it and a test can tell it from the engine being down."""

    def __init__(self, why: str) -> None:
        super().__init__(why, type="NoEngineClientHere", non_retryable=True)


def engine_client():
    """The durable engine's client FOR THE ACTIVITY THAT IS RUNNING: the one its worker holds.

    FIVE ACTIVITIES OPENED THEIR OWN, on every execution (#217) — `available_slots` on every
    poller tick, `start_jobs`, both coordinator notifications and the tech-lead's hourly round
    each called `connection.connect()`: a new gRPC channel (on Temporal Cloud a TLS handshake and
    an API-key exchange too), used for one or two calls and dropped, inside a process that was
    already holding a connected client built by the same function from the same environment.
    The installed SDK (1.32.0) has nothing to close a client with, so a dropped one sits in a
    reference cycle until a collection nobody schedules. MEASURED ON A REAL WORKER over a throwaway
    dev server, 2026-09-19: 60 executions of `available_slots` made 60 connects, and the process's
    established connections to the engine climbed `2, 3, … 12`, fell to 1 when the collector
    happened to run, climbed to 23, fell again — a sawtooth whose height is whatever the worker
    allocated in between. Asking here instead: 0 connects, 1 connection, all 60.

    THE SDK ALREADY HANDS IT OVER. `activity.client()` is the client `worker.py` gave `Worker(…)`,
    made once by `connection.connect()` — so the namespace, the `pydantic_data_converter` and the
    credentials are the deployment's, exactly what each of the five was rebuilding. Nothing to
    pool, key by loop or release, which is why this is not `view.connect()`, the read side's door.
    (Since #681 that door, and every other in the process, hands out this same client too:
    `connection.connect()` holds one per process. An activity still asks the SDK for it, because
    the SDK says which worker it is running in.)

    EVERY ACTIVITY ASKS HERE, and nothing else in this module spells the SDK call or a `connect`
    — `tests/test_an_activity_uses_the_client_its_worker_holds.py` parses the package for both, so
    the next activity that needs the engine finds this and not the old habit.

    OUTSIDE AN ACTIVITY IT REFUSES, AND DOES NOT CONNECT INSTEAD. Nothing in the package calls one
    of these as a plain function — the poller and the workflows execute them — so a fallback
    would run in no deployment and be the one door the habit could come back through unseen: a
    seam that connects "when there is no context" satisfies every structural guard while opening
    a client per call. The three ways to have no client are told apart because their remedies
    differ, and the SDK's own words for them are two bare `RuntimeError`s."""
    if not activity.in_activity():
        raise NoEngineClientHere(
            "the engine client was asked for outside a running activity. An activity uses the "
            "client its worker already holds, and there is no worker here: a command connects "
            "through `connection.connect()`, the panel through `view.connect()`, and a test runs "
            "the activity inside `temporalio.testing.ActivityEnvironment(client=<a double>)`.")
    try:
        return activity.client()
    except RuntimeError as exc:
        name = activity.info().activity_type
        raise NoEngineClientHere(
            f"activity `{name}` has no engine client: the worker hands its client to `async def` "
            "activities only. Declare it `async def` and move the blocking work into "
            "`asyncio.to_thread`; in a test, build the environment as "
            "`ActivityEnvironment(client=<a double>)`.") from exc


def _project_or_none(project_name: str):
    """The Project behind a name, or None. The coordinator's queue items carry only the name, and
    the judging sandbox needs the project to know which harness credentials it declared."""
    try:
        return ProjectRegistry().get(project_name)
    except Exception as exc:  # noqa: BLE001 — advisory path; a miss must degrade, not raise
        # Said out loud: degrading to None means the judging sandbox declares no harness
        # credential, so on a Bedrock deployment this is the difference between a tech-lead that
        # answers and one that cannot reach a model at all.
        activity.logger.warning("could not resolve project %r for a judging sandbox (%s)",
                                project_name, str(exc)[:120])
        return None


def _judge_for(project_name: str):
    """The JUDGMENT harness configured for a project, resolved by name.

    Some tech-lead surfaces only carry the project's name (the coordinator's queue items), so the
    Project has to be looked up. A registry miss falls back to the default harness — but SAYS SO,
    because a silent fallback is how an experiment ends up reporting clean numbers for a harness
    nobody chose. This path is advisory and best-effort by design (ADR-0015), so it must degrade
    rather than fail; loudly is the compromise."""
    from beeverforge.adapters.agent import build_techlead

    try:
        return build_techlead(ProjectRegistry().get(project_name))
    except ValueError:
        raise  # an unknown harness KIND is a config error — never paper over it
    except Exception:  # noqa: BLE001 — a registry miss/hiccup, not a config error
        activity.logger.warning(
            "judgment harness: could not resolve project %r — using the default harness",
            project_name)
        return build_techlead(None)


# ── a stop reaches the work, not only its workflow (#44) ─────────────────────────────────────────
#
# MEASURED IN THE INSTALLED SDK (temporalio 1.35), and it decided the shape. `stop` terminates the
# job's workflow (`catalog._stop`). Nothing tells a running activity that directly: its next
# heartbeat is answered NotFound by the server, core turns that into a Cancel with
# `is_not_found`, and `worker/_activity.py::_handle_cancel_activity_task` sets
# `activity.cancellation_details()` and cancels the async activity's task — so `_heartbeat_while`
# gets a CancelledError at its next beat (every ~30 s). `stop` keeps TERMINATING rather than asking
# for a cancel first: a cancel request is acted on only by the workflow, and a wedged workflow —
# the case `stop` exists for — never acts on it, so a cancel-first stop would end nothing there.
#
# WHAT ENDS THE WORK, AND WHAT DOES NOT. An ended workflow (`not_found`), a cancel the workflow
# asked for (`cancel_requested`) and a worker shutting down (`worker_shutdown`) end it: the agent's
# process groups are killed and nothing more is published. `worker_shutdown` is among them because
# a stoppable box starts its commands in a process group of their own (`stopping.own_group`), so a
# signal sent to the worker's whole group no longer reaches the harness; the shutdown's cancel is
# what reaches it instead. A heartbeat TIMEOUT, a PAUSE and a RESET are not a person ending the
# work, and they are left exactly as they were.
#
# A TIMED-OUT ATTEMPT IS NOT A STOP, AND THE ENGINE SPELLS IT LIKE ONE (#259, measured in sdk-core,
# `worker/activities.rs`). The worker's own timer for the activity's StartToClose (or heartbeat)
# timeout cancels it with `is_not_found` AND `is_timed_out`; a timeout the server noticed first
# reaches the worker as a plain NotFound on the next heartbeat, exactly as a stop's does. Read as a
# stop, a four-hour pass that ran past the ceiling was killed and its worktree removed with nothing
# pushed. So `_the_attempt_timed_out` is asked first: `timed_out`, or `not_found` while the job's
# workflow still runs (a stop ends the workflow; a timed-out attempt's workflow goes on to park).
# Such an attempt is ended as a stop is, and keeps what its agent wrote (`_keep_the_work`).
_THE_WORK_ENDS = ("not_found", "cancel_requested", "worker_shutdown")

#: How long the activity waits, after telling the runner, for its thread to end — the agent's
#: groups are already killed, so what is left is a `git worktree remove`; bounded because nothing
#: heartbeats for it any more.
_A_STOPPED_JOB_ENDS_WITHIN = 60.0

#: The same wait for an attempt that timed out (#259): its runner also commits and pushes what the
#: agent wrote, and a push whose lease is refused copies the forge's tip first (#11) — a fetch and
#: two pushes. Bounded for the same reason; a thread still keeping past it finishes on its own.
_A_TIMED_OUT_ATTEMPT_KEEPS_WITHIN = 300.0

#: How long a stop waits for a remote box's runner to answer that the job's task was ended (#452).
_A_REMOTE_BOX_ENDS_WITHIN = 60.0

#: THE STOP OF THE ACTIVITY THIS THREAD WORKS FOR (#452), set by `_heartbeat_while`, which hears
#: it; `asyncio.to_thread` carries it into the work. Read where an activity builds a runner, where
#: it launches on a remote box and before a step it takes on the forge itself, so a pass added to
#: one of them hears the stop without being handed it. None outside such an activity.
_THE_STOP: contextvars.ContextVar[Stop | None] = contextvars.ContextVar("the_stop", default=None)


@dataclasses.dataclass(eq=False)
class _Attempt:
    """One activity's work on a job, for as long as its THREAD runs (#872): the engine giving an
    attempt up ends its coroutine, and its thread goes on until it hears its stop."""

    stop: Stop
    over: threading.Event = dataclasses.field(default_factory=threading.Event)


#: The attempt at work on each job on this worker, by (project, card). One entry, because every
#: activity of a job — its run, a repair, an adjust, a re-review — uses the job's one box.
_AT_WORK: dict[tuple[str, str], _Attempt] = {}
_AT_WORK_LOCK = threading.Lock()

#: How many looks, of how many seconds, a new attempt gives the earlier one to end: what a
#: timed-out one may take to keep its work, and a stopped one's minute. The activity beats between
#: two looks, well inside its heartbeat window.
_LOOKS_FOR_THE_EARLIER, _A_LOOK = 36, 10.0


def _the_job_of(box) -> tuple[str, str]:
    return box.project, str(box.issue).lstrip("#")


class _CardBox:
    """The card's box, held against the other processes that share the state volume (#1297), by a
    lock the kernel lets go of when its holder dies. Taken and released on a thread of its own: a
    lock is released by the thread that took it, and it is taken before the work's thread starts."""

    def __init__(self, project: str, card: str) -> None:
        path = (namespace._state_dir() / "card-boxes"
                / f"{quote(project, safe='')}--{quote(card, safe='')}.lock")
        self._lock = lock_for(path, key=f"card-box:{project}:{card}")
        self._thread = ThreadPoolExecutor(1, thread_name_prefix="card-box")
        self._mutex = threading.Lock()
        self._claimed = self._let_go = False

    async def take(self, timeout: float) -> None:
        await asyncio.get_running_loop().run_in_executor(
            self._thread, partial(self._lock.acquire, timeout=timeout))

    def claim(self) -> bool:
        """The work's thread starts: the release is its from here on."""
        with self._mutex:
            self._claimed = not self._let_go
            return self._claimed

    def release_if_unclaimed(self) -> None:
        """For work cancelled before its thread ever started."""
        self.release(wait=False, claimed=False)

    def release(self, *, wait: bool = True, claimed: bool = True) -> None:
        """Let go, once. `claimed` False leaves it to the work's thread where that one started:
        decided with `claim` under one lock, or the work could start on a box let go."""
        with self._mutex:
            if self._let_go or (self._claimed and not claimed):
                return
            self._let_go = True
        # queued behind a `take` still waiting; one that never got it has nothing to release
        released = self._thread.submit(self._lock.release)
        self._thread.shutdown(wait=False)
        if wait:
            released.result()


async def _the_box_is_held(box, detail: str) -> _CardBox | None:
    """The card's box for this attempt, waited for as `_the_earlier_attempt_ends` waits, and
    refused the same way. That one tells an attempt of this process to end; another process's can
    only be waited for. None for a remote box, whose retry takes up the task already running, and
    where the state directory cannot hold a lock: one process is then guarded as before."""
    from beeverforge.runtime.temporal.io import default_sandbox

    if installed_box_traits(getattr(box, "sandbox", "") or default_sandbox()).remote:
        return None
    held = _CardBox(*_the_job_of(box))
    try:
        for look in range(_LOOKS_FOR_THE_EARLIER + 1):
            if look:
                activity.heartbeat(f"{detail} — waiting for the earlier attempt to end")
            try:
                await held.take(_A_LOOK if look else 0)
                return held
            except Waited:
                if not look:
                    activity.logger.warning(
                        "BEEVERFORGE_EARLIER_ATTEMPT %s — another worker process holds this "
                        "card's box: it is waited for", detail)
        raise ApplicationError(
            "an earlier attempt of this job is still at work in another worker process and did "
            f"not end within {_LOOKS_FOR_THE_EARLIER * _A_LOOK / 60:g} minutes, so this one was "
            "not started: both would work in the same box. Resume tries again once that process "
            "is done with it.", type="EarlierAttemptAtWork", non_retryable=True)
    except OSError as exc:
        held.release(wait=False)
        activity.logger.warning("BEEVERFORGE_CARD_BOX_UNLOCKED %s — no lock could be taken in the "
                                "state directory (%s): another worker process would not be seen",
                                detail, str(exc)[:160])
        return None
    except BaseException:
        held.release(wait=False)
        raise


def _at_work(box, stop: Stop, fn, held: _CardBox | None = None):
    """`fn`, seen at work on its job from its thread's first step to its last, holding `held`."""
    def work():
        if held is not None and not held.claim():
            raise RuntimeError("the attempt was cancelled before its work started")
        mine, job = _Attempt(stop), _the_job_of(box)
        with _AT_WORK_LOCK:
            _AT_WORK[job] = mine
        try:
            return fn()
        finally:
            with _AT_WORK_LOCK:
                if _AT_WORK.get(job) is mine:  # a remote retry may be at work beside it by now
                    del _AT_WORK[job]
            if held is not None:
                held.release()
            mine.over.set()

    return work


async def _the_earlier_attempt_ends(box, detail: str) -> None:
    """End the earlier attempt of this job on this worker, its thread and its box, before this one
    starts (#872). Both use one box name and one branch: a resumed job removed the box from under
    the thread still working in it, whose `make setup` then exited 137.

    ASKED TO KEEP ITS WORK, unless a person stopped its job: the engine gave the attempt up and the
    job goes on, and its branch is where this one starts. One already told is only waited for: a
    second request would close the window it keeps its work in.

    ON A REMOTE BOX ONLY A STOPPED JOB'S IS WAITED FOR, whose task its stop is ending. Any other is
    a retry, and the launcher hands it the task that is running.

    ONE THAT WILL NOT END REFUSES THIS ONE, in a sentence the job parks with: two attempts at work
    in one box is the defect. A dead worker's attempt is not seen here, and died with it; another
    live process's is `_the_box_is_held`'s to see."""
    with _AT_WORK_LOCK:
        earlier = _AT_WORK.get(_the_job_of(box))
    if earlier is None:
        return
    from beeverforge.runtime.temporal.io import default_sandbox

    stopped = await asyncio.to_thread(earlier.stop.confirm) and not earlier.stop.keep
    if not stopped and installed_box_traits(box.sandbox or default_sandbox()).remote:
        return
    activity.logger.warning("BEEVERFORGE_EARLIER_ATTEMPT %s — an earlier attempt of this job is "
                            "still at work on this worker: it is ended first", detail)
    if not earlier.stop.requested:
        await asyncio.to_thread(earlier.stop.request, "a new attempt of its job started",
                                keep=True)
    for _ in range(_LOOKS_FOR_THE_EARLIER):
        activity.heartbeat(f"{detail} — waiting for the earlier attempt to end")
        if await asyncio.to_thread(earlier.over.wait, _A_LOOK):
            return
    raise ApplicationError(
        "an earlier attempt of this job is still at work on this worker and did not end within "
        f"{_LOOKS_FOR_THE_EARLIER * _A_LOOK / 60:g} minutes of being told to, so this one was not "
        "started: both would work in the same box. Resume tries again; if it says this again, "
        "restart the worker.", type="EarlierAttemptAtWork", non_retryable=True)


_WHY_THE_WORK_ENDS = {
    "not_found": "its workflow was ended in the engine (a stop)",
    "cancel_requested": "its workflow cancelled it",
    "worker_shutdown": "its worker is shutting down",
}


def _the_work_must_end(details) -> bool:
    """Whether a cancellation with these `ActivityCancellationDetails` ends the job's work."""
    return details is not None and any(getattr(details, k, False) for k in _THE_WORK_ENDS)


async def _the_attempt_timed_out(details) -> bool:
    """Whether a cancellation with these details ended this ATTEMPT while its job goes on (#259):
    the worker's own timer said it timed out, or the engine said the task is gone (`not_found`)
    while the job's workflow is still running. A stop ends the workflow; a timed-out attempt's
    workflow goes on, to park the job. An engine that cannot answer is read as a stop: what a stop
    forbids is any push, and the attempt is ended either way."""
    if details is None:
        return False
    if getattr(details, "timed_out", False):
        return True
    if not getattr(details, "not_found", False):
        return False
    return await _the_workflow_runs_on()


async def _the_workflow_runs_on() -> bool:
    """This activity's workflow run is still RUNNING in the engine — asked once, bounded."""
    from temporalio.client import WorkflowExecutionStatus

    try:
        client = engine_client()
        info = activity.info()
        handle = client.get_workflow_handle(info.workflow_id, run_id=info.workflow_run_id)
        described = await asyncio.wait_for(handle.describe(), timeout=_THE_ENGINE_ANSWERS_WITHIN)
    except Exception as exc:  # noqa: BLE001 — no answer is read as a stop (the caller says why)
        activity.logger.warning("BEEVERFORGE_JOB_STOP_UNASKED could not ask the engine whether "
                                "the job's workflow still runs after its activity was gone (%s) — "
                                "read as a stop: nothing is pushed", str(exc)[:160] or
                                type(exc).__name__)
        return False
    return described.status == WorkflowExecutionStatus.RUNNING


async def _keep_the_work(work: asyncio.Task, stop, detail: str) -> None:
    """End a timed-out attempt as a stop does, and let its runner keep what the agent wrote on the
    job's branch before the worktree goes (#259, `JobRunner._keep_what_the_attempt_wrote`)."""
    activity.logger.warning("BEEVERFORGE_ATTEMPT_TIMED_OUT %s — the attempt ran past its time "
                            "limit and its job goes on: the agent's processes are killed, and "
                            "what it wrote is committed and pushed to the job's branch before its "
                            "worktree is removed", detail)
    stop.request("this attempt ran past its time limit", keep=True)
    await asyncio.wait({work}, timeout=_A_TIMED_OUT_ATTEMPT_KEEPS_WITHIN)
    if not work.done():
        activity.logger.warning("BEEVERFORGE_ATTEMPT_KEPT_LATE %s — the runner thread had not "
                                "ended %ss after it was told; it keeps the work on its own",
                                detail, _A_TIMED_OUT_ATTEMPT_KEEPS_WITHIN)
        return
    if not work.cancelled():
        work.exception()


def _hearing_the_stop(runner):
    """`runner`, told of this activity's stop, and its box with it (#452, `JobRunner.hears`)."""
    stop = _THE_STOP.get()
    if stop is not None:
        runner.hears(stop)
    return runner


def _waits_for_its_store(fn):
    """`fn`, a job's work, waiting for a credential store that is away (`patience`). Entered in the
    work's OWN thread: set beside `_THE_STOP` it would hold in the heartbeat loop too."""
    from beeverforge.adapters.credential_store.patience import a_job_waits

    def work():
        with a_job_waits(lambda s: _sleeps_hearing_the_stop(s, "read a credential")):
            return fn()

    return work


def _the_attempt_was_cancelled() -> bool:
    """Whether the engine has cancelled this activity, even before the heartbeat loop's
    `CancelledError` handler has requested the stop: temporalio sets the activity's cancelled
    event when the cancellation arrives. A thread that finishes in that window must not take a
    step the next attempt owns. False outside an activity, where the tests set `_THE_STOP`."""
    try:
        return activity.is_cancelled()
    except RuntimeError:
        return False


def _unless_stopped(step: str) -> None:
    """`JobRunner._unless_stopped`, for a step an activity takes on the forge or on a remote box
    itself, outside any runner (#452). As there, a timed-out attempt that is keeping its work
    goes on (`Stop.still_keeping`)."""
    stop = _THE_STOP.get()
    if stop is None or stop.still_keeping():
        return
    if stop.confirm():
        _log.warning("BEEVERFORGE_JOB_STOPPED before %s — %s; nothing more is published", step,
                     stop.why or "a person stopped the job")
        raise JobStopped(step, stop.why)
    if _the_attempt_was_cancelled():
        _log.warning("BEEVERFORGE_JOB_STOPPED before %s — this attempt was cancelled; nothing "
                     "more is published", step)
        raise JobStopped(step, "this attempt was cancelled")


def _stop_the_box(inp) -> int:
    """Stop what the job `inp` names left running on its REMOTE box; 0 for a local one."""
    from beeverforge.runtime.temporal.io import default_sandbox

    sandbox = inp.sandbox or default_sandbox()
    if not installed_box_traits(sandbox).remote:
        return 0
    return remote_box(sandbox).stop(_box_for(
        RunJobInput(project=inp.project, issue=inp.issue, sandbox=sandbox)))


async def _end_the_remote_box(box, detail: str, details) -> None:
    """End a stopped job's task on its remote box (#452). The workflow's `_cleanup` does it for a
    job that failed, and never runs for one a person's stop terminated: the task went on, pushed
    and merged.

    NOT WHEN ONLY THE WORKER GOES (`worker_shutdown`), nor for an attempt that timed out, which
    does not come here: the job goes on, and on a box whose launcher re-attaches the engine's next
    attempt takes up the very task this would end. NEVER RAISES: the activity's answer is its
    cancellation, and a task that could not be ended is said, because it goes on and it costs."""
    if box is None or not (getattr(details, "not_found", False)
                           or getattr(details, "cancel_requested", False)):
        return
    try:
        ended = await asyncio.wait_for(asyncio.to_thread(_stop_the_box, box),
                                       timeout=_A_REMOTE_BOX_ENDS_WITHIN)
    except Exception as exc:  # noqa: BLE001 — see the docstring; a timeout is one of them
        activity.logger.warning("BEEVERFORGE_REMOTE_STOP_FAILED %s — the job was stopped and its "
                                "task on the %s box could not be ended (%s): it may still run, "
                                "publish and cost, so end it there by hand", detail, box.sandbox,
                                str(exc)[:200] or type(exc).__name__)
        return
    if ended:
        activity.logger.info("%s — %s task(s) of the stopped job ended on its remote box", detail,
                             ended)


async def _end_the_work(work: asyncio.Task, stop, detail: str, details, box=None) -> None:
    """Tell the runner thread, kill what it started, here or on the remote `box`, and wait
    (bounded) for it to clean up."""
    why = next((_WHY_THE_WORK_ENDS[k] for k in _THE_WORK_ENDS if getattr(details, k, False)), "")
    activity.logger.warning("BEEVERFORGE_JOB_STOPPED %s — %s: the agent's processes are killed, "
                            "its worktree is removed and nothing more is published", detail, why)
    stop.request(why)
    await _end_the_remote_box(box, detail, details)
    await asyncio.wait({work}, timeout=_A_STOPPED_JOB_ENDS_WITHIN)
    if not work.done():
        activity.logger.warning("BEEVERFORGE_JOB_STOPPED_LATE %s — the runner thread had not ended "
                                "%ss after it was told; it publishes nothing when it does",
                                detail, _A_STOPPED_JOB_ENDS_WITHIN)
        return
    # RETRIEVED, so nothing logs "exception never retrieved": a `JobStopped`, or whatever the
    # pass raised on its way out; the activity's own answer is the cancellation either way
    if not work.cancelled():
        work.exception()


#: The runner's thread logs here: `activity.logger` belongs to the activity's own context.
_log = logging.getLogger("beeverforge.runtime.activities")

#: How long the runner's thread waits for the engine's answer before a publishing step. An answer
#: that does not come in time is no answer: the step goes on, as it did before the engine was asked.
_THE_ENGINE_ANSWERS_WITHIN = 15.0


def _the_engine_asked(loop):
    """What the runner's thread calls before each publishing step (`Stop.ask`): a reason when this
    activity's workflow run is no longer running, None while it is or when the engine cannot say.

    WHY ASK AT ALL. `stop` terminates the workflow and the heartbeat loop hears it only when a
    heartbeat reaches the server. temporalio throttles those to `min(0.8 × heartbeat_timeout,
    max_heartbeat_throttle_interval)` — 60 s here (the job's 120 s timeout, the SDK's 60 s default,
    temporalio 1.35 `worker/_worker.py`) — so for up to a minute after `stop` answered, a runner
    whose agent finished would push, open and merge. The engine is the one record both the person's
    stop and this worker can read, wherever each of them runs.

    ON THE ACTIVITY'S OWN LOOP, which is awake (it is awaiting the thread), through the activity's
    own client. NOT FOUND is an answer — the run is gone; any other failure is not, and is logged:
    an engine this worker cannot reach is one a stop could not have reached either."""
    try:
        client = engine_client()  # the one seam (#217): the client this worker already holds
        info = activity.info()
    except NoEngineClientHere:  # a test environment built with no client: nothing to ask
        return None

    def ask() -> str | None:
        from temporalio.client import WorkflowExecutionStatus
        from temporalio.service import RPCError, RPCStatusCode

        asked = None
        try:
            handle = client.get_workflow_handle(info.workflow_id, run_id=info.workflow_run_id)
            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)
            described = asked.result(timeout=_THE_ENGINE_ANSWERS_WITHIN)
        except RPCError as exc:
            if exc.status == RPCStatusCode.NOT_FOUND:
                return "its workflow is no longer in the engine (a stop)"
            return _unasked(info.workflow_id, exc)
        except Exception as exc:  # noqa: BLE001 — a timeout or a closed loop: no answer
            if asked is not None:
                asked.cancel()
            return _unasked(info.workflow_id, exc)
        if described.status == WorkflowExecutionStatus.RUNNING:
            return None
        status = getattr(described.status, "name", str(described.status)).lower()
        return f"its workflow was {status} in the engine (a stop)"

    return ask


def _unasked(workflow_id: str, exc: BaseException) -> None:
    _log.warning("BEEVERFORGE_JOB_STOP_UNASKED could not ask the engine whether %s is still "
                 "running (%s) — the step goes on", workflow_id,
                 str(exc)[:160] or type(exc).__name__)


def _with_correlation(correlation_id: str, fn):
    """Run `fn` inside `correlation_id`'s scope, so every `JobEvent` it builds carries the id of
    the action that started this job (#43)."""
    from beeverforge.observability import audit

    def within():
        with audit.correlation_scope(correlation_id):
            return fn()

    return within


async def _heartbeat_while(fn, detail: str, *, tick=None, stop=None, box=None) -> RunResult:
    """Run blocking work in a thread while heartbeating every ~30s, so Temporal sees the
    activity is alive (a dead worker trips heartbeat_timeout instead of the full ceiling).
    On cancellation/timeout the pending thread-task is cancelled, never leaked (H7).

    `tick` IS THE ONLY MOMENT ANYTHING IS AWAKE DURING A FOUR-HOUR PASS (C-39). `fn` blocks a
    worker thread for as long as the agent runs; this loop is already up every 30 seconds to
    heartbeat, and until now it used that to say the WORKER is alive — which is not the same claim
    as the AGENT is working, and the difference is the whole of #82. A `tick` that returns a
    sentence has it appended to the heartbeat detail, so the engine's own view of the activity
    carries it too.

    IT MUST NEVER BE ABLE TO END THE WORK. A watcher raising here would cancel a pass that was
    perfectly healthy, so it is called defensively — the heartbeat is what keeps the activity
    alive, and it is issued whether or not the tick succeeded.

    `stop` is what `fn` hears when the job is stopped (`_THE_STOP`), and `box` the activity's
    input, which names the job whose task on a remote box then has to end (#452) and whose earlier
    attempt has to end first (#872)."""
    correlation = getattr(box, "correlation_id", "") if box is not None else ""
    if correlation:
        fn = _with_correlation(correlation, fn)
    if stop is not None:  # a job's pass, and not a read or a judgment beside it
        fn = _waits_for_its_store(fn)
    held = None
    if stop is not None and box is not None:
        await _the_earlier_attempt_ends(box, detail)
        held = await _the_box_is_held(box, detail)
        fn = _at_work(box, stop, fn, held)
    if stop is not None:
        # THE RUNNER ASKS THE ENGINE BEFORE IT PUBLISHES (review of #453): a heartbeat reaches the
        # server at most once a throttled minute, and a terminate is heard only then
        stop.ask = _the_engine_asked(asyncio.get_running_loop())
        _THE_STOP.set(stop)
    work = asyncio.create_task(asyncio.to_thread(fn))
    if held is not None:
        work.add_done_callback(lambda _: held.release_if_unclaimed())
    try:
        while not work.done():
            note = ""
            if tick is not None:
                try:
                    note = tick() or ""
                except Exception as exc:  # noqa: BLE001 — observing must not kill the observed
                    activity.logger.warning("the harness watcher raised (%s) — the pass continues "
                                            "unwatched", str(exc)[:160])
            activity.heartbeat(f"{detail} — {note}" if note else detail)
            await asyncio.wait({work}, timeout=30)
        return work.result()
    except asyncio.CancelledError:
        # `stop` IS WHAT THE THREAD HEARS (#44): cancelling `work` below ends only the wrapper
        details = activity.cancellation_details() if stop is not None else None
        if await _the_attempt_timed_out(details):
            await _keep_the_work(work, stop, detail)
        elif _the_work_must_end(details):
            await _end_the_work(work, stop, detail, details, box)
        raise
    finally:
        # the underlying Fargate task is stopped by the workflow's cleanup compensation
        if not work.done():
            work.cancel()


# ═════════════════════════════════════════════════════════════════════════════════════════════════
# WATCHING THE HARNESS WHILE IT RUNS (C-39, #82)
#
# The arithmetic already existed and was reached only from the END: `stream.pulses_of` turns a
# harness stream into pulses, `watch.read_harness` turns pulses into named stalls, and both were
# called from the 4h wall and the no-result branch. So the platform's answer to "is the agent
# stuck?" was correct and four hours late by construction.
#
# What was missing was somebody holding the other end of the pipe. `SandboxAdapter.tail()` is that
# end; this is the thing that pulls on it. Nothing here is new judgment — every decision is made by
# the same two functions the wall already uses, which is the card's "um cérebro só": a second
# decision path diverges from the first within three months.
#
# IT OBSERVES AND REPORTS. It never signals, throttles, kills or answers the agent — the card's own
# risk note says an interrupted pass leaves a half-written worktree and a half-pushed branch, and
# that interrupting is a second step, after thresholds have proven they do not fire on healthy runs.
# ═════════════════════════════════════════════════════════════════════════════════════════════════

#: THE LIVE WATCHER IS WHAT MAKES THE SILENCE SIGNAL EXIST AT ALL, and this line is where.
#:
#: Only opencode stamps its events with a wall clock, so post-mortem the other three harnesses
#: cannot answer "no event for N minutes" and `read_harness` honestly reports itself blind to it.
#: Reading LIVE removes the question: a pulse that arrives now happened now. The stamp is applied
#: only where the stream did not carry one, so a harness with a real clock keeps its own.
def _stamped(pulses: list, now: float) -> list:
    from dataclasses import replace

    return [p if p.at is not None else replace(p, at=now) for p in pulses]


class HarnessWatch:
    """One job's live reading of its own harness. Not a thread, not a clock — `tick()` is called by
    whoever already has one (`_heartbeat_while`, every ~30s).

    THE STATE IS PER PASS AND DIES WITH THE ACTIVITY: one pulse list, bounded by the events a
    single harness invocation emits (turns and tool calls — hundreds, not millions), released when
    this object is. Nothing module-level, nothing that outlives the job.
    """

    def __init__(self, *, harness: str, project: str, issue: str) -> None:
        self.harness = harness
        self.project = project
        self.issue = issue
        self._runner = None
        self._box = None
        self._events = None
        #: the runner's pass these pulses were read in (`JobRunner.harness_at_work`)
        self._pass = 0
        self._pulses: list = []
        #: when the box last produced ANY line, parseable or not. See `_still_writing`.
        self._last_line: float | None = None
        #: stall kinds already reported for this pass. A four-hour silence would otherwise put the
        #: same line in the panel 480 times, and a feed that repeats itself is one nobody reads on
        #: the tick that matters (`techlead.watch.worth_saying` makes the same argument for the
        #: hourly rounds).
        self._said: set[str] = set()

    def attach(self, runner) -> None:
        """The box to read and the journal to report into — BOTH from the runner, which is the
        object that actually holds them. Called from inside the worker thread the moment the runner
        exists, because that is the earliest anything can be watched; before it, `tick()` says so
        rather than reporting a quiet agent."""
        self._runner = runner
        self._box = getattr(runner, "sandbox", None)
        self._events = getattr(runner, "events", None)

    def read(self, *, now: float):
        """The reading right now, or `None` when nothing could be read — and the difference is the
        whole discipline. `None` here means *could not look*: the runner does not exist yet, the
        box cannot read its own output, this harness has no reader, or no agent pass is under way.
        `[]` pulses would mean *read it and it was empty*, which is a different sentence and is
        `read_harness`'s to write.

        ONLY AN AGENT AT WORK CAN BE STUCK. One box runs `setup:`, then the harness, then
        `validate:`, and `tail()` does not say which of them wrote; the runner knows
        (`harness_at_work`), so nothing is concluded between passes and each pass starts from no
        events. What the box wrote between passes is still read, and dropped: lines an agent wrote
        after the last look at its pass would otherwise wait there and be read as the next pass's.
        A runner that does not say is read as it streams."""
        from beeverforge.adapters.agent.stream import pulses_of
        from beeverforge.techlead.watch import read_harness

        if self._box is None:
            return None
        at_work = getattr(self._runner, "harness_at_work", None)
        between = at_work is not None and not at_work
        if at_work and at_work != self._pass:
            self._pass, self._pulses, self._last_line = at_work, [], None
        try:
            new = self._box.tail()
        except Exception as exc:  # noqa: BLE001 — advisory; a box that cannot answer is not a job
            activity.logger.warning("could not read the box for %s#%s (%s)",
                                    self.project, self.issue, str(exc)[:120])
            return None
        if new is None or between:
            # the box says it cannot read itself — never "the agent said nothing" — or what it
            # wrote is no pass's
            return None
        if new:
            self._last_line = now
        fresh = pulses_of(self.harness, "".join(new))
        if fresh is None and not self._pulses:
            return None  # no reader for this harness: nothing may be concluded, ever
        self._pulses.extend(_stamped(fresh or [], now))
        # `grant_known=False`: the tool allow-list belongs to the agent adapter's invocation and
        # does not reach here, so the "reaching for what it was never granted" signal reports
        # itself unanswerable rather than reading absence as good behaviour.
        return self._not_the_next_command(read_harness(self._pulses, now=now, grant_known=False),
                                          now=now)

    def _not_the_next_command(self, reading, *, now: float):
        """Drop a silence finding while the box is demonstrably still writing.

        A pass also writes lines that are no event of the harness's, so its last pulse can age
        while the box is busy. A false alarm is how a watcher gets turned off before the real one
        fires. (`setup:` and `validate:` are `read`'s: it does not look there.)

        THIS IS NOT A SECOND CLASSIFIER, and the distinction matters because a second decision path
        is what this card explicitly forbids. `read_harness` still decides everything; this declines
        to REPORT one of its findings when the raw stream contradicts the premise it was computed
        from — the harness cannot be silent while lines are arriving.

        IT CANNOT HIDE THE STALL IT EXISTS FOR. A harness stuck at a prompt, looping inside its own
        thinking, or waiting on an approval nobody will give writes NOTHING — no lines at all — so
        `_last_line` stops moving and the finding stands. What it hides is a box that is busy with
        something else, which was never the thing being looked for."""
        from dataclasses import replace

        from beeverforge.techlead.watch import HARNESS_SILENCE_MINUTES, SILENT

        if not reading.stalls or self._last_line is None:
            return reading
        if now - self._last_line >= HARNESS_SILENCE_MINUTES * 60:
            return reading
        kept = tuple(s for s in reading.stalls if s.kind != SILENT)
        return reading if len(kept) == len(reading.stalls) else replace(reading, stalls=kept)

    def tick(self) -> str:
        """Called on the heartbeat. Returns a short line for the heartbeat detail, and puts a
        stall in the job's own journal — the same sink every other event on this card goes to, so
        it lands in the panel beside them (ADR-0038: the panel is the reference surface)."""
        import time

        reading = self.read(now=time.time())
        if reading is None or not reading.stalled:
            return ""
        fresh = [s for s in reading.stalls if s.kind not in self._said]
        if not fresh:
            return ""
        self._said.update(s.kind for s in fresh)
        # ONE BRAIN. The same classifier that reads a park note reads this one, so a live stall and
        # a stall found at the wall are described and remedied identically. `reading.note` is
        # already written to be read by `classify` — see `HarnessReading.note`, which explains why
        # its wording avoids the TRANSIENT rules on purpose.
        from beeverforge.techlead.classify import classify, remedy_for

        verdict = classify(reading.note)
        remedy = remedy_for(verdict)
        from beeverforge.techlead import voice

        project = getattr(self._runner, "project", None)
        self._say(voice.say(voice.NARRATION, "job.harness-stuck",
                            str(getattr(project, "language", "") or ""), note=reading.note),
                  stalls=[s.kind for s in fresh], cause=verdict.cause,
                  remedy=remedy.action, say=remedy.say)
        return "; ".join(s.kind for s in fresh)

    def _say(self, message: str, **data) -> None:
        """Into the JOB'S OWN journal, under the job's own id — not a parallel feed.

        `_pf_emit` below keys its events `beeverforge-<project>-<issue>` because the pre-flight runs
        before a job exists. This one runs INSIDE a job, and `machine._emit` keys every event of
        that job by the ticket ref, so an id of a different shape here would put the one line that
        says "this pass is stuck" in a stream of its own, next to but not among the events an
        operator is reading. Best-effort like every journal write: a telemetry hiccup must never
        end a pass, and losing the line is said out loud because a lost warning reads exactly like
        a healthy run."""
        try:
            from beeverforge.observability.events import JobEvent, now_iso

            ref = canonical_ref(self.issue)
            self._events.emit(JobEvent(ts=now_iso(), job_id=ref, ticket_id=ref,
                                       kind="warning", message=message, data=data))
        except Exception:  # noqa: BLE001 — the journal is additive; never fail a job over it
            activity.logger.warning(
                "the harness watcher found a stall on %s#%s and could not journal it: %s",
                self.project, self.issue, message[:200])


def _watch_for(inp: RunJobInput) -> HarnessWatch | None:
    """A watcher for this job, or `None` WITH A REASON SAID OUT LOUD.

    A box that cannot be read must not get a watcher: it would attach, receive nothing for four
    hours and report a calm agent — silence read as health, which is the defect this whole card is
    about. `BoxTraits.streams` is the question, asked before anything starts believing an empty
    stream, and today `fargate` answers no (the harness's output never leaves the task; only the
    orchestrator's own `BEEVERFORGE_EVENT:` lines reach CloudWatch). Saying so in the log is
    the honest
    half: an unwatched pass should be a known gap, not an assumption."""
    from beeverforge.adapters.agent.registry import harness_kind

    try:
        # THE INSTALLED lookup, like every other activity-side question: the built-in table asked
        # here refused a plugin box before its `streams` was ever read, and the log blamed "an
        # unknown box" — a stranger's box that streams was never watched, for the wrong reason.
        if not installed_box_traits(inp.sandbox).streams:
            activity.logger.info(
                "the %r box cannot be read while it runs, so %s#%s runs unwatched — a stall in "
                "this pass stays invisible until the wall", inp.sandbox, inp.project, inp.issue)
            return None
        harness = harness_kind(_project_or_none(inp.project), "executor")
        return HarnessWatch(harness=harness, project=inp.project, issue=inp.issue)
    except Exception as exc:  # noqa: BLE001 — a watcher is advisory; never fail a job to build one
        activity.logger.warning("could not build a harness watcher for %s#%s (%s)",
                                inp.project, inp.issue, str(exc)[:120])
        return None


@activity.defn
async def run_job(inp: RunJobInput) -> RunResult:
    """Drive one ticket to a PR: get_ticket → sandbox → execute → validate →
    review → open PR. The whole existing JobRunner, as one durable step.

    A REMOTE box (`installed_box_traits(kind).remote`) runs the whole job on another machine
    through the row's own runner; a local one runs the JobRunner here (container/worktree). Every
    event the pass writes into the journal carries the correlation id of the action that started
    it (#43)."""
    from beeverforge.observability import audit

    with audit.correlation_scope(getattr(inp, "correlation_id", "")):
        # Discriminates THIS run's tasks (R8) AND this lifecycle-loop iteration: an operator
        # "Resume" after an impediment must launch a FRESH task, not reconcile the previous
        # iteration's stale stopped result (same shape as repair_ci's -r{attempt}).
        run_id = activity.info().workflow_run_id
        if inp.attempt:
            run_id = f"{run_id}-a{inp.attempt}"
        # THE WATCHER IS BUILT HERE BECAUSE THIS IS THE ONLY PLACE THAT IS AWAKE (C-39).
        # `_do_run_job` blocks a worker thread for the whole pass; the heartbeat loop below is the
        # one thing still running, so it is what pulls on the box. `watch` is None for a box that
        # cannot be read, and `_watch_for` says so in the log rather than attaching a watcher that
        # would see nothing.
        watch = _watch_for(inp)
        applied = _this_activitys_event("handed-back")
        # WHAT THE RUNNER THREAD HEARS WHEN THE JOB IS STOPPED (#44): the loop below requests it
        # on a cancel that ends the work, and `_do_run_job` hands it to the runner and its box
        stop = Stop()
        result = await _heartbeat_while(
            lambda: _refused_as_a_start(inp.project, inp.issue, _its_plan_is_compared(
                inp.project, inp.issue, _the_worker_applies(
                    inp.project, inp.issue, applied,
                    _do_run_job(inp, run_id, watch=watch, stop=stop)))),
            f"{inp.project}#{inp.issue} via {inp.sandbox}",
            tick=watch.tick if watch else None,
            stop=stop, box=inp,
        )
        try:
            # BOUNDED, BECAUSE NOTHING BEATS FOR IT: the loop above stopped beating when the job
            # returned, and the engine is still counting (`_A_PREVIEW_STARTS_WITHIN`)
            await asyncio.wait_for(_a_preview_starts_on_its_own(inp.project, inp.issue, result),
                                   timeout=_A_PREVIEW_STARTS_WITHIN)
        except TimeoutError:
            activity.logger.warning(
                "BEEVERFORGE_PREVIEW_AUTO_START_CUT %s#%s — starting its preview outlived %ss; the "
                "job's result is returned without it, and the card's button starts one",
                inp.project, inp.issue, _A_PREVIEW_STARTS_WITHIN)
        return result


def _the_worker_applies(project_name: str, issue: str, event_id: str, result: RunResult
                        ) -> RunResult:
    """THE BOX HANDS ITS OUTCOMES BACK, AND THE WORKER APPLIES THEM THROUGH THE CARD'S DOOR
    (ADR-0055 D7, #414) — a pull request opened, a merge, a delivery, a refusal, a park, in the
    order the box reached them. The box wrote only its progress marks; this is where the board, the
    record and the role's snapshot hear the rest. Returns `result`, each outcome stamped with the
    transition the door recorded (`HandedBack.event_id`), which the workflow hands the park's
    reconcile so it is answered from the record (`mark_needs_action`).

    INSIDE THE HEARTBEAT, NOT IN THE ACTIVITY'S TAIL: the door reads the card and writes the
    tracker, and a tail past the last beat is a window the engine is still counting (#408).
    `event_id` is this activity's own, so a retried activity — a box that re-attaches to the work
    it already did — is answered from the card's record and applies nothing twice (D5).

    A RESULT WITH NOTHING HANDED BACK is applied as nothing: a box from before #414 wrote its own
    outcomes, and an older result in a job's history replays as it always did. NEVER RAISES — the
    job's result is the workflow's to act on whatever the door managed."""
    if getattr(result, "conflicts", None):
        from beeverforge.observability.job_record import record_conflicts

        record_conflicts(project=project_name, issue=issue, conflicts=result.conflicts,
                         event_id=event_id)
    if not getattr(result, "handed_back", None):
        return result
    try:
        from beeverforge.lifecycle import handed_back

        project = ProjectRegistry().get(project_name)
        handed_back.apply(project, issue, result, event_id=event_id,
                          tracker=_tracker_for(project))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_CARD_OUTCOME_UNAPPLIED %s#%s — the outcomes its box "
                                "handed back did not go through the card's door (%s)",
                                project_name, issue, str(exc)[:200])
    return result


def _refused_as_a_start(project_name: str, issue: str, result: RunResult) -> RunResult:
    """WHAT THE RUN FOUND BEFORE ANY PASS, THAT THE CHECK BEFORE THE LANE COULD NOT YET READ
    (`RunResult.not_ready_missing`), recorded and routed as that check's own refusal
    (`_not_ready_before_the_lane`): the card is not started again until its text, what was said on
    it or the commits move, and its cause is told to whom it belongs. After the card's outcomes, so
    the card has left the job when it is routed. INSIDE THE HEARTBEAT, for
    `_the_worker_applies`' reason. Returns `result` untouched. NEVER RAISES."""
    if not getattr(result, "not_ready_missing", None):
        return result
    try:
        from types import SimpleNamespace

        from beeverforge.product import contract
        from beeverforge.runtime import endings, ready

        project = ProjectRegistry().get(project_name)
        tracker = _tracker_for(project)
        ticket = tracker.get_ticket(str(issue).lstrip("#"))
        missing = [m for m in map(contract.Missing.from_dict, result.not_ready_missing) if m]
        commits = ready.commits_now(project, ticket) or {}
        reach = SimpleNamespace(code_commit=str(commits.get("code") or ""),
                                context_commit=str(commits.get("context") or ""), commits=commits)
        _not_ready_before_the_lane(project, tracker, ticket, missing, reach,
                                   endings.digest(ticket), kind=ready.REHEARSED,
                                   lang=str(getattr(project, "language", "") or ""))
    except Exception as exc:  # noqa: BLE001 — the job ended and the lane is free whatever happens
        activity.logger.warning("BEEVERFORGE_NOT_READY_UNROUTED %s#%s — what its run found could "
                                "not be recorded (%s)", project_name, issue, str(exc)[:160])
    return result


def _its_plan_is_compared(project_name: str, issue: str, result: RunResult) -> RunResult:
    """WHAT THE RUN CHANGED, COMPARED WITH THE PLAN ITS DOOR RECORDED (`ready.compared`): per
    planned proof, the file the plan named is in the change or not — the measure of a plan nobody
    acted on, in shadow, and of one the builder was handed, at a gate. On the worker, because the
    worker holds the record a box does not; INSIDE THE HEARTBEAT, for `_the_worker_applies`'
    reason. Mechanical: no model, one read and one write of the store. Returns `result` untouched.
    NEVER RAISES — a measure never costs a job its result; what broke is said by name."""
    try:
        from beeverforge.runtime import ready

        ready.compared(ProjectRegistry().get(project_name), issue, result)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_PLAN_NOT_COMPARED %s#%s — the plan recorded for the "
                                "card was not compared with what its run changed (%s)",
                                project_name, issue, str(exc)[:200])
    return result


# ── what an activity does AFTER its work returned is bounded, because nothing beats for it ──────
#
# THE TAIL OF AN ACTIVITY IS NOT COVERED BY ITS HEARTBEAT (review of #408). `_heartbeat_while` and
# `_heartbeating` beat WHILE the work runs and stop the moment it returns; whatever the activity
# awaits after that runs with nothing beating, against a window the engine is still counting. Two
# tails were written that way in #405 — the start that follows a job, and the telling that follows
# a preview coming up — and both swallowed a failure while neither bounded a HANG. What is in
# them can hang: reading the previews up is a `docker ps -a` that waits sixty seconds on a daemon
# that does not answer, the engine's start is an RPC made with no timeout, and a tracker is told
# once per card, each a call to a forge that may be throttling. Measured with the heartbeat
# instrumented and a tail made to hang for N seconds, the gap from the last beat to the return
# was N plus the second the job took, with no ceiling: 4.01 s at 3, 41.01 s at 40.
#
# WHAT IT COST WAS NEVER THE PREVIEW'S. Past the window the engine fails the activity. For the job
# that is the most expensive step in the system failed — or RE-RUN, on a box that re-attaches —
# after its pull request was opened; for the preview it is a stack that came up being taken down
# as "the start did not finish", while its cards were still being told it was up.
#
# THE ARITHMETIC. A beat can be one period old when the work returns (and the preview's step may
# not have beaten at all: then the window counts from a start under one period ago), so what a
# tail has is the window LESS one period — 120 − 30 = 90 s for the job, 60 − 10 = 50 s for the
# step. Each bound keeps the return within HALF its window of the last beat: 30 + 30 of 120,
# 10 + 20 of 60. The other half is the engine's, to be handed the result in.
# `tests/test_a_preview_starts_itself_when_the_pull_request_opens.py` holds both sums against the
# windows the workflows declare, so a window that shrinks or a bound that grows is said.
#
# WHAT OUTLIVES ITS BOUND. The job's tail is a coroutine, so it is cancelled where it waits and
# begins nothing more. A THREAD CANNOT BE CANCELLED (`asyncio.to_thread`): the call in flight —
# and, for the telling, which is one thread, every card after it — runs on in the background to
# its own end (the daemon's call and the trackers' each carry a timeout of their own), and its
# result is dropped. Nothing it writes late can disagree with what is already there:
#   - a start the engine accepted after the bound is the unit's ONE workflow
#     (`preview.workflow_id`): the same start the button makes, refused as a duplicate to whoever
#     asks second, and said `starting` on the card by its own first step;
#   - the note of a start the cap held back is written on the record AS IT IS WHEN IT IS WRITTEN,
#     and only while that is still `offered` (`_held_back`);
#   - a card is commented once, because the step runs once and its answer no longer waits for
#     the telling; and the product role is told once per start, by key (`<unit>@<started_at>`).

#: How long `run_job` waits for the start that follows the job, in seconds.
_A_PREVIEW_STARTS_WITHIN = 30.0
#: How long `preview_up` waits for the telling that follows the stack coming up, in seconds.
_SAID_UP_WITHIN = 20.0


async def _a_preview_starts_on_its_own(project_name: str, issue: str, result) -> str:
    """Start the card's preview when its job just handed the pull request to a person (ADR-0050
    D6 as amended 2026-09-29, #405) — the workflow id when one was started, `""` otherwise.

    HERE, AFTER THE JOB RETURNED, AND NOT IN EITHER OF THE TWO OBVIOUS PLACES. Not inside the
    job's machine: a job never waits on, or fails over, a preview, and the machine also runs
    outside the engine (`beeverforge run`). Not as a step of `JobWorkflow`: a new command in a
    workflow with jobs in flight breaks their replay. This activity already holds the engine's
    client and returns the result the workflow is waiting for; starting a separate workflow from
    here adds nothing to the job's history.

    WHAT DECIDES IS `preview/live.py::should_start`, from the record the job's offer just wrote —
    the offer is the one judge of "this change can be previewed" (a declared shape, a named
    runtime), so the automatic start and the button can never disagree about it. A limit that
    held it back (the cap) is said on the card as a note; the button still starts it.

    NEVER FAILS THE JOB: the pull request is open and the work is done. Never HOLDS it either —
    that half of the promise is the caller's, which cuts this where it waits
    (`_A_PREVIEW_STARTS_WITHIN`)."""
    if getattr(result, "state", None) != JobState.PR_OPEN or not getattr(result, "pr_url", ""):
        return ""
    try:
        from beeverforge import preview
        from beeverforge.contracts.project import PreviewPolicy
        from beeverforge.preview import live
        from beeverforge.runtime.temporal import view as tv
        from beeverforge.runtime.temporal.io import PreviewParams, default_preview_runtime

        project = ProjectRegistry().get(project_name)
        card = preview.card_of(issue)
        if not card:
            return ""
        token = await asyncio.to_thread(preview.unit_of_card, project.name, card)
        found = await asyncio.to_thread(preview.latest, project.name, token)
        kind = default_preview_runtime()
        # THE DAEMON IS ASKED ONLY WHEN EVERYTHING CHEAPER SAID YES: handed over as a value, the
        # previews up were read on every job that opened a pull request — a project whose
        # operator turned the start off included (`should_start`, review of #408)
        start, why = await asyncio.to_thread(
            live.should_start, project, found, kind=kind,
            running=lambda: _running_previews(kind))
        if why and found is not None:
            await asyncio.to_thread(_held_back, project, token, why)
            activity.logger.info("BEEVERFORGE_PREVIEW_HELD %s %s — %s", project.name, token, why)
            return ""
        if not start:
            return ""
        policy = getattr(project, "preview", None) or PreviewPolicy()
        params = PreviewParams(project=project.name, unit=token, started_by=live.AUTO_STARTER,
                               runtime=kind, start_timeout_minutes=policy.start_timeout_minutes)
        try:
            wf_id = await tv.start_preview(engine_client(), params)
        except tv.PreviewAlreadyStarted:
            return ""  # somebody pressed the button first: one workflow per unit, as ever
        activity.logger.info("BEEVERFORGE_PREVIEW_AUTO_START %s %s (%s)", project.name, token,
                             wf_id)
        return wf_id
    except Exception as exc:  # noqa: BLE001 — the promise above: a preview never fails a job
        activity.logger.warning("no preview was started on its own for %s#%s (%s)", project_name,
                                issue, str(exc)[:200])
        return ""


def _held_back(project, token: str, why: str) -> bool:
    """The cap held an automatic start back: its sentence, as a note on the unit's record —
    whether it was written.

    ON THE RECORD AS IT IS NOW, READ HERE, AND ONLY WHILE IT IS STILL `offered` (review of #408).
    The record the decision read is as old as the daemon's answer took, and the store is
    append-only with the newest row the truth: a note written on that copy relabels `offered` a
    unit a person started in between, and hides its `starting` — or its failure — from the card
    until the next step writes. Read and written in ONE thread, so the caller's bound, which
    cannot cut a thread, cannot fall between the two."""
    from beeverforge import preview
    from beeverforge.preview import live

    now = preview.latest(project.name, token)
    if now is None or now.state != preview.OFFERED:
        return False
    said = live.held(why, getattr(project, "language", None))
    return preview.record(now.model_copy(update={
        "notes": tuple(dict.fromkeys([*now.notes, said]))}))


def _running_previews(kind: str):
    """The previews up on this deployment's runtime, for the cap — `()` when it cannot be read,
    which lets the plan step's own cap check be the judge (it refuses by name)."""
    from beeverforge.adapters.preview.registry import build_runtime

    try:
        return build_runtime(kind).running()
    except Exception as exc:  # noqa: BLE001 — an unread count is the plan step's to refuse
        activity.logger.info("could not count the previews up (%s)", str(exc)[:160])
        return ()


def _a_job_started(project, issue: str) -> list[str]:
    """THE CARD STARTED (K4): a job's run is where a start is observed, on this worker whichever box
    runs it. It is written on the card's record (`lifecycle/started.py`), once per run of this
    activity, so the story of a card that opens no pull request has its start too; and its open
    needs-action conversations are settled, "started", once per card
    (`action_sessions.after_the_card_moved`, idempotent) — here, whatever the door then says of a
    card it could not read. Returns the conversations settled. Never raises.

    BOTH IN ONE NAME (`started.started_by`, read once): the start rule, or the person who queued
    the card, or the factory — the conversations said "the factory" for a card a person queued."""
    from beeverforge.lifecycle.started import record_start, started_by

    who = started_by(project, issue)
    settled: list[str] = []
    try:
        from beeverforge.product import action_sessions

        settled = action_sessions.after_the_card_moved(
            project, issue, "picked_up", by=who, language=getattr(project, "language", None))
    except Exception as exc:  # noqa: BLE001 — the run goes on; the conversation is said open
        activity.logger.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s (%s)", issue,
                                str(exc)[:160])
    record_start(project, issue, event_id=_this_activitys_event("picked_up"), by=who)
    return settled


def _the_versions_said(project, issue: str, tracker) -> list[str]:
    """What the cards `issue` waited for published in other repositories, a sentence each for the
    run's brief — and SAID ON THE CARD, once, in the project's language: the person who reads it
    sees which version the work uses, or that nobody could read one and what is missing."""
    from beeverforge.runtime.published import said

    found = _what_it_waited_for_published(project, issue, tracker)
    if found:
        _say_on_the_card(project, tracker, f"#{str(issue).lstrip('#')}", "\n".join(
            said(p, language=getattr(project, "language", None)) for p in found))
    return [said(p) for p in found]


def _its_branch(project, issue: str) -> dict[str, str]:
    """What a runner of `issue` is told of its branch (`build_runner(branch_id=…)`): nothing, for a
    card whose ref names it."""
    named = branch_id_of_a_job(project, issue)
    return {"branch_id": named} if named else {}


def _do_run_job(inp: RunJobInput, run_id: str | None = None,
                watch: HarnessWatch | None = None, stop: Stop | None = None) -> RunResult:
    # BY TRAIT, NOT BY NAME. `if inp.sandbox == "fargate"` stood here, and it meant a third box
    # declaring `remote=True` was built as a LOCAL adapter by this line while `stop_job` ignored
    # it — the two halves of one lifecycle disagreeing about where the job is (measured with an
    # `ssh` row, 2026-08-24). The row's runner is the only thing that knows how to run it there.
    # WHAT THE CARD WAS BLOCKED ON IS SETTLED NOW IT STARTS (K4)
    _a_job_started(ProjectRegistry().get(inp.project), inp.issue)
    if installed_box_traits(inp.sandbox).remote:
        return _run_remote(inp, run_id)
    project = ProjectRegistry().get(inp.project)
    # C-18: the runner works the CARD's repository. The ref stays qualified — it is the platform's
    # identity for this job (workflow id, journal, ledger) — while every adapter under it is built
    # against that one repo, where a bare `#1` is unambiguous.
    view, repo_key = _runner_view(project, inp.issue)
    runner = build_runner(
        view, inp.issue, sandbox=inp.sandbox, image=_image_of_the_pass(project, inp),
        review=inp.review, repo_key=repo_key, change=inp.change,
        branch_prefix=inp.branch_prefix, **_its_branch(project, inp.issue),
    )
    runner.launched_with = inp.image
    # THE HANDOFF, and it is the whole reason the watcher is reachable at all. The box is built
    # inside `build_runner`, three layers below this activity, and the agent adapter calls it three
    # layers further down — so a push callback would have had to be threaded through both. The
    # runner holds the box and the journal as plain fields, and this line is where the watcher
    # (which lives one frame up, in the loop that stays awake) is given them.
    if watch is not None:
        watch.attach(runner)
    # …and the stop, beside it: the runner checks it before each step that reaches the forge or the
    # board, and its box starts each command in a group the stop can kill (#44)
    if stop is not None:
        runner.hears(stop)
    runner.a_watch_follows = True
    # WHAT LIFTED THE CARD'S HOLD IS THE RUN'S INSTRUCTION (K7): what people said on it since its
    # last ending, read by the door's own rule, handed to the brief
    said = _said_since(project, inp.issue, getattr(runner, "tracker", None))
    versions = _the_versions_said(project, inp.issue, getattr(runner, "tracker", None))
    result = runner.run(inp.issue, resume_handle=inp.resume_handle,
                        spent_turns=inp.spent_turns, decision=inp.decision,  # C2 + D4 + a choice
                        another_pass=inp.another_pass,  # #448 slice 4: the card's next change
                        **({"said_since": said} if said else {}),
                        # #1288: the versions another repository published for it
                        **({"published": versions} if versions else {}),
                        # T7: what an earlier attempt wrote in its outbox, written back
                        **({"outbox": list(inp.outbox)} if inp.outbox else {}),
                        # a stop the job tries again by itself is put to nobody
                        **({} if inp.tried_again is None else {"tried_again": inp.tried_again}),
                        **({} if inp.tried_once is None else {"tried_once": inp.tried_once}),
                        # the job reads the change again before anybody is called
                        **({"a_pass_is_out": True} if inp.a_pass_is_out else {}),
                        # #952: a finished change whose pull request is still to open
                        **({"finished": inp.finished} if inp.finished else {}),
                        # #1303: built again from the current base, once
                        **({"starts_over": True} if inp.starts_over else {}),
                        **({"may_start_over": True} if inp.may_start_over else {}),
                        **({"merges_in_turn": True} if _in_its_turn(project, inp) else {}),
                        # a job begun before criteria named their tests is read per card
                        names_tests=inp.names_tests)
    # which A/B arm this run was in (ADR-0017's gate) — see the box path for why it's stamped
    # at the boundary, and why a dashboard dimension is never allowed to fail a finished run.
    try:
        result.knowledge = runner.knowledge_arm()
    except Exception:  # noqa: BLE001 — a DASHBOARD dimension must never fail a finished run
        # The ticket lands with no arm and the A/B silently loses a data point. Still must not fail
        # a run that succeeded — but a comparison quietly missing rows is worse than a visible gap.
        activity.logger.warning("could not record the knowledge arm for #%s", inp.issue)
    return result


def _box_for(inp: RunJobInput, *, references: dict[str, str] | None = None):
    """The job's `BoxConfig`. `references` is what `box_launch_credentials` answered for the
    launch (#903): an axis handed as a reference is read from the variable the launcher fills."""
    from beeverforge.runtime.boxed_job import BoxConfig

    project = ProjectRegistry().get(inp.project)
    # C-18: the box clones and works THE CARD'S repo; inside it the ref is bare — branch names,
    # issue ops and board moves all happen against that one repo, where bare is unambiguous.
    card_repo, bare_issue = _ref_repo(project, inp.issue)
    return BoxConfig(
        project=inp.project,
        issue=bare_issue,
        repo=card_repo,
        board_owner=project.tracker.options.get("board_owner"),
        board_number=project.tracker.options.get("board_number"),
        # WHICH provider the box talks to. Read off the project rather than assumed: the seam was
        # honoured here and then abandoned inside the container (ADR-0022 §1).
        tracker_kind=project.tracker.kind,
        forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
        # …AND EACH AXIS'S COORDINATES (#162). Whole, because they are the provider's own
        # vocabulary: `board_owner`/`board_number` above are two keys of GitHub Projects' that an
        # earlier fix hand-picked, and a box told only those cannot build an Azure adapter at all.
        tracker_options=box_options(project, "tracker", references=references),
        forge_options=box_options(project, "forge", references=references),
        review=inp.review,
        resume_handle=inp.resume_handle,  # C2: propagate to the remote box via env
        spent_turns=inp.spent_turns,  # D4: the effort budget's running total
        decision=inp.decision,  # a resolved human choice, injected into the box's agent
        another_pass=inp.another_pass, change=inp.change,  # #448 slice 4: the card's next change
    )


def _said_since(project, issue: str, tracker) -> list[dict]:
    """What people said on the card since its last run and whose words instruct the next one
    (`endings.instruction_for`, K7), read on the worker — which holds the card's record a box does
    not — or `[]` with no tracker to ask."""
    from beeverforge.runtime import endings

    if tracker is None:
        return []
    return endings.instruction_for(project, issue, tracker=tracker)


def _what_it_waited_for_published(project, issue: str, tracker, *, ticket=None) -> list:
    """What the cards `issue` waited for published in OTHER repositories of the product
    (`runtime/published.py`): the version this card is to use. `[]`, with nothing asked of a forge,
    for a card that waits for none there, and for a project of no product. NEVER RAISES."""
    from beeverforge.runtime import predecessors, published
    from beeverforge.runtime.waits import waits_of as card_waits

    if tracker is None or getattr(project, "product", None) is None:
        return []
    try:
        card = _addressed(ticket if ticket is not None else tracker.get_ticket(issue), issue)
        waits: list[str] = []
        for ref in card_waits(card):
            # A CARD THAT WAS SPLIT PUBLISHED NOTHING ITSELF: its parts did
            history, _unread = predecessors._history(project, ref)
            waits += predecessors._split_into(history) or [ref]
        if not waits:
            return []
        return published.of_what_it_waited_for(
            project, dict.fromkeys(waits), home=_ref_repo(project, issue)[0],
            repository_of=lambda ref: _ref_repo(project, ref)[0],
            ask=lambda ref, repo: _what_it_published(project, ref, repo))
    except Exception as exc:  # noqa: BLE001 — the run goes on with the card alone, said here
        activity.logger.warning("BEEVERFORGE_PUBLISHED_UNREAD %s#%s — what the cards it waited for "
                                "published could not be read (%s)", project.name,
                                str(issue).lstrip("#"), str(exc)[:160])
        return []


def _what_it_published(project, ref: str, repo: str):
    """`published.look` at the delivery of `ref`, whose change merged in `repo`: the pull request
    its record says merged — a later change's, when it had one — else the one of its branch."""
    from beeverforge.runtime import predecessors, published

    history, _unread = predecessors._history(project, ref)
    pr = next((str(url) for row in reversed(getattr(history, "rows", ()) or ())
               if str(getattr(row, "event", "") or "") == "merged"
               and (url := (getattr(row, "facts", None) or {}).get("pr_url"))), "")
    forge = _forge_of_the_card(project, ref)
    pr = pr or str(forge.pr_for_head(branch_of(project, ref)) or "")
    _path, manifest, _url, _token = _worker_checkout(project, repo)
    watch = manifest.post_merge_deploy
    return published.look(forge, merge=str(forge.merge_commit_sha(pr=pr) or "") if pr else "",
                          workflow=watch.workflow if watch is not None else "",
                          branch=manifest.base_branch or "main")


def _the_published_env(sentences: list[str]) -> dict[str, str]:
    """`_what_it_waited_for_published`, said, for a remote box — nothing for a card with none."""
    import json

    return {"BEEVERFORGE_PUBLISHED": json.dumps(sentences, ensure_ascii=False)} if sentences else {}


#: How much of what people said a remote box is handed in its variable: the brief bounds what it
#: renders (`SAID_SINCE_MAX_CHARS`); this bounds what travels.
SAID_ENV_MAX_CHARS = 32_000


#: The characters each comment may take of that before any takes more.
_SAID_ENV_EACH = 8_000


def _on_its_way(body: str, most: int) -> str:
    """`body` in at most `most` characters, the mark included: whole, or its beginning with the
    words the brief uses, so the box never reads a comment that ended where it did not."""
    if len(body) <= most:
        return body
    from beeverforge.adapters.agent.base import CUT_MARK

    kept = max(most - len(CUT_MARK.format(most, len(body))), 0)
    return body[:kept] + CUT_MARK.format(kept, len(body))


def _the_said_env(said: list[dict]) -> dict[str, str]:
    """What people said on the card since its last ending, for a remote box (K7) — JSON the box
    reads itself (`boxed_job.config_from_env`), each with whether it instructs (`standing`); the
    newest comments kept within the bound, and WHAT IS ONLY CONTEXT LEFT OUT FIRST: no flood of
    remarks drops an instruction. Empty when nothing was said: a box is launched as before.

    WHICH COMMENTS TRAVEL IS DECIDED FIRST, each at `_SAID_ENV_EACH` at most; what they leave of the
    bound then goes to the ones that are longer, the instructions first and the newest of them
    before the others. So a comment handed at length never pushes another one out, and one that is
    alone travels as far as the variable goes: the box's brief cuts it at the prompt's budget."""
    import json

    from beeverforge.contracts.ticket import INSTRUCTS

    given = [c for c in said or [] if isinstance(c, dict)]
    whole = [str(c.get("body") or "") for c in given]
    kept = [(n, {k: _on_its_way(whole[n], _SAID_ENV_EACH) if k == "body"
                 else str(c.get(k) or "")[:8000]
                 for k in ("author", "created_at", "body", "standing")
                 if k != "standing" or k in c}
             # SAID BESIDE THE WORDS: a brief that cuts them again still counts what was written
             | ({"whole": len(whole[n])} if len(whole[n]) > _SAID_ENV_EACH else {}))
            for n, c in enumerate(given)]

    def handed() -> list[dict]:
        """The comments that travel, and after them how many were left out: inside the bound."""
        left = len(given) - len(kept)
        return [c for _, c in kept] + ([{"author": "the platform", "body":
                         f"{left} comment(s) on this card were left out on the way here: a box is "
                         f"handed {SAID_ENV_MAX_CHARS:,} characters of them. Read them on the "
                         f"card."}] if left else [])

    def over() -> int:
        """How many characters past the bound, as they travel: a quote or a new line takes two."""
        return len(json.dumps(handed(), ensure_ascii=False)) - SAID_ENV_MAX_CHARS

    def instructs(c: dict) -> bool:
        return c.get("standing") in INSTRUCTS

    while kept and over() > 0:
        kept.pop(next((i for i, (_, c) in enumerate(kept) if not instructs(c)), 0))
    for n, c in sorted(kept, key=lambda one: (instructs(one[1]), one[0]), reverse=True):
        fits, past = len(c["body"]), SAID_ENV_MAX_CHARS + 1
        while len(whole[n]) > len(c["body"]) and past - fits > 1:
            most = (fits + past) // 2
            before, c["body"] = c["body"], _on_its_way(whole[n], most)
            if over() > 0:
                c["body"], past = before, most
            else:
                fits = most
        if c["body"] == whole[n]:
            c.pop("whole", None)
    return ({"BEEVERFORGE_SAID_SINCE": json.dumps(handed(), ensure_ascii=False)}
            if given else {})


def _the_names_env(names_tests: bool) -> dict[str, str]:
    """Whether a remote box's builder names the test that proves each criterion — said only when it
    does: a box told nothing (a job begun before the rule, a worker older than it) asks for none
    and its end is read per card."""
    return {"BEEVERFORGE_NAMES_TESTS": "1"} if names_tests else {}


def _the_pass_env(a_pass_is_out: bool) -> dict[str, str]:
    """That a pass of the job's is out, for a remote box (`RunJobInput.a_pass_is_out`) — said only
    when one is: a box told nothing calls whoever a pull request it finds open waits for."""
    return {"BEEVERFORGE_A_PASS_IS_OUT": "1"} if a_pass_is_out else {}


def _the_session_env(project) -> dict[str, str]:
    """That the project's Tech Lead is a session, for a remote box, whose project says nothing of
    it: its review then names the commit it read. A box of any other project is told nothing."""
    from beeverforge.contracts.tech_lead import SESSION, is_a_session

    return {"BEEVERFORGE_TECH_LEAD": SESSION} if is_a_session(project) else {}


def _the_tries_env(tried_again: int | None, tried_once: list[str] | None = None
                   ) -> dict[str, str]:
    """That the job tries a service that did not answer again by itself, and how many times it
    did, and which stops it already ran again once, for a remote box — said only where it is so: a
    box told nothing calls a person."""
    return {**({} if tried_again is None else {"BEEVERFORGE_TRIED_AGAIN": str(tried_again)}),
            **({} if tried_once is None else {"BEEVERFORGE_TRIED_ONCE": ",".join(tried_once)})}


def _the_finished_env(finished: FinishedChange | None) -> dict[str, str]:
    """The finished change a remote box is left to open a pull request for (#952). WHOLE OR NOT AT
    ALL: one larger than what may travel (`SAID_ENV_MAX_CHARS`) is not sent, and the box builds
    the card again, as it did before; a cut one would be a pull request that says half of what
    its gates and its review found."""
    if finished is None:
        return {}
    whole = finished.model_dump_json()
    if len(whole) > SAID_ENV_MAX_CHARS:
        activity.logger.warning("BEEVERFORGE_FINISHED_TOO_LARGE the finished change at %s is %d "
                                "characters, more than a box's variable carries — the box builds "
                                "it again", finished.head[:12], len(whole))
        return {}
    return {"BEEVERFORGE_FINISHED": whole}


def _the_correlation_env(correlation_id: str) -> dict[str, str]:
    """The action's correlation id, for a remote box whose own `JobEvent` lines are written by
    another process (#43). Empty when there is none: a box launched by no action is as before."""
    from beeverforge.observability import audit

    safe = (audit.sanitize_correlation_id(correlation_id)
            or audit.current_correlation_id())
    return {"BEEVERFORGE_CORRELATION_ID": safe} if safe else {}


def _the_prefix_env(branch_prefix: str) -> dict[str, str]:
    """The prefix of the branch a remote box works on, as the job STARTED under it (#742), for a job
    whose prefix is not the product's own. In a variable of its own and never the deployment's
    setting: the box's machine may carry that one too, and it may have changed since."""
    return {"BEEVERFORGE_BRANCH_PREFIX": branch_prefix} if branch_prefix else {}


def _the_start_over_env(*, starts_over: bool = False, may_start_over: bool) -> dict[str, str]:
    """Whether a remote box builds the card again, and whether it may ask for that (#1303) — said
    only where it is so. A box image that reads neither finds the pull request open and goes back
    to the merge, where the person is asked."""
    return {**({"BEEVERFORGE_STARTS_OVER": "1"} if starts_over else {}),
            **({"BEEVERFORGE_MAY_START_OVER": "1"} if may_start_over else {})}


def _in_its_turn(project, inp: RunJobInput) -> bool:
    """Whether the run leaves its merge to the job's turn (#1324): the job can wait for one, and the
    project runs more than one card. A lane of one merges in its run, as it always did."""
    from beeverforge.runtime import lanes

    return inp.merges_in_turn and lanes.lane_of(project) > 1


def _the_turn_env(in_turn: bool) -> dict[str, str]:
    """The same for a remote box. An image that does not read it merges in its run, unordered."""
    return {"BEEVERFORGE_MERGES_IN_TURN": "1"} if in_turn else {}


def _the_change_env(change: int, another_pass: str = "") -> dict[str, str]:
    """WHICH CHANGE OF THE CARD, AND WHAT IS STILL WRONG WITH THE LAST ONE, for a remote box
    (#448 slice 4) — as variables the box reads itself (`boxed_job.config_from_env`), so they
    reach it whatever a launcher row does with `BoxConfig`. Empty on a card's first change: a
    box launched for it is launched exactly as before."""
    out: dict[str, str] = {}
    if change:
        out["BEEVERFORGE_CHANGE"] = str(change)
    if another_pass:
        out["BEEVERFORGE_ANOTHER_PASS"] = another_pass
    return out


def _run_remote(inp: RunJobInput, run_id: str | None = None) -> RunResult:
    """The whole job on the box's own machine, through the row's runner (`RemoteBox.launch`)."""
    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file

    project = ProjectRegistry().get(inp.project)
    # tee the task's streamed events into the host journal the panel reads (dedup: a
    # retry that re-tails from the head must not duplicate the feed — R7).
    journal = journal_for(events_file(project, inp.issue), dedup=True)
    # THE A/B ARM (knowledge/experiment.py) is decided HERE, on the worker, and carried into the
    # box. The box is credential-less by design, so it cannot read the metrics that say how the
    # arms are balanced so far — deciding there would degrade to "always inject" every time and the
    # experiment would never run while looking as though it did. No-op unless a window is open; a
    # project's standing control needs no history and is `_remote_launch`'s, for every pass.
    from beeverforge.knowledge.experiment import arm_env, arm_for

    extra_env = ({} if not getattr(project, "knowledge_experiment", False)
                 or getattr(project, "knowledge_control_one_in", 0)
                 else arm_env(arm_for(project)))
    return _remote_launch(
        project, inp.sandbox, lambda references: _box_for(inp, references=references),
        journal=journal, run_id=run_id,
        extra_env={**extra_env, **_the_correlation_env(inp.correlation_id),
                   **_the_change_env(inp.change, inp.another_pass),
                   **_the_prefix_env(inp.branch_prefix),
                   **_the_names_env(inp.names_tests), **_the_pass_env(inp.a_pass_is_out),
                   **_the_tries_env(inp.tried_again, inp.tried_once),
                   **_the_finished_env(inp.finished),
                   **_the_start_over_env(starts_over=inp.starts_over,
                                         may_start_over=inp.may_start_over),
                   **_the_turn_env(_in_its_turn(project, inp)),
                   **_the_session_env(project),
                   **_the_published_env(_the_versions_said(
                       project, inp.issue, _tracker_for_the_card(project, inp.issue))),
                   **_the_said_env(_said_since(project, inp.issue,
                                               _tracker_for_the_card(project, inp.issue)))},
    )


def _tracker_for_the_card(project, issue: str):
    """The card's tracker, built on the worker for what a remote box cannot read itself — or None,
    said in the log, when it cannot be built: the box is launched with the card alone."""
    try:
        from beeverforge.runtime import start_scope

        view, _repo = _runner_view(project, issue)
        return start_scope.tracker_of(view)
    except Exception as exc:  # noqa: BLE001 — the run goes on with the card alone, said here
        activity.logger.warning("BEEVERFORGE_INSTRUCTION_UNREAD card=%s — the card's tracker "
                                "could not be built (%s)", issue, str(exc)[:160])
        return None


def _remote_launch(project, kind: str, build_box: Callable[[dict[str, str]], BoxConfig], *,
                   extra_env: dict[str, str], **launch) -> RunResult:
    """THE ONE WAY AN ACTIVITY LAUNCHES ON A REMOTE BOX (#903): the job, a promotion phase, a
    re-review and a CI repair or adjustment all come through here, so what a launcher is handed
    cannot differ between them.

    The credentials are asked FIRST, before the box is built and before `launch`: a secret the
    credential store holds is refused for a launcher that does not declare it resolves references,
    and that refusal must come before anything was started (docs/engineering-lessons.md §12).
    `build_box(references)` builds the `BoxConfig` with the same answer, so an axis handed as a
    reference names the variable the launcher fills. `references=` is passed only when it is
    non-empty, which `box_launch_credentials` answers only for a declaring launcher: a launcher
    that declares nothing is called with exactly the keywords every launcher was called with
    before the declaration existed (`AcmeRunner.launch` takes no `references`)."""
    runner = remote_box(kind)
    env, references = box_launch_credentials(project, kind, runner)
    if references:
        launch["references"] = references
    _unless_stopped("launch on the remote box")
    from beeverforge.knowledge.experiment import env_for

    box = build_box(references)
    arm = env_for(project, box.issue)
    result = runner.launch(box, extra_env={**arm, **extra_env, **env} or None, **launch)
    _unless_stopped("apply what the remote box handed back")  # its task was ended, or is void
    return result


# ---------------------------------------------------------------------------
# Pre-flight sizing gate (ADR-0013 D2) — runs on the WORKER, before any Fargate.


def _record_the_areas(tracker, ticket, area_map: dict[str, list[str]], *,
                      sizer_paths: list[str] | None = None) -> None:
    """Record on the card, in its fence, the areas it is expected to touch and their source
    (#1162): its own `areas:` (a person's decision, which wins and is never rewritten), else the
    sizer's paths, else the paths its objective and criteria name — else `unknown`.

    IDEMPOTENT — a card whose record is already the answer is not written again — and NEVER
    A REASON TO PARK: an unreadable fence or a failed write is logged and the card runs as before.
    A record the sizer made is not lowered to the text's by a later scan."""
    from beeverforge import areas as _areas

    named = [str(p) for p in (sizer_paths or []) if str(p).strip()]

    def _to_write(card) -> tuple[str, _areas.Found] | None:
        body = str(getattr(card, "raw", "") or "")
        have = _areas.record_of(body)
        text = "\n".join([str(card.objective or ""), *(c.text for c in card.acceptance_criteria)])
        if have[1] == "card" or (have[1] == "sizer" and not named):
            return None
        found = _areas.resolve(card_areas=[], sizer_paths=named, text=text, area_map=area_map)
        # A CARD WITH NO AREA FOUND IS `unknown` BY READING, with or without a record: nothing is
        # written for it, and a card's body stays as its author wrote it
        if found.source == _areas.UNKNOWN or (found.areas, found.source) == have:
            return None
        return body, found

    try:
        if _to_write(ticket) is None:
            return
        # THE CARD IS READ AGAIN JUST BEFORE IT IS WRITTEN: the one this pass holds may be a
        # minute old (a sizer ran since), and the body written back is the person's of now
        fresh = tracker.get_ticket(str(ticket.id).lstrip("#"))
        again = _to_write(fresh)
        if again is None:
            return
        from beeverforge.product import card_text

        card_text.write(tracker, str(ticket.id), again[0], _areas.with_record(*again))
    except Exception as exc:
        activity.logger.warning("BEEVERFORGE_AREAS_NOT_RECORDED %s — %s; the card runs as before",
                                getattr(ticket, "id", "?"), str(exc)[:160])


def _sizer_facts(ticket, manifest, verdict) -> dict:
    """What the sizer judged, as numbers and codes: the verdict, how many paths and criteria it
    expected, the manifest's `components` those paths fall in (no path is recorded), the parent's
    ref for a split child, and its size bucket and range of turns when it stated them validly.
    Never a title, a path, or a sentence from the card or the sizer."""
    from beeverforge.contracts.refs import ref_label, split_parent_of
    from beeverforge.orchestrator.validation import resolve_touched_components

    parent = split_parent_of(getattr(ticket, "title", ""))
    facts = {
        "verdict": verdict.verdict,
        "touches_count": len(verdict.touches),
        "components": resolve_touched_components(list(verdict.touches), manifest),
        "criteria_count": len(getattr(ticket, "acceptance_criteria", None) or []),
        "from_parent": ref_label(parent) if parent else None,
    }
    if verdict.size:
        facts["size"] = verdict.size
    if verdict.expected_turns:
        facts["expected_turns"] = dict(verdict.expected_turns)
    return facts


def _record_the_sizer(project, tracker, ticket, manifest, verdict) -> None:
    """Record on the card's record, in a `sized` transition, what the sizer judged (#508): numbers
    and codes only (`_sizer_facts`). Idempotent through its event id; never raises and never
    stops the sizing: a refused or failed record is logged by name."""
    from beeverforge.lifecycle import CardEvent, transition

    try:
        moved = transition(project, str(ticket.id), CardEvent.SIZED, by="the workflow",
                           facts=_sizer_facts(ticket, manifest, verdict),
                           event_id=_this_activitys_event("sized"), tracker=tracker,
                           board=None, columns={}, publish=False)
        if moved.refused:
            activity.logger.warning("BEEVERFORGE_SIZER_FACTS_NOT_RECORDED %s %s — %s",
                                    getattr(project, "name", "?"), getattr(ticket, "id", "?"),
                                    moved.refused[:160])
    except Exception as exc:  # noqa: BLE001 — the record is additive; the card is still sized
        activity.logger.warning("BEEVERFORGE_SIZER_FACTS_NOT_RECORDED %s %s — %s",
                                getattr(project, "name", "?"), getattr(ticket, "id", "?"),
                                str(exc)[:160])


class _QueueMap(NamedTuple):
    """What the queue reads of a project's manifest, in ONE read: its area map (#1162), its serial
    paths and, when the serial list was refused, `[cause, entry]` (#1323), and the files a command
    writes (`derived_files`, #1303) — a path declared there does not hold a card at the start."""
    areas: dict[str, list[str]]
    serial: list[str]
    refused: list[str]
    derived: dict[str, str]


def _the_queue_map_of(project) -> _QueueMap | None:
    """The project's declared area map and serial paths, read from its manifest the way every
    reader of it does — through `load_manifest`, which resolves a project registered by clone URL
    to the worker's own cached checkout. An empty map when the project declares none (or the map
    was refused: the manifest load logs why); None when the manifest could not be read at all,
    which is NOT "no map": a scan that cannot tell the names records nothing, so it never renames
    what an earlier pass wrote, and holds a card for the areas it has, as before serial paths.

    ONE READ FOR BOTH (review F4 of #1323): the serial paths were a second `load_manifest`, with
    a budget of its own, on every scan of a project with a lane above one, serial paths or none."""
    try:
        from beeverforge.loader import load_manifest

        manifest = load_manifest(project)
        return _QueueMap(dict(manifest.areas), list(manifest.serial_paths),
                         list(manifest.serial_paths_refused), dict(manifest.derived_files))
    except Exception as exc:
        activity.logger.info("no area map read for %s (%s)", getattr(project, "name", "?"),
                             str(exc)[:120])
        return None


async def _the_queue_map_in_its_budget(project) -> _QueueMap | None:
    """`_the_queue_map_of`, off the event loop and bounded: a map not read in its budget is a map
    not known (None), never a wait without end."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(_the_queue_map_of, project), timeout=60)
    except Exception as exc:  # noqa: BLE001 — a map not read in its budget is a map not known
        activity.logger.info("the area map of %s was not read in time (%s)",
                             getattr(project, "name", "?"), str(exc)[:120])
        return None


async def _the_recorded_verdicts(project, refs: list[str]):
    """The recorded readiness verdicts of each of `refs` (`ready.verdicts_of`), newest first, one
    bounded read off the event loop — `{}` when none was asked for, None when the record could not
    be read (#1304): not read is unknown, never "no record". A later verdict of the same card and
    digest without `touches` does not hide an earlier one's (review F4)."""
    from beeverforge.runtime import ready

    if not refs:
        return {}
    try:
        found = await asyncio.wait_for(
            asyncio.to_thread(ready.verdicts_of, project, refs), timeout=60)
    except Exception as exc:  # noqa: BLE001 — not read is unknown, never "no record"
        activity.logger.warning("BEEVERFORGE_OVERLAP_UNREAD the record of the cards' predicted "
                                "paths could not be read (%s) — the cards wait rather than start "
                                "on a guess", str(exc)[:120])
        return None
    if found is None:
        activity.logger.warning("BEEVERFORGE_OVERLAP_UNREAD the record of the cards' predicted "
                                "paths could not be read — the cards wait rather than start on a "
                                "guess")
    return found


def _the_sizer_paths(verdicts, ref: str, card) -> list[str]:
    """The sizer's recorded paths of `card`, for the card's DIGEST (#1304): kept with the verdict
    and outliving a move of the commits — the hold does not compare the commits, only the digest
    the verdict was recorded for."""
    from beeverforge.runtime import endings

    found = verdicts.get(canonical_ref(ref)) if verdicts else None
    if not found:
        return []
    try:
        digest = endings.digest(card)
    except Exception as exc:  # noqa: BLE001 — a digest unread is no sizer paths
        activity.logger.info("the digest of #%s could not be read for its recorded paths (%s)",
                             str(ref).lstrip("#"), str(exc)[:120])
        return []
    for verdict in found:
        if verdict.touches and verdict.digest == digest:
            return list(verdict.touches)
    return []


class _Asked(NamedTuple):
    """What came of asking for a card's paths: `cause` is `predicting` while it is asked, `tried`
    when the door answered (its paths, if it gave any, are in the verdict it recorded), or
    `predict_failed`; `at` is when it was asked, on the monotonic clock."""
    cause: str
    detail: str
    at: float
    thread: threading.Thread


#: What the scan asked the paths of, by `(project, card, digest)`: a card is asked at most once for
#: the same text, and a new text is a new digest. An asking that FAILED is no answer: the card is
#: asked again after `_ASKED_AGAIN_AFTER_SECONDS`, or a short outage of the model held it for good.
_PREDICTED: BoundedDict = BoundedDict(2048)
#: How long an asking is waited for before its hold says it timed out and another card is asked. An
#: answer that comes later is still used: it is read from the record, as any verdict.
_PREDICTION_SECONDS = 600
_ASKED_AGAIN_AFTER_SECONDS = 1800


def _came_of_asking(project, ref: str, card) -> tuple[str, str]:
    """`(cause, detail)` of the asking for `card`'s paths as it reads now; `("", "")` when it was
    not asked."""
    from beeverforge.runtime import endings

    try:
        asked = _PREDICTED.get((project.name, canonical_ref(ref), endings.digest(card)))
    except Exception:  # noqa: BLE001 — a digest unread is a card not asked
        return "", ""
    if asked is None:
        return "", ""
    if asked.cause == "predicting" and time.monotonic() - asked.at >= _PREDICTION_SECONDS:
        return "predict_timeout", ""
    if (asked.cause == "predict_failed"
            and time.monotonic() - asked.at >= _ASKED_AGAIN_AFTER_SECONDS):
        return "", ""
    return asked.cause, asked.detail


def _ask_for_the_paths_of_a_contract(project, ref: str) -> str:
    """THE PATHS OF A CARD ITS CONTRACT ADMITTED, kept with its verdict (ADR-0062, amended
    2027-01-01); why they could not be asked for, or "". The pre-flight's question is asked and
    ONLY `touches` is read from the answer: the contract said the card is ready, so what the model
    makes of its size, its waits or its proofs holds, splits and writes nothing. OUTSIDE THE DOOR,
    which takes one caller per card: a start of this card meanwhile asks no model and waits for
    none."""
    from dataclasses import replace

    from beeverforge.runtime import endings, product_material, ready, rehearsal

    had = ready.latest(project, ref)
    if had is None or not had.ready or had.kind != ready.CONTRACT or had.touches:
        return ""
    issue, tracker = str(ref).lstrip("#"), _tracker_for(project)
    ticket = tracker.get_ticket(issue)
    if endings.digest(ticket) != had.digest:
        return ""  # another text by now: the next scan asks for the paths of that one
    checkout, manifest = _worker_checkout(project, _ref_repo(project, issue)[0])[:2]
    material = product_material.lend(project, ticket, for_a_run=False)
    try:
        res = rehearsal.ask(project, ticket, checkout=checkout, manifest=manifest,
                            material=material, explore=bool(manifest.preflight.code_check),
                            said_since=_said_since(project, issue, tracker))
    finally:
        product_material.give_back(material)
    if not res.ok:
        return (f"agent paused: {res.pause_reason}" if res.pause_reason
                else _harness_failure_line(res))
    answer = _parse_verdict(_sizer_result_text(res))
    if answer is None:
        return "unparseable verdict"
    now = ready.latest(project, ref) or had  # a start may have recorded a newer one meanwhile
    if answer.touches and now.digest == had.digest:
        ready.record(project, replace(now, touches=tuple(answer.touches), at=""))
    return ""


def _ask_for_the_paths(project, ref: str, card) -> None:
    """Have the paths of `card` predicted BESIDE THE SCAN, NEVER INSIDE IT: the scan ends within two
    minutes (`poller.PollWorkflow`) and a prediction is a model call, so one awaited here ended the
    pass and no card started. The pre-flight door runs (`ready.before_the_lane`, what the card
    meets at its start anyway: it routes or splits a card that is not ready) and records its
    verdict with the paths; the next pass reads them there. A card its contract admits has none in
    that verdict, and they are asked for apart. One card of a project at a time. NEVER
    RAISES: a prediction that fails is a cause on the hold, and starts nothing."""
    from beeverforge.runtime import endings, ready

    try:
        key = (project.name, canonical_ref(ref), endings.digest(card))
    except Exception as exc:  # noqa: BLE001 — a text that cannot be digested is not asked
        activity.logger.info("the digest of #%s could not be read, so its paths are not asked "
                             "for (%s)", str(ref).lstrip("#"), str(exc)[:120])
        return
    began, door = time.monotonic(), ready.before_the_lane

    def ask() -> None:
        try:
            got = door(project, ref, by=ready.THE_SCAN)
            why = str(getattr(got, "could_not_run", "") or "")
            if not why and got.ok and got.kind == ready.CONTRACT:
                why = _ask_for_the_paths_of_a_contract(project, ref)
        except Exception as exc:  # noqa: BLE001 — the cause is said on the hold
            why = str(exc) or type(exc).__name__
        if why:
            activity.logger.warning("BEEVERFORGE_PREDICT_FAILED %s#%s: its paths could not be "
                                    "predicted (%s) — it stays held", project.name,
                                    str(ref).lstrip("#"), why[:120])
        _PREDICTED[key] = _Asked("predict_failed" if why else "tried", why[:120], began, thread)

    thread = threading.Thread(target=ask, daemon=True, name=f"paths-{project.name}-{key[1]}")
    _PREDICTED[key] = _Asked("predicting", "", began, thread)
    thread.start()


async def _the_paths_running_cards_changed(project, running: list[str], cards: dict[str, object]
        ) -> tuple[dict[str, list[str] | None], dict[str, tuple[str, str]]]:
    """`(changed, causes)` (#1304): for each running card with a card, the files its branch has
    changed, read through the forge's pull request of its job branch (`pr_for_head`,
    `changed_files`, each bounded and off the event loop). `changed[ref]` is None with a cause
    `(step, what it answered)` in `causes` when that could not be read; a card with no pull
    request yet has changed nothing known: `[]`, and so has a forge with no list of files — it is
    not asked, as the serial paths never asked it (review F2)."""
    from beeverforge.adapters.forge.base import changed_files_of

    changed: dict[str, list[str] | None] = {}
    causes: dict[str, tuple[str, str]] = {}
    wanted = [ref for ref in running if cards.get(ref) is not None]
    if not wanted:
        return changed, causes
    forge, unreached = None, ""
    try:
        forge = _forge_for(project)
    except Exception as exc:  # noqa: BLE001 — an unreached forge holds, never guesses
        unreached = str(exc)[:120] or type(exc).__name__
    for ref in wanted:
        step = "forge"
        try:
            if forge is None:
                raise RuntimeError(unreached)
            files: list[str] = []
            pr, _ = await asyncio.wait_for(
                asyncio.to_thread(job_branch.pull_request_of, project, ref.lstrip("#"), forge),
                timeout=30)
            if pr is None:
                raise RuntimeError("the forge could not say whether its pull request exists")
            if pr and can(forge, "changed_files"):
                step = "files"
                changed_files = await asyncio.wait_for(
                    asyncio.to_thread(changed_files_of, forge, pr=str(pr)), timeout=60)
                if changed_files is None:
                    raise RuntimeError(f"no list of the files of {pr}")
                files = [c.path for c in changed_files]
            changed[ref] = files
        except Exception as exc:  # noqa: BLE001 — an unread change is unknown, never empty
            answered = str(exc)[:120] or type(exc).__name__
            activity.logger.warning("BEEVERFORGE_OVERLAP_UNREAD #%s: the files its branch changed "
                                    "could not be read (%s: %s) — the cards wait rather than start "
                                    "on a guess", ref.lstrip("#"), step, answered)
            changed[ref], causes[ref] = None, (step, answered)
    return changed, causes


async def _what_each_card_touches_on_a_serial_path(
        globs: list[str], area_map, admitted: list[str], running: list[str],
        cards: dict[str, object], changed: dict[str, list[str] | None],
        changed_causes: dict[str, tuple[str, str]]
        ) -> tuple[dict[str, list[str] | None], dict[str, tuple[str, str]]]:
    """`(serials, causes)` (#1323): for each waiting card and each running one, the serial paths it
    touches — or None, and in `causes` which read failed (`overlap.UNREAD_CAUSES`) and what it
    answered, when that could not be read.

    THE PLATFORM READS: the cards (the board, already read by this scan or by `get_ticket`) and,
    for each RUNNING card, its pull request's own files — read once for both the serial paths and
    the predicted paths (`_the_paths_running_cards_changed`, #1304). A card with no pull request
    yet is read by its text; a pull request whose files cannot be read is None, never "touches
    nothing"."""
    from beeverforge import areas as _areas

    serials: dict[str, list[str] | None] = {}
    causes: dict[str, tuple[str, str]] = {}
    for ref in admitted:
        if cards.get(ref) is None:
            serials[ref], causes[ref] = None, ("card", "")
        else:
            serials[ref] = _areas.serial_touched(cards[ref], area_map, globs)
    for ref in running:
        card = cards.get(ref)
        if card is None:
            serials[ref], causes[ref] = None, ("card", "")
        elif changed.get(ref) is None:
            serials[ref] = None
            causes[ref] = changed_causes.get(ref, ("forge", ""))
            step, answered = causes[ref]
            activity.logger.warning("BEEVERFORGE_SERIAL_UNREAD #%s: what it touches could not be "
                                    "read (%s: %s) — a card that touches a serial path waits",
                                    ref.lstrip("#"), step, answered)
        else:
            serials[ref] = _areas.serial_touched(card, area_map, globs,
                                                 files=changed[ref] or [])
    return serials, causes


def _lift_the_waits(project, tracker, previous: dict[str, str],
                    current: set[str]) -> set[str]:
    """Lift every wait in `previous` whose card is not in `current`, naming its cause, and return
    the cards whose lift was written. The one place a wait's `hold_lifted` row is written from
    what an earlier pass left waiting."""
    from beeverforge.lifecycle import serial_hold

    lifted: set[str] = set()
    for ref, cause in previous.items():
        if ref not in current:
            if serial_hold.record_lifted(project, ref, tracker=tracker, cause=cause):
                lifted.add(str(ref))
    return lifted


#: How long a scan waits for another scan's read-modify-write of the recorded waits.
_WAITS_LOCK_SECONDS = 30.0


def _acquire_the_waits_lock(project):
    """The per-project lock over `lanes.recorded_waits` / `lanes.note_recorded_waits`, or None
    when it cannot be had within the wait; never raises."""
    from beeverforge.runtime import lanes
    from beeverforge.util.filelock import Waited

    lock = lanes.waits_lock(project.name)
    try:
        lock.acquire(timeout=_WAITS_LOCK_SECONDS)
    except (OSError, Waited) as exc:
        _log.warning("BEEVERFORGE_SERIAL_WAITS_UNRECORDED project=%s — the recorded waits "
                     "could not be locked (%s)",
                     getattr(project, "name", "?"), str(exc)[:120])
        return None
    return lock


def _record_the_serial_waits(project, tracker, admitted: list[str], held: dict,
                             last: dict | None, predictions: dict | None = None, *,
                             lane_idle: bool = True, lane_full: dict | None = None,
                             last_lane_full: dict | None = None, lane: int = 1) -> None:
    """The waits for a lane begun in this scan, and those that ended, on the cards' records
    (`lifecycle/serial_hold.py`, #1323, #1304). Never raises.

    EVERY WAIT IS A RECORD — a path or area overlap, a serial path's, an unknown or unread one,
    and a wait because every lane is busy (`lane_full`) — with its cause (`overlap` or `lane_full`),
    the card it waited for and, for an overlap, the paths that held it, once when it begins and
    once when it ends. ONLY WHAT MAY HAVE CHANGED IS READ (review F4): a card waiting now is
    recorded (its record read to write the wait once); a card not waiting now is let go only when
    `last`, `last_lane_full` or `lanes.recorded_waits` — what the last pass left waiting, on the
    board's lane record or on the cards by any start door, the panel button's included — had it
    waiting, since no other card has a wait to end. Every admitted card's record was read on every
    scan. `last` None (no record of the last pass, or one that cannot be read) is not knowing, and
    every card is looked at once for an overlap; a panel scan that never records a full lane does
    not lift one, keeps a recorded overlap wait of a card still admitted open because it does not
    cut the lane, and lifts only the own recorded wait of a card it starts.

    A CARD THAT LEFT THE QUEUE IS STILL LET GO: every card the last pass left waiting enters the
    pass, admitted or not, so a card dragged out of TO-DO or removed by an earlier gate gets its
    `hold_lifted` row and its wait does not run open to the end of the record. A PROJECT THAT
    STOPS RECORDING — its lane lowered to one, or `hold_overlap` turned off — lifts the waits
    already recorded here on its first pass, so a one-lane period adds no wait time and a card
    that goes back to two lanes does not carry an old wait open. A card that is still waiting but
    whose cause changed keeps one open wait: the new `held_behind` row states the new cause and no
    lift is written between them. `lane_idle` is whether the lane was left idle by the waits this
    pass holds: false when the lane is full (or the cards kept this pass fill it), so a wait for
    the overlap is not measured as time with a free lane when it was not."""
    lock = _acquire_the_waits_lock(project)
    if lock is None:
        return
    try:
        _record_the_waits_locked(project, tracker, admitted, held, last, predictions,
                                 lane_idle=lane_idle, lane_full=lane_full,
                                 last_lane_full=last_lane_full, lane=lane)
    finally:
        lock.release()


def _record_the_waits_locked(project, tracker, admitted: list[str], held: dict,
                             last: dict | None, predictions: dict | None = None, *,
                             lane_idle: bool = True, lane_full: dict | None = None,
                             last_lane_full: dict | None = None, lane: int = 1) -> None:
    """The body of `_record_the_serial_waits`, run with `lanes.waits_lock(project)` held."""
    from beeverforge.lifecycle import lane_prediction, serial_hold
    from beeverforge.runtime import lanes, overlap

    open_waits = lanes.recorded_waits(project.name)
    if not lane_prediction.recording_on(project):
        if open_waits:
            lifted = _lift_the_waits(project, tracker, open_waits, set())
            if lifted:
                lanes.note_recorded_waits(
                    project.name,
                    {ref: cause for ref, cause in open_waits.items() if ref not in lifted})
        return
    language = getattr(project, "language", None)
    predictions = predictions or {}
    lane_full_was_read = lane_full is not None
    lane_full = lane_full or {}
    now_open = dict(open_waits)
    for ref, hold in held.items():
        said = lanes.said_overlaps(project.name, ref, hold.behind, hold.area,
                                   unread=hold.unread, detail=hold.detail, cause=hold.cause,
                                   language=language)
        paths = overlap.shared_paths(predictions.get(ref), predictions.get(hold.behind))
        prediction = lane_prediction.as_facts(predictions.get(ref))
        if serial_hold.record_held(project, ref, hold, said=said, tracker=tracker,
                                   paths=paths, prediction=prediction or None,
                                   lane_idle=lane_idle):
            now_open[str(ref)] = serial_hold.OVERLAP
    for ref, ahead in lane_full.items():
        behind = str(ahead[0]) if ahead else ""
        said = lanes.said_waits(project.name, lane, ref, list(ahead), language=language)
        if serial_hold.record_lane_full(project, ref, behind, said=said, tracker=tracker):
            now_open[str(ref)] = serial_hold.LANE_FULL
    current = {str(ref) for ref in (*held, *lane_full)}
    keep_open = ({str(ref) for ref, cause in open_waits.items()
                  if cause == serial_hold.OVERLAP and str(ref) in admitted}
                 if not lane_full_was_read else set())
    previous: dict[str, str] = {}
    for ref, cause in open_waits.items():
        if not lane_full_was_read and cause == serial_hold.LANE_FULL:
            continue
        previous[str(ref)] = cause
    for ref in (last or {}):
        previous.setdefault(str(ref), serial_hold.OVERLAP)
    for ref in (last_lane_full or {}):
        previous.setdefault(str(ref), serial_hold.LANE_FULL)
    for ref in _lift_the_waits(project, tracker, previous, current | keep_open):
        now_open.pop(ref, None)
    if last is None:
        for ref in admitted:
            if str(ref) in current or str(ref) in previous:
                continue
            serial_hold.record_lifted(project, ref, tracker=tracker,
                                      cause=serial_hold.OVERLAP)
    if now_open != open_waits:
        lanes.note_recorded_waits(project.name, now_open)


def _lift_the_started_waits(project, tracker, started: list[str]) -> None:
    """Lift the recorded wait of each card the panel scan has just started, naming the cause the
    recorded wait had — a panel scan that never records a full lane does not lift another card's
    wait for the lane. Never raises."""
    from beeverforge.lifecycle import serial_hold
    from beeverforge.runtime import lanes

    if not started:
        return
    lock = _acquire_the_waits_lock(project)
    if lock is None:
        return
    try:
        open_waits = lanes.recorded_waits(project.name)
        now_open = dict(open_waits)
        for ref in started:
            wait_cause = now_open.get(str(ref))
            if wait_cause is None:
                continue
            if serial_hold.record_lifted(project, ref, tracker=tracker, cause=wait_cause):
                now_open.pop(str(ref), None)
        if now_open != open_waits:
            lanes.note_recorded_waits(project.name, now_open)
    finally:
        lock.release()


async def _let_go_the_waits(project) -> None:
    """Lift every wait the last pass left and clear the lane record — for a scan that reaches
    neither the board nor the lane (no cards, no board, or the box gate held), so an open wait
    does not run to the latest recorded time. A project whose recording is off still has the waits
    recorded before: `lanes.recorded_waits` names them and they are lifted too."""
    from beeverforge.lifecycle import lane_prediction
    from beeverforge.runtime import lanes

    recording = lane_prediction.recording_on(project)
    last = lanes.last_holds(project.name) if recording else None
    last_cuts = lanes.last_lane_full(project.name) if recording else None
    open_waits = lanes.recorded_waits(project.name)
    if last or last_cuts or open_waits:
        left = _tracker_for(project)
        await asyncio.to_thread(_record_the_serial_waits, project, left, [], {}, last, None,
                                lane_full={}, last_lane_full=last_cuts)
        lanes.record(project.name, {})


def _tracker_for(project):
    """A tracker bound to `project` — chosen by the REGISTRY, never named here.

    THE single construction point on the worker: every activity that needs a tracker comes through
    this, so a client on Jira changes one registry value and nothing in this file."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import tracker_token_for
    from beeverforge.factory import bot_token_provider_for

    tok = tracker_token_for(project)
    return build_tracker(project, token=tok,
                         token_provider=None if tok else bot_token_provider_for(project, "tracker"))


def _queued(project, tracker):
    """`tracker`, its writes queued past the forge's rate limit and applied after the reset
    (#699): for what the worker says on a card once and nothing else retries — the sizing and
    pre-flight verdicts, the gather's comments, the chase, the preview, the coordinator's advice
    and the diagnosis. Not for the card's door, whose failed effects its own record converges
    (ADR-0055 D5): one effect with two retry paths would be applied twice."""
    from beeverforge.factory import deferring_tracker

    return deferring_tracker(project, tracker)


def _sizer_result_text(res) -> str:
    """The sizer's FULL final message — the sizer writes its analysis FIRST and the JSON verdict
    LAST, so the 1000-char cap chops the verdict off (live bug: #37's 3509-char response). One
    shared reader now; this name stays because the call sites read better with it."""
    from beeverforge.adapters.agent.base import final_text

    return final_text(res)

def _harness_failure_line(res) -> str:
    """The first non-empty line of a sizer harness failure, for the card and the impediment (#247).

    ONE LINE, because the degrade sentence is a single line on the card and the whole error is the
    harness's output, which can run for pages."""
    for line in (_sizer_result_text(res) or getattr(res, "summary", "") or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return "the harness returned no error text"


def _a_sizing_failed_in_the_harness(project, issue: str, error: str) -> None:
    """File the impediment when the sizer's harness cannot run (#247), once for the project.

    ONE FAILED SIZING DOES NOT SHOW THAT. A card can fail a harness that works: the turn cap, the
    wall, a prompt too large to hand over (`agent.base.prompt_too_large_result`) all end `ok=False`
    with no pause reason, as an unsupported model does. Filed for one of those, the impediment says
    the harness cannot run, the next card closes it, and the two alternate. So the harness is asked
    the proof's one word, as the sizer runs it (`judging_harness.ask`): one that answers can run,
    and the failure stays on its card. One that is rate limited lifts by itself, as a paused pass
    does. Nothing is asked when this process already filed it: the answer would add nothing."""
    from beeverforge.ops import impediment
    from beeverforge.runtime import judging_harness

    if impediment.reported(project, impediment.HARNESS_CANNOT_RUN):
        return
    asked = judging_harness.ask(project)
    if asked.answered or asked.cause == "rate_limit":
        activity.logger.info("the sizing of %s failed and its harness (%s) %s: the failure is that "
                             "card's, and no impediment is filed", issue, asked.where,
                             "answers" if asked.answered else "is rate limited")
        return
    said = (asked.detail if error in asked.detail
            else f"{error} — asked for one word: {asked.detail}")
    impediment.report(project, impediment.HARNESS_CANNOT_RUN,
                      f"role sizer, {asked.where}: {said}")


def _the_sizer_harness_worked(project) -> None:
    """Close the sizer-harness impediment on the next sizing that succeeds (#247)."""
    from beeverforge.ops import impediment

    impediment.resolved(project, impediment.HARNESS_CANNOT_RUN,
                        evidence="the sizer harness answered and produced a verdict")


_SIZE_BUCKETS = ("xs", "s", "m", "l")
_MAX_EXPECTED_TURNS = 100_000


def _size_of(raw) -> str | None:
    """The sizer's size bucket as a code (`xs`, `s`, `m`, `l`), or None when absent or refused —
    never defaulted to `m`. A refused value is logged with what it was, bounded."""
    if raw is None:
        return None
    code = raw.strip().lower() if isinstance(raw, str) else ""
    if code in _SIZE_BUCKETS:
        return code
    activity.logger.warning("BEEVERFORGE_SIZER_SIZE_REFUSED %r is not one of xs, s, m, l — "
                            "recorded as absent", str(raw)[:40])
    return None


def _turns_of(raw) -> dict[str, int] | None:
    """The sizer's expected range of turns as `{"low": N, "high": N}`, both whole positive agent
    turns with low <= high, or None when absent or malformed — recorded as absent and why."""
    if raw is None:
        return None
    reason = ""
    low = high = None
    if not isinstance(raw, dict):
        reason = "it is not an object with low and high"
    else:
        low, high = raw.get("low"), raw.get("high")
        if type(low) is not int or type(high) is not int:
            reason = "low and high must be whole numbers of turns"
        elif low < 1 or high < 1:
            reason = "low and high must be at least 1 turn"
        elif high > _MAX_EXPECTED_TURNS:
            reason = f"high is above {_MAX_EXPECTED_TURNS} turns"
        elif low > high:
            reason = f"low {low} is above high {high}"
    if reason:
        activity.logger.warning("BEEVERFORGE_SIZER_TURNS_REFUSED expected_turns %s — recorded as "
                                "absent", reason)
        return None
    return {"low": low, "high": high}


def _parse_verdict(text: str) -> PreflightVerdict | None:
    """Extract the sizer's LAST fenced JSON block. None → caller degrades to fit. Tolerates
    prose around the block and minor sloppiness; never raises."""
    import json as _json
    import re as _re

    from beeverforge.areas import keeping_a_directory
    from beeverforge.contracts.decision import fenced_blocks

    try:
        blocks = [body for _start, _end, body in fenced_blocks(text)]
        raw = blocks[-1] if blocks else None
        if raw is None:  # maybe bare JSON without a fence
            m = _re.search(r"\{[^{}]*\"verdict\"[\s\S]*\}", text[:text.rfind("}") + 1])
            raw = m.group(0) if m else None
        if raw is None:
            return None
        d = _json.loads(raw)
        v = str(d.get("verdict", "")).lower()
        if v not in ("fit", "split", "unclear"):
            return None
        missing = [m for m in d.get("missing") if isinstance(m, dict)][:12] if isinstance(
            d.get("missing"), list) else []
        return PreflightVerdict(
            verdict=v,
            size=_size_of(d.get("size")),
            expected_turns=_turns_of(d.get("expected_turns")),
            estimated_files=d.get("estimated_files"),
            reasons=str(d.get("reasons", ""))[:800],
            children=[c for c in (d.get("children") or []) if isinstance(c, dict)][:4],
            questions=[str(q)[:300] for q in (d.get("questions") or [])][:6],
            touches=[keeping_a_directory(p)[:200]
                     for p in (d.get("touches") or []) if str(p).strip()][:30],
            waits=_waits_answered(d.get("waits")),
            # THE PLAN, IN THE SAME ANSWER (ready-before-the-lane): kept as the model gave it,
            # bounded (`rehearsal.parse`, which says what it left out) and verified by the
            # platform before anything is taken from it
            steps=[s for s in d.get("plan") if isinstance(s, dict)]
            if isinstance(d.get("plan"), list) else [],
            missing=missing,
            planned=isinstance(d.get("plan"), list) or isinstance(d.get("missing"), list),
        )
    except Exception as exc:  # noqa: BLE001 — a malformed verdict degrades, never crashes
        # None means "the gate had no opinion": the door then checks the card again, and it is
        # not started — a verdict nobody can read never starts a card.
        activity.logger.warning("pre-flight verdict unreadable (%s) — the card is not started",
                                exc)
        return None


def _waits_answered(raw) -> list[dict]:
    """The sizer's `waits` (#1025), bounded and typed: `{"card", "waits", "because"}` per entry,
    `waits` a bool only when the answer says yes or no — anything else is no answer for that card,
    which is never read as a decision (`waits.judged`)."""
    yes, no = {True, "true", "yes"}, {False, "false", "no"}
    out: list[dict] = []
    words: list[dict] = []
    for entry in raw if isinstance(raw, list) else []:
        # WHICH CARDS A WAIT IN WORDS MEANS (`waits.meant`): the wait's number, and a list of cards
        if isinstance(entry, dict) and type(entry.get("wait")) is int:
            if isinstance(entry.get("cards"), list):
                words.append({"wait": entry["wait"], "cards": [
                    str(c).strip()[:80] for c in entry["cards"] if str(c or "").strip()],
                    "because": " ".join(str(entry.get("because") or "").split())[:300]})
            continue
        if not isinstance(entry, dict) or not str(entry.get("card") or "").strip():
            continue
        said = entry.get("waits")
        if not isinstance(said, (bool, str)):
            continue
        said = said.strip().lower() if isinstance(said, str) else said
        if said not in yes and said not in no:
            continue
        out.append({"card": str(entry["card"]).strip()[:80], "waits": said in yes,
                    "because": " ".join(str(entry.get("because") or "").split())[:300]})
    return out[:_REFS_LOOKED_UP] + words[:_WORDS_READ]


# The marker every auto-split child carries in its title. Single source of truth: the splitter
# writes it, and pre-flight reads it to recognise its own children and NEVER re-size them. The
# spelling lives in `contracts/refs.py` since 2026-09-19, because the delivery sweep reads it too.
_SPLIT_CHILD_MARK = SPLIT_CHILD_MARK

#: THE BODY LIMIT OF A TRACKER ROW THAT DECLARES NONE (#624) — the smallest any shipped row
#: declares, because a row nobody measured should get the most cautious bound: Jira Cloud's 32,767
#: characters for a description (`JiraTracker.body_limit`, cited there). A row says its own with a
#: `body_limit` attribute, asked through `TRACKER` and never added to the port: a new member of a
#: `runtime_checkable` Protocol fails every row a stranger shipped (measured in #150,
#: `catalog.py`). Read only by the split, the one writer whose body grows with a parent's.
CARD_BODY_LIMIT = 32_767


def _pf_emit(sink, project: str, issue: str, kind: str, message: str, **data) -> None:
    """Stream one pre-flight/split event as an `BEEVERFORGE_EVENT:` line on the worker's stdout
    (→ /ecs/beeverforge-worker), tagged with this job's id so the panel can tail the sizing LIVE.
    The step runs on the WORKER (no Fargate task), so without this it is invisible on the
    board — the operator sees a silent card and assumes 'nothing is happening'. Best-effort:
    a telemetry hiccup must never break sizing."""
    try:
        from beeverforge.observability.events import JobEvent, now_iso

        sink.emit(JobEvent(ts=now_iso(), job_id=f"beeverforge-{project}-{issue}",
                           ticket_id=str(issue),
                           kind=kind, message=message, data=data))
    except Exception:  # noqa: BLE001 — the journal is additive; never fail a job over it
        # The panel's live feed loses this line, and journalling that fails repeatedly reads to an
        # operator exactly like a job doing nothing.
        activity.logger.warning("journal entry lost for %s#%s (%s)", project, issue, kind)


def _belongs_elsewhere_said(project, tracker, issue: str) -> str:
    """The pre-flight's sentence when no job of this board can work `issue`'s repository (#665,
    #1288), else `""` — and `""` when the card cannot be read, which the sizing below finds out and
    says."""
    from beeverforge.runtime import card_repo

    try:
        held = card_repo.not_run_here(project, getattr(tracker.get_ticket(issue), "belongs_to",
                                                       None))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.info("pre-flight could not read #%s for its repository (%s)", issue, exc)
        return ""
    return card_repo.said(project, held, ref=issue, door="preflight") if held is not None else ""


def _the_builders_reach(project, ticket, manifest, checkout):
    """WHAT A RUN OF `ticket` WOULD HAVE, as the start door reads it — the one function every door
    and every writer builds the reach with (`runtime/builders_reach.py`), with the board asked
    whether another card's delivery is there."""
    from beeverforge.runtime import builders_reach

    return builders_reach.the_builders_reach(
        project, ticket, manifest, checkout, delivered=_delivered_on_the_board(project, ticket))


def _delivered_on_the_board(project, ticket):
    """WHETHER ANOTHER CARD'S DELIVERY IS ALREADY THERE, asked of the board when the contract
    meets a criterion that `needs` it (`contract.Reach.delivered`) — by the one answer every door
    gives about a predecessor (`predecessors.read`: closed as finished, nothing still to come).
    True delivered, False not, None not known (the tracker could not be asked just now). Each
    card asked once per door.

    WHY THE BOARD AND NEVER THE CARD: the card's decision about what it waits for is written
    without the cards already delivered — nobody is asked whether to wait for a delivery that is
    done (`_waits_to_judge`) — so the card's text cannot say a delivery happened. A card that
    `needs` card #N was held as "the decision says it does not wait for #N" the day after #N was
    delivered, and judged again with the same answer, because nothing here looked.

    A BARE NUMBER IS A CARD OF THE CARD'S OWN REPOSITORY, as `_waits_to_judge` reads one, so a
    board of several repositories asks about the right card. NEVER RAISES."""
    from beeverforge.runtime import predecessors

    answers: dict[str, bool | None] = {}

    def delivered(ref: str) -> bool | None:
        asked = str(ref or "").strip()
        if not asked:
            return None
        if asked not in answers:
            try:
                if "/" in str(getattr(ticket, "id", "")) and asked.startswith("#"):
                    repo, _bare = _ref_repo(project, ticket.id)
                    asked_as = f"{repo}{asked}"
                else:
                    asked_as = asked
                verdict, _card = predecessors.read(project, asked_as,
                                                   tracker=_tracker_for(project),
                                                   not_found=predecessors.not_found)
                answers[asked] = (None if verdict.kind == predecessors.UNREAD
                                  else verdict.delivered)
            except Exception as exc:  # noqa: BLE001 — not known: the need is judged as before
                activity.logger.info("BEEVERFORGE_PREDECESSOR_UNREAD whether %s is delivered could "
                                     "not be asked (%s): what needs it is judged as before", asked,
                                     str(exc)[:120])
                answers[asked] = None
        return answers[asked]

    return delivered


def _what_stops_it(project, ticket, manifest, checkout, *, reach=None,
                   found: dict | None = None) -> list:
    """WHAT THE CARD LACKS IN THE BUILDER'S REACH — the contract's missing items
    (`product/contract.py::validate`, the one deterministic check, which carries the start check's
    own kinds), in the order the card is told them; `[]` when nothing is missing. `found`, when
    given, receives the whole `Contract` under `"contract"` — whether it is complete is what lets a
    card that was born ready skip the rehearsal.

    ASKED OF DATA THE WORKER ALREADY HOLDS: the card, the manifest's blocking gates, the code
    repository's checkout and the product's context repository at the commit a run would be lent
    (`_the_builders_reach`). Pure after that. A failure to ASK is not a verdict: it is said, loudly,
    and the card is judged as if nothing were missing — and it is then rehearsed, whose plan the
    platform verifies against the same trees. What the card waits for is the card's decision, and
    an undecided one is the rehearsal's to judge (`_waits_to_judge`)."""
    from beeverforge.product import contract

    try:
        reach = reach if reach is not None else _the_builders_reach(project, ticket, manifest,
                                                                    checkout)
        verdict = contract.validate(ticket, reach)
        for warned in verdict.warnings:
            logs.announce(activity.logger, f"BEEVERFORGE_READINESS_WARNING: {project.name} "
                          f"{ticket.id} — {warned.text}", logging.INFO)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        logs.announce(activity.logger, f"BEEVERFORGE_READINESS_DEGRADED: could not ask whether "
                                       f"{project.name} {ticket.id} is ready ({str(exc)[:160]}) — "
                                       f"it is rehearsed as if nothing were missing",
                      logging.WARNING)
        if found is not None:
            found["contract"] = contract.Contract()
        return []
    if found is not None:
        found["contract"] = verdict
    if verdict.missing:
        logs.announce(activity.logger, f"BEEVERFORGE_NOT_READY: {project.name} {ticket.id} — "
                      + "; ".join(f"{m.kind} {m.cause} criterion {m.criterion}"
                                  for m in verdict.missing), logging.INFO)
    return list(verdict.missing)


#: The most cards one card's text names that are looked up on the board. The rest are named to the
#: Tech Lead as not looked up (`_waits_not_looked_up`): a number the board was not asked about is
#: not known to be a card.
_REFS_LOOKED_UP = 8
#: The most answers read about what a card waits for in words (`waits.Unread`), one per wait.
_WORDS_READ = 30


def _unmeetable_criterion(ticket) -> str | None:
    """The sentence for the first criterion of `ticket` no pass can produce; None when all can."""
    from beeverforge.orchestrator.unmeetable import said, unmeetable

    for number, criterion in enumerate(getattr(ticket, "acceptance_criteria", None) or [], 1):
        text = getattr(criterion, "text", criterion)
        why = unmeetable(text)
        if why:
            return said(number, why, text)
    return None


def _unmeetable_child(children: list) -> str:
    """Why a split child asks for what no pass can produce, naming it; "" when all can be met."""
    from beeverforge.orchestrator.unmeetable import said, unmeetable

    def said_texts(value):
        if isinstance(value, str):
            for line in value.splitlines():
                yield line.strip()
        elif isinstance(value, (list, tuple)):
            for entry in value:
                yield str(entry)
        elif value is not None:
            yield str(value)

    for i, child in enumerate(children):
        if not isinstance(child, dict):
            continue
        title = str(child.get("title") or f"child {i + 1}").strip()[:80]
        for key in ("criteria", "upgrade", "failure_paths", "real_conditions", "release_note",
                    "leftovers"):
            # numbered within its own list, so the number names an entry a person can find
            what = "criterion" if key == "criteria" else f"`{key}` entry"
            for number, text in enumerate((t for t in said_texts(child.get(key)) if t), 1):
                why = unmeetable(text)
                if why:
                    return f"{title!r} — {said(number, why, text, what=what)}"
    return ""


def _do_preflight(inp: PreflightInput) -> PreflightVerdict:
    """THE PRE-FLIGHT, BEFORE THE LANE (ready-before-the-lane): every start door asks it before a
    job exists (`runtime/ready.py::before_the_lane`), and a card it does not verify never takes a
    lane. In this order, the first that answers says:

      1. a card of another repository, a split child, an e2e card, a project whose pre-flight is
         off — as before;
      2. A VERDICT RECORDED FOR THE CARD'S DIGEST AND THE COMMITS A RUN WOULD HAVE: not judged again
         (`ready.latest`) — no model, no routing but the move its cause asks for;
      3. THE CONTRACT (`_what_stops_it`): what is missing is routed by its cause, and a complete
         contract that resolves is ready, recorded, with no model asked — born ready;
      4. THE REHEARSAL — ONE model call carrying the sizing, the waits question and the plan
         (`rehearsal.ask`), with exactly the builder's reach; the platform verifies the plan
         (`rehearsal.verify`) and a verified plan is recorded with the verdict, for the builder.

    NOTHING HERE PARKS A CARD: no Needs Action before a job exists. What cannot run degrades with
    its reason — and a door reads a degraded answer as "could not check": the card is checked again
    at the next door, and after `ready.TRIES` in a row starts without its check.

    IN SHADOW (`ready.mode_of`, the default) THE NEW JUDGEMENT HOLDS NOTHING: what the contract's
    references and the rehearsal find is recorded as the verdict the door WOULD have given
    (`_not_ready_before_the_lane(holds=False)`), nothing is said on the card, nothing is routed,
    and the card starts. What stopped a start before this door existed — what the card DECLARES
    against the start check (`readiness.START_BLOCKS`), the sizer's split and "cannot be sized", a
    decided wait — stops it in both modes."""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.observability.registry import journal_for
    from beeverforge.runtime import ready as _door
    from beeverforge.runtime.repo_cache import RepoCache, current_branch
    from beeverforge.techlead import voice as tl_voice

    project = ProjectRegistry().get(inp.project)
    shadow = _door.mode_of(project) == _door.SHADOW
    tracker = _tracker_for(project)
    # A CARD OF ANOTHER REPOSITORY OF THE PRODUCT IS NOT SIZED HERE (#665): a job started on it
    # past the queue and the pickup is parked with the sentence naming where it belongs
    elsewhere = _belongs_elsewhere_said(project, tracker, inp.issue)
    if elsewhere:
        return PreflightVerdict(verdict="unclear", questions=[elsewhere], reasons=elsewhere)
    # THE TICKET IS THE CLIENT'S (#160). Everything this gate writes onto it is unprompted — it
    # comments before anything runs, to say why — and it went out in English on every project.
    _lang = str(getattr(project, "language", "") or "")
    events = journal_for(None, live=True)  # live pre-flight feed → panel (no Fargate task)
    _pf_emit(events, inp.project, inp.issue, "state", "sizing",
             note="pre-flight — is this card ready to build, before it takes the lane?")
    # Intentional skips (the gate is OFF, or an e2e ticket) are silent; a FAILURE to actually
    # check (no token, clone/sizer error, garbage verdict) must NEVER be silent — the card is not
    # started, and the card and the log say why.
    _INTENTIONAL = {"disabled", "e2e ticket"}
    # WHAT THE CARD WAITS FOR, WHEN NOBODY DECIDED IT (#1025): the open cards its text names, read
    # once. The rehearsal is asked about them in the call it makes; a path that does not rehearse
    # cannot decide, and neither starts nor returns a card that needs the decision.
    judging: dict = {}

    def to_judge(ticket=None) -> list[tuple[str, str]]:
        if "asked" not in judging:
            try:
                card = _addressed(ticket if ticket is not None else tracker.get_ticket(inp.issue),
                                  inp.issue)
                judging["ticket"], judging["asked"] = card, _waits_to_judge(project, tracker,
                                                                           card)
            except Exception as exc:  # noqa: BLE001 — an unread card is not started (`degrade`)
                activity.logger.warning("BEEVERFORGE_WAITS_UNREAD %s %s — what its text names "
                                        "could not be read (%s); it is not started, and is tried "
                                        "again at the next poll",
                                        inp.project, inp.issue, str(exc)[:160])
                # COULD NOT TELL IS NOT "NOTHING TO DECIDE": what the card names is unknown, so
                # it is neither started nor sized as before (`degrade` answers `undecided`)
                judging["ticket"], judging["asked"], judging["unread"] = None, [], str(exc)[:160]
        return judging["asked"]

    def words_to_settle(ticket=None):
        """WHAT THE CARD WAITS FOR IN WORDS THAT NAME NO CARD (`waits.Unread`), read once; empty
        when its every wait is a card, None when it could not be read (`judging["unread"]`)."""
        if "words" not in judging:
            try:
                judging["words"] = _words_to_settle(project, tracker, _addressed(
                    ticket if ticket is not None else tracker.get_ticket(inp.issue), inp.issue))
            except Exception as exc:  # noqa: BLE001 — as above: not read is not "nothing to settle"
                activity.logger.warning("BEEVERFORGE_WAITS_UNREAD %s %s — what it waits for could "
                                        "not be read (%s); it is not started, and is tried again "
                                        "at the next poll", inp.project, inp.issue, str(exc)[:160])
                judging["words"], judging["unread"] = None, str(exc)[:160]
        return judging["words"]

    def not_settled(why: str, *, never: bool = False) -> PreflightVerdict:
        """What the card waits for is not settled, so it does not start: said on the card or asked
        of a person (`_the_judge_could_not_run`), and in the feed, which else says it is sized."""
        to_judge()
        out = _the_judge_could_not_run(project, tracker, judging["ticket"], judging["asked"], why,
                                       lang=_lang, never=never, words=words_to_settle())
        _pf_emit(events, inp.project, inp.issue, "warning", f"not started — {out.reasons}",
                 verdict=out.verdict)
        return out

    def degrade(reason: str) -> PreflightVerdict:
        if not (to_judge() or words_to_settle()) and judging.get("unread"):
            said = (f"{inp.project}#{inp.issue} could not be read ({judging['unread']}), so "
                    f"nobody can tell whether it waits for another card: it stays queued and is "
                    f"tried again at the next poll")
            _pf_emit(events, inp.project, inp.issue, "warning", said, verdict="undecided")
            return PreflightVerdict(verdict="undecided", reasons=said)
        if to_judge() or words_to_settle():
            return not_settled(reason, never=reason in _NEVER_JUDGED)
        _pf_emit(events, inp.project, inp.issue,
                 "note" if reason in _INTENTIONAL else "warning",
                 f"pre-flight did not run ({reason})"
                 + ("" if reason in _INTENTIONAL else " — the card is not checked"))
        if reason not in _INTENTIONAL:
            logs.announce(activity.logger, f"BEEVERFORGE_PREFLIGHT: DEGRADED for "
                                           f"{inp.project}#{inp.issue} — {reason}",
                          logging.WARNING)
            # ONCE PER REASON, THOUGH EVERY DOOR TRIES AGAIN: the same sentence on every poll is a
            # comment per poll (`_say_on_the_card` keeps the thread and this process in mind).
            # IN SHADOW the card starts all the same, so nothing on it says it does not
            if not shadow and not inp.paths_only:
                _say_on_the_card(project, tracker, f"#{inp.issue.lstrip('#')}",
                                 tl_voice.say(tl_voice.NARRATION, "preflight.unsized", _lang,
                                              why=reason))
        return PreflightVerdict(degraded=reason)

    # `project.repo_path` is a REGISTRY value — on Fargate it's where the entrypoint clones
    # to (a real path inside that container); on the WORKER it names no real directory at
    # all. So the worker must sync its OWN cached checkout FIRST and load the manifest from
    # THAT — never from `project.repo_path` directly (the bug that made every worker-side
    # preflight degrade: "no manifest at /work/<project>/.sdlc/project.yaml").
    #
    # THE CARD'S repo, not the project's (C-18): each source repo carries its own manifest, and
    # sizing a `…-web` ticket against `…-api`'s components is sizing the wrong world.
    repo, _ = _ref_repo(project, inp.issue)
    cache_key = _checkout_key(project, repo)
    # PER PROJECT (`forge_token_for`): this clones the CARD'S repository, and on a
    # deployment hosting two forges the process-wide value is the other vendor's.
    token = forge_token_for(project) or deployment_forge_token(project)
    # THE BASE BRANCH IS NOT KNOWN UNTIL THE MANIFEST LOADS, and the manifest lives inside the
    # checkout — so the first sync asks for the registry's named base if there is one and OTHERWISE
    # for nothing at all, letting the clone land where the repository points (#162).
    # THE URL RESOLUTION IS INSIDE THE GUARD, not just the clone: a ValueError escaping here would
    # turn a misconfigured registry row into a dead door, which is worse than a card checked again.
    try:
        url = clone_url_for(project, repo, token=token)
    except Exception as exc:  # noqa: BLE001 — a bad provider row degrades, never kills the door
        return degrade(f"clone: {str(exc)[:160]}")
    from beeverforge.loader import load_manifest_base_branch

    asked = load_manifest_base_branch(project, default="")
    repo_path = RepoCache().sync(cache_key, url, asked)
    if repo_path is None and asked and cache_key != project.name:
        # another repository of the product need not have the branch the registry names
        repo_path = RepoCache().sync(cache_key, url, "")
    if repo_path is None:
        return degrade("clone: could not reach the repo for a worker-side checkout")

    try:
        from beeverforge.loader import load_manifest  # local: the tests' patch seam
        manifest = load_manifest(project.model_copy(update={"repo_path": str(repo_path)}))
    except Exception as exc:  # noqa: BLE001
        return degrade(f"manifest: {str(exc)[:120]}")
    if not manifest.preflight.enabled:
        return degrade("disabled")
    # RE-SYNC AGAINST WHAT WE ACTUALLY LANDED ON, not against the literal `main`.
    # `declared_base_branch`, NOT `base_branch` — the field has the schema default `"main"`.
    declared = manifest.declared_base_branch
    if declared and declared != current_branch(repo_path):
        repo_path = RepoCache().sync(cache_key, url, declared)
        if repo_path is None:
            return degrade(f"clone: could not sync branch {declared!r}")

    try:
        ticket = tracker.get_ticket(inp.issue)
    except Exception as exc:  # noqa: BLE001
        return degrade(f"ticket: {str(exc)[:120]}")
    # A TICKET THAT IS ITSELF A SPLIT CHILD is already a scoped, sized work unit — NEVER re-size
    # it: re-sizing recurses into a runaway cascade of ever-smaller children. It is still a card
    # nobody wrote by contract, so it is checked like any other — its contract, else its
    # rehearsal — and a rehearsal that answers `split` for it is read as `fit`, with ONE exception
    # (#1147): a child of THIS release, of a project that declares a size rule, is sized again
    # against it, because the sizer that wrote it may have left it over.
    # THE CASCADE GUARD STAYS: only a first-generation child is sized again (`_split_generation`),
    # its own children are born second-generation and are never split, and a child born before this
    # release carries no generation and is treated as spent — so a resume re-splits nothing, and a
    # project with no rule is exactly as before.
    resize = False
    child = _SPLIT_CHILD_MARK in (ticket.title or "")
    if child:
        generation = _split_generation(ticket.title or "", getattr(ticket, "raw", "") or "")
        resize = generation == 1 and bool(getattr(manifest.docs, "size_rule", None))
        if resize:
            _pf_emit(events, inp.project, inp.issue, "note",
                     "split child of a project with a size rule — sized again, once")
    # e2e tickets aren't implemented at all (ADR-0008) — sizing is meaningless for them
    if manifest.e2e_workflow and manifest.e2e_label.lower() in ticket.labels:
        return degrade("e2e ticket")

    from beeverforge.runtime import endings, ready

    def unsized(reason: str) -> PreflightVerdict:
        """`degrade`, once the card has the areas of the sources that need no sizer (#1162): a
        sizer that fails, times out or says nothing usable leaves its areas as the card's own
        and its text give them. Never raises."""
        _record_the_areas(tracker, ticket, dict(manifest.areas))
        return degrade(reason)

    def unwritten() -> PreflightVerdict:
        """Its proof plan could not be written: said once on the card with why, and the door counts
        it as a check that could not run (`ready.UNWRITTEN`), so the operators hear of it."""
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.product import criterion_kinds

        why = criterion_kinds.WHY_NOT.get((project.name, canonical_ref(inp.issue)), "refused")
        said = f"{ready.UNWRITTEN}: {why}"
        _pf_emit(events, inp.project, inp.issue, "warning", said, verdict="not_ready")
        if not inp.paths_only:
            _say_on_the_card(project, tracker, f"#{inp.issue.lstrip('#')}", tl_voice.say(
                tl_voice.NARRATION, "preflight.unwritten-account"
                if criterion_kinds.refused_for_the_factorys_account(why) else "preflight.unwritten",
                _lang, why=why))
            criterion_kinds.HELD[(project.name, canonical_ref(inp.issue))] = True
        return PreflightVerdict(verdict="not_ready", kind=ready.UNWRITTEN, reasons=said)

    # ── 2. A VERDICT FOR THIS TEXT AND THESE COMMITS IS NOT JUDGED AGAIN ────────────────────────
    try:
        reach = _the_builders_reach(project, ticket, manifest, repo_path)
    except Exception as exc:  # noqa: BLE001 — what a run would have could not be read: no start
        return degrade(f"reach: {str(exc)[:160]}")
    if reach.context_repo and reach.context is None:
        return degrade("the product's documents could not be read to check what the card cites")
    digest = endings.digest(ticket)
    # WHAT ITS RUN WOULD BE HANDED BESIDE THE CARD: what people said on it since its last ending —
    # read through the function the run itself reads it through (`_said_since`,
    # `endings.instruction_for`), so the door and the builder can never read two answers. A verdict
    # holds for it as for the text and the trees: one taken before a person answered is not the
    # verdict of the run that will read the answer
    said = _said_since(project, inp.issue, tracker)
    spoken = ready.spoken(said)
    had = ready.latest(project, ticket.id)
    if (had is not None and shadow and not had.ready and not had.shadow
            and had.kind in (ready.CONTRACT, ready.REHEARSED)):
        # HELD AT A GATE, AND THE DOOR NOW STANDS IN SHADOW: a door that holds nothing does not
        # go on holding a card for a refusal it took when it was a gate. The card is judged
        # again, as shadow judges — what the start check always stopped still stops it
        had = None
    if had is not None and not had.ready and _a_wait_it_was_held_for_is_delivered(had, reach):
        # HELD FOR A DELIVERY THAT HAS SINCE BEEN MADE: the verdict was right for the board it was
        # taken on, and the board moved. The card's text and the trees may be exactly as they
        # were — the delivery can land in another repository, or the code head may not have
        # moved yet — so the verdict is not reused: the card is judged again, on the board as it
        # is. (A refusal fixed elsewhere lifts by itself, as when the commits move.)
        had = None
    words = words_to_settle(ticket)
    if judging.get("unread"):
        return degrade("what the card waits for could not be read")
    if words and not (had is not None and had.kind == ready.FORCED
                      and had.valid_for(digest, reach.code_commit, reach.context_commit, spoken)):
        # A WAIT NOBODY COULD READ IS SETTLED BEFORE THE CARD STARTS, whatever was recorded of it: a
        # verdict that lets it start was taken while those words were dropped. A person who started
        # the card as it is has answered, and it starts
        if had is not None and (had.ready or had.shadow):
            had = None
        if words.theirs:
            return not_settled("a person decided it, and says which card it means", never=True)
        if words.board:
            return not_settled(f"the board could not be read: {words.board}")
        if not words.cards:
            # a judge with no card to choose from is not asked: nothing it answered could be taken
            return not_settled("no card of the board is one it can mean", never=True)
    if had is not None and had.valid_for(digest, reach.code_commit, reach.context_commit, spoken):
        if had.ready:
            _pf_emit(events, inp.project, inp.issue, "note",
                     f"verified before ({had.kind}, {had.at[:19]}) — the text and the trees are "
                     f"the same: not checked again", verdict="fit")
            return PreflightVerdict(verdict="fit", plan=ready.handed(project, had.plan),
                                    touches=list(had.touches),
                                    kind=had.kind, reasons="verified before")
        from beeverforge.product import contract

        if shadow and had.shadow:
            # JUDGED IN SHADOW BEFORE, AND NOTHING CHANGED: it would be held, and is not
            _pf_emit(events, inp.project, inp.issue, "note",
                     f"judged in shadow before ({had.kind}, {had.at[:19]}): it would be held — "
                     f"{had.said[:200]} — and it starts", verdict="fit")
            return PreflightVerdict(verdict="fit", kind=had.kind, cause=had.cause,
                                    touches=list(had.touches), missing=list(had.missing),
                                    would_have_held=had.said or "not ready", reasons=had.said)
        missing = [m for m in (contract.Missing.from_dict(x) for x in had.missing) if m]
        _pf_emit(events, inp.project, inp.issue, "note",
                 f"not ready ({had.kind}, {had.at[:19]}) and nothing changed since: "
                 f"{had.said[:200]}", verdict="not_ready")
        if missing:
            _route_not_ready(project, tracker, ticket, missing, had.said, _lang, reach.commits)
        return PreflightVerdict(verdict="not_ready", reasons=had.said, kind=had.kind,
                                cause=had.cause, missing=list(had.missing))

    # ── 2b. A CRITERION NO PASS CAN PRODUCE: STOP IT BEFORE IT IS SIZED ────────────────────────
    # Holds even in shadow: the card's own words ask for a result no run can produce, so every
    # pass would end held. Already-ready cards answered in step 2, and are not judged again.
    if getattr(manifest.preflight, "unmeetable_criteria", "on") != "off":
        why = _unmeetable_criterion(ticket)
        if why:
            activity.logger.warning("BEEVERFORGE_UNMEETABLE_CRITERION %s %s — %s",
                                    inp.project, ticket.id, why)
            _pf_emit(events, inp.project, inp.issue, "note", f"not ready — {why}",
                     verdict="not_ready")
            _return_unready(project, tracker, ticket, why, _lang)
            return PreflightVerdict(verdict="not_ready", reasons=why)

    # ── 3. THE CONTRACT: deterministic, before any model ──────────────────────────────────────
    found: dict = {}
    stops = _what_stops_it(project, ticket, manifest, repo_path, reach=reach, found=found)
    would_hold: list = []
    if stops:
        # WHAT THE START CHECK ALWAYS STOPPED, IT STOPS IN SHADOW TOO: a gate the card names that
        # the project lacks, a deliverable that is not the builder's, a person's verification
        # nobody accepted — declared by the card, deterministic, older than this door. What the
        # door ADDED (a reference that does not resolve, a place, a wait nobody decided) is the
        # new judgement: in shadow it is recorded, and holds nothing
        from beeverforge.product import readiness as _start_check

        # …AND A TEST THE CARD NAMES THAT NO GATE RUNS is a proof the card declares and the
        # project cannot run
        from beeverforge.product.contract import UNSEEN_TESTS

        as_before = [m for m in stops if m.kind in (*_start_check.START_BLOCKS, *UNSEEN_TESTS)]
        if not shadow or as_before:
            return _not_ready_before_the_lane(project, tracker, ticket,
                                              stops if not shadow else as_before, reach, digest,
                                              kind=ready.CONTRACT, lang=_lang, events=events,
                                              spoken=spoken)
        # IN SHADOW THE NEW JUDGEMENT HOLDS NOTHING — AND SWITCHES NOTHING OLDER OFF. The card
        # starts, so it goes on as every card that starts does: what it delivers is said on it,
        # it is sized (and split when too large), what it waits for and its criteria's kinds are
        # decided. What the contract found is recorded at the end, as what the door would have
        # held it for (`would_hold`)
        would_hold = list(stops)

    # WHAT THE CARD DELIVERS, DECIDED BEFORE IT STARTS AND SAID ON IT (T7): code, documents into
    # the product's context repository, or both — never discovered at the end of a run. Said after
    # the start check lets the card by and before the rehearsal is paid for — which then reads the
    # card as its builder will. AND THE CARD IS READ AGAIN AFTER THE WRITE (`_read_again`): it went
    # through the card's door and the card reads differently, and the door's verdict is for the
    # card its run will read
    unsaid = not getattr(ticket, "delivers", None)
    delivers = _say_what_it_delivers(project, tracker, ticket, lang=_lang)
    if unsaid and delivers in ("documents", "both"):
        ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, said)
        spoken = ready.spoken(said)
    if found["contract"].complete:
        # BORN READY, AND STILL TOLD HOW IT WILL END (proof at the source): its proofs written
        # where any proof nobody named is decided, and the card read again for its verdict
        if _say_how_it_ends(project, tracker, inp.issue, manifest) is None:
            # H: A CARD WITH A PLAN THAT COULD NOT BE WRITTEN DOES NOT START (#1294) — it ran
            # with no plan at all before, discovered only at the end. Tried again at the next
            # poll, as an unreadable board already is.
            return unwritten()
        ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, said)
        spoken = ready.spoken(said)
        ready.record(project, ready.Verdict(card=str(ticket.id), digest=digest, ready=True,
                                            kind=ready.CONTRACT, code_commit=reach.code_commit,
                                            context_commit=reach.context_commit,
                                            instruction=spoken))
        _pf_emit(events, inp.project, inp.issue, "note",
                 "born ready: its contract is complete and every reference resolves — no "
                 "rehearsal", verdict="fit")
        return PreflightVerdict(verdict="fit", kind=ready.CONTRACT)

    # ── 4. THE REHEARSAL: ONE call — the sizing, the waits question and the plan ───────────────
    from beeverforge.orchestrator.size_rule import read_size_rule
    from beeverforge.runtime import product_material, rehearsal

    # A PROJECT THAT DECLARES A SIZE RULE (#1146) has it rendered ahead of everything the rehearsal
    # reads (`ctx.size_rule`), and the built-in "never by counting files" is not said beside it
    # (`rehearsal.ask`). One that is declared and cannot be read degrades loudly — the card is not
    # sized, and the note on it says why. A checkout that is not there (lost under the pass) is
    # None: the rule is then the manifest's own words and the card is sized from its text
    # (ADR-0013 D6), not left unsized.
    checkout = repo_path if Path(repo_path).is_dir() else None
    read = read_size_rule(manifest, checkout, project=project.name)
    if read.problem:
        return unsized(f"size rule: {read.problem}")
    to_judge(ticket)    # reads the card under the reference it was asked by (`judging["ticket"]`)
    more = _waits_not_looked_up(project, judging["ticket"])
    material = product_material.lend(project, ticket, for_a_run=False)
    # THE VERSION IT IS TO USE OF WHAT ANOTHER REPOSITORY PUBLISHED is in the builder's brief, so it
    # is in the rehearsal's: else it calls missing what the builder will read (#1288)
    from beeverforge.runtime.published import said as version_said

    versions = [version_said(p) for p in _what_it_waited_for_published(
        project, inp.issue, tracker, ticket=ticket)]
    others = _other_repositories(project, repo)
    try:
        res = rehearsal.ask(project, ticket, checkout=checkout, manifest=manifest,
                            material=material, waits_to_judge=[r for r, _ in to_judge(ticket)],
                            **({"waits_unread": words} if words else {}),
                            **({"waits_not_looked_up": more} if more else {}),
                            **({"published": versions} if versions else {}),
                            **({"other_repositories": others} if others else {}),
                            explore=bool(manifest.preflight.code_check) and checkout is not None,
                            said_since=said)
        if not res.ok:
            if res.pause_reason:
                if res.pause_reason == "auth":  # no reset lifts a refused sign-in
                    _a_sizing_failed_in_the_harness(project, inp.issue, "agent paused: auth")
                return unsized(f"agent paused: {res.pause_reason}")
            if rehearsal.at_its_limit(res.summary):
                # NAMED, WITH WHAT SETS IT: read as an answer, it was "unparseable verdict"
                return unsized(f"the check did not finish: {res.summary}")
            # A FAILED PASS ANSWERED NOTHING (#247): its text is the harness's error, not a verdict
            # nobody could parse, so it is never parsed. The card says the cause; a harness that
            # cannot run at all is filed once, where an operator looks
            error = _harness_failure_line(res)
            logs.announce(activity.logger, f"BEEVERFORGE_PREFLIGHT: harness failed — {error}",
                          logging.WARNING)
            _a_sizing_failed_in_the_harness(project, inp.issue, error)
            return unsized(f"harness failed: {error}")
        sizer_text = _sizer_result_text(res)
        verdict = _parse_verdict(sizer_text)
        if verdict is None:
            # Log the tail so a genuinely malformed verdict is diagnosable without a rerun.
            logs.announce(activity.logger, f"BEEVERFORGE_PREFLIGHT: unparseable verdict "
                                           f"({len(sizer_text)} chars) "
                                           f"tail={sizer_text[-300:]!r}", logging.WARNING)
            return unsized("unparseable verdict")
        _the_sizer_harness_worked(project)
        _record_the_sizer(project, tracker, ticket, manifest, verdict)
    except NotImplementedError:
        return unsized("adapter has no sizer")
    except Exception as exc:  # noqa: BLE001
        return unsized(f"sizer: {str(exc)[:120]}")
    finally:
        product_material.give_back(material)

    # THE AREAS THE SIZER NAMED (#1162): recorded on the card ahead of the card's own text. Never
    # raises, and a sizer that named no path leaves the card's areas as they were. The card is read
    # again after the write: the verdict below is recorded for the text its run will read
    _record_the_areas(tracker, ticket, dict(manifest.areas), sizer_paths=verdict.touches)
    ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, said)
    spoken = ready.spoken(said)

    # THE PLAN IS READ BEFORE THE WAITS DECISION: what the sizer said is a missing dependency on
    # a card past the looked-up ones is a decided wait, as its answer about a looked-up card is,
    # and holds the card in either door mode (#1298).
    plan = rehearsal.parse({"plan": verdict.steps if verdict.planned else None,
                            "missing": verdict.missing if verdict.planned else None},
                           project=project.name)
    needed = _not_looked_up_needs(plan, more, reach)
    # THE TECH LEAD'S DECISION ABOUT WHAT THE CARD WAITS FOR (#1025), written once on the card with
    # one comment; a card that now waits for a card not delivered stays in its queue, unstarted
    asked = to_judge(ticket)
    if asked or words or needed:
        from beeverforge.runtime.waits import SENTENCE_LIMIT, judged, meant

        decided = judged(verdict.waits, asked) if asked else ([], "")
        settled = meant(verdict.waits, words) if words else []
        if decided is None or settled is None:
            return not_settled("the judgement left a card it was asked about unanswered")
        waits_for, because = decided
        if needed:
            says = list(waits_for)
            waits_for = list(dict.fromkeys([*waits_for, *(ref for ref, _ in needed)]))
            because = " / ".join(dict.fromkeys([*([because] if says and because else []),
                                                *(why for _, why in needed)]))[:SENTENCE_LIMIT]
        held = _decide_the_waits(project, tracker, judging["ticket"], asked, waits_for, because,
                                 lang=_lang, words=words, settled=settled)
        if held:
            _pf_emit(events, inp.project, inp.issue, "note", f"waits — {held}", verdict="waits")
            return PreflightVerdict(verdict="waits", reasons=held, waits=list(verdict.waits))
        # THE DECISION IS ON THE CARD NOW: the verdict below is recorded for the text it was
        # written into (the plan is verified against the criteria the rehearsal read, which the
        # decision — a key of the card's fence — does not change)
        ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, said)
        spoken = ready.spoken(said)
    if resize:
        if verdict.verdict == "unclear":
            # a child is already scoped: a question about it is not a reason to stop it
            note = tl_voice.say(tl_voice.NARRATION, "preflight.resize-unjudged", _lang)
            _pf_emit(events, inp.project, inp.issue, "note", "re-size gave no verdict — to code",
                     verdict="fit")
            try:
                _queued(project, tracker).comment(ticket.id, note)
            except Exception as exc:
                # the note is best-effort, the child still runs
                activity.logger.warning("could not note the re-size of #%s: %s", inp.issue,
                                        str(exc)[:120])
            return PreflightVerdict(verdict="fit", reasons=note)
        if verdict.verdict == "split" and not (
                1 <= len(verdict.children) <= _MAX_RESIZE_CHILDREN):
            # HELD, NOT LOOPED: a re-size that wants a crowd of children is a person's call
            why = (f"a second split would make {len(verdict.children)} cards, and the most it "
                   f"makes is {_MAX_RESIZE_CHILDREN}")
            _pf_emit(events, inp.project, inp.issue, "note", f"held — {why}", verdict="not_ready")
            _return_unready(project, tracker, ticket, why, _lang)
            return PreflightVerdict(verdict="not_ready", reasons=why)
    elif child and verdict.verdict == "split":
        verdict = verdict.model_copy(update={"verdict": "fit", "children": []})

    # EACH CRITERION'S KIND, DECIDED BEFORE THE CARD RUNS (the stop of 2026-12-12): for a card that
    # runs now, what nobody declared is decided here, where the card is already read, and written
    # on it through its door — after the decision about what it waits for, which rewrote the card
    # as it read it — so the run, the review and the merge read the kinds from the card
    if verdict.verdict == "fit":
        # …SINCE EVERY CRITERION HAS A PROOF (proof at the source): the proofs nobody named are
        # decided and written through the card's door with HOW THE CARD WILL END, on every card
        # that runs (`_say_how_it_ends`) — not behind the door's mode: the proofs are what end
        # the holds at the merge, so a card the door would have held in shadow gets them too
        if _say_how_it_ends(project, tracker, inp.issue, manifest) is None:
            # H: A CARD WITH A PLAN THAT COULD NOT BE WRITTEN DOES NOT START (#1294)
            return unwritten()
        # …AND THE DOOR READS THE CARD AFTER IT: the plan is verified against the card as its
        # run will read it — a criterion decided a reading is proven by reading, whatever check
        # the plan worded for it (`rehearsal.verify`) — and the verdict is recorded for THAT
        # text, or the job's own pre-flight would find a card that changed since its door
        ticket, digest, said = _read_again(project, tracker, inp.issue, ticket, digest, said)
        spoken = ready.spoken(said)

    # A CARD THAT CANNOT BE SIZED IS THE CARD'S CONTENT (S4 as amended): its questions go to the
    # product owner with the refinement routing — never a park, never Needs Action
    if verdict.verdict == "unclear":
        from beeverforge.product import contract

        questions = list(verdict.questions) or [verdict.reasons or "the card cannot be sized"]
        missing = [contract.needs_of_its_product_owner(contract.UNCLEAR, _lang, question=q)
                   for q in questions]
        out = _not_ready_before_the_lane(project, tracker, ticket, missing, reach, digest,
                                         kind=ready.REHEARSED, lang=_lang, events=events,
                                         spoken=spoken)
        return out.model_copy(update={"verdict": "unclear", "questions": questions})

    # A PROJECT THAT DECLARES A SIZE RULE HAS EVERY CHILD OF A SPLIT CARRY ITS OWN CRITERIA (#1148);
    # `_do_split` reads the flag from here, because on a worker it has no manifest to read it from
    verdict.child_criteria_required = (verdict.verdict == "split"
                                       and bool(getattr(manifest.docs, "size_rule", None)))
    # Stream the verdict so the operator SEES the decision land, live, on the card.
    if verdict.verdict == "split":
        titles = ", ".join(c.get("title", "?") for c in verdict.children)
        _pf_emit(events, inp.project, inp.issue, "note",
                 f"verdict: SPLIT into {len(verdict.children)} — {titles}", verdict="split")
        try:
            kids = "\n".join(f"- **{c.get('title', '?')}** — {c.get('objective', '')}"
                             for c in verdict.children)
            _queued(project, tracker).comment(
                ticket.id, tl_voice.say(tl_voice.NARRATION, "preflight.too-large", _lang,
                                        why=verdict.reasons, children=kids))
        except Exception:  # noqa: BLE001 — commentary is cosmetic
            activity.logger.warning("could not comment the sizing verdict on #%s", inp.issue)
        return verdict

    # ── THE PLATFORM VERIFIES THE PLAN, IT DOES NOT TRUST IT ─────────────────────────────────────
    plan = rehearsal.parse({"plan": verdict.steps if verdict.planned else None,
                            "missing": verdict.missing if verdict.planned else None},
                           project=project.name)
    checked = rehearsal.verify(plan, ticket, reach)
    checked = replace(checked, missing=rehearsal.in_another_repository(
        checked.missing, here=repo, declared=lambda other: _the_products(project, other)))
    if would_hold or not checked.ok:
        # ROUTED BY WHAT THE CARD NEEDS, when it needs anything; else by the rehearsal's own
        # failures, which are the factory's and never the product owner's (`Verified.routed`).
        # In shadow, what the contract's references found comes first: it is the card's
        lacking = [*would_hold, *(() if checked.ok else checked.routed)]
        return _not_ready_before_the_lane(project, tracker, ticket, lacking, reach,
                                          digest, kind=ready.CONTRACT if would_hold
                                          else ready.REHEARSED, lang=_lang,
                                          events=events, touches=verdict.touches,
                                          holds=not shadow, spoken=spoken,
                                          notes=checked.notes)
    # THE DETAILS LEFT TO THE BUILDER ride with the plan it is handed (at a gate) and are kept with
    # the verdict on the card's record (`Verdict.notes`), in shadow too: what the door chose not
    # to hold the card for is written down where a person can read it
    rendered = rehearsal.render(checked.steps, ticket, notes=checked.notes)
    ready.record(project, ready.Verdict(
        card=str(ticket.id), digest=digest, ready=True, kind=ready.REHEARSED,
        code_commit=reach.code_commit, context_commit=reach.context_commit, plan=rendered,
        steps=tuple(s.as_dict() for s in checked.steps), touches=tuple(verdict.touches),
        instruction=spoken, notes=tuple(n.as_dict() for n in checked.notes)))
    _pf_emit(events, inp.project, inp.issue, "note",
             f"verdict: FIT and VERIFIED — {len(checked.steps)} criteria planned, "
             f"{sum(checked.checked.values())} citations and checks verified"
             + (f", {len(checked.notes)} detail(s) left to the builder" if checked.notes else ""),
             verdict="fit")
    # THE PLAN LEAVES THE RECORD ONLY AT A GATE (`ready.handed`): in shadow it is measured, and
    # the run is the run it would have been
    return verdict.model_copy(update={"plan": ready.handed(project, rendered),
                                      "kind": ready.REHEARSED})


def _other_repositories(project, here: str) -> tuple[str, ...]:
    """The repositories the product declares besides `here`, which the rehearsal is told of
    (#1609); `()` from a board that cannot take one for a card. NEVER RAISES."""
    from beeverforge.adapters.tracker.registry import holds_the_repository
    from beeverforge.product.config import repo_match
    from beeverforge.product.sources import declared_by

    try:
        if not holds_the_repository(project):
            return ()
        return tuple(r for _, r in declared_by(project).sources if not repo_match(r, here))
    except Exception as exc:  # noqa: BLE001 — unread: the prompt is as it was
        activity.logger.info("the other repositories of %s's product could not be read (%s)",
                             project.name, str(exc)[:160])
        return ()


def _the_products(project, repo: str) -> str:
    """The product's own spelling of the repository `repo` names, when a card given it would run
    there from this board: the project's own, one the product declares as it is written, or the
    only one it declares under that name. `""` otherwise: a card is never given a spelling the
    product did not write, and a board that keeps every card in one place runs none of them."""
    from beeverforge.adapters.tracker.registry import holds_the_repository
    from beeverforge.product.config import MATCH_EXACT, repo_match
    from beeverforge.product.sources import declared_by
    from beeverforge.runtime import card_repo

    if not holds_the_repository(project):
        return ""
    if card_repo._is_default_repo(project, repo):
        return card_repo.coordinate(card_repo._default_repo(project))
    declared = declared_by(project).sources
    named = ([spelled for one, spelled in declared if repo_match(repo, one) == MATCH_EXACT]
             or [spelled for one, spelled in declared if repo_match(repo, one)])
    return named[0] if len(named) == 1 else ""


def _a_wait_it_was_held_for_is_delivered(had, reach) -> bool:
    """Whether a not-ready verdict held its card, among other things, for ANOTHER CARD'S DELIVERY
    that the board now shows delivered (`contract.delivered`): the verdict is stale, whatever else
    it said, and the card is judged again. NEVER RAISES: a record nobody can read is no reason to
    judge again."""
    from beeverforge.contracts import refinement
    from beeverforge.product import contract

    try:
        waited = [m for m in (contract.Missing.from_dict(x) for x in had.missing or ())
                  if m is not None and m.cause == refinement.WAIT and m.card]
        return any(contract.delivered(reach, m.card) for m in waited)
    except Exception as exc:  # noqa: BLE001 — see the docstring; said in the log
        _log.info("BEEVERFORGE_READY_WAIT_NOT_READ (%s)", str(exc)[:160])
        return False


def _read_again(project, tracker, issue: str, ticket, digest: str, said: list):
    """`(the card, its digest, what people said on it)` AS THE CARD READS NOW — after the start
    check wrote on it through its door: what it delivers, what it waits for, each criterion's
    kind. THE DOOR'S VERDICT IS FOR THE CARD ITS RUN WILL READ: the plan is verified against these
    criteria, and the verdict is recorded with this digest, which is what the job's own pre-flight
    compares (`ready.in_the_job`) — and with what its run is handed of what people said NOW, read
    through the function the run reads it through (`_said_since`): whatever that answers once the
    card carries the platform's own writes, the door and the run read one answer, and the next
    door finds its verdict instead of paying for a second rehearsal.

    THE PLATFORM'S WRITES LEAVE EVERY CRITERION'S TEXT AS IT WAS. A card whose criteria read
    differently now was changed by somebody while it was being checked: what was judged stands,
    recorded for the text that was judged — its job then finds a card that changed since its
    door, ends without a pass, and the next door judges the new text. The same for a card that
    cannot be read again."""
    from beeverforge.runtime import endings

    def texts(card) -> list[str]:
        return [" ".join(str(getattr(c, "text", "") or "").split())
                for c in getattr(card, "acceptance_criteria", None) or []]

    try:
        again = tracker.get_ticket(issue)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.info("%s could not be read again after the start check wrote on it (%s): "
                             "its verdict is for the text that was judged", issue, str(exc)[:120])
        return ticket, digest, said
    if texts(again) != texts(ticket):
        logs.announce(activity.logger, f"BEEVERFORGE_CARD_CHANGED_UNDER_THE_DOOR {issue} — its "
                                       f"criteria read differently than when it was checked: the "
                                       f"verdict is for the text that was judged, and the next "
                                       f"door judges the new one", logging.WARNING)
        return ticket, digest, said
    return again, endings.digest(again), _said_since(project, issue, tracker)


def _not_ready_before_the_lane(project, tracker, ticket, missing: list, reach, digest: str, *,
                               kind: str, lang: str, events=None, touches=(),
                               holds: bool = True, spoken: str = "",
                               notes=()) -> PreflightVerdict:
    """A card the contract or the rehearsal found not ready: the verdict recorded with its digest
    and the commits it was validated against (`ready.record`), counted once per card and text
    (`ready.held`), and the card ROUTED BY CAUSE (`_route_not_ready`). It never takes the lane.

    `spoken` is what people had said on the card since its last ending when it was judged
    (`ready.spoken`): the verdict is recorded with it, and is not reused once somebody says more.
    A REFUSAL THAT HOLDS MAY ITSELF BE AN ENDING (the card's content goes back to the backlog
    awaiting refinement): what was said before it is then no longer what the next run is handed,
    so the verdict is recorded AFTER the routing, with what the next run would be handed NOW —
    the next door reads it, and pays for no second answer to the same card.

    `holds=False` — THE DOOR STANDS IN SHADOW: the same verdict is recorded, marked as one that
    held nothing; NOTHING IS SAID ON THE CARD AND NOTHING IS ROUTED; and the answer is `fit`,
    carrying what the door would have said (`would_have_held`). The card starts, and what then
    happens to it is counted against the verdict (`ready.delivered`, `ready.escaped`).

    `notes` are the details the rehearsal left to the builder (`rehearsal.Note`): kept with the
    verdict, whatever else holds the card, so a person reading why it was held also reads what was
    NOT a reason to hold it."""
    from beeverforge.product import contract
    from beeverforge.runtime import ready

    said = contract.sentence(missing, lang)
    cause = contract.cause_of(missing)

    def recorded(instruction: str) -> None:
        ready.record(project, ready.Verdict(
            card=str(ticket.id), digest=digest, ready=False, kind=kind,
            code_commit=reach.code_commit, context_commit=reach.context_commit,
            missing=tuple(m.as_dict() for m in missing), cause=cause, said=said,
            touches=tuple(touches), shadow=not holds, instruction=instruction,
            notes=tuple(n.as_dict() for n in notes or ())))

    ready.held(project, str(ticket.id), digest=digest, cause=cause,
               kinds=[m.kind for m in missing], shadow=not holds)
    if not holds:
        recorded(spoken)
        if events is not None:
            _pf_emit(events, project.name, str(ticket.id).lstrip("#"), "note",
                     f"in shadow: it would be held ({cause}) — {said[:300]} — and it starts",
                     verdict="fit")
        return PreflightVerdict(verdict="fit", reasons=said, kind=kind, cause=cause,
                                touches=list(touches), missing=[m.as_dict() for m in missing],
                                would_have_held=said or "not ready")
    if events is not None:
        _pf_emit(events, project.name, str(ticket.id).lstrip("#"), "note",
                 f"not ready to start ({cause}) — {said[:300]}", verdict="not_ready")
    _route_not_ready(project, tracker, ticket, missing, said, lang, reach.commits)
    recorded(ready.spoken(_said_since(project, str(ticket.id), tracker)))
    return PreflightVerdict(verdict="waits" if cause == "wait" else "not_ready", reasons=said,
                            kind=kind, cause=cause, missing=[m.as_dict() for m in missing])


def _split_by_hand(project, issue: str, children: list, why: str) -> str:
    """A CARD JUDGED TOO LARGE THAT THE FACTORY COULD NOT SPLIT ITSELF IS ITS PRODUCT OWNER'S TO
    SPLIT BY HAND: recorded as not ready for this text and these commits — the same card is not
    judged, and no model asked, again — and routed as the card's content
    (`_not_ready_before_the_lane`), naming the cards it would have become and why the split
    could not be made. Returns the sentence. Raises what reading the card raises: its caller
    says so and starts nothing."""
    from types import SimpleNamespace

    from beeverforge.product import contract
    from beeverforge.runtime import endings, ready

    tracker = _tracker_for(project)
    ticket = tracker.get_ticket(str(issue).lstrip("#"))
    commits = ready.commits_now(project, ticket) or {}
    titles = "; ".join(str(c.get("title", "?"))[:120] for c in children[:8] if isinstance(c, dict))
    lang = str(getattr(project, "language", "") or "")
    missing = [contract.needs_of_its_product_owner(contract.TOO_LARGE, lang, titles=titles,
                                                   why=why[:160])]
    reach = SimpleNamespace(code_commit=str(commits.get("code") or ""),
                            context_commit=str(commits.get("context") or ""), commits=commits)
    out = _not_ready_before_the_lane(project, tracker, ticket, missing, reach,
                                     endings.digest(ticket), kind=ready.REHEARSED, lang=lang)
    return str(out.reasons or "")


def _route_not_ready(project, tracker, ticket, missing: list, said: str, lang: str,
                     commits: dict) -> str:
    """A CARD THAT IS NOT READY IS ROUTED BY ITS CAUSE (ready-before-the-lane §3) — never parked:

      * THE CARD'S CONTENT: back to the backlog awaiting refinement with the product owner through
        the refinement routing (`endings.route`), the missing items said whole, with a PROPOSED
        WORDING of the correction when one can be drafted, and the commits it was validated
        against — so a refusal fixed elsewhere lifts by itself when they move;
      * A CAPABILITY THIS DEPLOYMENT LACKS: the operators are told, and the requester is told
        plainly that the factory cannot do this yet (`endings.route`'s operators' branch); the
        card goes back to the backlog, where it holds no queue;
      * A TRUE WAIT: a decision about what the card waits for, written on the card
        (`_decide_the_waits`); the pickup then holds it on its prerequisite.

    Returns what was done, in a few words. NEVER RAISES."""
    from beeverforge.contracts import refinement
    from beeverforge.product import contract
    from beeverforge.runtime import endings, ready

    cause = contract.cause_of(missing)
    try:
        # MATERIAL A PERSON PASTED IN THE THREAD IS FILED AND CITED, NEVER LEFT THERE (§2): when
        # what the card lacks is material its requester can supply and they pasted it on the card,
        # it becomes a document of the product, cited on the card — the card changed, and its next
        # door checks it again with the material in the builder's reach
        material = {contract.REQUESTER, contract.REQUIREMENT_AUTHOR}
        if cause == refinement.CARD_CONTENT and any(m.who in material for m in missing):
            filed = ready.file_what_was_pasted(project, tracker, ticket)
            if filed:
                return "filed: " + ", ".join(filed)
        if cause == refinement.WAIT:
            waited = [m for m in missing if m.cause == refinement.WAIT and m.card]
            cards = list(dict.fromkeys(m.card for m in waited))
            because = waited[0].needed if waited else said
            # WHERE NO DECISION WILL BE WRITTEN (no card named, or the card's own is already
            # there), nothing else tells the person why it is held. Said once per reason
            from beeverforge.runtime import waits

            if not cards or waits.decided(ticket):
                _say_on_the_card(project, tracker, ticket.id, said)
            if cards:
                _decide_the_waits(project, tracker, ticket, [(c, because) for c in cards], cards,
                                  because, lang=lang)
            return "waits"
        telling = (endings.Telling(
            operators=lambda sentence: ready.tell_the_operators(project, str(ticket.id),
                                                                sentence),
            comment=_queued(project, tracker).comment)
            if cause == refinement.PLATFORM_CAPABILITY else None)
        done = endings.route(
            project, ticket.id, cause=cause or refinement.CARD_CONTENT, reason=said,
            found_by=endings.START_CHECK, tracker=tracker,
            event_id=_this_activitys_event("refused"), box_said=False,
            asking=_asking(project, tracker),
            proposed=contract.proposed_wording(missing, ticket, lang), commits=commits,
            telling=telling)
    except Exception as exc:  # noqa: BLE001 — the card is not started whatever the routing did
        activity.logger.warning("BEEVERFORGE_NOT_READY_UNROUTED %s %s — %s (%s); it is not "
                                "started", project.name, ticket.id, said[:160], str(exc)[:160])
        return "not routed"
    if done.awaiting or cause == refinement.PLATFORM_CAPABILITY:
        return done.asked
    activity.logger.warning("BEEVERFORGE_NOT_READY_STAYED: the card's door did not take %s %s "
                            "back to the backlog (%s) — the reason is commented and the card "
                            "stays", project.name, ticket.id,
                            str(getattr(done.moved, "refused", "")
                                or "it could not be moved")[:120])
    from beeverforge.techlead import voice as tl_voice

    _say_on_the_card(project, tracker, ticket.id,
                     tl_voice.say(tl_voice.NARRATION, "preflight.not-ready", lang, why=said))
    return done.asked


#: HOW MANY TIMES THE TECH LEAD'S JUDGEMENT MAY FAIL TO DECIDE WHAT A CARD WAITS FOR before a person
#: is asked (#1025). Each try is a poll that found the card in its queue: neither started nor
#: returned, said once on the card. A path that never sizes the card asks at once.
JUDGE_TRIES = 3
#: Why the sizer does not run for a card at all, so its judgement is never tried again for it.
_NEVER_JUDGED = frozenset({"disabled", "e2e ticket", "adapter has no sizer"})
#: The tries so far, per `(project, card)`, in this process. A BoundedDict: an evicted entry, or a
#: worker that restarted, counts the tries again from one — the person is asked a few polls later,
#: never not at all, and the card says each time that it waits for the decision.
_JUDGE_TRIES: BoundedDict[tuple[str, str], int] = BoundedDict(4096)


def _addressed(card, ref):
    """`card` under the reference it was asked by. A board of several repositories asks for
    `acme/web#4`, and a tracker may answer it with the id `#4`: written to under that id, the
    decision would land on the default repository's card of the same number."""
    if "/" in str(ref) and "/" not in str(card.id):
        return card.model_copy(update={"id": str(ref)})
    return card


def _named_and_undecided(project, ticket) -> list[tuple[str, str]]:
    """`(ref, the sentence naming it)` for every card `ticket`'s text names, when nobody decided
    what it waits for — less the ones it waits for already."""
    from beeverforge.runtime import waits
    from beeverforge.runtime.card_repo import _ref_repo

    if ticket is None or waits.decided(ticket):
        return []
    repo, _bare = _ref_repo(project, ticket.id)
    # A CARD IT WAITS FOR ALREADY is no question: an undecided card carries some beside the words
    # its writer could not say as a card (`waits.unread_of`)
    certain = {ref_label(w).lower() for w in waits.waits_of(ticket)}
    # a bare number is a card of the card's OWN repository
    named = [(f"{repo}{ref}" if "/" in str(ticket.id) and ref.startswith("#") else ref, sentence)
             for ref, sentence in waits.named_in(ticket, repo=repo)]
    return [(ref, sentence) for ref, sentence in named if ref_label(ref).lower() not in certain]


def _waits_not_looked_up(project, ticket) -> list[str]:
    """The cards `ticket`'s text names past the `_REFS_LOOKED_UP` that are looked up (#1298). Left
    out in silence, the ninth was never asked about and the card could start before it: the Tech
    Lead is told of them in the same call, and says one this card needs first as missing."""
    more = [ref for ref, _sentence in _named_and_undecided(project, ticket)[_REFS_LOOKED_UP:]]
    if more:
        activity.logger.warning("BEEVERFORGE_WAITS_NAMED_NOT_LOOKED_UP %s names %d cards and %d "
                                "are looked up; the Tech Lead is told of the rest: %s", ticket.id,
                                len(more) + _REFS_LOOKED_UP, _REFS_LOOKED_UP,
                                ", ".join(more)[:200])
    return more


def _not_looked_up_needs(plan, more: list[str], reach) -> list[tuple[str, str]]:
    """The not-looked-up cards the Tech Lead named as this card's missing dependency, each with
    what it needs — a card the board already shows delivered is not one (#1298). `_do_preflight`
    folds them into the waits decision, so they hold the card before its lane in either mode."""
    from beeverforge.contracts import refinement
    from beeverforge.product import contract
    from beeverforge.product.readiness import ref_key

    if not more:
        return []
    allowed = {ref_key(ref): ref for ref in more}
    found: dict[str, str] = {}
    for item in plan.missing:
        if item.cause != refinement.WAIT or not item.card:
            continue
        key = ref_key(item.card)
        ref = allowed.get(key)
        if ref is None or key in found or contract.delivered(reach, item.card):
            continue
        found[key] = item.needed
    return [(allowed[key], why) for key, why in found.items()]


def _waits_to_judge(project, tracker, ticket) -> list[tuple[str, str]]:
    """`(ref, the sentence naming it)` for the cards OPEN on this board that `ticket`'s text names,
    when nobody decided what it waits for (#1025) — `[]` when it is decided or names none open.

    A card closed, unknown to the board or of another repository needs no decision; one that could
    not be read just now (a rate limit) is asked about, since what the judge decides about a card
    already delivered holds nothing. At most `_REFS_LOOKED_UP` cards are looked up."""
    out: list[tuple[str, str]] = []
    for ref, sentence in _named_and_undecided(project, ticket)[:_REFS_LOOKED_UP]:
        try:
            named = tracker.get_ticket(ref)
        except Exception as exc:  # noqa: BLE001 — see the docstring
            if _not_found(exc):
                activity.logger.info("BEEVERFORGE_WAITS_NAMED_NOT_ON_THE_BOARD %s names %s, "
                                     "which this board does not hold: no decision is needed",
                                     ticket.id, ref)
                continue
            activity.logger.info("BEEVERFORGE_WAITS_NAMED_UNREAD %s names %s, which could not be "
                                 "read just now (%s): the Tech Lead is asked about it", ticket.id,
                                 ref, str(exc)[:120])
            out.append((ref, sentence))
            continue
        if str(getattr(named, "state", None) or "open").lower() == "closed":
            continue
        # NOR ONE THAT WAITS FOR THIS CARD, down any chain: this card cannot wait for it, and an
        # answer that said so would close a circle (`runtime/circles.py`)
        if _waits_for_this_one(project, tracker, ticket, ref):
            activity.logger.info("BEEVERFORGE_WAITS_NAMED_WAITS_FOR_IT %s names %s, which waits "
                                 "for it: no decision is needed", ticket.id, ref)
            continue
        out.append((ref, sentence))
    return out


def _waits_for_this_one(project, tracker, ticket, ref: str) -> bool:
    """Whether the card `ref` waits for `ticket`, directly or down a chain. A chain that could not
    be read whole is not known to: the question is asked, and an answer that closes a circle is
    held, with the circle said, at the pickup and at the start."""
    from beeverforge.runtime import circles

    key_of = circles.keys_of(project)
    graph, _shown, _unknown = circles.followed(ref, tracker.get_ticket, key_of=key_of,
                                                gone=_not_found)
    return key_of(ticket.id) in graph


def _words_to_settle(project, tracker, ticket):
    """What `ticket` waits for in words that name no card, and who says which card they mean
    (`waits.Unread`) — empty for a card whose every wait is a card, which is asked nothing and
    costs no read. The cards they can mean are read from the board the product reads; a person's
    own decision needs none, because that person is asked."""
    from beeverforge.product.board import read_board
    from beeverforge.runtime import waits

    entries = waits.unread_of(ticket)
    if not entries:
        return waits.Unread()
    beside = tuple(waits.waits_of(ticket))
    if waits.by_a_person(ticket):
        return waits.Unread(tuple(entries), theirs=True, who=ticket.waits_decided.by, beside=beside)
    tickets, why = read_board(project, limit=0, tracker=tracker)
    if why:
        # COULD NOT LOOK IS NOT "NO CARD": the card is not started, and is tried again
        activity.logger.warning("BEEVERFORGE_WAITS_BOARD_UNREAD %s %s waits for words that name "
                                "no card, and the board could not be read for the ones they can "
                                "mean (%s); it is not started, and is tried again at the next poll",
                                project.name, ticket.id, str(why)[:160])
        return waits.Unread(tuple(entries), beside=beside, board=str(why)[:160])
    found = waits.can_mean(ticket, tickets)
    if found.more:
        activity.logger.warning("BEEVERFORGE_WAITS_CARDS_CUT %s %s — %d cards its words can mean "
                                "are not shown to the Tech Lead, past the first %d", project.name,
                                ticket.id, found.more, len(found.cards))
    return found


def _say_how_it_ends(project, tracker, issue: str, manifest) -> list[str] | None:
    """EACH CRITERION'S PROOF, WRITTEN ON THE CARD BEFORE IT RUNS, AND HOW IT WILL END, SAID
    (proof at the source): the proofs nobody named, decided and written through the card's door
    with one comment that says each and how the card ends (`criterion_kinds.written_on_the_card`)
    — and, on a card whose every criterion already named its proof, that line said once on it. A
    person learns at the start, never at the end, that they will be asked.

    `None` (H, #1294): there was something to write and the door could not write it, EVEN ON A
    SECOND TRY — a card with no plan at all must not be read as one that needed none. The caller
    does not start it. Otherwise NEVER RAISES."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product import criterion_kinds
    from beeverforge.product import readiness as _readiness
    from beeverforge.techlead import voice as tl_voice

    folders = _readiness.docs_folders(manifest)
    written = criterion_kinds.written_on_the_card(project, issue, tracker=tracker,
                                                  folders=folders, manifest=manifest)
    if written is None:   # written again, once, before the card is told it cannot start
        written = criterion_kinds.written_on_the_card(project, issue, tracker=tracker,
                                                       folders=folders, manifest=manifest)
    if written is None:
        return None
    criterion_kinds.WHY_NOT.pop((project.name, canonical_ref(issue)), None)
    if criterion_kinds.HELD.pop((project.name, canonical_ref(issue)), None):
        # IT WAS HELD FOR ITS PLAN, and the note saying so must not stand as still true
        _say_on_the_card(project, tracker, issue, tl_voice.say(
            tl_voice.NARRATION, "preflight.unwritten-gone", getattr(project, "language", None)))
    if written:
        return written
    try:
        ends = criterion_kinds.how_it_ends(project, tracker.get_ticket(issue), manifest, folders)
    except Exception as exc:  # noqa: BLE001 — the card runs; the line is said next time
        activity.logger.warning("BEEVERFORGE_HOW_IT_ENDS_UNSAID %s %s — the card could not be "
                                "read (%s)", project.name, issue, str(exc)[:160])
        return []
    if ends:
        _say_on_the_card(project, tracker, issue, tl_voice.say(
            tl_voice.NARRATION, "proofs.ends", getattr(project, "language", None), ends=ends))
    return []


def _say_what_it_delivers(project, tracker, ticket, *, lang: str) -> str:
    """WHAT `ticket` DELIVERS, decided from the card before it starts (T7, `delivery.delivery_of`)
    and, for a card that delivers documents into the product's context repository, WRITTEN ON IT:
    `delivers:` in its front matter, through its door, with one comment that says where they go and
    that no pull request, merge or deploy follows. Returns the kind.

    Nothing is written on a card that says it already, nor on one that delivers code — which is
    every card of a project with no context repository, or whose product keeps no design records
    there: the card stays the body it always was. A door that refuses, or a body that cannot be
    written, is said in the log and the comment is said on the card; the run decides again by the
    same rule, so the card is delivered where this said."""
    from beeverforge.contracts.ticket import TECH_LEAD
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.authoring import with_delivers
    from beeverforge.product.delivery import delivery_of
    from beeverforge.runtime import product_material
    from beeverforge.techlead import voice as tl_voice

    said = str(getattr(ticket, "delivers", "") or "")
    docs = product_material.docs_repo_of(project)
    if said or not docs:
        return said
    decided = delivery_of(ticket, context=True,
                          records_dir=product_material.records_dir_of(project))
    if not decided.files_documents:
        return decided.kind
    comment = tl_voice.say(tl_voice.NARRATION, f"delivers.{decided.kind}", lang, repo=docs,
                           folder=decided.records_dir or "docs")
    written = False
    try:
        body = with_delivers(getattr(ticket, "raw", "") or "", decided.kind)
    except ValueError as exc:
        activity.logger.warning("BEEVERFORGE_DELIVERS_UNWRITTEN %s %s — what the card delivers "
                                "cannot be written on it (%s); it is said on the card instead",
                                project.name, ticket.id, exc)
        body = None
    if body is not None:
        def act():
            try:
                from beeverforge.product import card_text

                card_text.write(tracker, ticket.id, getattr(ticket, "raw", "") or "", body)
            except Exception as exc:  # noqa: BLE001 — said below, and the card says it
                activity.logger.warning("BEEVERFORGE_DELIVERS_UNWRITTEN %s %s — the card's body "
                                        "could not be written (%s); it is said on the card",
                                        project.name, ticket.id, str(exc)[:160])
                return "unwritten"
            return None

        moved = transition(project, ticket.id, CardEvent.EDITED, by=TECH_LEAD,
                           facts={"note": comment}, tracker=tracker, act=act,
                           event_id=_this_activitys_event("delivers_decided"))
        written = not moved.refused and moved.answer is None
        if moved.refused:
            activity.logger.warning("BEEVERFORGE_DELIVERS_UNWRITTEN %s %s — the card's door "
                                    "refused it (%s); it is said on the card", project.name,
                                    ticket.id, moved.refused[:160])
    if not written:
        _say_on_the_card(project, tracker, ticket.id, comment)
    activity.logger.info("BEEVERFORGE_DELIVERS_DECIDED %s %s delivers %s into %s — %s",
                         project.name, ticket.id, decided.kind, docs, decided.why)
    return decided.kind


def _left_in_the_backlog(project, tracker, ref) -> bool:
    """Whether the board shows the card `ref` in the backlog, where no pickup looks. A board that
    cannot say is not a card in the backlog."""
    from beeverforge.adapters.board.base import stage_key
    from beeverforge.contracts.refs import board_key

    try:
        board = _board_beside(project, tracker)
        where = board.columns() or {}
        return stage_key(board, where.get(board_key(where, ref), "")) == "backlog"
    except Exception as exc:  # noqa: BLE001 — the sentence is then the queued card's
        activity.logger.info("where %s is on the board could not be read (%s)", ref,
                             str(exc)[:160])
        return False


def _decide_the_waits(project, tracker, ticket, asked: list[tuple[str, str]],
                      waits_for: list[str], because: str, *, lang: str, words=None,
                      settled: list[str] | tuple[str, ...] = ()) -> str:
    """Write the Tech Lead's decision about what `ticket` waits for — `waits_for` of the `asked`
    cards, relying on `because` — on the card, through its door, with ONE comment that says what
    was decided, the sentence, and how a person changes it (#1025). Returns the comment when the
    card now waits for a card not delivered (every card asked about is open), else `""`.

    A DOOR THAT REFUSES, OR A BODY THAT CANNOT BE WRITTEN, is said in the log and the decision is
    said on the card once: this run follows it, and the next start of the card asks again.

    THE CARD IS READ AGAIN RIGHT BEFORE IT IS WRITTEN: the judgement took a model call, and a
    person may have decided, or edited the card, meanwhile. A decision already there is
    followed and never overwritten, and what is written is the body the board holds now.

    `settled` are the cards the Tech Lead says the card's `words` mean (`waits.Unread`): written
    with the cards it waits for already, which the judgement was not asked about. Only the words it
    read are settled: a card whose words changed meanwhile is left as it reads, and not started."""
    from beeverforge.contracts.ticket import TECH_LEAD, WaitsDecision
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.authoring import with_depends_on
    from beeverforge.runtime import waits

    unread = ""
    try:
        ticket = _addressed(tracker.get_ticket(ticket.id), ticket.id)
    except Exception as exc:  # noqa: BLE001 — never written over a body nobody read
        unread = str(exc)[:160] or type(exc).__name__
    left = [] if unread else waits.unread_of(ticket)
    as_read = list(words.entries) if words else []
    still_to_settle = bool(words) and left == as_read and not waits.by_a_person(ticket)
    if not unread and (left != as_read or waits.decided(ticket)) and not still_to_settle:
        theirs = waits.waits_of(ticket)
        activity.logger.info("BEEVERFORGE_WAITS_DECIDED_MEANWHILE %s %s was decided while the "
                             "Tech Lead judged it: that decision is followed", project.name,
                             ticket.id)
        if not theirs and left:
            return waits.cause_of(ticket, language=lang)["said"]
        return (waits.said_waits(theirs, decision=ticket.waits_decided, card=ticket.id,
                                 language=lang, unread=left,
                                 queued=not _left_in_the_backlog(project, tracker, ticket.id))
                if theirs else "")
    if words:
        joined = " / ".join(dict.fromkeys([*words.entries, *([because] if because else [])]))
        because = line_of(joined, waits.SENTENCE_LIMIT, "this reason")
    decision = WaitsDecision(by=TECH_LEAD, at=_decided_now(), because=because)
    # WHAT HOLDS THE CARD NOW: every card asked about is open; what the words mean may be delivered
    delivered = {c.ref for c in words.cards if not c.open} if words else set()
    open_now = list(dict.fromkeys([*waits_for, *(c for c in settled if c not in delivered)]))
    certain = waits.waits_of(ticket)
    said = partial(waits.said_waits, decision=decision, card=ticket.id, language=lang,
                   queued=not _left_in_the_backlog(project, tracker, ticket.id))
    comment = (said(open_now) if open_now else
               waits.said_delivered(list(settled), decision=decision, card=ticket.id,
                                    language=lang) if settled else
               said(certain) if certain else
               waits.said_no_wait(asked, decision=decision, card=ticket.id, language=lang))
    have = {ref_label(c).lower() for c in certain}
    waits_for = [*certain, *(c for c in dict.fromkeys([*waits_for, *settled])
                             if ref_label(c).lower() not in have)]
    written = False
    try:
        if unread:
            raise ValueError(f"the card could not be read again: {unread}")
        body = with_depends_on(getattr(ticket, "raw", "") or "", waits_for, by=TECH_LEAD,
                               at=decision.at, because=because)
    except ValueError as exc:
        activity.logger.warning("BEEVERFORGE_WAITS_UNWRITTEN %s %s — the decision cannot be "
                                "written on the card (%s); it is said on the card instead",
                                project.name, ticket.id, exc)
        body = None
    if body is not None:
        def act():
            try:
                from beeverforge.product import card_text

                card_text.write(tracker, ticket.id, getattr(ticket, "raw", "") or "", body)
            except Exception as exc:  # noqa: BLE001 — said below, and the card says the decision
                activity.logger.warning("BEEVERFORGE_WAITS_UNWRITTEN %s %s — the card's body could "
                                        "not be written (%s); the decision is said on the card",
                                        project.name, ticket.id, str(exc)[:160])
                return "unwritten"
            return None

        moved = transition(project, ticket.id, CardEvent.EDITED, by=TECH_LEAD,
                           facts={"note": comment}, act=act, tracker=tracker,
                           event_id=_this_activitys_event("waits_decided"))
        written = not moved.refused and moved.answer is None
        if moved.refused:
            activity.logger.warning("BEEVERFORGE_WAITS_UNWRITTEN %s %s — the card's door refused "
                                    "the decision (%s); it is said on the card", project.name,
                                    ticket.id, moved.refused[:160])
    if not written:
        _say_on_the_card(project, tracker, ticket.id, comment)
    activity.logger.info("BEEVERFORGE_WAITS_DECIDED %s %s waits for %s — the Tech Lead's "
                         "decision, from: %s", project.name, ticket.id,
                         ", ".join(waits_for) or "no other card", because[:160])
    return comment if open_now else ""


def _the_judge_could_not_run(project, tracker, ticket, asked: list[tuple[str, str]], why: str,
                             *, lang: str, never: bool, words=None) -> PreflightVerdict:
    """The card names open cards and nobody decided whether it waits for them, and the Tech Lead's
    judgement could not run (#1025): the card is NEITHER STARTED NOR RETURNED. It stays in its
    queue and is tried again at the next poll, said once on the card; after `JUDGE_TRIES` — at once
    when nothing will ever size it (`never`) — a person is asked through the question loop, and
    when the loop reaches nobody the card goes to a person with the question on it. Never a
    silent hold.

    `words` are its waits that name no card (`waits.Unread`), held and asked about the same way: the
    question quotes them. A PERSON'S OWN WORDS ARE ASKED OF THAT PERSON, at once and nobody else
    first: the decision is theirs, and stays on the card as it is until they say."""
    from beeverforge.knowledge.ask import WAITS
    from beeverforge.runtime import waits
    from beeverforge.runtime.card_repo import _ref_repo

    key = (project.name, str(ticket.id).lstrip("#"))
    tries = _JUDGE_TRIES.get(key, 0) + 1
    activity.logger.warning("BEEVERFORGE_WAITS_UNDECIDED %s %s names %s and nobody decided whether "
                            "it waits for them; the Tech Lead could not judge it (%s) — try %d of "
                            "%d", project.name, ticket.id, ", ".join(
                                [*(r for r, _ in asked),
                                 *(f"“{e[:80]}”" for e in (words.entries if words else ()))]),
                            why[:160], tries, JUDGE_TRIES)
    if not never and tries < JUDGE_TRIES:
        _JUDGE_TRIES[key] = tries
        said = " ".join([*([waits.said_undecided(asked, language=lang)] if asked else []),
                         *([waits.said_unsettled(words, language=lang)] if words else [])])
        _say_on_the_card(project, tracker, ticket.id, said)
        return PreflightVerdict(verdict="undecided", reasons=said)
    _JUDGE_TRIES.pop(key, None)
    question = " ".join([
        *([waits.asked_of_a_person(asked, card=ticket.id, language=lang)] if asked else []),
        *([waits.which_card(words, card=ticket.id, language=lang)] if words else [])])
    repo, _bare = _ref_repo(project, ticket.id)
    # NO NEEDS ACTION BEFORE A JOB EXISTS (ready-before-the-lane): the question is a question about
    # a card in the backlog — the product role first, then the person in a needs-action
    # conversation — and the card goes back to the backlog with it, never parked
    if words and words.theirs:
        from beeverforge.runtime.temporal import asks

        put = asks.ask_in_the_backlog(project, tracker, ticket, [question], trigger=WAITS,
                                      lang=lang, now=_now_iso,
                                      comment=_queued(project, tracker).comment,
                                      asked_of=(words.who,) if words.who else ())
    else:
        put = _ask_the_record_first(project, tracker, ticket, [question], trigger=WAITS, lang=lang,
                                    repo=repo, park=False)
    if not put.took_the_card:
        activity.logger.warning("BEEVERFORGE_WAITS_ASKED_ON_THE_CARD %s %s — the question loop "
                                "reached nobody (%s); the card goes back to the backlog with the "
                                "question on it, for the product owner", project.name, ticket.id,
                                (put.degraded or put.note)[:160])
    _return_unready(project, tracker, ticket, question, lang, ask=False)
    if put.took_the_card:
        return PreflightVerdict(verdict="asked", reasons=put.note, questions=[question])
    return PreflightVerdict(verdict="not_ready", reasons=question)


def _ask_the_record_first(project, tracker, ticket, questions: list[str], *, trigger: str,
                          lang: str, repo: str = "", once: bool = False, park: bool = True):
    """The Tech Lead's questions about `ticket`, to the product role first and to the requester only
    where the record cannot settle them (flow v2 S4, ADR-0048 as amended). On by default: it does
    not read `okf_gate` or `preflight.gather`. Never raises — `Asked.took_the_card` says whether the
    card is settled and requeued or waiting on a person; otherwise the caller does what it did
    before, and the reason is in `Asked.degraded` and the log."""
    from beeverforge.credentials import bot_identity
    from beeverforge.runtime.temporal import asks

    try:
        return asks.ask_first(project, tracker, ticket, questions, trigger=trigger, lang=lang,
                              repo=repo, comment=_queued(project, tracker).comment, now=_now_iso,
                              event_id=_this_activitys_event, poster=bot_identity().login or "",
                              once=once, park=park, **({} if park else {"group": "gate"}))
    except Exception as exc:  # noqa: BLE001 — asking informs; it never fails a job
        activity.logger.warning("BEEVERFORGE_ASK_FAILED: asking before starting %s %s failed (%s) "
                                "— the card is handled as before", project.name, ticket.id,
                                str(exc)[:160], exc_info=True)
        return asks.Asked(degraded=f"ask: {str(exc)[:160]}")


def _asking(project, tracker):
    """What `endings.route` needs to put a refinement to the product owner from an activity: the
    card's comments queued past the forge's rate limit, the clock, and this activity's own ids, so
    a retried activity asks nothing twice."""
    from beeverforge.credentials import bot_identity
    from beeverforge.runtime import endings

    return endings.Asking(comment=_queued(project, tracker).comment, now=_now_iso,
                          event_id=_this_activitys_event, poster=bot_identity().login or "")


def _return_unready(project, tracker, ticket, reason: str, lang: str, *,
                    ask: bool = True) -> None:
    """THE START CHECK WOULD NOT START THE CARD, AND THAT IS THE CARD'S, NEVER A RUN'S: it goes
    back to the BACKLOG AWAITING REFINEMENT WITH THE PRODUCT OWNER through its door, with `reason`
    on its record and in the door's one comment, and the product owner takes it to its requester
    (`endings.route`, the card's content, found by the start check). It went to Needs Action,
    which is for a run that waits on a person: no run exists here, nobody was asked, and the card
    sat in the column of the parked jobs with nothing that would ever answer it.

    `ask=False`: the caller already put its own question to the product role and the requester
    and it reached nobody — the card is recorded, and no second question is put.

    When the door refuses or fails, the reason is still commented once, and the log says the card
    stayed; the next poll does not say it again."""
    from beeverforge.contracts import refinement
    from beeverforge.runtime import endings
    from beeverforge.techlead import voice as tl_voice

    done = endings.route(
        project, ticket.id, cause=refinement.CARD_CONTENT, reason=reason,
        found_by=endings.START_CHECK, tracker=tracker,
        event_id=_this_activitys_event("refused"), box_said=False,
        asking=_asking(project, tracker) if ask else None)
    if done.awaiting:
        return
    why = str(getattr(done.moved, "refused", "") or "it could not be moved")
    activity.logger.warning("BEEVERFORGE_NOT_READY_STAYED: the card's door did not take %s %s "
                            "back to the backlog (%s) — the reason is commented and the card "
                            "stays", project.name, ticket.id, why[:120])
    # ONCE, THOUGH THE CARD STAYS IN TO-DO: every poll reads it again, and the same reason posted
    # again is a comment per poll. `_say_on_the_card` keeps the thread and the process in mind, and
    # logs a comment it could not post (`BEEVERFORGE_PICKUP_WAIT_UNSAID`).
    _say_on_the_card(project, tracker, ticket.id,
                     tl_voice.say(tl_voice.NARRATION, "preflight.not-ready", lang, why=reason))


def _clipped(text: str, limit: int) -> str:
    """`text` cut at a WORD boundary, with an ellipsis when it was cut.

    A hard slice ends mid-word and can leave an unbalanced bracket: the pilot's own split
    announcement read "…with an unaddressed 1/day quota conflict) to)." — a sentence that stops
    in the middle of a thought, with a stray `to` and a parenthesis that closes nothing. A reader
    cannot tell that from a sentence the model wrote badly.
    """
    clean = " ".join((text or "").split())
    if len(clean) <= limit:
        return clean
    # `rsplit` WITH NO SEPARATOR RETURNS THE WHOLE STRING, so a single word longer than the cap
    # comes back intact rather than empty — the `or clean[:limit]` this line used to carry was a
    # branch nothing could reach, found by a mutation that removed it and stayed green.
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:([{-")
    return f"{cut}…"


#: The most cards a SECOND split may make. A re-size past it is held for a person, never looped.
_MAX_RESIZE_CHILDREN = 3

#: The split's marker line, the LAST line of a child's body (`_child_sections`), whole, as
#: `_unmarked` leaves it.
_GENERATION = _re_module.compile(r"Split generation: (\d+)")


def _unmarked(line: str) -> str:
    """`line` without the emphasis a tracker's editor may have put around it or escaped: the
    factory writes `_Split generation: 1_`; a body saved in Jira's editor reads back with the
    emphasis as a mark (`Split generation: 1`), one saved as html on Azure Boards likewise, and a
    markdown editor may escape it (`\\_Split generation: 1\\_`) or use `*`."""
    text = line.strip().replace("\\_", "_").replace("\\*", "*")
    return text.strip("_*").strip()


def _keep_the_requester(project, parent_ref: str, child_ref: str) -> None:
    """A split's child is opened for whoever asked for its parent: the parent's requester record
    is its own too. A parent with none leaves the child with none."""
    from beeverforge import requester_record

    try:
        asked = requester_record.read(project, parent_ref)
    except requester_record.Unreadable as exc:
        activity.logger.error("BEEVERFORGE_REQUESTER_RECORD_UNREADABLE %s — %s is left with no "
                              "recorded requester: %s", parent_ref, child_ref, str(exc)[:160])
        return
    if asked is not None:
        requester_record.record_opened(project, child_ref, requester=asked.requester,
                                       conversation=asked.conversation, via=asked.via)


def _split_generation(title: str, raw: str) -> int:
    """How many splits deep a card is: 0 for a card nobody split, 1 for a child of this release,
    2 for a grandchild — and 2 (spent) for a child born BEFORE generations were written, which is
    how a resume over existing data never splits one of them again.

    READ FROM ITS OWN PLACE ONLY: the last line of the body, which the split writes after
    everything else, matched whole once the emphasis around it is taken off (`_unmarked`): Jira
    and Azure Boards read back what the factory wrote as written, and a body saved in their own
    editor comes back with the emphasis as markup. A search of the body read the sizer's words —
    a Focus of "Handle Split generation: 1 parsing" sits above the marker, and made a grandchild
    generation 1, sized again past the one re-size allowed — and a parent's marker carried in its
    sections is above it too. A body whose last line is not the marker (a person wrote below it)
    reads as a child born before generations: spent, never re-sized."""
    lines = (raw or "").rstrip().splitlines()
    found = _GENERATION.fullmatch(_unmarked(lines[-1])) if lines else None
    if found:
        return int(found.group(1))
    return 2 if _SPLIT_CHILD_MARK in (title or "") else 0


def _child_title(parent_title: str, i: int, parent_ref: str) -> str:
    """The child's issue title — DETERMINISTIC, derived ONLY from the parent, NEVER from the
    LLM's per-child text. That is what makes the split idempotent: a re-run of the sizer
    (a re-drop, a workflow retry) produces the SAME titles, so find-or-create REUSES the
    existing children instead of spawning a fresh duplicate set — the bug that littered the
    board with 30 near-identical 'Plan 92x' issues. The title also carries the parent→child
    link and marks the ticket auto-generated:
        'Plan 92 — Guest hardening'  →  'Plan 92a — Guest hardening [auto-split of #37]'
    Deliberately independent of the child COUNT (no i/N), so even a re-size that proposes a
    different number of children still matches a,b,c… by letter. The child's SPECIFIC scope
    (the LLM's objective + criteria) lives in the body, never the title."""
    import re as _re

    letters = "abcdefghijklmnopqrstuvwx"
    # Strip any prior auto-split marker off the parent text so a (defensive) re-split can't
    # stack '[auto-split of #37] [auto-split of #385]' tails — the title stays clean.
    clean = (parent_title.split(_SPLIT_CHILD_MARK, 1)[0].strip()
             if _SPLIT_CHILD_MARK in parent_title else parent_title)
    m = _re.search(r"(Plan\s+\d+)", clean, _re.IGNORECASE)
    tag = f"[auto-split of {parent_ref}]"
    if m:
        desc = clean.split(" — ", 1)[1].strip() if " — " in clean else ""
        base = f"{m.group(1)}{letters[i]}" + (f" — {desc}" if desc else "")
    else:  # no house 'Plan N' — suffix the whole parent title with the letter
        base = f"{clean.strip()} ({letters[i]})"
    return f"{base} {tag}"


def _child_body(child: dict, parent_ref: str, order: int, total: int, *,
                carried: tuple[str, list[tuple[str, str]]] = ("", []),
                limit: int = CARD_BODY_LIMIT, parent_url: str = "", title: str = "",
                front: dict | None = None, after: list[str] | None = None,
                generation: int = 1) -> str:
    # The LLM's specific framing moves to the body (the title is deterministic) so the card
    # still shows WHAT this child covers — as a Focus line, plus the full objective/criteria.
    #
    # …AND WHAT THE PARENT'S AUTHOR WROTE BESIDE THEM (#624). The child was built from the sizer's
    # output alone, and the parent is closed as not planned, so its Scope, its Context and every
    # other section a person wrote reached neither the job nor the reviewer (field run, card 79 →
    # 98: the Scope said where each ingredient grows, and no child said it). `carried` is
    # `parse.carried_sections` of the parent: it goes under `## From the parent card (#N)`, each
    # section demoted to `### ` so the parser never reads the parent's Scope as this card's own.
    # Nothing carried → the body is byte-identical to the one written before.
    #
    # BOUNDED BY THE TRACKER'S `limit`: only the carried block is cut, at a line boundary, with an
    # open code fence closed and a line that says where the rest is. The sizer's own part is never
    # cut: when it leaves no room for the header and the cut line, nothing is carried and the
    # body is the one written before this change — and if it alone exceeds the limit, the create
    # fails as it did then.
    #
    # …AND ITS FRONT MATTER (#62). `parse_ticket_body` reads `base_branch`, `belongs_to`,
    # `depends_on` and `relevant_docs` from the fence, so a child written without one ran on the
    # default branch, outside its epic, without what the parent waited for. `front` is the parent's
    # fence, written as it was (any other key too) ahead of everything; the fence is not part of
    # the budget the carried block is cut to, so it is counted out of `limit` first (never below
    # zero: a fence that fills the limit leaves the carried block no room, and it is not carried).
    # `after` is the split's own ordering — the earlier children — MERGED into the parent's
    # `depends_on`, never replacing it.
    #
    # …AND THE TECH LEAD DECIDED IT (#1025). A child is a card the Tech Lead wrote, so what it waits
    # for is written as its decision — the parent's waits and the split's order — even when that is
    # nothing, and a child of a parent with no fence gets one: it lost the split's order before,
    # and an undecided child would have been judged again at its start. `front=None` (a caller
    # that is not the split) writes no fence, as before;
    # the split passes `{}` for a parent with none.
    fence = ""
    if front is not None:
        from beeverforge.contracts.ticket import (
            DECIDED_AT,
            DECIDED_BECAUSE,
            DECIDED_BY,
            TECH_LEAD,
            WAITS_UNREAD,
        )

        front = dict(front)
        theirs = front.get("depends_on") or []
        # ONE REF WRITTEN BARE (`depends_on: '#7'`) IS ONE REF, never its characters — and a
        # person's `none` is nothing, never a card called none
        theirs = [theirs] if isinstance(theirs, str) else list(theirs)
        theirs = [t for t in theirs if str(t).strip().lower() != "none"]
        # WHAT THE PARENT WAITED FOR IN WORDS THAT NAME NO CARD IS THE CHILD'S TOO, and nobody's
        # decision: kept apart, and settled at the child's start (`waits.unread_of`)
        keys = project_keys([parent_ref])
        theirs, unread = read_entries(theirs, keys)
        kept = front.pop(WAITS_UNREAD, None) or []
        kept, still = read_entries([kept] if isinstance(kept, str) else kept, keys)
        theirs, unread = [*theirs, *kept], [*unread, *still]
        for key in ("depends_on", DECIDED_BY, DECIDED_AT, DECIDED_BECAUSE):
            front.pop(key, None)
        front["depends_on"] = list(dict.fromkeys([*theirs, *(after or [])]))
        front[DECIDED_BY] = TECH_LEAD
        front[DECIDED_AT] = _decided_now()
        if unread:
            front[WAITS_UNREAD] = unread
            front.pop(DECIDED_BY, None)
            front.pop(DECIDED_AT, None)
        fence = "---\n" + yaml_io.dump(front, default_flow_style=False, sort_keys=False) + "---\n"
        limit = max(limit - len(fence), 0)
    return fence + _child_sections(child, parent_ref, order, total, carried=carried, limit=limit,
                                   parent_url=parent_url, title=title, generation=generation)


def _decided_now() -> str:
    """Now, ISO-8601 in UTC to the second: when the Tech Lead decided what a card waits for."""
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _child_sections(child: dict, parent_ref: str, order: int, total: int, *,
                    carried: tuple[str, list[tuple[str, str]]], limit: int, parent_url: str,
                    title: str, generation: int = 1) -> str:
    from beeverforge.adapters.tracker.parse import FROM_THE_PARENT

    focus = str(child.get("title", "")).strip()
    head = f"**Focus:** {focus}\n\n" if focus else ""
    crits = ("\n".join(f"- {c}" for c in (child.get("criteria") or []))
             or "- (define before running)")
    ordering = (f"\n\n## Out of scope\n- Everything covered by the sibling sub-tickets of "
                f"{parent_ref} (this is part {order}/{total}; run in order).")
    own = (f"{head}## Objective\n{child.get('objective', '')}\n\n"
           f"## Acceptance criteria\n{crits}{ordering}")
    # THE GENERATION IS THE BODY'S LAST LINE, written by nothing but this (`_split_generation`):
    # the sizer's text and the parent's carried sections are all above it
    tail = (f"\n\n_Auto-split from {parent_ref} by the pre-flight sizer (ADR-0013)._"
            f"\n\n_Split generation: {generation}_")
    preamble, sections = carried
    block = "\n\n".join([*([preamble] if preamble.strip() else []),
                          *(f"### {heading}\n{text}" for heading, text in sections if text)])
    if not block:
        return own + tail
    lead = (f"\n\n## {FROM_THE_PARENT} ({parent_ref})\n"
            "_What the parent card said beyond its objective and acceptance criteria, carried as "
            "its author wrote it. This card delivers only its own criteria above; the rest is its "
            "sibling cards'._\n\n")
    if len(own) + len(lead) + len(block) + len(tail) <= limit:
        return own + lead + block + tail
    where = f"{parent_ref}: {parent_url}" if parent_url else parent_ref
    cut_line = (f"\n\n_The parent card's sections are cut here, to keep this card within the "
                f"tracker's limit of {limit} characters; the rest is on {where}._")
    budget = limit - len(own) - len(lead) - len(cut_line) - len(tail)
    if budget <= 0:
        # NO ROOM FOR EVEN THE HEADER AND THE CUT LINE (~360 characters): writing them pushed a
        # child main would have created over the limit — 579 characters at a limit of 222 (review
        # of 83256a1). The child is then what it was before #624, and the cut is still logged.
        activity.logger.warning(
            "BEEVERFORGE_SPLIT_CARRIED_CUT %s — kept 0 of %d characters of %s's sections: the "
            "sizer's own part leaves no room under the tracker's limit of %d characters",
            title or parent_ref, len(block), parent_ref, limit)
        return own + tail
    kept = _markdown_within(block, budget)
    activity.logger.warning(
        "BEEVERFORGE_SPLIT_CARRIED_CUT %s — kept %d of %d characters of %s's sections, to stay "
        "within the tracker's limit of %d characters; the rest is on the parent",
        title or parent_ref, len(kept), len(block), parent_ref, limit)
    return own + lead + kept + cut_line + tail


def _markdown_within(text: str, budget: int) -> str:
    """`text` cut to at most `budget` characters at a LINE boundary (a word boundary when one line
    is longer than the whole budget), with a code fence the kept part opened closed again.

    NOT `_clipped`, which collapses whitespace and would flatten the markdown into one line. A
    fence left open swallows everything after it — the cut line and the "Auto-split from" line
    would render as code — so it is closed, and lines are given back until the closed text fits.

    THE OPENER IS TRACKED, NOT THE PARITY OF FENCE LINES. Counting them left a backtick fence
    holding a `~~~` line open, and closed a four-backtick fence with three (review of 83256a1). As
    CommonMark reads it: a fence closes on a line of the opener's character, at least as long,
    with nothing after it; the closer written is the opener's own marker."""
    lines: list[str] = []
    used = 0
    for line in text.splitlines():
        cost = len(line) + (1 if lines else 0)
        if used + cost > budget:
            if not lines and budget > 0:
                head = line[:budget]
                lines.append(head.rsplit(" ", 1)[0] if " " in head else head)
            break
        lines.append(line)
        used += cost
    while lines:
        kept = "\n".join([*lines, *([opener] if (opener := _open_fence(lines)) else [])]).rstrip()
        if len(kept) <= budget:
            return kept
        lines.pop()
    return ""


def _open_fence(lines: list[str]) -> str:
    """The marker of the code fence `lines` leave open (`"````"`, `"~~~"`), or `""`."""
    opener = ""
    for line in lines:
        found = _re_module.match(r" {0,3}(`{3,}|~{3,})(.*)$", line)
        if not found:
            continue
        marker, rest = found.groups()
        if not opener:
            opener = marker
        elif marker[0] == opener[0] and len(marker) >= len(opener) and not rest.strip():
            opener = ""
    return opener


def _children_safe(tracker, parent_ref: str) -> list[str]:
    """Native child refs of `parent_ref`, defensively (a tracker may not implement linkage)."""
    fn = TRACKER.ask(tracker, "children_of")
    if not fn:
        return []
    try:
        return fn(parent_ref) or []
    except Exception as exc:  # noqa: BLE001 — a tracker may not implement linkage
        activity.logger.info("could not read the children of %s (%s) — treating it as childless",
                             parent_ref, exc)
        return []


def _link_safe(tracker, parent_ref: str, child_ref: str) -> None:
    """Best-effort native parent→child link (no-op if the tracker doesn't support it)."""
    fn = TRACKER.ask(tracker, "link_child")
    if not fn:
        return
    try:
        fn(parent_ref, child_ref)
    except Exception as exc:  # noqa: BLE001 — a link is not worth failing a split
        # The child is orphaned: it exists, but nothing connects it to what it came from, and the
        # epic that spawned it will never look complete.
        activity.logger.warning("could not link %s under %s (%s)",
                                child_ref, parent_ref, str(exc)[:120])


def _board_beside(project, tracker):
    """The board `tracker`'s cards are placed on: the tracker's own when it holds one (the GitHub
    row keeps its project board), else the project's, built once through the card door's port —
    which says so in the log when none can be built, and then a card is placed nowhere."""
    own = TRACKER.ask(tracker, "board")
    if own is not None:
        return own
    from beeverforge.lifecycle.ports import Ports

    return Ports(project, tracker=tracker).board


def _file_the_child(project, tracker, board, ref: str, *, column: str) -> bool:
    """File one split child through its door (ADR-0055, #414): `filed`, placed in `column` — TO-DO,
    in creation order, when the project sends a split's children straight to the queue (ADR-0013
    D3), the backlog otherwise — and recorded. Returns whether the placement POSITIVELY happened.

    THE BOARD'S OWN VERDICT, NEVER `set_state`'s SILENCE. A rate-limited `gh project item-edit`
    once left children column-less — invisible to the poller's exact-match TO-DO scan — while the
    parent's close comment and the announcement claimed they were queued. The door's `Place` asks
    the board and FAILS when it did not move the card, so a refused placement is a failed effect of
    a recorded transition, which the hourly round places again; the card's link is the port's own
    (`Ports._url`, asked of the tracker, never composed). A deployment with no board has nowhere to
    place a card and nothing that picks one up: that is an outcome, not a straggler, as a tracker's
    no-raise was before.

    `columns={}`: the child was written a moment ago, on no column this put it in, so no hosted
    board is read for an answer this already has — once per child, it would be the split's cost."""
    from beeverforge.lifecycle import CardEvent, transition

    # `publish=False`: the split is ONE action, and the parent's close publishes its board once
    moved = transition(project, ref, CardEvent.FILED, by="the workflow",
                       facts={"column": column}, tracker=tracker, board=board, columns={},
                       event_id=_this_activitys_event("filed"), publish=False)
    if moved.refused:
        activity.logger.warning("split child %s: its door refused the filing (%s)", ref,
                                moved.refused[:160])
        return False
    return not moved.outcome("place").startswith("failed")


def _close_split_parent(project, tracker, board, parent_ref: str, links: str, reasons: str,
                        where: str) -> None:
    """Close a split as not delivered through the same lifecycle door on every path."""
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.techlead import voice as tl_voice

    lang = str(getattr(project, "language", "") or "")
    closed = transition(
        project, parent_ref, CardEvent.CLOSED, by="the workflow", why=reasons[:300],
        facts={"delivered": False, "split_into": links,
               "note": tl_voice.say(tl_voice.NARRATION, "split.parent.closed", lang,
                                    children=links, why=reasons[:300], where=where)},
        tracker=tracker, board=board, columns={}, event_id=_this_activitys_event("closed"))
    if closed.refused or closed.outcome("close").startswith("failed"):
        raise RuntimeError(f"{parent_ref} was split into {links} and could not be closed: "
                           f"{closed.refused or closed.outcome('close')}")


def _split_refused(why: str) -> ApplicationError:
    """A split the sizer proposed that may not be carried out (#1148): NON-RETRYABLE, because the
    same proposal is refused the same way, and TYPED so the workflow parks the card with the
    sentence instead of the generic "the auto-split failed"."""
    return ApplicationError(f"the split was refused: {why}", type="SplitRefused",
                            non_retryable=True)


def _refuse_a_split(events, project_name: str, issue: str, parent_ref: str, refused: str) -> None:
    """Refuse a proposed split before anything is written, naming why, and stop the activity."""
    activity.logger.warning("BEEVERFORGE_SPLIT_REFUSED %s — %s", parent_ref, refused[:300])
    _pf_emit(events, project_name, issue, "note", f"split refused: {refused[:300]}")
    raise _split_refused(refused)


def _the_split_policy_manifest(project, issue):
    """The project's manifest for a split: read from the registry's path when that is a checkout,
    else from the worker's own synced clone (on the worker the registry path names no directory)."""
    from beeverforge.loader import load_manifest  # local: the tests' patch seam

    try:
        return load_manifest(project)
    except FileNotFoundError:
        # a placeholder path names no checkout on this worker: read the synced clone instead
        repo, _ = _ref_repo(project, issue)
        return _worker_checkout(project, repo)[1]


def _do_split(inp: SplitInput) -> str:
    """Create the children, LINK them to the parent natively, and close it. IDEMPOTENT on two
    levels: (1) DECISION — if the tracker already records native children for this parent, the
    split was already taken, so reuse them and never split twice; (2) per-child — deterministic
    titles make find-or-create reuse an existing child. Together they killed the '8 re-runs →
    30 duplicate Plan 92x issues' bug.

    Each child carries the sizer's objective and criteria for it AND the parent's other sections
    as its author wrote them, under `## From the parent card (#N)`, cut to the tracker's
    `body_limit` with a link to the parent when they do not fit (#624, `_child_body`). A child
    `find_ticket` reuses keeps the body it was born with.

    Children go straight to TO-DO in ORDER (ADR-0013 D3, owner decision — keep the flow
    autonomous). Each part after the first carries the parts before it in its `depends_on`, whether
    or not the parent had front matter, and the pickup holds a part until they are delivered — so
    92b is not picked, whatever the lane count, until 92a's pull request is merged; a part before
    it closed without delivery holds it too. `split_to_todo: false` reverts to Backlog.

    THROUGH THE CARDS' DOOR (ADR-0055, #414): each child is `filed` where the split policy puts it,
    and the parent is `closed` as split — not delivered, and not gone either: its promise stands
    until its children are delivered, so nothing is cancelled and nobody is told it will not be
    built (`table.consequences`)."""
    from beeverforge.observability.registry import journal_for

    project = ProjectRegistry().get(inp.project)
    tracker = _tracker_for(project)
    events = journal_for(None, live=True)  # live split feed → panel (same card as the sizing)
    try:
        manifest = _the_split_policy_manifest(project, inp.issue)
        to_todo = manifest.split_to_todo
        check_unmeetable = getattr(getattr(manifest, "preflight", None),
                                   "unmeetable_criteria", "on") != "off"
    except Exception as exc:  # noqa: BLE001 — config trouble → the safe default (autonomous flow)
        # THIS DEFAULT SPENDS MONEY: the children go straight to TO-DO and the poller picks them
        # up, on a project that may have asked for Backlog. Autonomy is the right default, and a
        # config read that failed is exactly when somebody should know which default was taken.
        activity.logger.warning(
            "could not read %s's split policy (%s) — sending the children straight to TO-DO",
            inp.project, str(exc)[:120])
        to_todo = True
        check_unmeetable = True
    parent_ref = f"#{inp.issue.lstrip('#')}"
    n = len(inp.children)

    # DECISION idempotency: if the parent already carries the WHOLE set of native children, this
    # ticket was already split — reuse them, don't create a second set. Existing children do not
    # prove the parent was closed: a person may have created them, or the previous close failed.
    #
    # AGAINST THE DECISION, NEVER AGAINST ZERO. "Some children exist" and "the split is done" are
    # different facts, and reading the first as the second turns any interruption mid-loop into a
    # permanently truncated split reported as success: the forge answers `#a` and `#b`, children
    # three and four are never created, the parent is never closed, and the workflow returns
    # `done`. That interruption is now ordinary rather than exotic — `find_ticket` RAISES when the
    # search is throttled (adapters/tracker/github.py: search carries a much lower limit than
    # issue creation), which is exactly the shape that leaves half a set behind. The loop below is
    # find-or-create on deterministic titles, so resuming re-uses what exists and finishes the
    # rest.
    existing = _children_safe(tracker, parent_ref)
    if existing and len(existing) >= n:
        links = ", ".join(existing)
        parent = tracker.get_ticket(parent_ref)
        if (getattr(parent, "state", None) or "open") == "open":
            from beeverforge.techlead import voice as tl_voice

            lang = str(getattr(project, "language", "") or "")
            where = tl_voice.say(tl_voice.NARRATION, "split.parent.existing", lang)
            _close_split_parent(project, tracker, _board_beside(project, tracker), parent_ref,
                                links, inp.reasons, where)
        _pf_emit(events, inp.project, inp.issue, "state", "done",
                 note=f"already split → {links} (reusing, no duplicates)")
        return f"already split into {links}"
    if existing:
        activity.logger.warning(
            "BEEVERFORGE_SPLIT_RESUMED %s — %d of %d children exist; a previous pass stopped "
            "mid-split, "
            "so the rest are created and the parent is closed now", parent_ref, len(existing), n)
        _pf_emit(events, inp.project, inp.issue, "note",
                 f"resuming an interrupted split ({len(existing)} of {n} already created)")

    # EVERY CHILD CARRIES ITS OWN CRITERIA (#1148), or nothing is created. Asked AFTER the decision
    # above, so a split that already happened keeps its children whatever a repeat proposes, and
    # BEFORE anything is written, so a refusal leaves nothing half-made: the workflow parks the
    # card with this sentence, and a retry finds the same thing to refuse (non-retryable).
    children = list(inp.children)
    if check_unmeetable:
        refused = _unmeetable_child(children)
        if refused:
            _refuse_a_split(events, inp.project, inp.issue, parent_ref, refused)
    if inp.child_criteria_required:
        refused = child_criteria.refusal(children)
        if refused:
            activity.logger.warning("BEEVERFORGE_SPLIT_REFUSED %s — %s", parent_ref, refused[:300])
            _pf_emit(events, inp.project, inp.issue, "note", f"split refused: {refused[:300]}")
            raise _split_refused(refused)
        # ONLY HERE: a project with no size rule has its children written as the sizer proposed them
        children = child_criteria.carried(children)

    parent = tracker.get_ticket(parent_ref)
    # WHAT EACH CHILD CARRIES OF ITS PARENT (#624), read once: the sections its author wrote beside
    # the objective and the criteria the sizer rewrote, the tracker's own body limit, and the link
    # a cut line points at. `raw == ""` (a double that does not fill it) carries nothing.
    from beeverforge.adapters.tracker.parse import carried_sections, front_matter_of

    carried = carried_sections(getattr(parent, "raw", "") or "")
    front = front_matter_of(getattr(parent, "raw", "") or "")
    limit = TRACKER.ask(tracker, "body_limit") or CARD_BODY_LIMIT
    try:
        parent_url = tracker.ticket_url(parent_ref) or ""
    except Exception as exc:  # noqa: BLE001 — a missing link is not worth failing a split
        activity.logger.warning("could not read the link of %s (%s) — a cut line in its children "
                                "names the card without one", parent_ref, str(exc)[:120])
        parent_url = ""
    # ONE DEEPER THAN THE CARD BEING SPLIT; a card nobody split gives children of generation 1
    generation = _split_generation(parent.title, getattr(parent, "raw", "") or "") + 1
    board = _board_beside(project, tracker)
    # A CHILD IS NEVER BORN IN A QUEUE NOBODY SENT IT TO (#543). A deployment that keeps a split's
    # children in the backlog (`split_to_todo: false`) has said a person sequences them — and on a
    # board where a new card is born in the pickup column, each child would be taken by the poller
    # the moment it was written, with nobody queueing it (ADR-0019 §5); the door's `filed` into the
    # backlog then fails on a board that has none, and the child stays. So nothing is created: the
    # split fails, and the job parks with the proposal for a person to split by hand — the same
    # outcome as any split that could not finish. A board that could not say holds it too.
    #
    # STRAIGHT TO THE QUEUE IS NOT ASKED: those children go where they are born, by the policy the
    # deployment chose (ADR-0013 D3) — the parent was queued by a person — and each is placed there
    # the moment it is written, in creation order, exactly as it was before a child could be born
    # in the queue: being born there moves nothing earlier.
    if not to_todo:
        from beeverforge.adapters.board.base import intake_held

        born = intake_held(tracker, board)
        if born is not None:
            why = (f"a child created now would be born in {born.column!r}, the pickup column, and "
                   f"this project keeps a split's children in the backlog" if born.queued else
                   born.unknown or "the board could not say where a child created now would be "
                                   "born")
            activity.logger.error("BEEVERFORGE_SPLIT_HELD %s — nothing was created: %s. "
                                  "The job parks for a person to split it by hand; `beeverforge "
                                  "doctor` names the board's line", parent_ref, why)
            _pf_emit(events, inp.project, inp.issue, "note", f"not split: {why}")
            raise RuntimeError(f"{parent_ref} was not split: {why}")
    _pf_emit(events, inp.project, inp.issue, "state", "splitting",
             note=f"creating {n} children and closing the parent")
    # WHERE EACH CHILD WENT, AS THIS PROJECT'S BOARD CALLS IT (#502): the note is read by a person
    # looking at their own board, which may say `A Fazer` where the platform says `TO-DO`
    named = _named_columns(project, "todo", "backlog")
    refs: list[str] = []
    # A PART IS IN ITS PARENT'S REPOSITORY, where the board keeps it beside the card (#1288): the
    # parent's text need not say it, and a part that names none runs in the project's own
    from beeverforge.adapters.tracker.registry import holds_the_repository

    its_own = str(getattr(parent, "belongs_to", "") or "")
    in_its_repository = {"repo": its_own} if its_own and holds_the_repository(project) else {}
    stragglers: list[str] = []  # created but NOT positively queued — every claim below wears this
    for i, child in enumerate(children):
        # DETERMINISTIC title → find-or-create reuses an existing child on a re-run instead
        # of duplicating it (idempotent split). The LLM framing goes in the body.
        title = _child_title(parent.title, i, parent_ref)
        ref = tracker.find_ticket(title=title)
        if not ref:
            ref = tracker.create_ticket(
                title=title, **in_its_repository,
                body=_child_body(child, parent_ref, i + 1, n, carried=carried,
                                              limit=limit, parent_url=parent_url, title=title,
                                              generation=generation,
                                              front=front, after=list(refs)))
            _keep_the_requester(project, parent_ref, ref)
            # A WRITE OF THE RUNNING TURN'S, when the door before the lane splits the card inside
            # one (#1016): a card created. One found by its title was written by an earlier pass
            from beeverforge.product import stop

            stop.wrote()
        refs.append(ref)
        _link_safe(tracker, parent_ref, ref)  # native parent→child (traceability + decision idem)
        queued = False
        # FILED WHERE THE POLICY PUTS IT — TO-DO in creation order, so the poller picks 92a before
        # 92b; the backlog otherwise, where on a hosted board an issue is a card only once added
        try:
            placed = _file_the_child(project, tracker, board, ref,
                                     column="todo" if to_todo else "backlog")
        except Exception as exc:  # noqa: BLE001 — the split happened; the queueing did not
            activity.logger.warning("split child %s: board move raised (%s)",
                                    ref, str(exc)[:120])
            placed = False
        if to_todo:
            queued = placed
            if not queued:
                # A never-moved child sits column-less, unreachable by the poller's exact-match
                # TO-DO scan — work that vanishes unless a person hears which card to drag.
                stragglers.append(ref)
                activity.logger.error(
                    "BEEVERFORGE_SPLIT_CHILD_NOT_QUEUED %s — created but not in TO-DO; nothing "
                    "picks "
                    "it up until somebody moves it", ref)
        dest_note = (named["todo"] if queued
                     else ("NOT QUEUED — move it by hand" if to_todo else named["backlog"]))
        _pf_emit(events, inp.project, inp.issue, "note", f"created {title} → {dest_note}")
    links = ", ".join(refs)
    from beeverforge.techlead import voice as tl_voice

    # IN THE PROJECT'S LANGUAGE (#160), like the announcement below. These sentences were welded
    # English until 2026-09-19 and the language guard never saw them: they reach the card as
    # `close_ticket`'s reason, which it did not count among the surfaces that speak to a person.
    lang = str(getattr(project, "language", "") or "")
    if not to_todo:
        where = tl_voice.say(tl_voice.NARRATION, "split.parent.in-backlog", lang)
    elif stragglers:
        # The parent still closes (the split DID happen), but its record must never claim a queue
        # position the board refused — that claim is how work vanishes behind a confirmation.
        #
        # THE SAME SENTENCE THE CHANNEL GETS, and it had the same defect: "drag them" about one
        # refused card. This half lands on the CLIENT'S TICKET, which outlives the channel message
        # and is where somebody reads the history six months later.
        where = tl_voice.say(
            tl_voice.NARRATION,
            "split.parent.straggler-one" if len(stragglers) == 1 else "split.parent.stragglers",
            lang, stuck=", ".join(stragglers))
    else:
        where = tl_voice.say(tl_voice.NARRATION, "split.parent.in-todo", lang)
    # CLOSED AS NOT DELIVERED, THROUGH THE CARD'S DOOR (#414) AND THE PORT'S SEAM BEHIND IT. This
    # card shipped nothing — the cards split from it carry the work — and it was closed with the
    # port's default word, `delivered`, by a call that never chose one: the sweep then told a
    # client their requirement was ready with every child still unstarted (measured, 2026-09-19).
    # `triage.delivered_numbers` counts it again once those cards ship. THE NOTE SAYS `SPLIT INTO`
    # FIRST, because the vendor's own label for this close is "not planned" and a person must not
    # read that as "rejected" — and it is the close's one comment, on every row (D6).
    _close_split_parent(project, tracker, board, parent_ref, links, inp.reasons, where)
    _pf_emit(events, inp.project, inp.issue, "state", "done",
             note=f"split complete → {links} ({where})")
    try:  # ADR-0015: announce the split in Slack — a split MODIFIES the planned sequence (new
        # tickets, new order), so the humans who queued it must hear WHAT changed and how the board
        # looks now, not discover extra cards silently. Best-effort; never fails the split.
        from beeverforge.factory import notifier_for_project

        # IN THE PROJECT'S LANGUAGE (#160). This announcement was welded Portuguese and reached
        # every client of every deployment — the split is unprompted by definition, so nobody
        # asked for it in any language.
        # THE STUCK CHILD IS MARKED IN THE LIST. The sentence names its ref and the list under it
        # repeated three near-identical titles, so a reader had to cross-reference a number
        # against them to find the one card they had to move (measured on the pilot).
        stuck_note = tl_voice.say(tl_voice.NARRATION, "split.not-queued", lang)
        kids = "\n".join(
            f"  {'⚠' if r in stragglers else '•'} {r} — "
            f"{_child_title(parent.title, i, parent_ref)}"
            + (f"  ← {stuck_note}" if r in stragglers else "")
            for i, r in enumerate(refs))
        head = tl_voice.say(tl_voice.NARRATION, "split.head", lang, parent=parent_ref,
                            title=parent.title[:80], n=n, why=_clipped(inp.reasons, 160))
        if to_todo and stragglers:
            # ONE OR SEVERAL IS A DIFFERENT SENTENCE — see the note on these rows. English needs
            # the agreement and Portuguese hid the defect, which is why both rows exist.
            body = tl_voice.say(
                tl_voice.NARRATION,
                "split.straggler-one" if len(stragglers) == 1 else "split.stragglers",
                lang, n=n, stuck=", ".join(stragglers), children=kids, queue=named["todo"])
        else:
            body = tl_voice.say(
                tl_voice.NARRATION, "split.created", lang, children=kids,
                where=tl_voice.say(tl_voice.NARRATION,
                                   "split.to-todo" if to_todo else "split.to-backlog", lang,
                                   queue=named["todo"], backlog=named["backlog"]))
        notifier_for_project(project).notify(
            message=head + body, level="warning" if stragglers else "info")
    except Exception:  # noqa: BLE001 — the narration is additive; never fail the split
        activity.logger.warning("could not announce the split of %s", parent_ref)
    if stragglers:
        return f"split into {links} (not queued: {', '.join(stragglers)})"
    return f"split into {links}"


async def _split_ticket(inp: SplitInput) -> str:
    """ADR-0013 D3 — the autonomous splitter: children created with the .a/.b naming, parent
    linked + closed. The children land in Backlog; sequencing stays a human decision."""
    from beeverforge.adapters.rate_limit import RateLimited

    try:
        return await _heartbeat_while(
            lambda: _do_split(inp), f"split {inp.project}#{inp.issue}"
        )
    except RateLimited as exc:
        # The forge's budget is out. Re-asking now cannot succeed, so the engine's own retry is
        # refused (non_retryable) and the WORKFLOW waits for `reset_at` on a durable timer (#700).
        # The reset rides in the error's details: the type of an exception does not cross the
        # activity boundary, an `ApplicationError`'s `type` and details do.
        raise ApplicationError(str(exc), exc.reset_at, type="RateLimited",
                               non_retryable=True) from exc


@activity.defn
async def split_ticket(inp: SplitInput) -> str:
    """The autonomous splitter, with the correlation id of the action or job that caused it
    (#43)."""
    from beeverforge.observability import audit

    with audit.correlation_scope(getattr(inp, "correlation_id", "")):
        return await _split_ticket(inp)


@activity.defn
async def preflight_check(inp: PreflightInput) -> PreflightVerdict:
    """THE JOB'S PRE-FLIGHT, NOW THAT READINESS IS BEFORE THE LANE (ready-before-the-lane): the card
    was checked at its door, before the job existed (`ready_to_start`, the scan, a start by name,
    the ask to queue); here the job only reads the verdict its door recorded, for the card as it
    reads now — no model and no checkout while the lane is held (`ready.in_the_job`). `unverified`
    ends the job without a pass and leaves the card in its queue for the next door."""
    from beeverforge.observability import audit
    from beeverforge.runtime import ready

    with audit.correlation_scope(getattr(inp, "correlation_id", "")):
        return await _heartbeat_while(
            lambda: ready.in_the_job(inp.project, inp.issue),
            f"preflight {inp.project}#{inp.issue}")


@activity.defn
async def ready_to_start(inp: ReadyInput) -> list[str]:
    """THE PICKUP'S DOOR BEFORE THE LANE (ready-before-the-lane): of the cards the scan would start,
    in order, the ones the pre-flight verifies (`ready.before_the_lane`) — each checked before any
    job of it exists, so a card that is not ready never takes the lane. One card at a time, on the
    worker, heartbeating through each rehearsal; what is not ready was routed by its cause."""
    from beeverforge.runtime import authorised, ready

    project = ProjectRegistry().get(inp.project)
    kept: list[str] = []
    for issue in inp.issues:
        answer = await _heartbeat_while(
            lambda issue=issue: ready.before_the_lane(project, issue),
            f"ready {inp.project}#{issue}")
        ready.the_door_answered(inp.project, issue, answer.ok)
        if answer.ok:
            # THE CHECK TOOK ITS TIME, and a person may have changed their mind in it: a card taken
            # out of the queue meanwhile is not started because a scan minutes ago saw it there
            why = await asyncio.to_thread(authorised.still_queued, project, issue)
            if not why:
                kept.append(issue)
                continue
            activity.logger.warning("BEEVERFORGE_PICKUP_NOT_AUTHORISED %s#%s is not started: %s",
                                    inp.project, issue, why)
            continue
        activity.logger.info("BEEVERFORGE_NOT_STARTED_BEFORE_THE_LANE %s#%s — %s", inp.project,
                             issue, (answer.could_not_run or answer.said or answer.kind)[:200])
    return kept


# ── ADR-0048: the gather between the sizing and the plan, and the sweep that reads the answers ─

#: Chase once, after this long, in the same voice — then the open question is a visible item on
#: the ledger, and the answer to continued silence is a person looking at the list.
CARD_QUESTION_CHASE_AFTER_HOURS = 48.0


def _utcnow():
    """The sweep's clock — a seam, so the chase at 48 hours is testable under Temporal's skipped
    time, where the activity itself still runs on the real one."""
    from datetime import UTC, datetime

    return datetime.now(UTC)


def _worker_checkout(project, repo: str):
    """The worker's own synced checkout of `repo` and the manifest read from it — the same three
    steps `_do_preflight` takes, for the same reasons written there. Returns
    `(repo_path, manifest, url, token)` or raises; the caller degrades."""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.repo_cache import RepoCache, current_branch

    token = forge_token_for(project) or deployment_forge_token(project) or ""
    url = clone_url_for(project, repo, token=token)
    key = _checkout_key(project, repo)
    repo_path = RepoCache().sync(key, url, load_manifest_base_branch(project, default=""))
    if (repo_path is None and key != project.name
            and load_manifest_base_branch(project, default="")):
        # another repository of the product need not have the branch the registry names
        repo_path = RepoCache().sync(key, url, "")
    if repo_path is None:
        raise RuntimeError("could not reach the repository for a worker-side checkout")
    manifest = load_manifest(project.model_copy(update={"repo_path": str(repo_path)}))
    declared = manifest.declared_base_branch
    if declared and declared != current_branch(repo_path):
        repo_path = RepoCache().sync(key, url, declared) or repo_path
    return Path(repo_path), manifest, url, token


def _head_of(repo_path: Path) -> str:
    from beeverforge.runtime import builders_reach

    return builders_reach.head_of(repo_path)


def _inventory_paths(bundle: Path) -> list[str] | None:
    """The paths the bundle's inventory lists — the denominator the gate judges against — or None
    when the bundle carries no inventory the reader understands."""
    from beeverforge.knowledge.inventory import read_inventory

    inventory = read_inventory(bundle)
    if inventory is None:
        return None
    rows = getattr(inventory, "rows", None) or getattr(inventory, "files", None) or []
    return [str(getattr(r, "path", "") or "") for r in rows if getattr(r, "path", "")]


def _mention_for(tracker, requester: str) -> str:
    """How the requester is addressed on THIS tracker — ADR-0048 §5, a mention nobody is notified
    by is decoration.

    THE ROW ANSWERS, and that is the whole change (ADR-0049 D7/D8). This read the project's
    provider kind and compared it to `"github"`, which is the one provider-kind comparison the
    activities carried: every new row on the tracker axis — a client's own, a stranger's add-on,
    the platform's own board — was rendered as "not GitHub" by a module that had no way to ask.

    Defensive in the shape `children_of` already has: a tracker that implements nothing keeps
    today's answer, the login unchanged, so no add-on that passed conformance yesterday breaks.
    An exception is not allowed to cost the question — the comment is about to be posted, and a
    mention the row could not render is a worse outcome than a plain name."""
    who = (requester or "").strip()
    fn = TRACKER.ask(tracker, "mention")
    if not fn or not who:
        return who
    try:
        return fn(who) or who
    except Exception as exc:  # noqa: BLE001 — an unrenderable mention must not lose the question
        activity.logger.info("could not render a mention for %s (%s) — using the plain name",
                             who, exc)
        return who


def _do_gather(inp: GatherInput) -> GatherVerdict:  # noqa: C901 — one activity, one story
    """Gather what the bundle does not know about the files the change will touch, BEFORE the
    plan spends a budget (ADR-0048). Every failure path PROCEEDS — the job runs as it would have
    without the gather — and says why in `degraded`, never silently.

    THE ORDER IS THE CONTRACT (§5): publish → post what was established → post the ONE question →
    park the card and read the park back → open the loop → return `asked`. Every fallible step
    happens before the card is moved, so a gather that dies half-way leaves a card with more
    knowledge on it and nothing waiting. The last three steps are the card's door's since #414
    (`question_asked`), in the same order, stopping at the first write that does not land."""
    from beeverforge.contracts.ticket import tracker_requester_of
    from beeverforge.knowledge import gather as g
    from beeverforge.knowledge.gate import NO_CONCEPT, judge
    from beeverforge.knowledge.okf import read_concepts
    from beeverforge.knowledge.pipeline import (
        discard_fetched_bundle,
        fetch_bundle,
        okf_subpath,
        publish_bundle,
    )
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.observability.registry import journal_for
    from beeverforge.onboarding.cover import cover_paths
    from beeverforge.techlead import voice as tl_voice

    def proceed(note: str, *, degraded: str | None = None, **counts) -> GatherVerdict:
        return GatherVerdict(verdict="proceed", note=note[:300], degraded=degraded, **counts)

    touches = [str(t).strip() for t in inp.touches if str(t).strip()]
    if not touches:
        return proceed("the sizer named no area")
    try:
        project = ProjectRegistry().get(inp.project)
    except Exception as exc:  # noqa: BLE001
        return proceed("no such project", degraded=f"registry: {str(exc)[:120]}")
    lang = str(getattr(project, "language", "") or "")
    repo, _ = _ref_repo(project, inp.issue)
    try:
        repo_path, manifest, _url, token = _worker_checkout(project, repo)
    except Exception as exc:  # noqa: BLE001 — a checkout that failed is a gather that says so
        return proceed("could not read the repository", degraded=f"checkout: {str(exc)[:160]}")
    if not getattr(manifest.preflight, "gather", False):
        return proceed("gather is off for this project")
    mode = getattr(manifest, "okf_gate", "advise")
    if mode != "enforce":
        return proceed(f"okf_gate is {mode!r} — the gather runs under enforce only")
    docs_repo = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    if not docs_repo:
        return proceed("no context repository — nothing is published to judge against")
    from beeverforge.adapters.forge.registry import clone_url_for

    context_url = clone_url_for(project, docs_repo, token=token)
    subpath = okf_subpath(repo)
    fetched = fetch_bundle(context_url, subpath=subpath)
    if fetched.unreadable:
        activity.logger.warning("gather #%s: %s — nothing judged, the job proceeds", inp.issue,
                                fetched.unreadable)
        return proceed("the context repository could not be read — nothing judged",
                       degraded=f"bundle: {fetched.unreadable[:160]}")
    if fetched.path is None:
        return proceed("nothing published for this repository — run the backfill")
    bundle = fetched.path
    try:
        files = g.expand_touches(touches, repo_path, inventory_paths=_inventory_paths(bundle))
        if not files:
            return proceed("the named areas hold no files")
        report = judge(bundle, repo_path, files)
        dark = [f.path for f in report.files if f.verdict == NO_CONCEPT]
        if not dark:
            return proceed(f"the bundle covers what the change touches ({len(files)} file(s))")
        commit = _head_of(repo_path)
        now = _now_iso()
        covered = cover_paths(project, bundle, repo_path, dark, commit=commit, generated_at=now,
                              repo=repo)
        authored = covered.authored
        if authored:
            from beeverforge.credentials import bot_identity

            bot = bot_identity()
            if not publish_bundle(bundle, context_url, project=project, subpath=subpath,
                                  source_commit=commit,
                                  author=(bot.name or "beeverforge-bot",
                                          bot.email or "beeverforge-bot@local")):
                activity.logger.warning("gather #%s: authored %s concept(s) and could not publish "
                                        "them — judged with them anyway; the next refresh "
                                        "republishes", inp.issue, authored)
        still = list(covered.left) if authored else list(dark)
        tracker = _tracker_for(project)
        ticket = tracker.get_ticket(inp.issue)
        facts: list[str] = []
        if authored:
            by_path = {p for p in dark if p not in still}
            for concept in read_concepts(bundle):
                if any(s.path in by_path for s in concept.sources):
                    # `description` is front matter and reads back; `what_it_does` is prose
                    gist = " ".join((concept.description or concept.what_it_does).split())[:240]
                    facts.append(f"- **{concept.title}** — {gist}")
        questions: list[tuple[str, str]] = []
        established = 0
        if still:
            from beeverforge.product import engine
            from beeverforge.product.module import ProductModule

            # THROUGH THE ENGINE (#266 slice 2): `ProductModule.answer` has one caller, and the
            # factory's own question about a card is `engine.consult` — never a person's turn.
            module = ProductModule(project, via="api")
            try:
                for path in still[:g.QUESTIONS_PER_CARD]:
                    question = tl_voice.say(tl_voice.NARRATION, "gather.question", lang, path=path)
                    try:
                        answer = engine.consult(project, question,
                                                context=f"card {ticket.id}: {ticket.title}",
                                                module=module)
                    except Exception as exc:  # noqa: BLE001 — an unavailable role is a question
                        activity.logger.warning("gather #%s: the product role could not answer "
                                                "about %s (%s)", inp.issue, path, str(exc)[:120])
                        answer = None
                    if g.established(answer):
                        established += 1
                        facts.append(f"- `{path}`: {' '.join(answer.text.split())[:400]}")
                    else:
                        questions.append((path, question))
            finally:
                engine.release(module)
            if len(still) > g.QUESTIONS_PER_CARD:
                activity.logger.info("gather #%s: %s more undescribed file(s) not asked about — "
                                     "%s per card", inp.issue, len(still) - g.QUESTIONS_PER_CARD,
                                     g.QUESTIONS_PER_CARD)
        if facts:
            _queued(project, tracker).comment(
                ticket.id, tl_voice.say(tl_voice.NARRATION, "gather.established", lang,
                                        facts="\n".join(facts)))
        counts = {"authored": authored, "established": established, "asked": len(questions)}
        if not questions:
            return proceed(f"established before starting: {authored} concept(s) authored, "
                           f"{established} answer(s) from the context", **counts)
        # THE BUNDLE'S OWN OPEN QUESTIONS ABOUT THOSE FILES RIDE THE SAME COMMENT (ADR-0048 §7).
        # An author recorded a caveat about a file nobody had described; this is the one moment a
        # person is being asked about that file, and the person who can settle the caveat. Their
        # keys travel with the loop so the answer RETIRES them in the bundle — the retirement path
        # without which the gather could never terminate (refutation 5). Unanswered ones only,
        # bounded per file, never a trigger on their own: an open question stays an offer (§3).
        from beeverforge.knowledge.gaps import about as gaps_about
        from beeverforge.knowledge.okf import read_manifest as read_okf_manifest

        recorded = read_okf_manifest(bundle)
        open_qs: list = []
        for path, _ in questions:
            seen_keys = {x.key for x in open_qs}
            open_qs += [gp for gp in gaps_about(recorded.gaps if recorded else [], path)
                        if gp.kind == "open-question" and not gp.answered
                        and gp.key not in seen_keys][:g.OPEN_QUESTIONS_PER_FILE]
        qs_text = "\n".join(f"- {q}" for _, q in questions)
        if open_qs:
            qs_text += "\n" + "\n".join(f"- {' '.join(gp.detail.split())[:400]}" for gp in open_qs)
        requester = tracker_requester_of(ticket)
        if not requester:
            _queued(project, tracker).comment(
                ticket.id, tl_voice.say(tl_voice.NARRATION, "gather.unaddressed", lang,
                                        questions=qs_text))
            return proceed("questions recorded on the card; it names nobody this tracker can "
                           "notify, so the work proceeds", **counts)
        qhash = g.question_hash([p for p, _ in questions])
        bare = str(ticket.id).strip().lstrip("#")
        try:
            already = [x for x in waiting(loop_store.read(project.name), kind=CARD_QUESTION)
                       if x.subject == bare and x.about == qhash]
        except Exception:  # noqa: BLE001 — an unreadable ledger must not stop the question
            activity.logger.warning("gather #%s: could not read the ledger — asking without "
                                    "checking for an earlier copy of the question", inp.issue,
                                    exc_info=True)
            already = []
        if already:
            return GatherVerdict(verdict="asked", note="the same question is already on the card "
                                 "and waiting", **counts)
        # NO NEEDS ACTION BEFORE A JOB EXISTS (ready-before-the-lane): the gather runs before the
        # job's first pass, so what it could not establish is the CARD'S CONTENT, put to its
        # requester as a question about a card in the backlog — the comment on the card and the
        # needs-action conversation, nothing parked — and the card goes back to the backlog
        # awaiting refinement with the product owner (`endings.route`). The job ends and the lane
        # frees; the answer, written on the card, changes it, and its next door checks it again.
        from beeverforge.contracts import refinement
        from beeverforge.runtime import endings
        from beeverforge.runtime.temporal import asks

        # …with the bundle's own open questions about those files, as the park's comment carried
        put = asks.ask_in_the_backlog(
            project, tracker, ticket,
            [q for _, q in questions] + [" ".join(gp.detail.split())[:400] for gp in open_qs],
            trigger="gather", lang=lang, now=_now_iso, comment=_queued(project, tracker).comment)
        if put.outcome not in (asks.ASKED, asks.NOBODY):
            return proceed("the question could not be put — the work proceeds",
                           degraded=f"gather: {(put.degraded or put.note)[:160]}", **counts)
        done = endings.route(
            project, ticket.id, cause=refinement.CARD_CONTENT,
            reason=tl_voice.say(tl_voice.NARRATION, "gather.refinement", lang,
                                questions="; ".join(q for _, q in questions)),
            found_by=endings.START_CHECK, tracker=tracker,
            event_id=_this_activitys_event("refused"), box_said=False, asking=None)
        if not done.awaiting:
            return proceed("the card's door did not take it back to the backlog — the questions "
                           "are on the card and the work proceeds",
                           degraded=f"door: {str(getattr(done.moved, 'refused', '') or '')[:160]}",
                           **counts)
        _pf_emit(journal_for(None, live=True), inp.project, inp.issue, "note",
                 f"gather: {len(questions)} question(s) to {requester}; the card is back in the "
                 f"backlog awaiting refinement", verdict="asked")
        return GatherVerdict(verdict="asked", note=f"{len(questions)} question(s) to {requester} "
                             f"in the backlog; {authored} concept(s) authored first", **counts)
    except Exception as exc:  # noqa: BLE001 — the gather informs; it never fails a job
        activity.logger.warning("gather #%s failed (%s) — the job proceeds without it",
                                inp.issue, str(exc)[:200], exc_info=True)
        return proceed("the gather failed — the job proceeds without it",
                       degraded=f"gather: {str(exc)[:160]}")
    finally:
        discard_fetched_bundle(bundle)


@activity.defn
async def gather_context(inp: GatherInput) -> GatherVerdict:
    """ADR-0048 §1 — the gather after the sizing, on the WORKER, in its own activity."""
    from beeverforge.observability import audit

    with audit.correlation_scope(getattr(inp, "correlation_id", "")):
        return await _heartbeat_while(lambda: _gathered_for_an_open_card(inp),
                                      f"gather {inp.project}#{inp.issue}")


def _gathered_for_an_open_card(inp: GatherInput) -> GatherVerdict:
    """`_do_gather`, and the card read once more after it: a gather can take many minutes, and a
    card closed in them has no pass to run (#1574). A card that cannot be read goes on, as every
    failure of the gather does; a gather that raised is asked the same before it is raised."""
    from beeverforge.runtime import ready

    failed: Exception | None = None
    try:
        got = _do_gather(inp)
    except Exception as exc:  # noqa: BLE001 — raised again below, unless the card was closed
        failed, got = exc, GatherVerdict()
    if got.verdict != "proceed":
        return got
    try:
        project = ProjectRegistry().get(inp.project)
        closed = ready.closed_before_its_pass(project, _tracker_for(project).get_ticket(inp.issue))
    except Exception as exc:  # noqa: BLE001 — the gather informs; it never blocks a job
        activity.logger.warning("BEEVERFORGE_CARD_UNREAD_AFTER_THE_GATHER %s#%s (%s): the job goes "
                                "on", inp.project, inp.issue, str(exc)[:160])
        closed = ""
    if closed:
        return got.model_copy(update={"verdict": "closed", "note": closed})
    if failed is not None:
        raise failed
    return got


def _answer_into_bundle(project, *, repo: str, paths: list[str], question: str, answer: str,
                        by: str, at: str, gap_keys: list[str] | None = None) -> bool:
    """What stops the next card from asking again (ADR-0048 §7): the answer becomes a concept
    about the file, in the person's name, published where the gate reads — and the bundle's open
    questions the comment carried (`gap_keys`, from the loop) are RETIRED with the same answer,
    kept as the record, so the cover pass stops re-authoring on them and the author is told what
    was already answered. The front door is re-rendered so both show. Best-effort; False when
    nothing was published, and the sweep says so in the log rather than on the card."""
    from beeverforge.knowledge import gather as g
    from beeverforge.knowledge.bundle import _sha256
    from beeverforge.knowledge.gaps import retire
    from beeverforge.knowledge.okf import (
        OKF_INDEX_FILE,
        read_concepts,
        read_manifest,
        render_index,
        write_okf,
    )
    from beeverforge.knowledge.pipeline import (
        discard_fetched_bundle,
        fetch_bundle,
        okf_subpath,
        publish_bundle,
    )

    docs_repo = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    if not docs_repo or not paths:
        return False
    try:
        repo_path, _manifest, _url, token = _worker_checkout(project, repo)
    except Exception as exc:  # noqa: BLE001 — a fingerprint is worth having, not worth failing
        activity.logger.warning("card question: no checkout of %s to fingerprint against (%s)",
                                repo, str(exc)[:120])
        repo_path, token = None, ""
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import bot_identity, deployment_forge_token, forge_token_for

    token = token or forge_token_for(project) or deployment_forge_token(project) or ""
    context_url = clone_url_for(project, docs_repo, token=token)
    subpath = okf_subpath(repo)
    fetched = fetch_bundle(context_url, subpath=subpath)
    if fetched.path is None:
        return False
    bundle = fetched.path
    try:
        manifest = read_manifest(bundle)
        if manifest is None:
            return False
        existing = read_concepts(bundle)
        fresh = []
        for path in paths:
            fingerprint = ""
            if repo_path is not None and (repo_path / path).is_file():
                fingerprint = _sha256((repo_path / path).read_bytes())
            fresh.append(g.concept_from_answer(path=path, question=question, answer=answer, by=by,
                                               at=at, repo=repo, fingerprint=fingerprint))
        # A KEY THE BUNDLE NO LONGER HOLDS IS SKIPPED, NOT AN ERROR: a refresh between the ask and
        # the answer may have dropped it, and a person's answer must not cost the sweep that
        # carried it (`retire`'s own rule).
        held = {gp.key for gp in manifest.gaps}
        retired = [key for key in (gap_keys or []) if key in held]
        for key in retired:
            manifest = retire(manifest, key, answer=answer, by=by, at=at)
        if retired:
            activity.logger.info("card question: %s open question(s) retired in the bundle of %s "
                                 "by %s", len(retired), repo, by)
        # ONLY THE PERSON'S CONCEPT IS WRITTEN. The others were rewritten too, from what
        # `read_concepts` reads back — the front matter alone, so every other description lost
        # its body on each answered question; and a twin's file was renamed by the reassignment.
        # A NEWER ANSWER ABOUT THE SAME FILE takes the earlier answer's place, as it always did:
        # the same title, a person's word replaced by a person's word, and nothing else.
        answers = {(c.type, c.title) for c in fresh}
        earlier = [c._file for c in existing if (c.type, c.title) in answers
                   and (c.generated_by or "").startswith("human:")]
        write_okf(bundle, manifest=manifest, concepts=fresh, replaced=earlier)
        (bundle / OKF_INDEX_FILE).write_text(render_index(manifest, read_concepts(bundle)),
                                             encoding="utf-8")
        bot = bot_identity()
        return publish_bundle(bundle, context_url, project=project, subpath=subpath,
                              source_commit="",
                              author=(bot.name or "beeverforge-bot",
                                      bot.email or "beeverforge-bot@local"))
    except Exception:  # noqa: BLE001 — the answer is recorded in the context; the bundle is a copy
        activity.logger.warning("card question: could not write the answer into the bundle",
                                exc_info=True)
        return False
    finally:
        discard_fetched_bundle(bundle)


def _do_card_question_sweep(project_name: str) -> str:  # noqa: C901 — one round, one story
    """Read the cards the factory asked a question on; record the answers that arrived, in the
    requester's name; return the cards to the queue; chase once (ADR-0048 §6). Silent when
    nothing is open."""
    from datetime import datetime

    from beeverforge.knowledge import gather as g
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import (
        CARD_QUESTION,
        OPEN,
        chase_due,
        waiting,
    )
    from beeverforge.techlead import voice as tl_voice

    try:
        project = ProjectRegistry().get(project_name)
    except Exception as exc:  # noqa: BLE001
        activity.logger.error("card questions: project %r is not in the registry (%s)",
                              project_name, exc)
        return "no-project"
    try:
        ledger = loop_store.read(project.name)
    except Exception:  # noqa: BLE001 — an unreadable ledger is a round that did nothing, said
        activity.logger.warning("card questions: could not read the ledger for %s", project_name,
                                exc_info=True)
        return "no-ledger"
    open_qs = waiting(ledger, kind=CARD_QUESTION)
    if not open_qs:
        return "nothing-open"
    lang = str(getattr(project, "language", "") or "")
    tracker = _tracker_for(project)
    now = _now_iso()
    rows = []
    answered = chased = 0
    for loop in open_qs:
        ref = loop.subject
        ctx = loop.context or {}
        try:
            comments = tracker.comments(ref)
        except Exception as exc:  # noqa: BLE001 — one unreadable thread must not stop the round
            activity.logger.warning("card questions: could not read #%s (%s)", ref, str(exc)[:120])
            comments = None
        if comments is None:
            continue
        hit = g.answer_after(comments, asked_at=ctx.get("asked_at", ""),
                             requester=ctx.get("requester", ""), poster=ctx.get("poster", ""))
        if hit is None:
            if loop.state == OPEN:
                try:
                    opened = datetime.fromisoformat(loop.ts)
                    age_h = (_utcnow() - opened).total_seconds() / 3600
                except ValueError:
                    age_h = 0.0
                due = chase_due([loop], hours_open={(loop.kind, loop.subject, loop.about): age_h},
                                after_hours=CARD_QUESTION_CHASE_AFTER_HOURS, ts=now)
                if due:
                    _queued(project, tracker).comment(ref, tl_voice.say(
                        tl_voice.NARRATION, "gather.chase", lang,
                        mention=_mention_for(tracker, ctx.get("requester", ""))))
                    rows += due
                    chased += 1
            continue
        # THE TECH LEAD'S OWN QUESTION (S4) is about a requirement and not about a file: its answer
        # goes through the one function the conversation's confirmation uses too
        # (`asks.apply_answer`) — recorded as a decision on the requirement, written on the card,
        # the card back through the door, a parked job's resume made due — and the needs-action
        # conversation bound to the question is settled, saying it was answered on the card.
        trigger = ctx.get("trigger", "")
        if trigger:
            from beeverforge.runtime.temporal import asks

            applied = asks.apply_answer(project, tracker, loop, answer=hit.body, who=hit.author,
                                        lang=lang, now=now)
            if applied.refused:
                activity.logger.warning("card questions: #%s answered, and its card could not be "
                                        "read — left open, tried again next round (%s)", ref,
                                        applied.refused)
                continue
            answered += 1
            try:
                from beeverforge.product import action_sessions

                action_sessions.settle_card(project, ref, by=hit.author, answer=hit.body,
                                            language=lang)
            except Exception:  # noqa: BLE001 — the answer is applied; the log says what was left
                activity.logger.warning("card questions: #%s answered and its conversation could "
                                        "not be settled", ref, exc_info=True)
            continue
        paths = [p for p in (ctx.get("paths") or "").split("\n") if p.strip()]
        from beeverforge.product.module import ProductModule

        asked_about = paths[0] if paths else f"card {ref}"
        result = ProductModule(project, via="api").record_answer(
            about=asked_about, question=ctx.get("question", ""),
            answer=hit.body, said_by=hit.author, where=f"card #{ref}")
        recorded = bool(result.ok or result.existed)
        if recorded and paths:
            _answer_into_bundle(project, repo=ctx.get("repo", ""), paths=paths,
                                question=ctx.get("question", ""), answer=hit.body, by=hit.author,
                                at=now,
                                gap_keys=[k.strip() for k in (ctx.get("gap_keys") or "").split("\n")
                                          if k.strip()])
        said = (tl_voice.say(tl_voice.NARRATION, "gather.answered", lang,
                             who=hit.author, where="product context") if recorded else
                tl_voice.say(tl_voice.NARRATION, "gather.on-card-only", lang,
                             who=hit.author, why=(result.detail or "")[:160]))
        # THROUGH THE CARD'S DOOR (ADR-0055, #413). The card went back to TO-DO from the ledger
        # alone, so a card closed — or removed — while its question waited was put back in the
        # queue by the answer. The door reads where the card is first: back to the queue only from
        # the park the question put it in, the question closed as cancelled on a card that is
        # gone. The id is the question's, so a round that dies after the door is answered from
        # the record by the next one, never decided twice.
        from beeverforge.lifecycle import CardEvent, transition

        moved = transition(project, ref, CardEvent.QUESTION_ANSWERED, by=hit.author or "",
                           facts={"note": said, "about": loop.about}, tracker=tracker,
                           event_id=f"question_answered-{ref}-{loop.about}-{loop.ts}")
        if moved.refused:
            activity.logger.warning("card questions: #%s answered, and its card could not be "
                                    "read — left open, tried again next round (%s)", ref,
                                    moved.refused[:160])
            continue
        if moved.outcome("column").startswith("failed") and not moved.recorded:
            activity.logger.warning("card questions: #%s answered but could not be returned to the "
                                    "queue, and nothing records it — left for a person", ref)
        answered += 1
    if rows:
        loop_store.write(project.name, rows)
    return f"answered:{answered} chased:{chased} open:{len(open_qs) - answered}"


def _a_resume_is_due(ref: str, *, about: str, ts: str, by: str):
    """The row that says a parked job's question was answered and its resume is due (`RESUME_DUE`)
    — `asks.resume_is_due`."""
    from beeverforge.runtime.temporal import asks

    return asks.resume_is_due(ref, about=about, ts=ts, by=by)


async def _of_a_project_not_held(project_name: str) -> bool:
    """Asked first by each of a project's four scheduled rounds: is it running for a project that
    was removed? Then its schedules were just deleted, and there is nothing to do (#695)."""
    from beeverforge.runtime.temporal import schedule

    return await schedule.retire_the_rounds_of_a_project_not_held(project_name)


@activity.defn
async def card_question_sweep(project_name: str) -> str:
    """ADR-0048 §6 — the hourly sweep over the questions the factory asked on cards."""
    if await _of_a_project_not_held(project_name):
        return "no-project"
    return await asyncio.to_thread(_do_card_question_sweep, project_name)


@activity.defn
async def stop_job(inp: RunJobInput) -> int:
    """Cleanup: stop whatever a REMOTE box left running for this job (0 for a local box, whose
    process died with the worker). Called by the workflow when a job ends abnormally, so nothing
    is left orphaned and billing.

    THE SAME QUESTION `_do_run_job` ASKS, answered from the same row — it used to ask `!= "fargate"`
    and return 0 for every other kind, which for a remote add-on box is the orphaned task the
    `remote` trait exists to prevent, reported as a clean sweep."""
    if not installed_box_traits(inp.sandbox).remote:
        return 0
    return await asyncio.to_thread(lambda: remote_box(inp.sandbox).stop(_box_for(inp)))


def _run_promotion(
    project_name: str, issue: str, phase: str, extra_env: dict, run_id: str | None = None,
    *, sandbox: str,
) -> RunResult:
    """One promotion phase (`staging` | `release`) on the job's box.

    A REMOTE BOX RUNS IT AS ITS OWN TASK: the box program (`runtime/boxed_job.py`) with
    `BEEVERFORGE_PROMOTE_PHASE` set, where the forge credential and the cloned manifest are. EVERY
    OTHER BOX RUNS IT HERE, ON THE WORKER (#1438), because a local box runs a `JobRunner`, which
    has no promotion verb, and because the walk needs nothing a box exists to isolate: it runs no
    command of the manifest and no agent. It reads a deploy's status and a `health_url`, creates
    the tag and writes the card, and the worker holds the credential for all four. Until this the
    refusal arrived after the merge (#172), and a deployment on this machine could not release to
    production through the panel at all."""
    from beeverforge.runtime.boxed_job import BoxConfig
    from beeverforge.runtime.temporal.io import default_sandbox

    # "" = the deployment's box, resolved HERE on the worker: the promotion inputs are built inside
    # the workflow body, which may not read the environment (see `PromoteInput.sandbox`).
    sandbox = sandbox or default_sandbox()
    project = ProjectRegistry().get(project_name)
    if not installed_box_traits(sandbox).remote:
        return _promote_on_this_worker(project, issue, phase, extra_env)
    card_repo, bare_issue = _ref_repo(project, issue)  # C-18: promote acts on the card's repo

    def box(references):
        return BoxConfig(
            project=project_name,
            issue=bare_issue,
            repo=card_repo,
            board_owner=project.tracker.options.get("board_owner"),
            board_number=project.tracker.options.get("board_number"),
            tracker_kind=project.tracker.kind,
            forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
            # #162, as in `_box_for`
            tracker_options=box_options(project, "tracker", references=references),
            forge_options=box_options(project, "forge", references=references),
        )

    return _remote_launch(
        project, sandbox, box,
        # A LOOK AGAIN IS A TASK OF ITS OWN: under the first one's name it is answered by the first
        variant=f"-{phase}" + (f"-{again}" if (again := _looked_before(extra_env)) else ""),
        extra_env={"BEEVERFORGE_PROMOTE_PHASE": phase, **_the_correlation_env(""),
                   **extra_env},
        timeout=1800,  # 30min — below the activity's 40min ceiling (R2)
        run_id=run_id,
    )


#: How often a wait for a deploy listens for a stop. Each listen asks the engine whether the job's
#: workflow is still running (`Stop.confirm`), so it is a question every few seconds, not every
#: tick: the walk waits up to `REACH_WINDOW_SECONDS` for a deploy still pending.
_STOP_LISTENED_FOR_EVERY = 15.0


def _sleeps_hearing_the_stop(seconds: float, step: str = "wait for the stage") -> None:
    """`time.sleep` for a wait a job makes before `step`, ended by a stop: for its credential store
    (`_waits_for_its_store`), and the promotion's for a pending deploy (#1438). A
    remote box's task is ended by its launcher; here the wait is a thread of this worker, which a
    stop cannot kill, and it would hold the job's lane up to twenty minutes after the person who
    stopped it had been told it was over. Raises `JobStopped`, as every other step does."""
    until = time.monotonic() + max(0.0, seconds)
    while (left := until - time.monotonic()) > 0:
        _unless_stopped(step)
        time.sleep(min(left, _STOP_LISTENED_FOR_EVERY))


def _promote_on_this_worker(project, issue: str, phase: str, extra_env: dict) -> RunResult:
    """One promotion phase run by the worker itself, for every box that is not remote (#1438): the
    same runner the box program builds (`boxed_job.run_promotion`), on the card's own repository
    (C-18), asked the same two questions. Its outcomes are handed back in the result, which
    `_the_worker_applies` applies through the card's door exactly as it does a box's.

    A STOP IS HEARD BEFORE IT STARTS, DURING ITS WAITS AND BEFORE ITS RESULT IS APPLIED, because
    nothing here ends the work from outside: a remote box's task is ended by its launcher, and this
    runs in a thread of the worker (`_remote_launch` asks the same two questions of its box).

    A FAILURE IS A RESULT, AS IT IS IN THE BOX (`boxed_job.main`): any exception but a stop comes
    back as a `FAILED` `RunResult` naming its cause, redacted. Raised, it would leave the activity
    with no result at all (`promote_staging` and `release_prod` are single-attempt), the workflow
    would fail on it, and nothing would be said to anybody; returned, the workflow announces it
    (`stage.unverified`, `prod.failed`) and the card is told, as for a box. A STOP IS NOT A FAILURE:
    `JobStopped` is a `BaseException` (`stopping.py` says why), so `except Exception` leaves it
    alone and it goes on as the stop it is; a broader `except` here would return it as a result."""
    from beeverforge.factory import build_promotion_runner
    from beeverforge.runtime.boxed_job import redact
    from beeverforge.techlead.classify import typed

    ref = f"#{issue.lstrip('#')}"
    try:
        view, repo_key = _runner_view(project, issue)
        _, bare_issue = _ref_repo(project, issue)
        ref = f"#{bare_issue.lstrip('#')}"
        _unless_stopped("promote on this machine")
        runner = build_promotion_runner(view, bare_issue, repo_key=repo_key)
        runner.sleep = _sleeps_hearing_the_stop
        if phase == "release":
            result = runner.release_prod(
                ref,
                version=extra_env["BEEVERFORGE_RELEASE_VERSION"],
                approver=extra_env["BEEVERFORGE_RELEASE_APPROVER"],
                comment=extra_env.get("BEEVERFORGE_RELEASE_COMMENT", ""))
        else:
            result = runner.promote(ref)
    except Exception as exc:  # noqa: BLE001 — the box program's own contract, see the docstring
        _log.exception("BEEVERFORGE_PROMOTION_FAILED %s (%s) on this machine", ref, phase)
        said = redact(str(exc) or type(exc).__name__)
        return RunResult(ticket_id=ref, state=JobState.FAILED, note=f"promotion failed: {said}",
                         stop=typed(stops.of(stops.BOX_FAILED), said))
    _unless_stopped("apply what the promotion handed back")  # the job was stopped: it is void
    return result


@activity.defn
async def check_pr_merged(inp: MergeCheckInput) -> bool:
    """Read-only: has the PR actually been merged? The workflow polls this durably
    between PR_OPEN and promotion, so staging is never verified against a base that
    doesn't contain the change (A2). Runs on the worker (gh + bot creds baked)."""

    forge = _forge_for(ProjectRegistry().get(inp.project))
    return await asyncio.to_thread(lambda: forge.pr_merged(pr=inp.pr_url))


@activity.defn
async def check_pr_status(inp: MergeCheckInput) -> str:
    """Read-only: the PR's lifecycle state — "merged" | "closed" | "open". The durable
    merge-watch polls this so a PR a human CLOSES without merging ends the watch at once
    (ADR-0007) instead of holding the floor until the merge deadline. Worker (gh + creds)."""

    forge = _forge_for(ProjectRegistry().get(inp.project))
    return await asyncio.to_thread(lambda: forge.pr_status(pr=inp.pr_url))


#: How long one look at a pull request's state may take. It is ONE read of the forge; past this
#: the forge is not answering, and the look says so rather than waiting with it.
_FORGE_ANSWERS_WITHIN = 45.0
#: A read that failed is made once more after this, in the same look: a forge that dropped one
#: request is not a forge that cannot be read.
_ASK_THE_FORGE_AGAIN_SECONDS = 5.0


async def _pr_as_the_forge_says(inp: PrEndingInput) -> PrSeen:
    """`merged` | `closed` | `open` as the forge says it, or `unreadable` with why. NEVER RAISES,
    and never calls an answer it does not know an ending."""
    from concurrent.futures import ThreadPoolExecutor

    from beeverforge.runtime.boxed_job import redact

    def _read() -> str:
        return _forge_for(ProjectRegistry().get(inp.project)).pr_status(pr=inp.pr_url)

    why = ""
    for look in (1, 2):
        # A THREAD OF ITS OWN, not the worker's shared ones: a forge that hangs would otherwise
        # take one of those each minute, until nothing on the worker could read anything
        pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="pr-ending")
        try:
            said = str(await asyncio.wait_for(
                asyncio.get_running_loop().run_in_executor(
                    pool, contextvars.copy_context().run, _read),
                timeout=_FORGE_ANSWERS_WITHIN) or "").strip().lower()
            if said in ("merged", "closed", "open"):
                return PrSeen(status=said)
            why = f"the forge said {said!r}, which is no state of a pull request"
        except TimeoutError:
            why = f"the forge did not answer in {_FORGE_ANSWERS_WITHIN:.0f}s"
        except Exception as exc:  # noqa: BLE001 — every failure is the one answer: unreadable
            why = redact(" ".join((str(exc) or type(exc).__name__).split()))[:200]
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        if look == 1:
            await asyncio.sleep(_ASK_THE_FORGE_AGAIN_SECONDS)
    return PrSeen(status="unreadable", why=why)


@activity.defn
async def the_pr_ending(inp: PrEndingInput) -> PrSeen:
    """Read-only: whether the pull request ENDED, asked until the answer is not the one the job
    knows. Every other read of the merge watch is about the checks; this one is cheap, and it waits
    for none of them.

    WHILE NOTHING CHANGED IT FAILS ON PURPOSE, and the engine asks again a minute later
    (`workflow._UNTIL_THE_ANSWER_CHANGES`). The retries are the engine's own, so fourteen days of
    asking every minute are three events of the job's history, and a worker that restarts in
    between loses nothing. `BENIGN`: the engine neither counts nor logs it as a failure."""
    seen = await _pr_as_the_forge_says(inp)
    ended = seen.status in ("merged", "closed")
    if ended or (seen.status != inp.known and not inp.only_the_end):
        return seen
    raise ApplicationError(f"{inp.pr_url} is still {seen.status}", type="StillTheSame",
                           category=ApplicationErrorCategory.BENIGN)


@activity.defn
async def pr_ended_by(inp: MergeCheckInput) -> dict:
    """Read-only: who merged (or closed) the pull request, as its forge names them, and whether
    that is the factory's own account (#766) — `{"who": "", "by_the_factory": None}` when the forge
    cannot say. It names the person in the note a job leaves when its pull request was merged or
    closed while it waited; a forge row without the read, or one that fails, leaves the note
    without a name and never fails the ending.

    THE FACTORY'S OWN MERGE IS NOT "OUTSIDE THE JOB" (review of #834): an auto-merge armed earlier
    lands under the factory's account. Whether `who` is that account is known only where the
    deployment names its bot's login (`BEEVERFORGE_BOT_LOGIN`); elsewhere it is `None`, and the
    note says neither."""
    from beeverforge.credentials import bot_identity

    forge = _forge_for(ProjectRegistry().get(inp.project))
    ask = FORGE.ask(forge, "pr_ended_by")
    who = ""
    if ask is not None:
        try:
            who = str(await asyncio.to_thread(lambda: ask(pr=inp.pr_url)) or "").strip()
        except Exception as exc:  # noqa: BLE001 — a name is a courtesy, never the ending's condition
            activity.logger.info("who ended %s is not known: %s", inp.pr_url, str(exc)[:160])
    login = str(bot_identity().login or "").strip().lower()
    return {"who": who, "by_the_factory": (who.lower() == login) if who and login else None}


@activity.defn
async def purge_expired_records() -> str:
    """Delete what the metrics store holds past its period, from the file and not only from the
    reads (#201): conversation messages kept under ADR-0024, invitations, staged suggestions.

    The store's read path already hides an expired row; nothing deleted it, so on a `sqlite`
    deployment every row stayed in the file for ever. A sink that deletes by itself (a table with
    its own TTL) or keeps nothing has no `purge_expired`, and that is said rather than skipped in
    silence. One line in the log either way, so an operator can see the sweep ran and what it did.
    """
    from beeverforge.memory import transcript
    from beeverforge.observability.registry import deployment_metrics_sink, metrics_sink_kind

    # BEFORE ANYTHING IS DELETED: conversation rows written with a 180-day expiry are re-stamped to
    # none, so the first purge after the upgrade does not delete what a person was promised would
    # stay. It raises when the store will not take it, and then nothing is purged - the next tick
    # tries again.
    restamped = await asyncio.to_thread(transcript.keep_forever)
    if restamped:
        activity.logger.info("BEEVERFORGE_CONVERSATIONS_KEPT_FOR_GOOD rows=%d", restamped)
    kind = metrics_sink_kind()
    purge = getattr(deployment_metrics_sink(), "purge_expired", None)
    if not callable(purge):
        activity.logger.info("BEEVERFORGE_METRICS_PURGE kind=%s — this store deletes nothing "
                             "itself (it keeps nothing, or its own TTL deletes expired rows)", kind)
        return f"nothing to purge: the {kind} store does not keep expired rows itself"
    purged = await asyncio.to_thread(purge)
    activity.logger.info("BEEVERFORGE_METRICS_PURGED kind=%s rows=%d", kind, purged)
    return f"purged {purged} expired row(s) from the {kind} store"


@activity.defn
async def back_up_product_state() -> str:
    """Write today's dated archive of what cannot be rebuilt (`beeverforge/backup.py`) into
    `BEEVERFORGE_BACKUP_DIR`, and say what it wrote. The schedule exists only while the directory is
    set; an unset one reaching here (the variable removed since the last boot) is SAID, not a
    failure. A run that could not write raises, so the engine shows it failed and the next day's is
    the retry."""
    from beeverforge import backup

    try:
        report = await asyncio.to_thread(backup.run)
    except backup.NotConfigured as exc:
        activity.logger.info("BEEVERFORGE_BACKUP_SKIPPED %s", exc)
        return f"no backup written: {exc}"
    said = report.said()
    activity.logger.info("BEEVERFORGE_BACKUP_WRITTEN %s", said)
    return said


@activity.defn
async def work_history_projects() -> list[str]:
    """The enabled projects whose work-item history (#934) and delivery (#935) this round reads —
    none at all when the deployment's sink takes none of those models, which is said once and
    costs no tracker and no forge a read.

    THE ROUND IS ONE ACTIVITY PER PROJECT (`WorkHistoryWorkflow`), and this is its first step. It
    was one activity walking every project under one limit: a tracker that hung took the round of
    every project after it. Now a project is its own activity with its own limit."""
    from beeverforge.observability import (
        board_publication,
        delivery,
        publication,
        requirements_publication,
        work_history,
    )
    from beeverforge.observability.registry import deployment_metrics_sink, metrics_sink_kind

    sink = deployment_metrics_sink()
    if not any(publication.takes(sink, m)
               for m in (work_history.MODEL, board_publication.MODEL,
                         requirements_publication.MODEL, *delivery.MODELS)):
        activity.logger.info("BEEVERFORGE_WORK_HISTORY the %s sink takes none of work history, "
                             "the board, delivery nor requirements — nothing is read and "
                             "nothing is published", metrics_sink_kind())
        return []
    try:
        return [p.name for p in ProjectRegistry().list() if p.enabled]
    except Exception as exc:  # noqa: BLE001 — an unreadable registry is said, never a crash
        activity.logger.warning("BEEVERFORGE_WORK_HISTORY could not read the registry (%s)", exc)
        return []


@activity.defn
async def publish_work_history(project_name: str) -> str:
    """One project's work-item history, read within its tracker's budget (#934,
    `observability/work_history.py`), and its merged change requests and releases, read within its
    forge's (#935, `observability/delivery.py`) — each published through the deployment's sink,
    only what changed.

    WITHIN ITS OWN LIMIT: every round stops starting pages `WORK_HISTORY_READ_SECONDS` after the
    activity began (`publication.publish_round`'s `until`), so a slow tracker or forge leaves the
    rest of its pass for the next tick instead of running into the activity's limit and losing
    the rounds it had finished. A page already in flight ends within `gh`'s own timeout.

    ITS OWN READ: the poller's `scan_todo` is not touched. The tracker is read off the event loop,
    and the activity heartbeats while it waits, so a worker that died mid-read is noticed by the
    engine within the heartbeat timeout rather than at the end of the activity's limit."""
    from datetime import UTC, datetime, timedelta

    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.credentials import tracker_token_for
    from beeverforge.factory import bot_token_provider_for
    from beeverforge.observability import (
        board_publication,
        delivery,
        requirements_publication,
        work_history,
    )
    from beeverforge.observability.registry import deployment_metrics_sink
    from beeverforge.paths import project_memory_dir

    def clock() -> datetime:
        return datetime.now(UTC)

    until = clock() + timedelta(seconds=WORK_HISTORY_READ_SECONDS)

    def _one() -> str:
        project = ProjectRegistry().get(project_name)
        tok = tracker_token_for(project)
        provider = None if tok else bot_token_provider_for(project, "tracker")
        sink = deployment_metrics_sink()
        notes: list[str] = []
        # A ROW THAT CANNOT BE BUILT IS A PROJECT THAT COULD NOT BE READ (`None` below): a refused
        # credential or a misconfigured kind publishes `readable: false` for what that row reads,
        # never the last header, which said readable — and the other axis is still read.
        try:
            tracker = build_tracker(project, token=tok, token_provider=provider)
        except Exception as exc:  # noqa: BLE001 — said, and published as unreadable
            tracker = None
            notes.append(f"tracker not built — {type(exc).__name__}: {str(exc)[:160]}")
        try:
            forge = _forge_for(project)
        except Exception as exc:  # noqa: BLE001 — said, and published as unreadable
            forge = None
            notes.append(f"forge not built — {type(exc).__name__}: {str(exc)[:160]}")
        done = work_history.publish_round(
            project.name, tracker=tracker, sink=sink,
            state_path=project_memory_dir(project) / "work-history.json", clock=clock, until=until,
            # the schedule is the cadence; this only stops a second trigger inside the same
            # period from spending the budget twice
            every_seconds=WORK_HISTORY_MIN_SECONDS)
        parts = [f"work history: {done.said} ({done.pages} page(s) read)"]
        for model, part in zip(delivery.MODELS, delivery.publish_round(
                project.name, forge=forge, sink=sink,
                state_dir=project_memory_dir(project) / "delivery", clock=clock,
                until=until, every_seconds=WORK_HISTORY_MIN_SECONDS), strict=True):
            parts.append(f"{model.replace('_', ' ')}: {part.said} ({part.pages} page(s) read)")
        # THE BOARD (#640), on the board row's own cadence (`poll_seconds`), or on this schedule's
        # when the row does not say one: its own read, never the poller's pickup read
        parts.append("board: " + board_publication.publish_project(
            project, sink=sink, fallback_cadence=WORK_HISTORY_MIN_SECONDS).said)
        # THE REQUIREMENTS (#1180), beside the board and under this round's own time limit
        parts.append("requirements: " + requirements_publication.publish_project(
            project, sink=sink, clock=clock, until=until).said)
        return f"{project.name}: " + "; ".join(parts + notes)

    task = asyncio.ensure_future(asyncio.to_thread(_one))
    while True:
        done, _ = await asyncio.wait({task}, timeout=WORK_HISTORY_HEARTBEAT_SECONDS)
        if done:
            break
        with contextlib.suppress(RuntimeError):  # outside an activity context, as a test runs it
            activity.heartbeat(project_name)
    line = task.result()
    activity.logger.info("BEEVERFORGE_WORK_HISTORY %s", line)
    return line


#: How often a project's history read says it is alive while its tracker answers, in seconds.
WORK_HISTORY_HEARTBEAT_SECONDS = 20

#: How long one project's rounds start pages, in seconds (#935): the workflow gives the activity
#: four minutes, and a page already in flight may take two more (`gh`'s own timeout), so the
#: activity ends inside its limit with every round it finished published.
WORK_HISTORY_READ_SECONDS = 2 * 60


#: The shortest time between two rounds of one project's history, in seconds: half the schedule's
#: period, so a trigger by hand right after a scheduled one reads nothing, and a scheduled tick
#: that fires a little early still reads.
WORK_HISTORY_MIN_SECONDS = 7 * 60


@activity.defn
async def reap_previews() -> list[str]:
    """End every preview that should not be up any more (ADR-0050 D10), through the deployment's
    preview runtime — `BEEVERFORGE_PREVIEW_RUNTIME`'s row — and say which, one line each.

    The rules are `beeverforge/preview/reap.py`'s; this composes the world they read: the row's
    `running()` (exited stacks included), every registered project's policy and newest records,
    and the forge's answer about each pull request. On a deployment that names no runtime (`none`)
    nothing runs, and a `starting` record left by a worker that died is still ended."""
    import time

    from beeverforge import preview
    from beeverforge.adapters.preview.compose import log_dir_for, work_root
    from beeverforge.adapters.preview.registry import build_runtime
    from beeverforge.contracts.project import PreviewPolicy
    from beeverforge.observability.query import records_of_kind
    from beeverforge.preview.reap import latest_by_unit, reap
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.io import default_preview_runtime

    def tick() -> list[str]:
        projects = {p.name: p for p in ProjectRegistry().list()}
        return reap(
            build_runtime(default_preview_runtime()),
            policies={n: (p.preview or PreviewPolicy()) for n, p in projects.items()},
            latest_of=lambda name: latest_by_unit(records_of_kind(name, preview.KIND)),
            pr_status=lambda name, url: _forge_for(projects[name]).pr_status(pr=url),
            record=preview.record, now=time.time(), work_root=work_root(),
            log_dir=log_dir_for)

    ended = await asyncio.to_thread(tick)
    activity.logger.info("BEEVERFORGE_PREVIEW_REAPER %s", "; ".join(ended) or "nothing to end")
    return ended


# ── a preview on demand: the steps of `PreviewWorkflow` (ADR-0050 D6; the design on #265, §5.2) ──
#
# THE THIN HALF. What each step DOES is `beeverforge/preview/steps.py`, testable with the engine
# out of the room; what is here is what only an activity has: the runtime built from the
# deployment's kind (never inside the workflow — `plugins._load()` scans site-packages), and a
# HEARTBEAT carrying the step, so a worker that dies mid-build is noticed by the engine within the
# heartbeat timeout rather than after the whole start timeout. Every one runs ONCE (the workflow's
# retry policy): a step retried into a half-created stack is worse than a step that failed and
# said so.

#: How often a long step says it is alive. The workflow's heartbeat timeout is several of these.
PREVIEW_HEARTBEAT_SECONDS = 10.0


async def _heartbeating(step: str, fn):
    """`fn()` in a thread, the activity heartbeating `step` until it returns."""
    work = asyncio.ensure_future(asyncio.to_thread(fn))
    while True:
        done, _ = await asyncio.wait({work}, timeout=PREVIEW_HEARTBEAT_SECONDS)
        if done:
            return work.result()
        activity.heartbeat(step)


def _preview_unit(inp: PreviewStepInput):
    """(project, runtime) of one step — the registry's project and the deployment's row. The
    compose row's start timeout is the operator's, so a build is cut where the card says it is."""
    from beeverforge.adapters.preview.registry import build_runtime

    project = ProjectRegistry().get(inp.project)
    kw = {"start_timeout": inp.start_timeout_minutes * 60} if inp.runtime == "compose" else {}
    return project, build_runtime(inp.runtime, **kw)


def _preview_world():
    """What the steps read and write, with THIS worker's forge construction handed in — the one
    place the worker builds a forge (`_forge_for`)."""
    from beeverforge.preview import steps

    return steps.World(forge_of=_forge_for)


@activity.defn
async def preview_materialise(inp: PreviewStepInput) -> PreviewStepResult:
    """The unit's trees, fresh, on the worker's disk — `starting` on the card from its first
    second, `failed` with why when there is no open pull request or a tree cannot be checked
    out."""
    from beeverforge.preview import steps
    from beeverforge.preview.plan import Refused

    def run():
        project, runtime = _preview_unit(inp)
        return steps.materialise(project, inp.unit, runtime=runtime, world=_preview_world(),
                                 started_by=inp.started_by)

    layout = await _heartbeating("materialise", run)
    if isinstance(layout, Refused):
        return PreviewStepResult(ok=False, why=" ".join(layout.reasons))
    return PreviewStepResult(ok=True, layout=layout)


@activity.defn
async def preview_plan(inp: PreviewPlanInput) -> PreviewStepResult:
    """The admitted plan from the base's shape — or `failed` with every refusal, the deployment's
    cap and the unit's budget among them, and the fresh work directory removed."""
    from beeverforge.preview import steps
    from beeverforge.preview.plan import Refused

    def run():
        project, runtime = _preview_unit(inp.step)
        return steps.plan(project, inp.step.unit, inp.layout, runtime=runtime,
                          world=_preview_world())

    planned = await _heartbeating("plan", run)
    if isinstance(planned, Refused):
        return PreviewStepResult(ok=False, why=" ".join(planned.reasons))
    return PreviewStepResult(ok=True, plan=planned, expires_at=planned.expires_at)


@activity.defn
async def preview_up(inp: PreviewUpInput) -> PreviewStepResult:
    """The plan brought up on the deployment's runtime and judged ready — `live` on the card, or
    `failed` with the service and its last lines."""
    from beeverforge.preview import steps

    def run():
        project, runtime = _preview_unit(inp.step)
        return steps.up(project, inp.step.unit, inp.plan, runtime=runtime, world=_preview_world())

    result = await _heartbeating("up", run)
    if result.ok:
        try:
            # BOUNDED, BECAUSE NOTHING BEATS FOR IT: a tracker told once per card must not be
            # what has the engine call a stack that came up dead (`_SAID_UP_WITHIN`)
            await asyncio.wait_for(
                asyncio.to_thread(_the_preview_is_up, inp.step.project, inp.step.unit),
                timeout=_SAID_UP_WITHIN)
        except TimeoutError:
            activity.logger.warning(
                "BEEVERFORGE_PREVIEW_TELLING_CUT %s %s — saying the preview is up outlived %ss; "
                "the step answers that it is up, and the telling is left to finish on its own",
                inp.step.project, inp.step.unit, _SAID_UP_WITHIN)
    return PreviewStepResult(ok=result.ok, why=result.why, expires_at=inp.plan.expires_at)


def _the_preview_is_up(project_name: str, token: str) -> list[str]:
    """A preview just came up: said on each of its cards, in the thread that already says "PR
    ready for review", and to the product role (`events.preview_up`) — the cards told (#405).

    BEFORE THIS NOBODY WAS TOLD. The record went `live` and the card showed buttons to whoever
    happened to open it; the product role's sentence for it had no producer. Now the preview's own
    step says it, once per start (the step runs once; the event is keyed by the start).

    THE LINK OPENS THE PANEL, NEVER THE PREVIEW'S OWN HOST: the preview's URL carries a key, and a
    key written into a tracker is a credential everybody who reads the board holds
    (`preview/live.py`).

    A REQUIREMENT'S CARDS ARE TOLD ONLY WHEN THEY ALL LIVE IN THIS PROJECT'S REPOSITORY. The
    record keeps card NUMBERS, and two cards of one requirement in two repositories can share one
    (ADR-0050 D5's measured limit): a comment addressed by number alone could land on another
    repository's issue. The product role is still told, by card.

    NEVER RAISES: the preview is up whatever the telling does. And never holds the step: its
    caller waits `_SAID_UP_WITHIN` and answers, and what is still being told then is told in the
    background — once, the step having run once."""
    from beeverforge import preview
    from beeverforge.preview import demand, live
    from beeverforge.product import events

    try:
        project = ProjectRegistry().get(project_name)
        found = preview.latest(project_name, token)
    except Exception as exc:  # noqa: BLE001 — see above
        activity.logger.warning("could not read the preview of %s %s to say it is up (%s)",
                                project_name, token, str(exc)[:160])
        return []
    if found is None or not live.is_up(found):
        return []
    language = getattr(project, "language", None)
    from beeverforge.product.config import repo_match

    own = demand.repo_of_project(project)
    one_repo = not token.startswith("req") or all(
        not r or bool(repo_match(r, own)) for r in demand.repos_of(project, found).values())
    told: list[str] = []
    for card in found.cards:
        link = live.route(project_name, card)
        if one_repo:
            try:
                _queued(project, _tracker_for(project)).comment(
                    card, live.comment(found, link=link, language=language))
                told.append(card)
            except Exception as exc:  # noqa: BLE001 — the card misses a comment, said
                activity.logger.warning("BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the preview is "
                                        "up and the card does not say so (%s)", project_name,
                                        card, str(exc)[:160])
        try:
            events.preview_up(project, card=card, url=link,
                              key=f"{token}@{found.started_at}")
        except Exception as exc:  # noqa: BLE001 — the role's telling is additive
            activity.logger.warning("the product role was not told that %s %s is up (%s)",
                                    project_name, card, str(exc)[:160])
    return told


@activity.defn
async def preview_watch(inp: PreviewStepInput) -> str:
    """One look at a live unit: `running`, `failed` (recorded, with the exposed services' last
    lines) or `gone`."""
    from beeverforge.preview import steps

    def run():
        project, runtime = _preview_unit(inp)
        return steps.watch(project, inp.unit, runtime=runtime, world=_preview_world())

    return await _heartbeating("watch", run)


@activity.defn
async def preview_logs(inp: PreviewStepInput) -> list[str]:
    """Every service's log, kept where the card links to — before ANY down."""
    from beeverforge.preview import steps

    def run():
        project, runtime = _preview_unit(inp)
        return steps.logs(project, inp.unit, runtime=runtime)

    return await _heartbeating("logs", run)


@activity.defn
async def preview_down(inp: PreviewStepInput) -> list[str]:
    """The unit taken down — containers, its volumes, the images it built, its network, its work
    directory — and `ended` on the card with why, unless it is about to start again."""
    from beeverforge.preview import steps

    def run():
        project, runtime = _preview_unit(inp)
        return steps.down(project, inp.unit, runtime=runtime, world=_preview_world(), why=inp.why,
                          record=inp.record)

    return await _heartbeating("down", run)


def _forge_for(project):
    """The project's forge — chosen by the REGISTRY, never named here.

    THE single construction point on the worker: six activities built one independently, each
    repeating the same repo fallback and the same token dance. A client on another forge now
    changes one registry value and nothing in this file."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import forge_token_for
    from beeverforge.factory import bot_token_provider_for

    # PER PROJECT, because one deployment hosts N projects and they no longer share a forge. The
    # process-wide `forge_token()` that stood here is a GitHub credential on every deployment that
    # sets BEEVERFORGE_BOT_TOKEN, and this is the helper EVERY forge read in this file goes through.
    tok = forge_token_for(project)
    return build_forge(project, token=tok,
                       token_provider=None if tok else bot_token_provider_for(project, "forge"))


def _forge_of_the_card(project, issue: str):
    """The project's forge standing in the repository `issue`'s change is in (C-18, #1288): a
    pipeline, its runs and the history they are judged against are one repository's, and asked of
    the project's own, the run of a card of another one never happens."""
    from beeverforge.runtime.card_repo import names_a_repository

    if not names_a_repository(project, issue or ""):
        return _forge_for(project)
    view, key = _runner_view(project, issue)
    return _forge_for(project if key == project.name else view)


def _mergeable_word(forge, inp: MergeCheckInput) -> str:
    """The forge's mergeability word, carrying `@<sha>` when the caller asked for the head it
    was read on (`with_head`): the self-heal merges at that commit and no other."""
    if not inp.with_head:
        return forge.mergeable_state(pr=inp.pr_url)
    ask = asked(forge, "mergeable_state_at")
    if ask is not None:
        return ask(pr=inp.pr_url)
    state = forge.mergeable_state(pr=inp.pr_url)
    if state in ("clean", "unstable"):
        head = head_sha_of(forge, inp.pr_url)
        return f"{state}@{head}" if head else state
    return state


@activity.defn
async def pr_mergeable_state(inp: MergeCheckInput) -> str:
    """Read-only: the PR's mergeability ('clean'/'behind'/'blocked'/'dirty'/'unstable'/'unknown')
    so the merge-watch can KEEP A BEHIND PR FRESH instead of waiting on a merge that never fires
    (busy-main starvation). Worker (gh + creds)."""
    forge = _forge_for(ProjectRegistry().get(inp.project))
    word = await asyncio.to_thread(_mergeable_word, forge, inp)
    state, _head = mergeable_state_at(word)
    # THE NAMED CHECK, ASKED HERE AND NOT IN AN ACTIVITY OF ITS OWN (#1200). A pull request that
    # waits on a person is read every poll for up to the merge deadline: a second activity would
    # add its events to the history of every project, those naming no check included. And the
    # answer replays as recorded (`clean` in a history from before), where a `patched()` gate
    # memoises its first answer and never fires for a job already parked.
    #
    # IN TWO ASKS, SO THE RESULT RIDES ON ONE: the watch hands a poll no result, only its word that
    # NOT VERIFIED alone holds it (`may_settle`). The first ask reads the manifest and the head,
    # neither of which needs the result, and answers `THE_NAMED_CHECK_PASSED` when the check
    # passed; only then does the watch ask again with the result, for the holds read off it.
    #
    # ONLY ON THE FORGE'S `clean`, NEVER ON `unstable`: GitHub calls a pull request unstable when
    # its required checks passed and one it does not require is pending or red. The named check
    # stands for the factory's own review, not for every other check on the head, and on a
    # repository that requires few checks (or none) `unstable` is a check nobody has seen land.
    if not inp.may_settle or state != "clean":
        return word
    try:
        if inp.result is None:
            passed = await asyncio.to_thread(_the_named_check_passed, inp.project, inp.pr_url)
            return THE_NAMED_CHECK_PASSED if passed else word
        said = await asyncio.to_thread(_settled_by_the_named_check, inp.project, inp.pr_url,
                                       inp.result)
    except Exception as exc:  # a read that fails settles nothing: the forge's own word stands
        activity.logger.warning("could not ask the named check on %s (%s)", inp.pr_url,
                                str(exc)[:160])
        return word
    if settled_at(said):
        return said  # `settled@<sha>`: the head the check passed on, which the merge is pinned to
    return HELD_WHATEVER_A_CHECK_SAYS if said == "held" else word


@activity.defn
async def update_pr_branch(inp: MergeCheckInput) -> str | bool:
    """Bring a BEHIND PR up to date with its base via GitHub's update-branch API, so auto-merge
    can proceed — the self-heal for a PR that keeps falling behind other developers' merges.
    Best-effort: `""` on any error (the loop then escalates rather than looping forever).

    THE HEAD COMMIT THE UPDATE LEFT IS RETURNED when it can be read (`head_sha_of`), so the merge
    watch pins the commit the factory itself pushed rather than whatever the forge reads on its
    next poll (#1303); `"updated"` when the head, or the one before the
    update, could not be read. A forge that is slow to show
    a pushed commit declares its schedule (`push_shows_seconds`); otherwise it is read once. A
    history recorded before this activity returned a string holds `True`/`False`, which the `bool`
    side of its annotation lets Temporal decode; the workflow reads a truthy bool as "updated,
    head unknown", as it did."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> str:
        before = head_sha_of(forge, inp.pr_url)
        if not forge.update_branch(pr=inp.pr_url):
            return ""
        if not before:
            return "updated"  # the head read now may still be the one the update replaces
        # A FORGE THAT ANSWERS WHEN ACCEPTED, NOT WHEN THE NEW COMMIT SHOWS, declares how long
        # to wait between reads (`push_shows_seconds`): ask again while it still reads the head
        # the update replaced, so a stale read never pins the commit the factory replaced (#1303).
        for wait in (0, *getattr(forge, "push_shows_seconds", ())):
            if wait:
                time.sleep(wait)
            left = head_sha_of(forge, inp.pr_url)
            if left and left != before:
                return left
        return "updated"

    return await asyncio.to_thread(_do)


@activity.defn
async def pr_head_sha(inp: MergeCheckInput) -> str:
    """Read-only: the commit a pull request's head is at, or `""` when it cannot be read.

    The merge watch asks this after a pinned merge was refused, to tell a branch that moved (the
    commit checked is no longer the head: hold) from a passing refusal (a 502 or a rate limit: poll
    again) (#1303). Worker (gh + creds)."""
    forge = _forge_for(ProjectRegistry().get(inp.project))
    return await asyncio.to_thread(head_sha_of, forge, inp.pr_url)


@activity.defn
async def run_the_expired_build_again(inp: MergeCheckInput) -> str:
    """Ask the forge to run again the required build of a pull request whose result expired when
    the base moved. `""` when it took the request, else its own sentence: a refusal is an answer,
    which the watch counts and a person is told (`JobWorkflow._an_expired_build_is_run_again`)."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> str:
        try:
            forge.run_expired_again(pr=inp.pr_url)
            return ""
        except Exception as exc:  # noqa: BLE001 — see the docstring
            said = str(exc).strip() or f"{type(exc).__name__} with no message"
            activity.logger.warning("BEEVERFORGE_EXPIRED_BUILD_NOT_RUN %s — %s", inp.pr_url, said)
            return said[:600]

    return await asyncio.to_thread(_do)


@activity.defn
async def look_at_the_main_line(inp: MainLookInput) -> MainLook:
    """Where the main line stands, for a card that waits for it, and whether the card's own work is
    worth running on it now (`MainLook.go`). One question to the forge and one file of this
    deployment's; no box and no checkout. A line that could not be read has not moved."""
    return await asyncio.to_thread(_look_at_the_main_line, inp)


def _look_at_the_main_line(inp: MainLookInput) -> MainLook:
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.orchestrator import base_red_hold
    from beeverforge.preview.demand import ls_remote

    project, waits = ProjectRegistry().get(inp.project), inp.waits
    repo, _ = _ref_repo(project, inp.issue)
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    tip = ls_remote(clone_url_for(project, repo, token=token), waits.base) or ""
    if not tip or tip == waits.commit:
        return MainLook(commit=tip)
    # ANOTHER CARD OF THE PROJECT MAY HAVE BEEN THERE FIRST: what it found red on this very commit
    # is red for this one too, and is not run again for each card
    hold = base_red_hold.load(base_red_hold.key_of(project, inp.issue))
    mine = [r for r in hold.reds if r.test in waits.tests] if hold is not None else []
    return MainLook(commit=tip, go=not (mine and all(r.base == tip for r in mine)))


@activity.defn
async def go_on_after_main(inp: AfterMainInput) -> RunResult:
    """The card's work run on today's main line (`JobRunner.after_main`): no agent, and nothing
    pushed. Idempotent as a re-review is, by its own suffix."""
    run_id = f"{activity.info().workflow_run_id}-m{inp.attempt}"
    applied = _this_activitys_event("handed-back")
    return await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied, _run_after_main(inp, run_id)),
        f"{inp.project}#{inp.issue} after-main", stop=Stop(), box=inp)


def _run_after_main(inp: AfterMainInput, run_id: str | None = None) -> RunResult:
    project = ProjectRegistry().get(inp.project)
    if not installed_box_traits(inp.sandbox).remote:
        view, repo_key = _runner_view(project, inp.issue)
        runner = _hearing_the_stop(build_runner(
            view, inp.issue, sandbox=inp.sandbox,
            image=_resolved_image(project, sandbox=inp.sandbox), review=False,
            repo_key=repo_key, change=inp.change, branch_prefix=inp.branch_prefix,
            **_its_branch(project, inp.issue)))
        runner.a_watch_follows = True
        return runner.after_main(inp.issue, inp.pr_url, inp.decided)

    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.runtime.boxed_job import BoxConfig

    repo, _ = _ref_repo(project, inp.issue)

    def box(references):
        return BoxConfig(
            project=inp.project, issue=inp.issue, repo=repo,
            board_owner=project.tracker.options.get("board_owner"),
            board_number=project.tracker.options.get("board_number"),
            tracker_kind=project.tracker.kind,
            forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
            tracker_options=box_options(project, "tracker", references=references),
            forge_options=box_options(project, "forge", references=references),
        )

    return _remote_launch(
        project, inp.sandbox, box, variant="-after-main",
        extra_env={"BEEVERFORGE_PR": inp.pr_url, "BEEVERFORGE_AFTER_MAIN": "1",
                   **_the_change_env(inp.change), **_the_prefix_env(inp.branch_prefix),
                   **_the_decided_env(inp.decided)},
        journal=journal_for(events_file(project, inp.issue), dedup=True),
        timeout=LAUNCHER_TIMEOUT, run_id=run_id)


@activity.defn
async def run_its_checks_on_todays_main(inp: MergeCheckInput) -> str:
    """THE FORGE'S CHECKS OF A CARD THAT WAITED, RUN AGAIN ON TODAY'S MAIN LINE: `""` when the forge
    took it, else its own sentence. Until it did, the result that stands there is of the line as it
    was, and nobody reads it as the card's.

    ON A FORGE THAT BUILDS A PULL REQUEST ON TODAY'S BASE BY ITSELF (the one that says which results
    expired when the base moved) the red builds are queued again, and the branch does not move. On
    any other a new run of the old build is of the old base too, so the branch is brought up to
    date, which starts its checks."""
    forge = _forge_for(ProjectRegistry().get(inp.project))
    return await asyncio.to_thread(_its_checks_run_again, forge, inp.pr_url)


#: How many times the red checks of one pull request are asked for in one go: a forge runs the first
#: ones it read, and names the ones it left.
_RERUNS_IN_A_GO = 5


def _its_checks_run_again(forge, pr_url: str) -> str:
    from beeverforge.adapters.forge.base import RerunRefused, rerun_failed_of

    expires = FORGE.ask(forge, "run_expired_again")
    try:
        if not callable(expires) and forge.update_branch(pr=pr_url):
            return ""
        for _ in range(_RERUNS_IN_A_GO):
            reran = rerun_failed_of(forge, pr_url)
            if isinstance(reran, RerunRefused):
                return str(reran)[:600] or type(reran).__name__
            if reran is None or not reran.left or not reran:
                break
        if callable(expires):
            expires(pr=pr_url)
        return ""
    except Exception as exc:  # noqa: BLE001 — a refusal is an answer: the watch asks again
        said = str(exc).strip() or f"{type(exc).__name__} with no message"
        activity.logger.warning("BEEVERFORGE_CHECKS_NOT_RUN_AGAIN %s — %s", pr_url, said)
        return said[:600]


@activity.defn
async def force_merge_pr(inp: MergeCheckInput) -> bool:
    """Merge NOW, bypassing the up-to-date gate — the executable 'merge it now' option a human
    picked on a starving PR. True on success; False if even admin merge is refused (stays
    parked). Worker (gh + creds)."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> bool:
        try:
            if inp.head:
                # THE MERGE A NAMED CHECK SETTLED, AT THE HEAD IT PASSED ON (#1200): refused, and
                # read again at the next poll, if a push moved the head since
                force_merge_at(forge, inp.pr_url, inp.head)
            else:
                forge.force_merge(pr=inp.pr_url)
            return True
        except Exception as exc:  # noqa: BLE001 — refusal is an answer; it parks
            activity.logger.warning("admin merge refused for %s (%s) — the PR stays parked",
                                    inp.pr_url, exc)
            return False

    return await asyncio.to_thread(_do)


@activity.defn
async def withdraw_the_arming(inp: MergeCheckInput) -> str:
    """Withdraw the merge armed on a pull request and read the withdrawal back
    (`forge.base.withdraw_before_a_push`): `""` when none stands now, else the words that say why
    one does. For a person's Merge that does not stand after a wait for the main line."""
    from beeverforge.adapters.forge.base import withdraw_before_a_push

    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> str:
        try:
            withdraw_before_a_push(forge, inp.pr_url)
            return ""
        except Exception as exc:  # noqa: BLE001 — an answer, said to a person
            return str(exc).strip()[:300] or type(exc).__name__

    return await asyncio.to_thread(_do)


@activity.defn
async def merge_cannot_be_pinned(inp: MergeCheckInput) -> str:
    """Why the merge watch cannot pin a merge on this project's forge, or `""` when it can.

    `pinned_merge`'s declared `instead` is that the merge the watch would make is not made and the
    card waits for a person; the watch holds with this sentence rather than calling a forge that
    would refuse for ever or polling to the merge deadline in silence (#1303). Read-only, worker
    (registry + forge credential)."""
    forge = _forge_for(ProjectRegistry().get(inp.project))
    return "" if can_pin_a_merge(forge) else cannot(forge, "pinned_merge")


@activity.defn
async def merge_pr_now(inp: MergeCheckInput) -> bool:
    """Land the PR a human just approved at the merge gate (#68). True on success.

    `forge.merge_pr`, NOT `force_merge` — and that distinction is the whole of this function.
    `force_merge_pr` above uses `gh pr merge --admin`, which rides through the client's OWN branch
    protection: their required reviews, their required checks. It is correct THERE because it
    fires only on a PR already reported clean, where there is nothing left to bypass. Here a
    person is answering a gate on a PR that may still be blocked, and the platform must not be the
    way somebody gets around a rule their own organisation set.

    REFUSAL IS AN ANSWER, returned rather than raised, exactly as `force_merge_pr` does — the
    caller turns False into a parked question naming branch protection, because a merge button
    that quietly does nothing is the failure this card exists to end."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> bool:
        try:
            merge_pr_at(forge, pr=inp.pr_url, head=inp.head)
            return True
        except Exception as exc:  # noqa: BLE001 — refusal is an answer; the caller asks again
            activity.logger.warning("merge refused for %s (%s) — the human is told why",
                                    inp.pr_url, exc)
            return False

    return await asyncio.to_thread(_do)


@activity.defn
async def merge_pr_saying_why(inp: MergeCheckInput) -> str:
    """Land the pull request; answer `""` on success and the forge's OWN SENTENCE on a refusal.

    A SECOND ACTIVITY RATHER THAN A WIDER RETURN ON THE ONE ABOVE, and that is a replay
    constraint rather than a preference: activity RESULTS are recorded in history, so a job parked
    at the merge gate today has a `false` in its history that a `str`-shaped reader cannot
    deserialise. The old activity stays, exactly as it is, for those jobs; new runs take this one
    behind `workflow.patched`.

    WHY THE SENTENCE AT ALL (ADR-0049 D4). The caller turned `False` into a parked question that
    NAMES A CAUSE IT DID NOT MEASURE — "most likely branch protection this App cannot satisfy" —
    and on a forge that is a directory on this machine there is no branch protection to satisfy.
    The true refusal is git's, it names the file, and the person is standing in the repository it
    is about. It is an improvement for every row: a GitHub refusal's real message beats a guess
    about it too.

    THE SENTENCE IS THE PROVIDER'S, TRUNCATED ONLY AT A LENGTH A PARK CAN CARRY. Nothing here
    rewrites it — the whole point is that git names the file and this platform does not."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> str:
        try:
            merge_pr_at(forge, pr=inp.pr_url, head=inp.head)
            return ""
        except Exception as exc:  # noqa: BLE001 — refusal is an answer; the caller asks again
            said = str(exc).strip() or f"{type(exc).__name__} with no message"
            activity.logger.warning("merge refused for %s — %s", inp.pr_url, said)
            return said[:2000]

    return await asyncio.to_thread(_do)


@activity.defn
async def complete_the_commit(inp: MergeCheckInput) -> str:
    """Ask the forge to merge the pull request AT THE COMMIT THAT WAS READ, `inp.head`
    (`base.complete_at`). `""` when the forge took the request, which is not a merge: the caller
    reads the pull request again. `THE_HEAD_MOVED` when its head is another commit, and otherwise
    the forge's own sentence: every refusal is an answer, never an exception."""
    from beeverforge.adapters.forge.base import TheHeadMoved, complete_at

    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> str:
        try:
            complete_at(forge, inp.pr_url, inp.head)
            return ""
        except Exception as exc:  # noqa: BLE001 — the caller counts it, and tells a person
            said = str(exc).strip() or f"{type(exc).__name__} with no message"
            activity.logger.warning("BEEVERFORGE_COMMIT_NOT_MERGED %s at %s — %s", inp.pr_url,
                                    inp.head, said)
            return THE_HEAD_MOVED if isinstance(exc, TheHeadMoved) else said[:600]

    return await asyncio.to_thread(_do)


@activity.defn
async def what_holds_the_merge(inp: MergeAskedInput) -> MergeHold | None:
    """What the project's merge policy leaves to a person of a change the Tech Lead asks the job to
    merge, or None (`runtime/merge_asked.py`, which the session asks before it does)."""
    from beeverforge.runtime import merge_asked

    project = ProjectRegistry().get(inp.project)
    return await asyncio.to_thread(merge_asked.what_holds, project, inp.result,
                                   after_a_pass=inp.after_a_pass)


@activity.defn
async def the_commit_it_is_at(inp: MergeCheckInput) -> str:
    """The commit a pull request is at now, or the one that went in when it is merged; "" when the
    forge could not say (`base.change_refs_of`)."""
    from beeverforge.adapters.forge.base import change_refs_of

    forge = _forge_for(ProjectRegistry().get(inp.project))
    refs = await asyncio.to_thread(change_refs_of, forge, pr=inp.pr_url)
    return refs.head if refs is not None else ""


@activity.defn
async def only_the_factorys(inp: WhoseCommitsInput) -> str | bool | None:
    """Whether a pass a restart cut may be taken for a correction (#1303, F2; #1303 sixth
    reading, G1): every commit of `inp.pr_url` after `inp.first_read` is the factory's, as
    `only_the_factory_pushed` reads it off the forge's own list (`base.commits_of`) — None when
    that list could not be read, OR WHEN IT DOES NOT REACH THE HEAD READ AT THE SAME MOMENT
    (`base.change_refs_of`): answering for commits that stop short of the one now at the tip is
    answering for a push this walk never saw. The forge is also asked directly which identity it
    pushes as (`base.whoami_of`), where it can say; "" (GitHub cannot) falls back to the one
    commit first read.

    TRUE IS NOT ENOUGH, so it is not what is said: the caller needs the HEAD this answered for, to
    tell a later push at another commit from the one it read. True becomes that head; False and
    None travel unchanged."""
    from beeverforge.adapters.forge.base import change_refs_of, commits_of, whoami_of
    from beeverforge.orchestrator.only_the_factory_pushed import all_the_factorys

    forge = _forge_for(ProjectRegistry().get(inp.project))
    # THE HEAD FIRST, THEN THE LIST: a list that does not reach the head answers for none of it,
    # and what is answered for is that head, which the reading after it must be the reading of
    refs = await asyncio.to_thread(change_refs_of, forge, pr=inp.pr_url)
    commits = await asyncio.to_thread(commits_of, forge, pr=inp.pr_url)
    head = refs.head if refs is not None else ""
    if commits is None or not head or head not in {c.sha for c in commits}:
        return None
    ours = await asyncio.to_thread(whoami_of, forge)
    told = all_the_factorys(commits, first_read=inp.first_read, known=inp.known, ours=ours or "")
    return head if told else told


@activity.defn
async def a_commit_from_outside(inp: WhoseCommitsInput) -> OutsideCommit | None:
    """WHETHER SOMEBODY PUSHED ONTO A PULL REQUEST AFTER THE COMMIT THE REVIEW READ (`first_read`
    here is that commit, `known` what the factory left on the branch since): the newest commit that
    is not the factory's, and who made it. None for every other answer: the head is the one that
    was read, every newer commit is the factory's (`newest_from_outside`), or it cannot be told,
    which is logged and nothing is written on it. Read-only; asks the forge only for its head, its
    commits and the identity it pushes as."""
    from beeverforge.adapters.forge.base import change_refs_of, commits_of, whoami_of
    from beeverforge.credentials import bot_identity
    from beeverforge.orchestrator.only_the_factory_pushed import made_by, newest_from_outside

    found, why, bot = None, "the newest commit does not say", bot_identity()
    try:
        forge = _forge_for(ProjectRegistry().get(inp.project))
        refs = await asyncio.to_thread(change_refs_of, forge, pr=inp.pr_url)
        if refs is not None and refs.head == inp.first_read:
            return None
        commits = refs and await asyncio.to_thread(commits_of, forge, pr=inp.pr_url)
        if refs is not None and commits is None and refs.head in inp.known[-1:]:
            return None     # no list to look beneath it in, and the head is the one we left
        if not commits or refs.head not in {c.sha for c in commits}:
            why = "the forge did not say its head, or its commits up to that head"
        else:
            ours = await asyncio.to_thread(whoami_of, forge) or ""
            found = newest_from_outside(commits, head=refs.head, read=inp.first_read,
                                        known=inp.known, bot=bot, ours=ours)
    except Exception as exc:  # cannot tell is not a push: say why, go on
        why = str(exc)[:200]
    if found is None:
        activity.logger.warning("who pushed onto %s since the review read %s cannot be told (%s)",
                                inp.pr_url, inp.first_read[:10], why)
    return OutsideCommit(commit=found.sha, author=made_by(found, bot)) if found else None


@activity.defn
async def close_pr(inp: MergeCheckInput) -> bool:
    """Close the PR a human discarded at the merge gate, WITHOUT merging (#68).

    Nothing is deleted: `gh pr close` leaves the branch and its commits exactly where they are, so
    discard is reversible and does not deserve the password gate a production release has. Said
    out loud because 'discard' sounds destructive and a human reading the button deserves to know
    it is not."""
    forge = _forge_for(ProjectRegistry().get(inp.project))

    def _do() -> bool:
        try:
            forge.close_pr(pr=inp.pr_url)
            return True
        except Exception as exc:  # noqa: BLE001 — the job is ending either way; say why
            activity.logger.warning("could not close %s (%s) — the job still frees the floor, so "
                                    "the PR may be left open on the forge", inp.pr_url, exc)
            return False

    return await asyncio.to_thread(_do)


def _the_pass_is_called(kind: str, inp: CiRepairInput | AdjustInput | ReviewPassInput) -> str:
    """The name a launcher knows a pass over the pull request by: the job, the kind of pass, which
    one it is, and after a worker went away (#1125) which time, so that the pass done again is not
    answered with the stopped task of the one that was lost."""
    name = f"{activity.info().workflow_run_id}-{kind}{inp.attempt}"
    return f"{name}-w{inp.done_again}" if inp.done_again else name


@activity.defn
async def adjust_pr(inp: AdjustInput) -> RunResult:
    """One repair pass against a HUMAN's own words, on the same branch and the same PR (#68).

    The same machinery as `repair_ci` — `machine.repair_ci` checks out the existing branch, runs
    one agent pass, commits and pushes — with the person's sentence in the prose slot instead of a
    CI log. Same per-attempt idempotency scoping, and for the same reason: a genuine second pass
    must launch a fresh task rather than reconcile the first one's stale STOPPED result."""
    run_id = _the_pass_is_called("a", inp)
    applied = _this_activitys_event("handed-back")
    return _a_retry_cannot_say_unchanged(await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied, _run_adjust(inp, run_id)),
        f"{inp.project}#{inp.issue} adjust", stop=Stop(), box=inp
    ))


def _run_adjust(inp: AdjustInput, run_id: str | None = None) -> RunResult:
    """The human's instruction reaches the agent through the SAME slot a CI log does.

    THEIR WORDS, AND ONLY THEIR WORDS. The framing — "this is not a build failure, it is a review
    comment, make exactly the change asked for" — was written HERE and glued to the person's
    sentence, so the harness received one string, fenced the whole of it as data and closed it
    with its own "the validations reported above FAILED — do not change the tests" (#205). The
    machine writes that framing now (`JobRunner.repair_ci(human=True)`), apart from the words it
    is about; and because what arrives there is the bare comment, an EMPTY one is finally refused
    by the door that says "the review comment was empty" — a briefing was never empty."""
    repair = CiRepairInput(project=inp.project, issue=inp.issue, pr_url=inp.pr_url,
                           branch_prefix=inp.branch_prefix,
                           sandbox=inp.sandbox, attempt=inp.attempt, change=inp.change,
                           main_in=inp.main_in)
    if inp.source == REVIEW_THREAD:
        carried, held = _the_review_comments(inp)
        if held is not None or carried is None:
            return held
        result = _run_ci_repair(repair, run_id, ci_log=carried.words, given=carried.given)
        from beeverforge.techlead import TREE

        if result.state == JobState.ON_HOLD and result.hold_cause == TREE:
            # THE NOTE ABOVE SAID WHAT THIS PASS CARRIES, AND NO AGENT RAN (#623): the card's
            # branch is out in another working tree, which stops the pass at `prepare`, after the
            # note. Said on the pull request too, so "pass N carries …" does not stand alone, and
            # the resumed pass's note under the same number reads as the one that ran. Not the
            # card's sentence: it carries the person's local paths, and on a hosted forge the
            # pull request may be public (review of 83973c2).
            _say_on_the_pull_request(
                _forge_for(ProjectRegistry().get(inp.project)), inp.pr_url,
                f"Adjust pass {inp.attempt} did not run, so no agent saw these comments: the "
                f"card's branch is checked out in another working tree. The card says which one "
                f"and how to free it; the pass runs on resume.")
        if (result.state == JobState.ON_HOLD and result.stop is not None
                and result.stop.code == stops.CONFLICT_WHILE_IT_WAITED):
            # the base came in first and its conflict was not resolved (`JobRunner.repair_ci`)
            _say_on_the_pull_request(
                _forge_for(ProjectRegistry().get(inp.project)), inp.pr_url,
                f"Adjust pass {inp.attempt} did not reach these comments: this change conflicts "
                f"with its base, and the conflict was not resolved. Ask for them again once it is.")
        return result
    said = (inp.instruction or "").strip()
    if inp.source == THE_BASE_MOVED:    # a conflict is all this pass is for
        return _run_ci_repair(repair, run_id, ci_log=said, conflict=True)
    # the threads take what the person's words and the rest of the prompt leave (`threads._room`)
    handed = threads.beside(
        said, lambda: _forge_for(ProjectRegistry().get(inp.project)), inp.pr_url,
        around=lambda: around_a_pass(ProjectRegistry().get(inp.project), inp.issue),
        whole=threads.MAX_CHARS)
    return _run_ci_repair(repair, run_id, ci_log=handed.words, given=handed.given)


def _the_review_comments(inp: AdjustInput) -> tuple[threads.Carried | None, RunResult | None]:
    """`(what the pass carries, None)`, or `(None, a hold)` when there is nothing to (#330).

    READ HERE, WHEN THE PASS STARTS, not when the person pressed the button: the row checked a
    moment ago, and a thread resolved since then must not be sent to an agent.

    NOTHING TO CARRY LAUNCHES NOTHING. A forge that cannot list the comments, or a pull request
    whose threads are all resolved, ends the pass before any agent runs, with the reason said on
    the pull request, where the person who commented is. The hold carries `merge_refused` and
    `code_changed=False`, the marks the empty-instruction hold carries: the pull request is as it
    was, and the verdict still describes it.

    WHAT THE PASS TAKES IS SAID ON THE PULL REQUEST FIRST (`threads.what_was_carried`), by author
    and line, so a reader can tell which comments reached the agent."""
    from beeverforge.adapters.forge.base import CommentsNotListed, review_comments_of

    forge = _forge_for(ProjectRegistry().get(inp.project))
    found = review_comments_of(forge, inp.pr_url)
    if isinstance(found, CommentsNotListed) or not found:
        why = (str(found) if isinstance(found, CommentsNotListed) else
               "nothing people wrote on it still stands: every thread is resolved and no request "
               "for changes is open")
        _say_on_the_pull_request(forge, inp.pr_url,
                                 f"Adjust pass {inp.attempt} did not run: {why}.")
        return None, RunResult(
            ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=inp.pr_url, merge_refused=True,
            code_changed=False, note=f"no review comment was sent to an agent — {why}",
            stop=stops.of(stops.NO_COMMENT_TO_ACT_ON, pull_request=inp.pr_url))
    carried = threads.brief_of(found, around=lambda: around_a_pass(
        ProjectRegistry().get(inp.project), inp.issue))
    _say_on_the_pull_request(forge, inp.pr_url, threads.what_was_carried(
        carried, by=inp.by, pass_number=inp.attempt))
    return carried, None


def _say_on_the_pull_request(forge, pr_url: str, body: str) -> None:
    """A comment on the pull request, best-effort: the pass is the act, and the note about it
    must not be what stops it."""
    _unless_stopped("comment on the pull request")  # outside the `try`: no lost comment, a stop
    try:
        forge.review_pr(pr=pr_url, event="comment", body=body)
    except Exception as exc:  # noqa: BLE001 — the note is lost, the pass is not
        activity.logger.warning("could not comment on %s (%s): %s", pr_url, str(exc)[:160],
                                body[:160])


@activity.defn
async def answer_review_threads(inp: AnswerThreadsInput) -> list[ThreadAnswer]:
    """Reply on the review threads a pass answered, and resolve those that may be (#1273): what is
    left to do comes back, for the merge watch's next poll (`review/threads.py::answer`)."""
    return await asyncio.to_thread(lambda: threads.answer(
        _forge_for(ProjectRegistry().get(inp.project)), inp.pr_url, inp.answers))


@activity.defn
async def review_pr(inp: ReviewPassInput) -> RunResult:
    """Re-run the independent reviewer on the open PR as it stands, because a person asked (#181).

    Same machinery, same box, one difference that matters everywhere: it writes nothing. So it
    needs no `instruction` slot, cannot conflict with a repair on the same PR (its own variant and
    idempotency suffix), and the verdict it brings back REPLACES the one the gate was showing."""
    run_id = _the_pass_is_called("v", inp)
    applied = _this_activitys_event("handed-back")
    return await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied,
                                    _run_review_pass(inp, run_id)),
        f"{inp.project}#{inp.issue} re-review", stop=Stop(), box=inp
    )


def _run_review_pass(inp: ReviewPassInput, run_id: str | None = None) -> RunResult:
    project = ProjectRegistry().get(inp.project)
    repo, _ = _ref_repo(project, inp.issue)  # C-18: it reads where the card's PR lives
    if not installed_box_traits(inp.sandbox).remote:  # a local box reads it inline
        view, repo_key = _runner_view(project, inp.issue)
        # `review=True`, ALWAYS. The repair path builds its runner with `review=False` because
        # its job is to write; here the reviewer IS the job, and a runner assembled without one
        # would answer "this deployment has no reviewer" about a deployment that has one.
        runner = _hearing_the_stop(build_runner(
            view, inp.issue, sandbox=inp.sandbox,
            image=_resolved_image(project, sandbox=inp.sandbox), review=True,
            repo_key=repo_key, change=inp.change,
            branch_prefix=inp.branch_prefix,
            **_its_branch(project, inp.issue),
        ))
        # WHAT PEOPLE TOLD THE RUN ON THE CARD, read on the worker as the run reads it: a review
        # read again is handed it, or it calls what they asked for unrequested scope
        said = _said_since(project, inp.issue, getattr(runner, "tracker", None))
        return runner.review_pr(inp.issue, pr_url=inp.pr_url, decided_from=inp.decided_from,
                    **({"said_since": said} if said else {}),
                    **({"first": inp.first} if inp.first else {}),
                    **({"asked": inp.asked} if inp.asked else {}),
                    **({"kept": inp.kept, "kept_commit": inp.kept_commit} if inp.kept else {}))

    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.runtime.boxed_job import BoxConfig

    def box(references):
        return BoxConfig(
            project=inp.project, issue=inp.issue, repo=repo,
            board_owner=project.tracker.options.get("board_owner"),
            board_number=project.tracker.options.get("board_number"),
            tracker_kind=project.tracker.kind,
            forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
            # #162, as in `_box_for`
            tracker_options=box_options(project, "tracker", references=references),
            forge_options=box_options(project, "forge", references=references),
        )

    kept = ""
    if inp.kept is not None:
        kept = json.dumps({"review": inp.kept.model_dump(mode="json"), "commit": inp.kept_commit},
                          separators=(",", ":"))
        if len(kept) > DECIDED_ENV_MAX:
            # NO BOX WITHOUT IT: handed none, it would call the reviewer
            activity.logger.warning("BEEVERFORGE_MERGE_NOT_DECIDED_AGAIN — the review that stands "
                                    "is more than a box is handed (%d characters)", len(kept))
            return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, code_changed=False)
    journal = journal_for(events_file(project, inp.issue), dedup=True)
    return _remote_launch(
        project, inp.sandbox, box, variant="-review",
        extra_env={"BEEVERFORGE_PR": inp.pr_url, "BEEVERFORGE_REVIEW_PASS": "1",
                   **_the_correlation_env(inp.correlation_id),
                   **_the_prefix_env(inp.branch_prefix),
                   **_the_session_env(project),
                   **_the_change_env(inp.change), **_the_decided_env(inp.decided_from),
                   **({"BEEVERFORGE_FIRST_READ": inp.first} if inp.first else {}),
                   **({"BEEVERFORGE_ASKED_SINCE": json.dumps(inp.asked)} if inp.asked else {}),
                   **({"BEEVERFORGE_KEPT_REVIEW": kept} if kept else {}),
                   **_the_said_env(_said_since(project, inp.issue,
                                               _tracker_for_the_card(project, inp.issue)))},
        # a reading that decides a corrected change runs the project's setup and gates too,
        # and any reading of a project that declares a list of its tests runs its setup
        journal=journal, run_id=run_id,
        timeout=(LAUNCHER_TIMEOUT if inp.first or kept or _a_reading_runs_the_setup(project)
                 else 1800),
    )


def _a_reading_runs_the_setup(project) -> bool:
    """Whether a re-review of this project prepares its checkout before it reads: it does where
    the project has a list of its tests, its own (`test_inventory`) or the one its stack's preset
    ships, which is read at the commit under review after the project's `setup:`. THE SAME
    QUESTION THE RUNNER ASKS (`census.inventory_command`), so the two cannot disagree. Such a box
    needs the time of a box that runs the setup, not a diff's half hour. A DECLARATION THAT CANNOT
    BE READ HERE IS TAKEN AS ONE THAT HAS A LIST: the box reads its own checkout and may well find
    one, and the longer wait cuts nothing short."""
    try:
        from beeverforge.loader import load_manifest  # local: the tests' patch seam
        from beeverforge.policy.census import inventory_command

        return inventory_command(load_manifest(project)) is not None
    except Exception as exc:  # noqa: BLE001 — said, and the longer wait is taken
        activity.logger.info("the declaration of %s could not be read before its re-review (%s)",
                             getattr(project, "name", "?"), str(exc)[:120])
        return True


def _the_declaration_now(project_name: str, pr_url: str) -> str:
    """`merge_policy.decided_with` of the project's declaration as it stands now, read from the
    same checkout a runner reads it from, brought up to date; "" when it could not be read."""
    from beeverforge.adapters.forge.base import repository_of_change
    from beeverforge.factory import resolve_repo_path
    from beeverforge.loader import load_manifest
    from beeverforge.orchestrator.merge_policy import decided_with
    from beeverforge.runtime.card_repo import _is_default_repo

    try:
        project = ProjectRegistry().get(project_name)
        repo = repository_of_change(_forge_for(project), pr_url)
        if not repo or _is_default_repo(project, repo):
            path = resolve_repo_path(project)
            manifest = load_manifest(project, repo_root=path)
        else:
            path, manifest = _worker_checkout(project, repo)[:2]
        return decided_with(manifest, project_dir=path)
    except Exception as exc:  # noqa: BLE001 — unread is "not said", never a change
        activity.logger.warning("BEEVERFORGE_DECLARATION_UNREAD — what %s declares could not be "
                                "read (%s)", project_name, str(exc)[:160])
        return ""


#: WHAT EACH PROJECT DECLARED WHEN IT WAS LAST READ FOR A LOOK, and when. Every waiting job looks
#: every few minutes and a read of it may reach the forge, so it is read once in `_DECLARED_FOR`
#: seconds for all of them and by one thread at a time; and a look waits `_DECLARED_IN` seconds for
#: it and no longer, since the same look reads the checks a merge waits for.
_DECLARED: dict[tuple[str, str], tuple[str, float]] = {}
_DECLARED_FOR = 300.0
_DECLARED_IN = 15.0
_DECLARATIONS_BEING_READ: set[tuple[str, str]] = set()
_DECLARED_LOCK = threading.Lock()


async def _the_declaration_at_a_look(project_name: str, pr_url: str) -> str:
    """`_the_declaration_now` for a look of the merge watch, which it never holds up: the last read
    of it while that is recent, and "" (not said, so nothing is decided on it) while a read is
    under way or takes longer than a look waits. What a look is not told, the next one is."""
    key = (project_name, pr_url.rsplit("/", 1)[0])
    with _DECLARED_LOCK:
        said, at = _DECLARED.get(key, ("", 0.0))
        if said and time.monotonic() - at < _DECLARED_FOR:
            return said
        if key in _DECLARATIONS_BEING_READ:
            return ""
        _DECLARATIONS_BEING_READ.add(key)

    begun = threading.Event()

    def read() -> str:
        begun.set()
        try:
            now = _the_declaration_now(project_name, pr_url)
            if now:
                with _DECLARED_LOCK:
                    _DECLARED[key] = (now, time.monotonic())
            return now
        finally:
            with _DECLARED_LOCK:
                _DECLARATIONS_BEING_READ.discard(key)

    try:
        return await asyncio.wait_for(asyncio.to_thread(read), _DECLARED_IN)
    except TimeoutError:
        return ""
    finally:
        # A READ GIVEN UP WHILE IT STILL WAITED FOR A THREAD NEVER RUNS — the wait's end, or the
        # look's own cancellation, takes it out of the queue — so nothing would take its mark
        # away, and every later look of the project would be told nothing until the worker
        # restarted. One that began takes its own mark away when it ends
        if not begun.is_set():
            with _DECLARED_LOCK:
                _DECLARATIONS_BEING_READ.discard(key)


def _manifest_of_the_change(project, pr_url: str):
    """The manifest of the repository the pull request is in — THE RULES A MERGE IS HELD BY ARE THE
    REPOSITORY'S IT GOES INTO (C-18, #1288). Read from the project's own for a card of another one,
    a check the project names would have settled a merge there, under a policy that repository
    does not declare. Raises as `load_manifest` does."""
    from beeverforge.adapters.forge.base import repository_of_change
    from beeverforge.loader import load_manifest
    from beeverforge.runtime.card_repo import _is_default_repo

    repo = repository_of_change(_forge_for(project), pr_url)
    if not repo or _is_default_repo(project, repo):
        return load_manifest(project)
    return _worker_checkout(project, repo)[1]


def _the_named_check_passed(project_name: str, pr_url: str) -> bool:
    """Whether the project names a verifying check under `merge_policy: auto` and that check passed
    on the pull request's head (#1200): the first of `pr_mergeable_state`'s two asks, made with
    no result. Only True sends the watch back with the result; a failed read is False."""
    from beeverforge.adapters.forge.base import head_check_of

    project = ProjectRegistry().get(project_name)
    try:
        manifest = _manifest_of_the_change(project, pr_url)
    except Exception as exc:  # an unreadable manifest names no check
        activity.logger.warning("the manifest of %s could not be read to settle %s (%s)",
                                project_name, pr_url, str(exc)[:160])
        return False
    if not manifest.merge_verified_by or manifest.merge_policy != "auto":
        return False
    forge = _forge_for(project)
    from beeverforge.orchestrator.merge_policy import (
        TheBaseWasNotRead,
        takes_the_commit_that_was_read,
    )

    try:
        takes = takes_the_commit_that_was_read(manifest, forge, manifest.base_branch).yes
    except TheBaseWasNotRead as exc:   # not "no": the watch asks again at its next look
        activity.logger.warning("%s: %s", project_name, str(exc)[:160])
        return False
    if not _can_merge_what_a_check_settles(forge, takes):
        return False
    return head_check_of(forge, pr_url, manifest.merge_verified_by) == "success"


def _can_merge_what_a_check_settles(forge, read_commit: bool) -> bool:
    """Whether `forge` can make the one merge a passing named check leads to: of the commit that
    was read (`complete_named`), or past its gates at the checked head (`force_merge_pinned`).

    ASKED BEFORE THE CHECK IS. A forge that reads the check and cannot name the commit it merges
    (Azure DevOps has the first merge and not the second) would be told "merge it" at every poll
    and refuse at every poll, with the card saying it is being merged and nobody asked to."""
    return callable(FORGE.ask(forge, "complete_named" if read_commit else "force_merge_pinned"))


def _settled_by_the_named_check(project_name: str, pr_url: str, result: RunResult) -> str:
    """One word on whether the project's named verifying check (`merge_verified_by`, #1200)
    settles this pull request's NOT VERIFIED for the merge (asked by `pr_mergeable_state`):

        settled@<sha>
                     named, passed on the head commit <sha>, and every other hold of
                     `should_auto_merge` is clear — the merge may go
        none         the project names no check (the default): NOT VERIFIED is a person's
        held         the change is held by something a check cannot settle, or by nothing here
        pending / failure / absent / unreadable
                     how the named check stands on the HEAD commit (`head_check_of`)

    A FAILED READ IS NEVER A PASS: the manifest, the profile and the forge are each read under
    their own guard, and anything unreadable answers a word that is not `settled`."""
    from beeverforge.adapters.forge.base import head_check_of, head_sha_of
    from beeverforge.orchestrator.merge_policy import should_auto_merge
    from beeverforge.policy.profiles import resolve_profile

    project = ProjectRegistry().get(project_name)
    try:
        manifest = _manifest_of_the_change(project, pr_url)
    except Exception as exc:  # an unreadable manifest names no check
        activity.logger.warning("the manifest of %s could not be read to settle %s (%s)",
                                project_name, pr_url, str(exc)[:160])
        return "unreadable"
    named = manifest.merge_verified_by
    if not named:
        return "none"
    # THE HOLDS A CHECK CANNOT SETTLE ARE ASKED FIRST, and the forge not at all if one stands.
    try:
        profile = resolve_profile(manifest.profile)
    except Exception as exc:  # a class that does not resolve is a hold, as in the policy
        activity.logger.warning("profile %r of %s did not resolve (%s)", manifest.profile,
                                project_name, str(exc)[:160])
        return "held"
    if not should_auto_merge(manifest, result, profile=profile, check_settles=True):
        return "held"
    forge = _forge_for(project)
    if not _can_merge_what_a_check_settles(forge, result.read_commit is not None):
        return "held"
    # THE HEAD IS READ ONCE, AND THE CHECK ASKED OF THAT COMMIT: the merge is pinned to it
    head = head_sha_of(forge, pr_url)
    if not head:
        return "unreadable"
    on_the_head = head_check_of(forge, pr_url, named, head=head)
    return f"{SETTLED_BY_THE_NAMED_CHECK}@{head}" if on_the_head == "success" else on_the_head


#: How much of what the first decision read a remote box is handed (K8). Past it the box is told
#: how much it was and nothing else, so it decides nothing again: a person merges, and reads why
#: (`merge.held.decision-unsent`).
DECIDED_ENV_MAX = 32_000


def _the_decided_env(decided_from: dict | None) -> dict[str, str]:
    """`BEEVERFORGE_DECIDED_FROM` for a remote re-review box — what the first decision read, as
    JSON — or nothing: no inputs, or more than `DECIDED_ENV_MAX` characters of them."""
    if not decided_from:
        return {}
    said = json.dumps(decided_from, separators=(",", ":"))
    if len(said) > DECIDED_ENV_MAX:
        activity.logger.warning("BEEVERFORGE_MERGE_NOT_DECIDED_AGAIN — what the first decision "
                                "read is %d characters, over %d: the re-review decides nothing "
                                "again", len(said), DECIDED_ENV_MAX)
        said = json.dumps({"left_out": len(said)})
    return {"BEEVERFORGE_DECIDED_FROM": said}


@activity.defn
async def refresh_pr_description(inp: PrDescriptionInput) -> bool:
    """THE PULL REQUEST'S DESCRIPTION SAYS WHAT IS TRUE NOW (`orchestrator/description.py`): the
    latest verdict, whether the change still loosens the project's own checks (read from its diff
    as it stands), whether the setup repair was undone, and the passes it has had. Written when
    the job changes what the description said, and before a merge the policy makes.

    Returns whether the description was rewritten. NEVER RAISES, AND NEVER WRITES FROM A READ THAT
    FAILED: a body or a diff that could not be read leaves the description as it stands, and says
    so in the log by name. The merge does not wait on a description."""
    def _refresh() -> bool:
        from beeverforge.adapters.forge.base import DIFF_CUT_MARKER, description_ceiling
        from beeverforge.orchestrator import description

        forge = _forge_for(ProjectRegistry().get(inp.project))
        if not callable(FORGE.ask(forge, "set_pr_body")):
            return False
        body = forge.pr_body(pr=inp.pr_url)
        if body is None:
            activity.logger.warning("BEEVERFORGE_PR_BODY_UNREADABLE pr=%s — its description is "
                                    "left as it stands", inp.pr_url)
            return False
        diff = forge.pr_diff(pr=inp.pr_url, max_chars=_DESCRIPTION_DIFF_CHARS)
        if diff is None:
            activity.logger.warning("BEEVERFORGE_PR_DIFF_UNREADABLE pr=%s — what the change "
                                    "loosens is not re-read", inp.pr_url)
        if diff is not None and DIFF_CUT_MARKER in diff:
            # A CUT DIFF CANNOT SAY THAT NOTHING IN IT LOOSENS: what was cut is not read
            activity.logger.warning("BEEVERFORGE_PR_DIFF_CUT pr=%s — what the change loosens is "
                                    "not re-read", inp.pr_url)
            diff = None
        criteria = None
        if inp.proof_of is not None:
            from beeverforge.orchestrator.machine import _plan_lines

            criteria = _plan_lines(inp.proof_of.model_copy(update={
                "review": inp.review if inp.review is not None else inp.proof_of.review}))
        updated = description.bring_up_to_date(
            body, review=inp.review, diff=diff, setup_repair=inp.setup_repair,
            pr_url="", passes=inp.passes, criteria=criteria,
            ceiling=description_ceiling(forge))
        if updated == body:
            return False
        took = bool(forge.set_pr_body(pr=inp.pr_url, body=updated))
        if not took:
            activity.logger.warning("BEEVERFORGE_PR_BODY_REFUSED pr=%s — the description still "
                                    "says what it said before", inp.pr_url)
        return took

    try:
        return await asyncio.to_thread(_refresh)
    except Exception as exc:  # noqa: BLE001 — a description is never the merge's condition
        activity.logger.warning("BEEVERFORGE_PR_DESCRIPTION_NOT_REFRESHED pr=%s (%s)",
                                inp.pr_url, str(exc)[:160])
        return False


#: How much of the pull request's diff is read to say what it loosens: past the default bound, so a
#: large change is not read as one that loosens nothing.
_DESCRIPTION_DIFF_CHARS = 600_000


@activity.defn
async def say_the_re_review(inp: ReReviewSaidInput) -> bool:
    """WHAT A RE-REVIEW CAME TO, SAID ON THE CARD (K8 of the call of 2026-12-11): the new verdict
    and whether the project's policy now merges it, or the reason nothing was read again. Every
    re-review a person asks for ends in one of the two. Returns whether the card was told; NEVER
    RAISES — the gate stands whatever this manages, and a card that could not be told is said in
    the log by name."""
    def _say() -> bool:
        from beeverforge.orchestrator.machine import _review_sentence
        from beeverforge.review import left as what_is_left
        from beeverforge.techlead.voice import NARRATION, say

        project = ProjectRegistry().get(inp.project)
        language = getattr(project, "language", None)
        if inp.decided_again:
            text = say(NARRATION, "job.decided-again", language, pr=inp.pr_url)
        elif inp.review is not None and (inp.left is not None or inp.sent_back):
            # A CHANGE THE FACTORY CORRECTED: who decides now, and why, in one paragraph
            text = say(NARRATION, "job.re-reviewed", language, pr=inp.pr_url,
                       review=_review_sentence(SimpleNamespace(review=inp.review)))
            text += "\n\n" + say(
                NARRATION, "job.corrected." + ("sent-back" if inp.sent_back else
                                               "merges" if inp.merges else
                                               "lead" if inp.lead_next else "yours"), language,
                commit=inp.commit[:10] or "?", why=what_is_left.said(inp.left or [], language))
        elif inp.review is not None:
            text = say(NARRATION, "job.re-reviewed", language, pr=inp.pr_url,
                       review=_review_sentence(SimpleNamespace(review=inp.review)))
            if inp.after_a_pass and not inp.told and not inp.lead_next:
                # THE ONE TELLING, where this comment is the first the card has of it
                text += "\n\n" + say(NARRATION, "job.re-reviewed.yours", language, why=say(
                    NARRATION, f"job.after-a-pass.because.{inp.after_a_pass}", language,
                    detail=inp.detail))
            text += "\n\n" + say(NARRATION, "job.re-reviewed.merges" if inp.merges
                                 else "job.re-reviewed.lead-next" if inp.lead_next
                                 else "job.re-reviewed.after-a-pass" if inp.after_a_pass
                                 else "job.re-reviewed.holds", language)
        elif inp.after_a_pass:      # not a reading: why the merge is a person's from here
            text = say(NARRATION, "job.not-merged" if inp.after_a_pass in WHY_IT_WAS_NOT_MERGED
                       else "job.after-a-pass", language, pr=inp.pr_url, why=say(
                NARRATION, f"job.after-a-pass.because.{inp.after_a_pass}", language,
                detail=inp.detail))
            text += "".join("\n\n" + say(NARRATION, f"job.after-a-pass.taken-back.{what}", language)
                            for what in inp.taken_back)
        elif inp.not_merged:        # …nor this: why the Tech Lead's own merge was not made
            text = say(NARRATION, "job.tech-lead-did-not-merge", language, pr=inp.pr_url,
                       why=inp.not_merged)
        elif inp.not_pushed:        # …nor this: why a change asked for did not land
            text = say(NARRATION, "job.adjust-not-pushed", language, pr=inp.pr_url,
                       why=" ".join(str(inp.not_pushed).split())[:600])
        else:
            text = say(NARRATION, "job.re-review.unread", language, pr=inp.pr_url,
                       why=" ".join(str(inp.reason or "").split())[:600])
            if not inp.no_verdict:
                text += " " + say(NARRATION, "job.re-review.unread.stands", language)
        try:
            _queued(project, _tracker_for(project)).comment(inp.issue, text)
        except Exception as exc:  # noqa: BLE001 — see the docstring
            activity.logger.warning("BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the re-review's "
                                    "outcome is not on the card (%s)", inp.project, inp.issue,
                                    str(exc)[:160])
            return False
        return True
    try:
        return await asyncio.wait_for(asyncio.to_thread(_say), timeout=_ANNOUNCE_WITHIN)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the re-review's outcome "
                                "is not on the card (%s)", inp.project, inp.issue, str(exc)[:160])
        return False


async def _as_told(inp, *words: str):
    """`inp` with the job's own words as they are told outside the engine, every credential
    withheld: the fields `words`, or else what a stop is handed over with, cleaned as every read
    cleans it (`told_note.the_park_told`). The workflow wrote them and cannot scrub. Asked FIRST by
    every activity that puts them where somebody reads: a card, its record, its journal, a channel,
    the log."""
    from beeverforge.runtime.told_note import park_told, told

    if words:
        return inp.model_copy(update={name: (await told(getattr(inp, name)))[0] for name in words})
    return inp.model_copy(update=await park_told(_what_a_stop_is_told_with(inp)))


def _what_a_stop_is_told_with(inp) -> dict:
    """The note, the failure behind it and the stop as data, of an input that has them."""
    return {name: said for name in ("note", "failure", "stop")
            if (said := getattr(inp, name, None))}


@activity.defn
async def say_who_acts(inp: WhoActsInput) -> bool:
    """WHO ACTS ON A STOPPED CARD NOW, SAID ON IT: the factory trying a service again, said once
    however many times it tries; the operators, when it stopped trying; a person, when the Tech
    Lead's pass settled nothing. Returns whether the card was told; NEVER RAISES — what is said to
    be happening happens whatever this manages, and a card that was not told is said in the log."""
    inp = await _as_told(inp, "why")

    def _say() -> bool:
        from beeverforge.techlead.voice import DETAIL, NARRATION, REMEDY, say, why_it_stopped

        project = ProjectRegistry().get(inp.project)
        language = getattr(project, "language", None)
        text = say(NARRATION if inp.said in NARRATION else REMEDY, inp.said, language,
                   detail=say(DETAIL, inp.detail or "network", language), minutes=inp.minutes,
                   hours=inp.hours, tries=inp.tries,
                   why=why_it_stopped(inp.why, language))
        if inp.why:
            # the platform's own logger: the worker keeps its INFO, and not the engine library's
            _log.info("BEEVERFORGE_STOP_PASSED %s#%s had stopped on: %s", inp.project, inp.issue,
                      " ".join(inp.why.split())[:400])
        _queued(project, _tracker_for(project)).comment(inp.issue, text)
        return True
    try:
        return await asyncio.wait_for(asyncio.to_thread(_say), timeout=_ANNOUNCE_WITHIN)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — who acts now (%s) is not "
                                "on the card (%s)", inp.project, inp.issue, inp.said,
                                str(exc)[:160])
        return False


@activity.defn
async def tell_a_stop_ends(inp: StopEndsInput) -> str:
    """A STOP NOBODY ANSWERED: its job ends on a date, or it has (ADR-0065) — on the card, to
    whoever asked for it, and with its work kept (`runtime/unanswered.py`). Returns the sentence for
    the operators' line. A failure is the caller's to log: the stop stands whatever was said."""
    from beeverforge.runtime import unanswered

    inp = await _as_told(inp)
    project = ProjectRegistry().get(inp.project)
    return await asyncio.to_thread(unanswered.say, project, inp,
                                   tracker=_queued(project, _tracker_for(project)))


@activity.defn
async def keep_what_a_skip_leaves(inp: StopEndsInput) -> str:
    """A person set a card aside while its job held documents it had written: they are kept where a
    stopped card's work is kept (`runtime/unanswered.py`). Returns the words for the card's comment.
    A failure is the caller's to log: the skip stands whatever was kept."""
    from beeverforge.runtime import unanswered

    project = ProjectRegistry().get(inp.project)
    return await asyncio.to_thread(unanswered.keep_what_a_skip_leaves, project, inp)


@activity.defn
async def check_ci_status(inp: MergeCheckInput) -> str:
    """Read-only: the PR's aggregate CI state — "success" | "failure" | "pending" | "none".
    The durable workflow polls this to react to a red CI (ADR-0004). Worker (gh + creds).

    KEPT FOR THE JOBS ALREADY IN THE MERGE WATCH (#184). A history recorded before
    `read_ci_checks` replays this activity by name, so it stays — and it answers from the same
    rows and the same table, so a job that started before the fix stops reading an optional
    policy as a red build too. What this four-valued word cannot carry (that a person must be
    asked) is caught one step later, where `repair_ci` asks the table before it launches."""
    return (await read_ci_checks(inp)).verdict


def _without_credentials_in(decision: CiDecision) -> CiDecision:
    """`decision` with no credential in the logs it carries: the park's note quotes them and a
    note is a card comment, a banner and a channel message (`runtime/ci_park.py`, which runs in the
    workflow and so cannot scrub)."""
    from beeverforge.runtime.failure_evidence import scrubbed

    def checks(rows):
        return [c.model_copy(update={"evidence": scrubbed(c.evidence)}) if c.evidence else c
                for c in rows]

    return decision.model_copy(update={
        "failing": checks(decision.failing), "unrepaired": checks(decision.unrepaired),
        "evidence": scrubbed(decision.evidence) if decision.evidence else ""})


def _forge_reading_declared_checks(project, pr_url: str):
    """`_forge_for(project)`, told which checks the project declared a place for the findings of
    (manifest `checks:`, the worker's synced checkout of the pull request's repository;
    `contracts/checks.py::tell_declared_checks`).

    A PROJECT THAT DECLARES NONE GETS THE FORGE UNTOUCHED: nothing is assigned, so every decision
    is what it was. A manifest that cannot be read degrades to exactly that — the checks are then
    read as they were before, and the cause is in the worker log, because failing the merge watch
    over a declaration it cannot see would turn a red check into a dead job.

    ONLY A FORGE THAT CAN READ FINDINGS (`check_findings_why`) IS TOLD: the others answer `""` for
    a declared check, so the decision stays an ask without a checkout being synced for it."""
    forge = _forge_for(project)
    if not callable(FORGE.ask(type(forge), "check_findings_why")):
        return forge  # a forge that cannot read findings has nothing to be told (and no clone)
    try:
        from beeverforge.adapters.forge.base import repository_of_change

        repo = repository_of_change(forge, pr_url) or _ref_repo(project, "")[0]
        _path, manifest, _url, _token = _worker_checkout(project, repo)
    except Exception as exc:  # unreadable declarations: said, and the checks read as before
        activity.logger.warning("could not read the project's declared checks for %s (%s) — "
                                "reading its checks as before", pr_url, str(exc)[:160])
        return forge
    return tell_declared_checks(forge, manifest)


@activity.defn
async def read_ci_checks(inp: MergeCheckInput) -> CiDecision:
    """Read-only: what the PR's checks ARE and what the merge watch does about them (#184).

    The forge's row types each check — does it block, is it about the code — and
    `contracts/checks.py::decide` is the one table that turns them into an act: repair, ask a
    person, or stay on the path. DECIDED HERE AND RECORDED, not in the workflow: the answer is in
    the job's history, so a later change to the table cannot re-decide a step that already ran."""
    forge = await asyncio.to_thread(
        lambda: _forge_reading_declared_checks(ProjectRegistry().get(inp.project), inp.pr_url))

    def decided() -> CiDecision:
        from beeverforge.runtime.failure_evidence import scrubbed

        # …AND RECORDED AS AN EXCERPT: the whole logs of every failing check were stored in the
        # job's history through `evidence`, though only the kept checks' excerpts are read back
        made = _without_credentials_in(for_the_history(decide(
            read_checks(forge, inp.pr_url, clean=scrubbed))))
        # NOTHING WAS SUPPOSED TO RUN on a forge that declares it has no CI: the watch is told so,
        # and does not wait on — or hand to a person — a reading that is the forge's whole answer
        if made.verdict == NOTHING_RAN and declares_no_checks(forge):
            return made.model_copy(update={"nothing_expected": True})
        if made.why == STALE:
            # THE HEAD A REVIEW IS WAITED FOR ON (#1206), so the watch tells a head that moved from
            # one that is only slow. Read only for this decision: no other pays the extra read.
            return made.model_copy(update={"head": head_sha_of(forge, inp.pr_url)})
        return made

    made = await asyncio.to_thread(decided)
    # ASKED OF EVERY LOOK AND NOT BY A FIELD OF THE INPUT: what a job's watch hands this stays what
    # it always was
    return made.model_copy(update={
        "decided_with": await _the_declaration_at_a_look(inp.project, inp.pr_url)})


@activity.defn
async def rerun_declared_check(inp: RerunCheckInput) -> str:
    """Run a declared check of the pull request again (#1206): `""` when the forge took the order,
    else ONE SENTENCE saying why not, in the forge's words — the merge watch asks a person with it.

    NEVER RAISES: a refusal is the answer this activity exists to give, and an unreadable manifest
    or a forge that cannot re-run anything is said as what it is. Side effect, so asked once (the
    workflow runs it with one attempt): a second dispatch of a review is harmless but pointless."""

    def ask() -> str:
        from beeverforge.runtime.failure_evidence import scrubbed

        try:
            forge = _forge_reading_declared_checks(ProjectRegistry().get(inp.project), inp.pr_url)
            reran = rerun_check_of(forge, inp.pr_url, inp.name)
        except Exception as exc:  # said: the watch asks a person, who is told why
            activity.logger.warning("could not re-run '%s' on %s (%s)", inp.name, inp.pr_url,
                                    str(exc)[:160])
            return f"'{inp.name}' could not be re-run ({scrubbed(str(exc))[:160]})"
        if reran is None:
            return f"this forge has no re-run for '{inp.name}': {cannot(forge, 'rerun_check')}"
        if isinstance(reran, RerunRefused):
            return f"the forge refused to re-run '{inp.name}': {scrubbed(str(reran))[:240]}"
        if not reran:  # `Reran` is a list: empty is nothing re-run, whatever its `left`
            return (f"the project declared no re-run for '{inp.name}' (`rerun_workflow`), and its "
                    "status links to no workflow run of the pull request's repository to re-run")
        return ""

    return await asyncio.to_thread(ask)


@activity.defn
async def repair_ci(inp: CiRepairInput) -> RunResult:
    """One CI-repair pass on the open PR (ADR-0004): an ephemeral task checks out the branch,
    fixes it from the failing CI logs, and pushes. Idempotent by job tag like run_job — but
    scoped PER ATTEMPT: a genuine second attempt within the same workflow run must launch a
    fresh task, not reconcile the first attempt's stale STOPPED result (which ECS keeps ~1h,
    far longer than the 2-min CI poll). Suffixing the run_id with the attempt makes Temporal
    RETRIES of one attempt still converge (same attempt → same suffix) while a NEW attempt
    reads as a distinct run and runs fresh."""
    run_id = _the_pass_is_called("r", inp)
    await asyncio.to_thread(_the_checks_went_red, inp)
    applied = _this_activitys_event("handed-back")
    return _a_retry_cannot_say_unchanged(await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied, _run_ci_repair(inp, run_id)),
        f"{inp.project}#{inp.issue} ci-repair", stop=Stop(), box=inp
    ))


def _a_retry_cannot_say_unchanged(result: RunResult) -> RunResult:
    """A SECOND ATTEMPT OF A PASS THAT SAYS "NOTHING CHANGED" DOES NOT KNOW. The first attempt may
    have pushed before it was lost, and this one then starts from the branch as that push left
    it and measures no difference. `None` is "could not tell", which the job reads as a pass that
    may have pushed: the merge is a person's."""
    if activity.info().attempt > 1 and result.code_changed is False:
        return result.model_copy(update={"code_changed": None})
    return result


@activity.defn
async def settle_conflict(inp: ConflictPassInput) -> RunResult:
    """One pass on an open pull request that conflicts with its base (#1303): the branch put on the
    latest base, validated and reviewed. Idempotent by job tag, one task per attempt, as
    `repair_ci`."""
    run_id = _the_pass_is_called("c", inp)
    applied = _this_activitys_event("handed-back")
    return await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied,
                                    _run_conflict_pass(inp, run_id)),
        f"{inp.project}#{inp.issue} conflict", stop=Stop(), box=inp
    )


def _run_conflict_pass(inp: ConflictPassInput, run_id: str | None = None) -> RunResult:
    project = ProjectRegistry().get(inp.project)
    if not installed_box_traits(inp.sandbox).remote:
        view, repo_key = _runner_view(project, inp.issue)
        runner = _hearing_the_stop(build_runner(
            view, inp.issue, sandbox=inp.sandbox,
            image=_resolved_image(project, sandbox=inp.sandbox), review=inp.review,
            repo_key=repo_key, change=inp.change,
            branch_prefix=inp.branch_prefix, **_its_branch(project, inp.issue),
        ))
        return runner.settle_a_conflict(inp.issue, inp.pr_url, auto=inp.auto,
                                        decided_from=inp.decided_from,
                                        may_start_over=inp.may_start_over, in_turn=inp.in_turn,
                                        unread=inp.unread)

    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.runtime.boxed_job import BoxConfig

    repo, _ = _ref_repo(project, inp.issue)  # C-18: where the card's pull request lives

    def box(references):
        return BoxConfig(
            project=inp.project, issue=inp.issue, repo=repo, review=inp.review,
            board_owner=project.tracker.options.get("board_owner"),
            board_number=project.tracker.options.get("board_number"),
            tracker_kind=project.tracker.kind,
            forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
            # #162, as in `_box_for`
            tracker_options=box_options(project, "tracker", references=references),
            forge_options=box_options(project, "forge", references=references),
        )

    # THE REPAIR'S FLAG TOO: a box image from before this pass reads that one alone, asks what
    # there is to repair and launches nothing, where no flag it knows would build the card again
    return _remote_launch(
        project, inp.sandbox, box, variant="-conflict",
        extra_env={"BEEVERFORGE_PR": inp.pr_url, "BEEVERFORGE_CI_REPAIR": "1",
                   "BEEVERFORGE_CONFLICT": "auto" if inp.auto else "person",
                   **({"BEEVERFORGE_UNREAD": "1"} if inp.unread else {}),
                   **_the_correlation_env(inp.correlation_id),
                   **_the_start_over_env(may_start_over=inp.may_start_over),
                   **_the_turn_env(inp.in_turn),
                   **_the_decided_env(inp.decided_from), **_the_change_env(inp.change),
                   **_the_prefix_env(inp.branch_prefix)},
        journal=journal_for(events_file(project, inp.issue), dedup=True),
        timeout=LAUNCHER_TIMEOUT, run_id=run_id,
    )


def _the_checks_went_red(inp: CiRepairInput) -> None:
    """THE PRODUCT ROLE HEARS IT WHEN IT HAPPENS (#267 slice 3): the merge watch sends a pull
    request here because a check that blocks it failed on the code, and the card's requester is
    told — in their conversation, else the product's room, once per pull request however many
    passes the repair takes (`events.ci_went_red`). Never raises: the repair is the job's, the
    sentence is a courtesy on top of it."""
    try:
        from beeverforge.product import events

        events.ci_went_red(ProjectRegistry().get(inp.project), card=inp.issue,
                           pr_url=inp.pr_url)
    except Exception as exc:  # noqa: BLE001 — never the repair's price
        activity.logger.warning("could not tell the product role that %s#%s went red (%s)",
                                inp.project, inp.issue, str(exc)[:160])


def _nothing_to_repair(project, inp: CiRepairInput) -> tuple[RunResult | None, str]:
    """`(the hold, "")` when no agent should run on this pull request, else `(None, the log)` —
    the worker's door into `runtime/repairable.py`, the gate the box goes through as well."""
    return what_to_repair(lambda: _forge_reading_declared_checks(project, inp.pr_url),
                          inp.issue, inp.pr_url)


def _not_rerun(left: list[str], *, quoted: bool, then: str = "") -> str:
    """"`c3` was not re-run: its failing log was not read, so it is left red<then>", naming the
    red checks the forge left past the runs whose failing log was read (`Reran.left`), or ""
    when it left none (#756).

    WITHOUT IT THE COMMENT WAS FALSE (lesson §9; re-review on c4f591b, 2026-10-20). With three
    red runs GitHub re-runs the two whose logs were read, and the pull request was told "Re-ran
    the failed jobs of `c1`, `c2` ... so no agent was launched for it". `c3` stayed red, and the
    watch's next read (`_CI_POLL` later; a fail outranks a pending) launched an agent on it."""
    if not left:
        return ""
    names = ", ".join(f"`{n}`" if quoted else n for n in left)
    if len(left) == 1:
        return f"{names} was not re-run: its failing log was not read, so it is left red{then}"
    return f"{names} were not re-run: their failing logs were not read, so they are left red{then}"


def _the_files_it_changes(forge, pr_url: str, diff: object) -> list[str] | None:
    """The files a pull request changes, asked of the forge's own list (`changed_files_of`), for a
    forge whose `pr_diff` is whole and is no git diff; `None` for every other, read as before.

    AZURE DEVOPS HAS NO `pr diff`: its row answers the changed paths under a header that says so,
    which `changed_paths` rightly refuses to read as a diff. So the re-run never fired there, and
    a test that failed by chance was handed to an agent with nothing to change. A GIT DIFF THAT WAS
    CUT IS NOT ASKED AGAIN HERE: it goes to the agent, as it always did. An empty list beside a
    diff that names files is two answers that disagree, which is "could not see"."""
    from beeverforge.adapters.forge.base import DIFF_CUT_MARKER, changed_files_of

    if not isinstance(diff, str) or DIFF_CUT_MARKER in diff or "diff --git " in diff:
        return None
    files = changed_files_of(forge, pr=pr_url)
    return [f.path for f in files] if files else None


def _rerun_what_the_change_does_not_touch(project, inp: CiRepairInput, repo: str,
                                          evidence: str) -> RunResult | None:
    """The re-run that stands in for an agent, or `None`: launch the agent as before (#756).

    A blocking check that fails for a reason no changed file touches (a flaky test, a busy shared
    environment) was handed to a paid agent pass that had nothing to change, and the next attempt
    failed the same way until `_CI_REPAIR_MAX` parked the card. When the forge can re-run failed
    jobs, the failing log the gate decided from names no file the pull request changes, and this
    is the first attempt, the failed jobs are re-run and the watch reads the checks again on its
    own clock (`_CI_POLL`); no wait is taken here.

    IN THIS ORDER, each step cheaper than the next. The capability first, so the local forge, every
    add-on and every test double without `rerun_failed` never pay a diff read for a move they
    cannot make, and say nothing (GitHub re-runs the failed jobs, Azure Repos re-queues the failed
    build policy). Then the bound: the first repair attempt of the watch only (PO answer to Q1).
    A wrong "unrelated" (changed `invoice_totals.ts`, failing `checkout.spec.ts`, #258's review)
    then spends one of the two repair attempts (`_CI_REPAIR_MAX`) on a re-run, and the next
    attempt reaches an agent. Then the diff: one that could not be read or was cut is "could not
    see", and launches the agent. A forge whose answer is a list of paths and no git diff is asked
    for the files themselves (`_the_files_it_changes`).

    A REFUSED RE-RUN FALLS THROUGH TO THE AGENT, handed the same `evidence`, and is said both in
    the worker log and on the pull request (PO answer to Q3). `[]` (asked, and nothing was
    re-runnable) falls through with a warning: nothing was refused, and nothing was re-run.

    A RED CHECK THE FORGE LEFT PAST THE RUNS WHOSE LOG WAS READ (`Reran.left`) is named on the
    pull request and in the note as not re-run and left red for the next repair attempt; it does
    not turn the re-run into a refusal."""
    from beeverforge.adapters.forge.base import RerunRefused, rerun_failed_of

    forge = _forge_for(project)
    if not callable(FORGE.ask(forge, "rerun_failed")) or inp.attempt != 1:
        return None
    try:
        diff = forge.pr_diff(pr=inp.pr_url, repo=repo)
    except Exception as exc:  # noqa: BLE001 — an unread diff is "could not see": the agent runs
        activity.logger.warning("could not read the diff of %s, so its red check is repaired, "
                                "not re-run (%s)", inp.pr_url, str(exc)[:160])
        return None
    paths = changed_paths(diff if isinstance(diff, str) else None)
    if paths is None:
        paths = _the_files_it_changes(forge, inp.pr_url, diff)
    if paths is None or log_names_the_change(evidence, paths):
        return None
    _unless_stopped("re-run the failed jobs")
    reran = rerun_failed_of(forge, inp.pr_url)
    if isinstance(reran, RerunRefused):
        activity.logger.warning("not every failed job of %s could be re-run, so an agent repairs "
                                "it: %s", inp.pr_url, str(reran)[:300])
        # SAID AFTER THE FORGE ANSWERED, in its words (lesson §9), and before the agent runs. "NOT
        # EVERY", because a refusal can be partial: GitHub re-runs run 1 and refuses run 2 ("This
        # workflow is already running", gh 2.102.0), and "the failed jobs were not re-run" was
        # false for run 1's checks (review round 1, 2026-10-20).
        _say_on_the_pull_request(forge, inp.pr_url, (
            f"Not every failed job could be re-run: {str(reran)[:300]}. No file this pull request "
            "changes appears in their failing log, so an agent was launched to repair it "
            "instead."))
        return None
    if not reran:
        activity.logger.warning("the forge found no failed job of %s to re-run, so an agent "
                                "repairs it", inp.pr_url)
        return None
    names = ", ".join(f"`{n}`" for n in reran)
    # A red check past the runs read stays red, and the attempt after this one takes it up: this
    # is attempt 1 (the bound above) of `_CI_REPAIR_MAX` = 2 (workflow.py).
    left = _not_rerun(reran.left, quoted=True, then=" for the next repair attempt")
    _say_on_the_pull_request(forge, inp.pr_url, (
        f"Re-ran the failed jobs of {names}: no file this pull request changes appears in their "
        "failing log, so no agent was launched for it. The checks are read again once they "
        "finish." + (f" {left}." if left else "")))
    activity.logger.info("re-ran the failed jobs of %s (%s) instead of launching an agent",
                         inp.pr_url, ", ".join(reran))
    # `code_changed=False`: nothing was pushed, so the reviewer's verdict on the head still stands
    # (`_the_reviewed_code_is_still_here`), and the watch rests `_CI_POLL` before reading again.
    # NO SETTLE WAIT HERE, measured 2026-10-20 with gh 2.102.0 on a scratch pull request: after
    # `gh run rerun --failed` the check read `pending` within 3.0-3.7 s in 3 of 4 reruns (the
    # fourth stayed queued, still not red), and before that `gh pr checks` reported no checks
    # ("none"); the old red was read 0 of 4 times. The watch's rest of `_CI_POLL` (2 min,
    # workflow.py after `repair_ci`) is far longer than that gap, so its next read is not stale.
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False,
                     note=f"re-ran the failed jobs of {', '.join(reran)}: no changed file "
                          "appears in their failing log"
                          + (f"; {_not_rerun(reran.left, quoted=False)}" if reran.left else ""))


def _rerun_after_a_pass_that_changed_nothing(forge_of, inp: CiRepairInput, result: RunResult,
                                             *, human: bool) -> RunResult:
    """The pass's `result`, the failed jobs re-run once first if the pass changed nothing (#756).

    A pass that answered `PR_OPEN` with `code_changed is False` looked, and found nothing in the
    change to fix: the red check is not the change's. Nothing was pushed, so nothing asks the forge
    to run the checks again, and the watch would rest `_CI_POLL` and read the same red off the same
    run, paying a second agent pass for it. So the failed jobs are re-run once, here, and the watch
    reads them on its own clock; the attempt the pass spent counts against `_CI_REPAIR_MAX` as it
    always did.

    NOTHING ELSE RE-RUNS. A pass that pushed has its checks re-run by the push. `code_changed is
    None` is "could not see" (lesson §2): it may have pushed. A hold, a pause or a failure is the
    watch's to settle as it is. A person's adjust pass (`human`, #68) answered their words, not a
    red build. A forge without the capability (`rerun_failed_of` → `None`) is not even built for a
    pass that changed the code, and says nothing: the result goes back exactly as it came.

    SAID ON THE PULL REQUEST, AFTER THE FORGE ANSWERED (lesson §9): the checks it re-ran (PO answer
    Q4) and any red check it left past the runs whose log was read (`Reran.left`), or its refusal
    in its words (Q3), besides the worker log and the result's note. `[]`
    (asked, nothing re-runnable) is said in the note and the log only: nothing happened to tell."""
    if human or result.state is not JobState.PR_OPEN or result.code_changed is not False:
        return result
    if result.waits_for_main is not None:
        return result       # they are run again once the main line is green, and not on the red one
    from beeverforge.adapters.forge.base import RerunRefused, rerun_failed_of

    try:
        forge = forge_of()
    except Exception as exc:  # noqa: BLE001 — the pass is done; a missing re-run is not its price
        activity.logger.warning("could not reach the forge of %s to re-run its failed jobs after a "
                                "pass that changed nothing (%s)", inp.pr_url, str(exc)[:160])
        return result
    _unless_stopped("re-run the failed jobs after the pass")
    reran = rerun_failed_of(forge, inp.pr_url)
    if reran is None:
        return result
    if isinstance(reran, RerunRefused):
        why = str(reran)[:300]
        activity.logger.warning("not every failed job of %s could be re-run after a repair pass "
                                "that changed nothing: %s", inp.pr_url, why)
        # "NOT EVERY": the refusal may be partial, and `why` names what did re-run (see above).
        _say_on_the_pull_request(forge, inp.pr_url, (
            f"Not every failed job could be re-run after a repair pass that changed nothing: "
            f"{why}."))
        added = f"not every failed job could be re-run: {why}"
    elif not reran:
        activity.logger.warning("the forge found no failed job of %s to re-run after a repair pass "
                                "that changed nothing", inp.pr_url)
        added = "no failed job was found to re-run"
    else:
        names = ", ".join(f"`{n}`" for n in reran)
        # Not "for the next repair attempt" here: after the last attempt's pass none is left, and
        # the card parks for a person. What is true on every attempt is that it stays red.
        left = _not_rerun(reran.left, quoted=True)
        _say_on_the_pull_request(forge, inp.pr_url, (
            f"Re-ran the failed jobs of {names}: a repair pass changed nothing in this pull "
            "request, so its checks are run once more. They are read again once they finish."
            + (f" {left}." if left else "")))
        activity.logger.info("re-ran the failed jobs of %s (%s) after a repair pass that changed "
                             "nothing", inp.pr_url, ", ".join(reran))
        added = f"re-ran the failed jobs of {', '.join(reran)}: the pass changed nothing" + (
            f"; {_not_rerun(reran.left, quoted=False)}" if reran.left else "")
    return result.model_copy(update={"note": f"{result.note}; {added}" if result.note else added})


def _count_the_red_build(project, inp: CiRepairInput, *, reran: bool) -> None:
    """One red build of a pull request whose gates were green, counted with the step that failed and
    how the box stands to it (`runtime/forge_reds.py`). Never raises: the repair is the job's."""
    try:
        from beeverforge.adapters.forge.base import failed_steps_of
        from beeverforge.factory import resolve_repo_path
        from beeverforge.loader import load_manifest
        from beeverforge.onboarding import forge_steps
        from beeverforge.runtime import forge_reds

        view, key = _runner_view(project, inp.issue)  # the card's own repository
        steps = failed_steps_of(_forge_for(project), inp.pr_url)
        reading = None
        if steps:  # with no step named there is nothing to look up, and no checkout to sync
            root = resolve_repo_path(view, cache_key=key or None)
            reading = forge_steps.of_project(view, root, load_manifest(view, repo_root=root))
        forge_reds.count(inp.project, inp.issue, pr_url=inp.pr_url, attempt=inp.attempt,
                         steps=steps, reading=reading, reran=reran)
    except Exception as exc:  # counted or not, the repair goes on
        activity.logger.warning("BEEVERFORGE_FORGE_RED_UNRECORDED %s#%s (%s)", inp.project,
                                inp.issue, str(exc)[:160])


def _run_ci_repair(inp: CiRepairInput, run_id: str | None = None, ci_log: str | None = None, *,
                   conflict: bool = False, given: Sequence[GivenThread] = ()) -> RunResult:
    project = ProjectRegistry().get(inp.project)
    repo, _ = _ref_repo(project, inp.issue)  # C-18: the repair runs where the card's PR lives
    #: A person's own words fill the slot (#68) — not a red build, and never gated as one.
    human = ci_log is not None
    if ci_log is None:
        # ASKED AT THE POINT OF ACTION, WHATEVER SENT US HERE (#184). The merge watch reads the
        # same table before it calls this — but a job whose history predates that read still
        # arrives on the bare word `failure`, and the checks can move between the two reads. An
        # agent is launched only when the table says there is a blocking check about the code
        # with a failing log to act on; otherwise the pull request is handed to a person with
        # the check's name, at the price of one forge read instead of one agent pass.
        held, evidence = _nothing_to_repair(project, inp)
        if held is not None:
            return held
        # A THIRD MOVE, BETWEEN THE HOLD AND THE AGENT (#756): a log that names no changed file
        # is re-run first. Asked only here, after the gate, so an empty log never reaches it.
        if whole := log_cut_from(evidence):
            limits.reached("build.log", project.name, shown=len(evidence), of=whole)
        # A REVIEW'S FINDINGS NAME WHAT TO CHANGE: re-running the review would fix nothing
        if not carries_findings(evidence):
            rerun = _rerun_what_the_change_does_not_touch(project, inp, repo, evidence)
            _count_the_red_build(project, inp, reran=rerun is not None)
            if rerun is not None:
                return rerun
    else:
        evidence = ""
    if not installed_box_traits(inp.sandbox).remote:  # a local box runs the repair inline
        # `ci_log` is passed in ONLY by the human-adjust path (#68), which has a person's
        # sentence rather than a build log. None means the ordinary CI repair, and its log is
        # THE ONE THE DECISION WAS MADE FROM (#184): the gate above answers `repair` only with a
        # failing log in hand, so there is no second fetch here that could come back different —
        # or empty — after the decision to launch was already taken.
        view, repo_key = _runner_view(project, inp.issue)  # C-18: the card's own repository
        if ci_log is None:
            handed = threads.beside(evidence, lambda: _forge_for(project), inp.pr_url,
                                    around=lambda: around_a_pass(project, inp.issue))
            ci_log, given = handed.words, handed.given
        # RESOLVED, not hard-coded. This built the runner with the framework's image while holding
        # the project — so a client who configured their own box got it everywhere EXCEPT the CI
        # repair, which is the shape of bug that surfaces on the second failure of the day and
        # looks like the repair agent being incompetent rather than the toolchain being absent.
        runner = _hearing_the_stop(build_runner(
            view, inp.issue, sandbox=inp.sandbox,
            image=_resolved_image(project, sandbox=inp.sandbox), review=False,
            repo_key=repo_key, change=inp.change,
            branch_prefix=inp.branch_prefix, **_its_branch(project, inp.issue),
        ))
        runner.a_watch_follows = True
        said = _said_since(project, inp.issue, getattr(runner, "tracker", None))
        passed = runner.repair_ci(inp.issue, ci_log, pr_url=inp.pr_url, human=human,
                                  **({"said_since": said} if said else {}),
                                  **({"may_be_old": True} if inp.may_be_old else {}),
                                  **({"given": given} if given else {}),
                                  **({"conflict": True} if conflict else {}),
                                  **({"main_in": True} if inp.main_in else {}))
        # A PASS THAT CHANGED NOTHING RE-RUNS ONCE (#756), on this door and the box's alike.
        return _rerun_after_a_pass_that_changed_nothing(lambda: _forge_for(project), inp, passed,
                                                        human=human)

    from beeverforge.observability.registry import journal_for
    from beeverforge.paths import events_file
    from beeverforge.runtime.boxed_job import BoxConfig

    def box(references):
        return BoxConfig(
            project=inp.project, issue=inp.issue, repo=repo,
            board_owner=project.tracker.options.get("board_owner"),
            board_number=project.tracker.options.get("board_number"),
            tracker_kind=project.tracker.kind,
            forge_kind=(project.forge.kind if project.forge else None) or project.tracker.kind,
            # #162, as in `_box_for`
            tracker_options=box_options(project, "tracker", references=references),
            forge_options=box_options(project, "forge", references=references),
        )

    journal = journal_for(events_file(project, inp.issue), dedup=True)
    # A DIFFERENT VARIANT AND A DIFFERENT FLAG for the human path, so the box knows it is acting
    # on a review comment rather than a red build, and so the launcher's idempotency tag cannot
    # collide with a CI repair on the same PR.
    extra = {"BEEVERFORGE_PR": inp.pr_url}
    extra["BEEVERFORGE_ADJUST" if human else "BEEVERFORGE_CI_REPAIR"] = "1"
    if inp.may_be_old:
        extra["BEEVERFORGE_MAY_BE_OLD"] = "1"
    if human:
        extra["BEEVERFORGE_ADJUST_TEXT"] = ci_log
        if given:
            extra["BEEVERFORGE_ADJUST_THREADS"] = json.dumps([t.model_dump() for t in given])
    if conflict:
        extra["BEEVERFORGE_CONFLICT"] = "1"
    if inp.main_in:
        extra["BEEVERFORGE_MAIN_IN"] = "1"
    passed = _remote_launch(
        project, inp.sandbox, box, variant="-adjust" if human else "-ci-repair",
        extra_env={**extra, **_the_correlation_env(inp.correlation_id),
                   **_the_change_env(inp.change), **_the_prefix_env(inp.branch_prefix),
                   **_the_said_env(_said_since(project, inp.issue,
                                               _tracker_for_the_card(project, inp.issue)))},
        journal=journal, timeout=LAUNCHER_TIMEOUT, run_id=run_id,
    )
    # The box hands `code_changed` back on its result line (`boxed_job._emit` dumps the whole
    # `RunResult`, measured by the box's own `repair_ci`), so the worker can decide here.
    return _rerun_after_a_pass_that_changed_nothing(lambda: _forge_for(project), inp, passed,
                                                    human=human)


@activity.defn
async def fetch_ticket_title(inp: TicketRef) -> str:
    """Read-only: the ticket's title, so the workflow can stamp it into its memo and the panel
    shows "#123 Add health check" instead of a bare number. Best-effort — the caller ignores a
    failure (a title is cosmetic, never worth failing or delaying a job for). Worker (creds)."""

    tracker = _tracker_for(ProjectRegistry().get(inp.project))
    return await asyncio.to_thread(lambda: tracker.get_ticket(inp.issue).title)


@activity.defn
async def mark_needs_action(inp: HoldSyncInput) -> str:
    """Reconcile the board to a parked (Needs Action) state from the WORKFLOW, and return the
    ticket's CREATOR login so the caller can route the escalation to them (there is no assignee
    in a lights-out flow). The in-job orchestrator normally sets the tracker status as it parks —
    but a crash or activity timeout kills the job BEFORE it can, so the ticket silently stays
    'In progress' while it's really waiting for a human (the hole #394 hit). Best-effort and
    idempotent. Returns "" if the author can't be read. Worker (creds)."""
    inp = await _as_told(inp)
    tracker = _tracker_for(ProjectRegistry().get(inp.project))
    try:
        state = JobState(inp.state)
    except ValueError:
        # A state nobody defined means a caller is out of step with the contract — the ticket is
        # parked safely, but something upstream is wrong.
        activity.logger.warning("unknown job state %r — treating #%s as on hold",
                                inp.state, inp.issue)
        state = JobState.ON_HOLD

    def _apply() -> str:
        author = ""
        try:
            author = tracker.get_ticket(inp.issue).author or ""
        except Exception:  # noqa: BLE001 — the creator is a nice-to-have, never worth failing
            # The escalation goes out addressed to nobody in particular.
            activity.logger.warning("could not find who created #%s", inp.issue)
            author = ""
        # THROUGH THE CARD'S DOOR (ADR-0055, #413): `parked`, the park's own state as the column
        # and the note as the comment — on every row, where `set_state(reason=…)` wrote it on two
        # and dropped it on the local board. A park the box reached was applied by the worker
        # already (#414), and its id answers this from the card's record: one park, one row
        from beeverforge.lifecycle import CardEvent, transition

        moved = transition(ProjectRegistry().get(inp.project), inp.issue, CardEvent.PARKED,
                           by="the workflow", facts={"job_state": state.value,
                                                     "note": inp.note or "",
                                                     **({"stop": entry} if (
                                                         entry := stops.kept(inp.stop)) else {})},
                           tracker=tracker,
                           event_id=inp.event_id or _this_activitys_event("parked"))
        if moved.refused:
            activity.logger.info("mark_needs_action: #%s not parked by the door (%s)", inp.issue,
                                 moved.refused[:160])
        _a_capability_escaped(inp, tracker)
        return author

    try:
        return await asyncio.to_thread(_apply)
    except Exception:  # noqa: BLE001 — reconciliation is best-effort; never fail the park
        activity.logger.warning(
            "mark_needs_action: could not set %s#%s → %s", inp.project, inp.issue, state.value)
        return ""


def _a_capability_escaped(inp: HoldSyncInput, tracker) -> None:
    """A RUN THAT DELIVERED NOTHING BECAUSE THIS DEPLOYMENT LACKS A CAPABILITY
    (ready-before-the-lane §5): its park stays a park about the run, and the people who own the
    cause are told — the operators with the finding, the requester plainly that the factory cannot
    do this yet (`endings.route`'s operators' branch, the card left where its park put it) — and
    the escape is counted (`ready.escaped`). Every other park is left as it was. NEVER RAISES."""
    from beeverforge.contracts import refinement

    if inp.state != JobState.NEEDS_REFINEMENT.value or inp.cause != \
            refinement.PLATFORM_CAPABILITY:
        return
    try:
        from beeverforge.runtime import endings, ready

        project = ProjectRegistry().get(inp.project)
        endings.route(
            project, inp.issue, cause=inp.cause, reason=inp.note or "", finding=inp.finding,
            tracker=tracker, event_id="", box_said=bool(inp.event_id),
            telling=endings.Telling(
                operators=lambda sentence: ready.tell_the_operators(project, inp.issue, sentence),
                comment=_queued(project, tracker).comment, move=False))
        ready.escaped(project, inp.issue, cause=inp.cause, reason=inp.note or "",
                      finding=inp.finding, cost_usd=inp.cost_usd,
                      once=_this_activitys_event("escaped"))
    except Exception as exc:  # noqa: BLE001 — the park stands; the log says what was not told
        activity.logger.warning("BEEVERFORGE_OPERATORS_UNTOLD %s#%s — the capability this run "
                                "lacked could not be told (%s)", inp.project, inp.issue,
                                str(exc)[:160])


@activity.defn
async def end_for_refinement(inp: HoldSyncInput) -> str:
    """A run found its card needs refinement, and the job ends instead of parking on the lane: the
    end is ROUTED BY ITS CAUSE (`endings.route`, the one function). The product owner's — the
    card's content, a builder that gave no reason — puts the card back in the backlog AWAITING
    REFINEMENT through its door, with the run's finding on its record (`inp.finding`, the
    builder's words part by part, beside the note), and the product owner takes it up: a
    needs-action conversation with the card's requester, which the product admins read, seeded
    with the question built from that finding; when the refinement came back twice on an
    unchanged card, the question goes to the product admins. Asked once per question (`once`); the
    card is never parked for it and never queued by an answer (`park=False`).

    `inp.event_id` is the park the box already handed back (`recorded_park`), answered from the
    card's record: the box said the finding on the card, so the door says nothing twice. NEVER
    RAISES: the job ends whatever this managed, and the log says what it did not."""
    inp = await _as_told(inp)

    def _do() -> str:
        from beeverforge.runtime import endings

        project = ProjectRegistry().get(inp.project)
        tracker = _tracker_for(project)
        done = endings.route(
            project, inp.issue, cause=inp.cause, reason=inp.note or "", finding=inp.finding,
            tracker=tracker, event_id=inp.event_id or _this_activitys_event("refused"),
            box_said=bool(inp.event_id), asking=_asking(project, tracker))
        # A RUN THAT DISCOVERED ITS CARD NEEDS REFINEMENT IS AN ESCAPE (ready-before-the-lane §4):
        # the door should have caught it — counted with the verdict the card had, the builder's
        # finding and what the run cost, once per run
        from beeverforge.runtime import ready

        ready.escaped(project, inp.issue, cause=done.cause, reason=inp.note or "",
                      finding=inp.finding, cost_usd=inp.cost_usd,
                      once=inp.event_id or _this_activitys_event("escaped"))
        activity.logger.info("BEEVERFORGE_AWAITING_REFINEMENT %s#%s — %s (%s)%s; %s", inp.project,
                             inp.issue,
                             "back in the backlog with the product owner" if done.awaiting
                             else "not recorded on the card", done.cause,
                             " (twice: the product admins are asked)" if done.twice else "",
                             done.asked)
        return done.asked

    try:
        return await asyncio.to_thread(_do)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_REFINEMENT_UNRECORDED %s#%s — the card awaiting "
                                "refinement could not be handed to the product owner (%s)",
                                inp.project, inp.issue, str(exc)[:160])
        return "failed"


@activity.defn
async def claim_card(inp: ClaimInput) -> str:
    """Claim the job's card for THIS WORKER'S deployment, before the job moves or writes anything
    (#749): `""` when the claim is this deployment's, else the holder that has it.

    THE WORKER NAMES ITSELF, here and nowhere upstream: the process that started the job (the
    panel, the CLI) may run with another environment, and a claim taken under a name the worker
    does not answer to would hold the card against the worker itself, with no release to free it.
    The scan's `_not_claimed_elsewhere` asks the same `deployment_id`, on the same worker.

    HELD ELSEWHERE IS AN ANSWER, NOT AN ERROR: the job ends on it, and this is where it is said —
    one `BEEVERFORGE_CLAIMED_ELSEWHERE <card> <holder>` line. A claim that could not be decided
    (`ClaimFailed`: a refusal that is not "already exists", a forge with no atomic create) is not
    retried and never a win; the job ends on its sentence. Any other error (`ClaimUnanswered` — a
    5xx, the forge not answering — a spent rate limit, a timeout) is retried by the engine: the
    claim is idempotent, since a create that went through before an attempt died is this
    deployment's own claim the next time."""
    from beeverforge.adapters.forge.base import Claimed, ClaimFailed, HeldBy, Holder
    from beeverforge.runtime import claims

    me = Holder(deployment=claims.deployment_id(), run=inp.run)
    project = ProjectRegistry().get(inp.project)
    forge = _forge_for(project)
    try:
        said = await asyncio.to_thread(claims.claim, project, inp.issue, me, forge=forge)
        if inp.run and isinstance(said, Claimed) and said.holder.run != inp.run:
            said = await _claimed_again(project, inp.issue, me, said, forge)
    except ClaimFailed as exc:
        activity.logger.warning("BEEVERFORGE_CLAIM_FAILED %s#%s %s", inp.project, inp.issue, exc)
        raise ApplicationError(str(exc), type="ClaimFailed", non_retryable=True) from exc
    if isinstance(said, HeldBy):
        activity.logger.warning("BEEVERFORGE_CLAIMED_ELSEWHERE %s#%s %s — this job ends without "
                                "moving or writing anything", inp.project, inp.issue,
                                said.holder.deployment)
        return str(said.holder)
    return ""


async def _claimed_again(project, issue: str, me, said, forge):
    """AN EARLIER JOB OF THIS DEPLOYMENT HOLDS THE CARD (#750): it ended parked and kept its claim,
    and a person moved the card back to the pickup column, so the poller started it again with a
    fresh run. Its workflow id is this job's, so no job of it runs here: the old claim is released,
    naming its holder, and the card claimed again in this job's name — the claim names the job that
    works it, and this job's exit releases it.

    A RELEASE THAT RAISED MAY STILL HAVE LOST THE CLAIM (someone else released it meanwhile), so the
    holder is read again. Gone, or another deployment's: the card is claimed as after a release, and
    that answer stands. Still this deployment's, or unread: the job works the card under the old
    claim, and says why its claim names another run."""
    from beeverforge.runtime import claims

    try:
        await _release_as(project, issue, said.holder, forge,
                          why="an earlier job of this deployment held it; this job claims it again")
    except Exception as exc:  # noqa: BLE001 — what the card holds now decides, read below
        try:
            now = await asyncio.to_thread(claims.holder_of, project, issue, forge=forge)
        except Exception:  # noqa: BLE001 — unread: the old claim is taken to be there
            now = said.holder
        if now is not None and now.deployment == me.deployment:
            activity.logger.warning("the claim of %s#%s by an earlier job (%s) was not released "
                                    "(%s) — this job works the card under it", project.name,
                                    issue, said.holder, str(exc)[:200])
            return said
        activity.logger.warning("the release of the claim of %s#%s by an earlier job (%s) failed "
                                "(%s), and that claim is gone — claiming the card again",
                                project.name, issue, said.holder, str(exc)[:200])
    return await asyncio.to_thread(claims.claim, project, issue, me, forge=forge)


async def _release_as(project, issue: str, holder, forge, *, why: str) -> str:
    """Release `issue`'s claim if it names `holder` (only its own); `""` when it was released or
    there was none, else the holder that has it. One `BEEVERFORGE_CLAIM_RELEASED` line per
    release, naming the holder it had."""
    from beeverforge.adapters.forge.base import Released
    from beeverforge.runtime import claims

    said = await asyncio.to_thread(claims.release, project, issue, holder, forge=forge)
    if isinstance(said, Released):
        activity.logger.info("BEEVERFORGE_CLAIM_RELEASED %s#%s held by %s — %s", project.name,
                             issue, said.holder, why)
        return ""
    return "" if said is None else str(said.holder)


@activity.defn
async def release_claim(inp: ClaimInput) -> str:
    """Release the job's claim on its card, AS THIS WORKER'S DEPLOYMENT (#750): `""` when it was
    released or there was none, else the holder that has it, which is left untouched.

    ONLY ITS OWN: the claim is released when it names this deployment AND `inp.run` — so a job
    ending releases the claim IT took, a stop the claim of the run it stopped, and never the one
    another deployment, or a live job of this one, took meanwhile. An error raises, and the engine
    asks again; the job's ending never waits on it (`JobWorkflow._release_claim`)."""
    from beeverforge.adapters.forge.base import Holder
    from beeverforge.runtime import claims

    project = ProjectRegistry().get(inp.project)
    me = Holder(deployment=claims.deployment_id(), run=inp.run)
    left = await _release_as(project, inp.issue, me, _forge_for(project),
                             why="its job ended")
    if left:
        activity.logger.info("the claim of %s#%s is %s's, not this job's — left as it is",
                             inp.project, inp.issue, left)
    return left


@activity.defn
async def the_claim_id() -> ClaimId:
    """The id THIS worker claims cards as, and whether it is configured (#749) — read here, in the
    worker's own environment, the one `claim_card` reads, for a `doctor` run in the panel: the
    panel's environment may name another, and a record on disk may be one the worker could not
    overwrite."""
    from beeverforge.runtime import claims

    return ClaimId(deployment=claims.deployment_id(), configured=claims.deployment_id_configured())


async def _record_outcome(inp: HoldSyncInput) -> str:
    """Write a job's TERMINAL state into its journal — the record that outlives the engine.

    THE LIE THIS ENDS (pilot, 2026-08-17). The journal is written by the in-box orchestrator, and
    the outcome is decided by the WORKFLOW — after that box is gone. So `#89`'s journal read, in
    full: … validating → reviewing → `review: rejected`, and then nothing. Its `open_pr` had
    raised (the branch carried zero commits, which GitHub refuses), the workflow caught it and
    parked the job, the BOARD said *Needs Action* and the engine agreed — and the durable record
    stopped one event short of the only fact anybody needed.

    That is not a cosmetic gap. Temporal's default namespace keeps 24h of history; a day later the
    engine is empty and this file is the ONLY answer to "what happened to #89". Both readers that
    matter get it wrong: the panel's Recent runs called a parked job `reviewing`, and the operator
    was told *nothing shipped yet* about a floor that had shipped two tickets.

    ONE CALL SITE, AT THE ONE EXIT (`JobWorkflow.run`), on purpose. The terminal state is decided
    in a dozen branches — a crash, a rate-limit ladder giving up, an operator's skip, an answered
    merge gate, a chain that ends at its last stage — and a rule that has to be remembered in each
    of them is a rule most of them will eventually forget. That is the defect this platform has
    shipped seventeen times; the fix is a seam, not a reminder.

    AND ONE MORE, WHERE A CARD OUTLIVES ITS JOB (#448 slice 5): when the project's watched deploy
    is the card's last stage, the job ends at the merge with the card In review, and the deploy
    watch is what ends the card — so it records that ending here too (`DeployWatchWorkflow.
    _the_last_stage`), after its settle went through the card's door, which announced the
    delivery when the deploy was green. The job's own line still says `merged`.

    APPENDS, NEVER REWRITES. The journal is append-only like every other record here: the run's
    own `reviewing` stays true (it WAS reviewing), and this adds what it became.

    NO ANNOUNCEMENT HERE SINCE #414. It asked, for a job that ended with its card done, whether
    that completed a delivery — the second producer beside the card's door. Every way a card
    reaches Done is a transition of that door now (the settle at the merge, the box's hand-back at
    its last stage, a person's close, a close observed on the vendor's own screen), and its
    `Loops("deliver")` announces what the card completes, recorded once per card.

    NEVER RAISES. The job has already ended; nothing about recording that may fail it.
    """
    inp = await _as_told(inp)

    def _write() -> str:
        # THE ONE WRITER OF THE ENDING LINE, which the attended driver writes through too (#551)
        from beeverforge.observability.job_record import record_ending

        return record_ending(ProjectRegistry().get(inp.project), inp.issue, inp.state,
                             by="the workflow", note=inp.note or "")

    def _the_row() -> bool:
        # AND ITS ROW IN THE METRICS (#609): the attended driver writes it through the same function
        from beeverforge.observability.job_record import record_job_ending

        return record_job_ending(project=inp.project, issue=inp.issue, state=inp.state,
                                 pr_url=inp.pr_url)

    def _the_checks() -> None:
        # the runs of the checks since the last attempt recorded, from the journal
        from beeverforge.observability.job_record import record_gate_runs

        record_gate_runs(project=inp.project, issue=inp.issue)

    await asyncio.to_thread(_the_row)     # never raises: telemetry is additive
    await asyncio.to_thread(_the_checks)  # nor this
    if await _a_hold_after_the_delivery(inp):
        activity.logger.info(
            "BEEVERFORGE_WATCH_ENDED_AFTER_THE_DELIVERY %s#%s — its record says delivered, so the "
            "watch's %s is not written in its journal", inp.project, inp.issue, inp.state)
        return inp.state
    try:
        recorded = await asyncio.to_thread(_write)
    except Exception as exc:  # noqa: BLE001 — the job ended; the record failing must not undo it
        activity.logger.warning(
            "BEEVERFORGE_OUTCOME_NOT_JOURNALLED %s#%s ended as %s and its journal does not say so "
            "(%s) — once the engine's retention window passes, nothing will",
            inp.project, inp.issue, inp.state, str(exc)[:160])
        recorded = "unrecorded"
    return recorded


async def _a_hold_after_the_delivery(inp: HoldSyncInput) -> bool:
    """Whether this is a deploy watch's hold of a card whose record says it is delivered already:
    a later green run delivered it while the watch was still counting, and an `on_hold` written now
    would stand over the delivery for good, for nothing reads a delivered card again. THE RECORD,
    NOT THE DOOR'S REFUSAL of the park, which a board that cannot be read refuses too. A record
    that cannot be read is not "delivered"."""
    if inp.state != JobState.ON_HOLD.value or not activity.in_activity() \
            or activity.info().workflow_type != "DeployWatchWorkflow":
        return False

    def _delivered() -> bool:
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.lifecycle import CardEvent, record

        try:
            history = record.read(record.keyed_sink(), inp.project, canonical_ref(inp.issue))
        except Exception as exc:  # noqa: BLE001 — unread: the line is written as ever
            activity.logger.warning("BEEVERFORGE_CARD_RECORD_UNREAD project=%s card=%s — %s",
                                    inp.project, inp.issue, str(exc)[:160])
            return False
        latest = history.latest_move
        return latest is not None and latest.event == CardEvent.DELIVERED

    return await asyncio.to_thread(_delivered)


@activity.defn
async def record_outcome(inp: HoldSyncInput) -> str:
    """Write a job's terminal state into its journal, carrying the job's correlation id (#43)."""
    from beeverforge.observability import audit

    with audit.correlation_scope(getattr(inp, "correlation_id", "")):
        return await _record_outcome(inp)


#: How long an activity that tells a requester something waits for it — well inside its two
#: minutes (`tell_the_requester`, `card_adjusted`).
_ANNOUNCE_WITHIN = 75.0


def _ready_to_try(project, card: str, pr_url: str, *, by: str, review: str = "",
                  tracker=None, ports=None) -> bool:
    """`pr_opened` through the card's door (ADR-0055, #414): its requester hears the change is
    theirs to try (`events.ready_to_try`), once per card and pull request. Returns whether they
    were told NOW. The live preview's link travels when one is up (#405).

    ONE TRANSITION WITH THE BOX'S (`handed_back.gate_event`): the box that opened the pull request
    handed it back first, and the worker applied it with its column and this telling — so the
    watch and the round, coming after it, are answered from the card's record. They hand in a
    gate a person holds (`needs_person`) and no note: the box said the pull request on the card,
    and a watch or a round that comes first, for a box from before the hand-back, says nothing
    there twice either."""
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.handed_back import gate_event
    from beeverforge.preview.live import link_for

    moved = transition(project, card, CardEvent.PR_OPENED, by=by,
                       facts={"pr_url": pr_url, "review": review, "needs_person": True,
                              "note": "", "preview_url": link_for(project, card)},
                       tracker=tracker, ports=ports, event_id=gate_event(pr_url))
    if moved.refused:
        activity.logger.info("#%s: its door did not hand the pull request to its requester (%s)",
                             card, moved.refused[:160])
    return moved.outcome("tell") == "told" and not moved.replayed


def _pull_requests_waiting(project, gates: list[tuple[str, str]]) -> list[str]:
    """`events.pull_requests_at_the_gate`, never raising (#267 slice 3) — and, first, the
    catch-all of the ready-for-you telling (#401): a gate the watch did not announce (a job whose
    history predates `tell_the_requester`, a merge handed to a person later) is handed to the
    card's door as `pr_opened` on the first round that sees it, and one the watch did announce is
    answered from the card's record (#414). Returns the cards told now.

    ONE PORT FOR THE ROUND: the board is read once for every gate it holds, not once per gate."""
    told: list[str] = []
    try:
        from beeverforge.lifecycle.ports import Ports
        from beeverforge.product import events

        ports = Ports(project, tracker=_tracker_for(project))
        for card, pr in gates or []:
            try:
                if _ready_to_try(project, card, pr, by="the tech-lead's round", ports=ports):
                    told.append(card)
            except Exception as exc:  # noqa: BLE001 — one card's telling is not the round's price
                activity.logger.warning("could not hand #%s's pull request to its requester (%s)",
                                        card, str(exc)[:160])
        events.pull_requests_at_the_gate(project, gates)
        # …AND WHILE QUEUED CARDS WAIT FOR ONE, ITS REQUESTER AND THE OPERATORS HEAR IT (the stop of
        # 2026-12-12): the requester in their conversation, the operators on the card
        for held in events.lanes_held_at_the_gate(project, gates):
            _the_lane_is_held(project, held)
    except Exception as exc:  # noqa: BLE001 — never the floor report's price
        activity.logger.warning("could not tell the product role which pull requests wait on a "
                                "person (%s)", str(exc)[:160])
    return told


def _the_lane_is_held(project, held: dict) -> None:
    """A pull request a person holds while queued cards that depend on it wait, SAID ON THE CARD for
    the operators and in the log (`BEEVERFORGE_LANE_HELD`). Never raises: a card that could not be
    told is said in the log by name."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.techlead import voice as tl_voice

    lang = getattr(project, "language", None)
    # NAMED AS THE BOARD NAMES THEM: `#12` on a numbered board, `CONT-412` on Jira
    behind = [ref_label(str(b)) for b in held.get("behind") or []]
    text = tl_voice.say(tl_voice.NARRATION, "lane.held", lang, card=ref_label(str(held["card"])),
                        pr=held["pr"], hours=int(held.get("hours") or 0), count=len(behind),
                        first=", ".join(behind[:3]) + (", …" if len(behind) > 3 else ""))
    if held.get("last"):
        text += tl_voice.say(tl_voice.NARRATION, "lane.held.last", lang)
    activity.logger.warning("BEEVERFORGE_LANE_HELD %s #%s — %s has waited %d h for a person's "
                            "merge with %d queued card(s) that wait for it", project.name,
                            held["card"], held["pr"], int(held.get("hours") or 0), len(behind))
    try:
        _queued(project, _tracker_for(project)).comment(str(held["card"]), text)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_TICKET_COMMENT_LOST %s#%s — the held lane is not on "
                                "the card (%s)", project.name, held["card"], str(exc)[:160])


def _ask_its_reviewers(project, pr_url: str) -> None:
    """The reviewers the project's manifest names, asked on the forge as the box asks them when it
    opens a pull request for a person. Never raises: whoever asked for the card is told all the
    same."""
    try:
        # THE REVIEWERS OF THE REPOSITORY THE PULL REQUEST IS IN, not of the project's own
        reviewers = list(getattr(_manifest_of_the_change(project, pr_url), "reviewers", None)
                         or [])
        if reviewers:
            _forge_for(project).request_reviewers(pr=pr_url, reviewers=reviewers)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_REVIEWERS_NOT_ASKED %s %s (%s)",
                                getattr(project, "name", "?"), pr_url, str(exc)[:160])


@activity.defn
async def tell_the_requester(inp: ReadyForYouInput) -> bool:
    """A PULL REQUEST A PERSON MUST DECIDE JUST ENTERED THE MERGE WATCH, and whoever asked for the
    card hears it in the conversation they asked in (#401) — `pr_opened`, through the card's door
    since #414 (`_ready_to_try`), whose one telling the round's catch-all shares.

    HERE, ON THE WORKER, AND NOT WHERE THE PULL REQUEST WAS OPENED. The machine that opens it runs
    wherever the job runs — on a remote box, another machine with no product memory — and the
    delivery ledger that says whose conversation a card came from lives here. The watch is also the
    one point both ways into a human gate pass through: a job that just opened its pull request,
    and a person resuming a merge the forge refused.

    NEVER RAISES, AND BOUNDED: the job is waiting on a person either way; a telling that could not
    be made is the tech-lead round's to make on its next pass. Returns whether it was told now."""
    def _tell() -> bool:
        try:
            from beeverforge.product.events import _stance

            project = ProjectRegistry().get(inp.project)
            # THROUGH THE CARD'S DOOR (ADR-0055, #414), as `pr_opened`, with the review's word and
            # the preview's link when one is already up (#405): the message then says "try it
            # here" instead of "start it"; one that comes up later says so itself (`preview_up`)
            if inp.ask_reviewers:
                _ask_its_reviewers(project, inp.pr_url)
            return _ready_to_try(project, inp.issue, inp.pr_url, by="the workflow",
                                 review=_stance(inp.verdict), tracker=_tracker_for(project))
        except Exception as exc:  # noqa: BLE001 — the round says it, an hour late at worst
            activity.logger.warning("could not tell %s#%s's requester it is ready for them (%s)",
                                    inp.project, inp.issue, str(exc)[:160])
            return False

    try:
        return await asyncio.wait_for(asyncio.to_thread(_tell), timeout=_ANNOUNCE_WITHIN)
    except TimeoutError:
        activity.logger.warning("telling %s#%s's requester outlived %ss — the round tells them",
                                inp.project, inp.issue, _ANNOUNCE_WITHIN)
        return False


@activity.defn
async def card_adjusted(inp: AdjustedInput) -> str:
    """A PASS A PERSON ASKED FOR REWROTE THE PULL REQUEST, and it ends the way the first pass did
    (#413 part 3, #448 slice 2): `adjusted` through the card's door — a comment saying whose pass
    it is, the live preview rebuilt from the new head, and the requester told that THIS pass is
    theirs to try, keyed by its number.

    THE GAP IT CLOSES, measured on a live run (#448, card #1000007): the operator's adjust pass
    ended, and nothing rebuilt the preview or told the requester — `ready_for_you` is keyed on the
    card and the pull request, which a second pass does not change, so it was deduplicated away.

    A PASS THAT CHANGED NOTHING (`unchanged`) is told as that, with what the builder answered: the
    preview stands, and nothing is said to be ready.

    NEVER RAISES: the pass is pushed and the gate re-opens whatever this manages to say; what
    failed is the door's record, and the hourly round applies it again."""
    def _apply() -> str:
        from beeverforge.lifecycle import CardEvent, transition
        from beeverforge.product.voice import card_note

        project = ProjectRegistry().get(inp.project)
        # THE CARD QUOTES A PERSON WHOLE: it is what they asked for. The factory's own stays short
        asked = inp.instruction[:280] if inp.by == THE_TECH_LEAD else inp.instruction
        said = card_note("adjusted_unchanged" if inp.unchanged else "adjusted",
                         who=inp.by or "a person",
                         why=inp.answer if inp.unchanged else asked,
                         language=getattr(project, "language", None))
        moved = transition(project, inp.issue, CardEvent.ADJUSTED, by=inp.by or "a person",
                           why=inp.instruction[:280],
                           facts={"pass_number": inp.pass_number, "pr_url": inp.pr_url,
                                  "note": said,
                                  "by_the_factory": inp.by == THE_TECH_LEAD,
                                  "instruction": inp.instruction,
                                  **({"unchanged": True, "answer": inp.answer}
                                     if inp.unchanged else {}),
                                  # WHAT THE PASS CHANGED AND PUT BACK, for the card's story
                                  **({"changed": list(inp.changed),
                                      "restored": list(inp.restored)} if inp.measured else {})},
                           tracker=_tracker_for(project), event_id=_pass_event(inp.pass_number))
        return moved.refused or ", ".join(f"{n}={o}" for n, o in moved.effects)
    try:
        return await asyncio.wait_for(asyncio.to_thread(_apply), timeout=_ANNOUNCE_WITHIN)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("the adjust pass of %s#%s was not recorded as such (%s)",
                                inp.project, inp.issue, str(exc)[:160])
        return "unrecorded"


@activity.defn
async def card_pass_granted(inp: PassGrantedInput) -> str:
    """`pass_granted` through the card's door, by the job that TOOK the grant: who gave it, when and
    why, and the same said on the card. Returns "" once recorded, else why the door will not.

    RAISES for what another try can mend (a card or a record that cannot be read or written), so
    the engine tries again; the event id makes a second try one record. A deployment that keeps no
    record at all is applied once, like every transition there."""
    def _apply() -> str:
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.lifecycle import CardEvent, record, transition
        from beeverforge.product.voice import card_note

        project = ProjectRegistry().get(inp.project)
        keeps = True
        try:
            # READ FIRST: the door applies what it cannot record, and a retry would say it again
            record.read(record.keyed_sink(), inp.project, canonical_ref(inp.issue))
        except record.Unrecordable:
            keeps = False
        moved = transition(
            project, inp.issue, CardEvent.PASS_GRANTED, by=inp.by, why=inp.reason,
            facts={"note": card_note("pass_granted", who=inp.by, why=inp.reason,
                                     language=getattr(project, "language", None))},
            tracker=_tracker_for(project), event_id=_this_activitys_event("pass_granted"))
        if moved.unread or (keeps and not moved.refused and not moved.recorded):
            raise RuntimeError(moved.refused or "the card's record could not be written")
        return moved.refused or ("" if moved.recorded else "this deployment keeps no card record")

    return await asyncio.to_thread(_apply)


@activity.defn
async def file_documents(inp: FileDocumentsInput) -> FiledDocuments:
    """FILE THE DOCUMENTS A CARD DELIVERS INTO THE PRODUCT'S CONTEXT REPOSITORY (T7), on the worker,
    through the Documents door: one commit by the factory, citing the card, on the context
    repository's own branch, under the product's semaphore like every write of its record.

    The builder never writes the context repository: what it wrote in its outbox travelled here in
    the run's result, after the review read it against every criterion. Each filed path is recorded
    as delivered by the card (`documents/provenance.py`, `source: delivered`) — where the delivery's
    announcement and the Documents read find the card that delivered it — and read at once
    (`documents/ingest.py`), so the role and the Documents area see it now.

    NEVER RAISES: an outcome that is not `ok` says why in one sentence, and the workflow parks the
    card, undelivered, with the documents kept. Filing again files nothing twice."""
    project = ProjectRegistry().get(inp.project)
    return await asyncio.to_thread(_file_the_documents, project, inp)


def _file_the_documents(project, inp: FileDocumentsInput) -> FiledDocuments:
    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.contracts.refs import ref_label
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.product import semaphore
    from beeverforge.product.authoring import file_delivered_documents
    from beeverforge.product.delivery import document_link
    from beeverforge.runtime.product_material import docs_repo_of

    docs = docs_repo_of(project)
    paths = [d.path for d in inp.documents]
    if not docs:
        return FiledDocuments(ok=False, paths=paths, detail=(
            f"{project.name} names no context repository (or its product module is switched "
            f"off), so the documents have nowhere to be filed"))
    if not inp.documents:
        return FiledDocuments(ok=False, repo=docs, detail="the run handed no document to file")
    card = ref_label(inp.issue)
    title = " ".join((inp.title or "").split())[:120]
    message = "\n".join([
        f"{card}: {title}" if title else f"{card}: the documents it delivers", "",
        f"Delivered by card {card} of {project.name}: written by the factory's builder, read "
        f"against every criterion of the card by its review, and filed by the factory"
        + (f" when its pull request merged ({inp.pr_url})" if inp.pr_url else "") + ".", "",
        f"Card: {card}"])
    try:
        token = forge_token_for(project) or deployment_forge_token(project) or ""
        url = clone_url_for(project, docs, token=token)
        with semaphore.held(project, timeout=semaphore.TIMEOUT_SECONDS):
            written = file_delivered_documents(
                docs_repo=docs, clone_url=url, message=message,
                documents={d.path: d.text for d in inp.documents},
                base=getattr(project.product, "docs_branch", "") or "main",
                language=str(getattr(project, "language", "") or "") or None)
    except Exception as exc:  # noqa: BLE001 — said, and the workflow parks with them kept
        activity.logger.warning("BEEVERFORGE_DOCUMENTS_UNFILED project=%s card=%s — %s",
                                project.name, card, str(exc)[:200])
        return FiledDocuments(ok=False, repo=docs, paths=paths, detail=(
            f"the context repository could not be written ({str(exc)[:200]})"))
    if not written.ok:
        activity.logger.warning("BEEVERFORGE_DOCUMENTS_UNFILED project=%s card=%s — %s",
                                project.name, card, written.detail[:200])
        return FiledDocuments(ok=False, repo=docs, paths=paths, detail=written.detail)
    if not written.existed:
        # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the documents committed into
        # the context repository. A filing that found them there already wrote nothing
        from beeverforge.product import stop

        stop.wrote()
    _delivered_by_the_card(project, card, paths, title)
    activity.logger.info("BEEVERFORGE_DOCUMENTS_FILED project=%s card=%s repo=%s commit=%s "
                         "existed=%s paths=%s", project.name, card, docs, written.ref[:12],
                         written.existed, ",".join(paths))
    return FiledDocuments(ok=True, repo=docs, commit=written.ref, paths=paths,
                          existed=written.existed,
                          links=[document_link(project.name, p) for p in paths])


def _delivered_by_the_card(project, card: str, paths: list[str], title: str) -> None:
    """Each filed path, recorded as delivered by `card`, and read at once. Best-effort: the
    documents are filed whatever these do, and each says what it could not do in the log."""
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key

    key = product_key(project)
    for path in paths:
        provenance.record(key, path, by="the factory", source=provenance.DELIVERED, card=card,
                          title=title)
    try:
        from pathlib import Path

        from beeverforge.product.documents.ingest import ingest
        from beeverforge.product.module import ProductModule

        ctx = ProductModule(project).context(refresh=True)
        if ctx.docs_path:
            ingest(project, root=Path(ctx.docs_path), commit=ctx.docs_commit, paths=paths,
                   terms=[fact.term for fact in ctx.domain.live()], conversation="",
                   budget_seconds=120)
    except Exception as exc:  # noqa: BLE001 — filed; read at the next refresh instead, said here
        activity.logger.info("BEEVERFORGE_DOCUMENTS_NOT_READ_YET project=%s card=%s — the filed "
                             "documents are read at the next refresh (%s)", project.name, card,
                             str(exc)[:160])


@activity.defn
async def tell_the_requester_it_merged(inp: MergedInput) -> bool:
    """A CARD'S PULL REQUEST MERGED, and whoever asked for the card hears it went in (#448 slice 3,
    `events.merged_for_you`) — whoever merged it: a person, the factory on its own, or the merge a
    requester's acceptance gave when the look was all that held it.

    HERE, ON THE WORKER, for `tell_the_requester`'s reason: the ledger that says whose conversation
    a card came from, and the store that says where it was accepted, live here, never in the box.

    THROUGH THE CARD'S DOOR (#448 slice 6, ADR-0055 amended 2026-10-05): `merged`, the one hand of
    it that knows whether stages follow, keyed by the pull request (`handed_back.merged_event`) —
    so a retried or replayed activity is answered from the card's record, and its row's telling
    (`Tell(merged_for_you)`, `events.went_in`) is said once per card and pull request.

    NEVER RAISES, AND BOUNDED: the change is in either way. Returns whether it was told now."""
    def _tell() -> bool:
        try:
            from beeverforge.lifecycle import CardEvent, transition
            from beeverforge.lifecycle.handed_back import merged_event

            project = ProjectRegistry().get(inp.project)
            moved = transition(project, inp.issue, CardEvent.MERGED,
                               by=inp.merged_by or "the workflow",
                               facts={"pr_url": inp.pr_url, "stages_follow": inp.stages_follow,
                                      "note": inp.note if inp.merged_by_hand else "",
                                      **({"merged_by": inp.merged_by} if inp.merged_by else {}),
                                      **({"merged_by_hand": True} if inp.merged_by_hand else {})},
                               tracker=_tracker_for(project),
                               event_id=merged_event(inp.pr_url) if inp.pr_url else "")
            if moved.refused:
                activity.logger.info("#%s: its door did not hand the merge to its requester (%s)",
                                     inp.issue, moved.refused[:160])
            return moved.outcome("tell") == "told" and not moved.replayed
        except Exception as exc:  # noqa: BLE001 — the merge stands; only the telling is lost
            activity.logger.warning("could not tell %s#%s's requester it went in (%s)",
                                    inp.project, inp.issue, str(exc)[:160])
            return False

    try:
        return await asyncio.wait_for(asyncio.to_thread(_tell), timeout=_ANNOUNCE_WITHIN)
    except TimeoutError:
        activity.logger.warning("telling %s#%s's requester it went in outlived %ss — nothing else "
                                "says it", inp.project, inp.issue, _ANNOUNCE_WITHIN)
        return False


#: How long a skip waits for its leftover box to go, under what `settle_ticket` is given.
_A_BOX_GOES_WITHIN = 60.0


def _no_box_outlives_a_skip(project, inp: HoldSyncInput) -> None:
    """Remove the box a dead worker left of a job that was then skipped. NEVER RAISES: the skip
    stands, and a box still there is named in the log. A box on another machine ends there, and a
    kind with no leftover to remove has no such method."""
    if not inp.sandbox:
        return
    try:
        from beeverforge.adapters.sandbox.registry import build_sandbox

        if installed_box_traits(inp.sandbox).remote:
            return
        _view, repo_key = _runner_view(project, inp.issue)
        box = build_sandbox(inp.sandbox, image=_resolved_image(project, sandbox=inp.sandbox),
                            project=repo_key or project.name)
        if (remove := getattr(box, "remove_a_leftover", None)) is not None:
            remove(branch_of(project, inp.issue, inp.change))
    except Exception as exc:  # noqa: BLE001 — named, and the skip stands
        activity.logger.warning("BEEVERFORGE_BOX_LEFT_BEHIND %s#%s was skipped and whether its box "
                                "is gone is not known (%s)", inp.project, inp.issue, str(exc)[:200])


@activity.defn
async def settle_ticket(inp: HoldSyncInput) -> str:
    """Record a job's TERMINAL outcome on the tracker: the board column, and one comment saying
    why it ended there.

    SEPARATE FROM `mark_needs_action`, WHICH IS THE PARKED TWIN. That one also reads the ticket's
    author, because a park has to be escalated to somebody; an ended job has nobody to route to,
    and the read is a request against the same credential the poller and every running job share.
    Two jobs, two activities — the alternative was calling something named `mark_needs_action` to
    mark a ticket done, which is the kind of sentence a maintainer later believes.

    WHY THE WORKFLOW HAS TO DO THIS AT ALL (pilot, 2026-08-16). The in-job orchestrator writes the
    tracker state as it goes, but the human-gated merge happens OUTSIDE it: the operator answers
    the gate, the workflow lands the PR, and the machine that owns the writing has long since
    returned. `JobState.MERGED` also maps to *In review* by design (merged is still overseen while
    it deploys), so for a project whose manifest declares no `environments:` — which is every
    project this platform's own onboarding creates — the promotion tail never runs, nothing ever
    writes `DONE`, and the card sits in *In review* for ever. The board's terminal column was
    unreachable.

    BEST-EFFORT, LIKE ITS TWIN. The ticket has already merged. Nothing about recording that may
    fail the job or hold the floor."""
    inp = await _as_told(inp)
    project = ProjectRegistry().get(inp.project)
    tracker = _tracker_for(project)
    try:
        state = JobState(inp.state)
    except ValueError:
        activity.logger.warning("unknown job state %r — not settling #%s", inp.state, inp.issue)
        return "unknown-state"
    # THROUGH THE CARD'S DOOR (ADR-0055, #413). A skip is `skipped` — and a person's skip or
    # discard went through the door from the action row already, so the card is in the backlog and
    # this settles nothing twice: no second comment on the rows that wrote `set_state`'s reason. A
    # job settled DONE is `delivered`: the card closes as delivered on every row, and the delivery
    # it completes is announced (on the local board it never was, the card staying open in Done).
    #
    # AND THE TWO ENDS OF A WATCHED DEPLOY THAT IS THE CARD'S LAST STAGE (#448 slice 5), each the
    # event the box's own outcome is (`handed_back.OUTCOMES`), so a card is one kind of card
    # whoever moved it: the job's settle at the merge is `merged` — In review, with the job's word
    # on why it waits — and the watch's deploy that failed or was never seen to finish is `parked`
    # (`on_hold`, Needs Action), nothing delivered and nobody told it is ready. The green deploy is
    # the watch's `delivered`, above: the door's `Loops("deliver")` announces it, at the last
    # stage and nowhere else (`record_outcome`, after it, only writes the journal).
    from beeverforge.contracts.tech_lead import a_session_looks
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.lifecycle.card import record_refused
    from beeverforge.lifecycle.table import State, after

    event = {JobState.SKIPPED: CardEvent.SKIPPED, JobState.DONE: CardEvent.DELIVERED,
             JobState.MERGED: CardEvent.MERGED, JobState.ON_HOLD: CardEvent.PARKED}.get(state)
    if event is None:
        activity.logger.warning("settle_ticket: %s is no ending the door knows — #%s left as it is",
                                state.value, inp.issue)
        return "unknown-state"
    facts: dict = {"note": inp.note or "", "job_state": state.value}
    if state is JobState.SKIPPED and inp.pr_left_open:
        facts.update(pr_left_open=True, pr_url=inp.pr_url)
    # …BEFORE ANY PERSON while the project still has such a session: the watch began hours ago
    the_leads = inp.lead and a_session_looks(project)
    why_it_failed = ""
    if inp.deploy:
        # THE WATCHED DEPLOY'S FACTS ON THE CARD'S RECORD (T3): which run failed, where, at which
        # stage — what the roles read when they are asked why a merged card is not delivered
        facts["deploy"] = {k: str(v)[:(1500 if k == "excerpt" else 400)]
                           for k, v in dict(inp.deploy).items()
                           if k in ("status", "run", "run_url", "stage", "excerpt", "whose")}
        # …AND SAID IN THE ROW'S OWN WORDS: the stage and the line, where the card's comment, the
        # story and the panel read its note
        from beeverforge.runtime.failure_evidence import of_deploy

        seen = of_deploy(facts["deploy"])
        if the_leads:       # what a person would have to do about it is said to a person
            seen = dataclasses.replace(seen, whose="")
        why_it_failed = seen.said(language=str(getattr(project, "language", "") or ""))
        if why_it_failed and not the_leads:
            facts["note"] = f"{facts['note']} {why_it_failed}".strip()
    if the_leads and event is CardEvent.PARKED:
        # THE TECH LEAD'S SESSION HAS IT BEFORE ANY PERSON: the card says what happened and who has
        # it, stays in its column, and nobody is asked anything (`handed_over.to_people` is)
        from beeverforge.techlead.voice import NARRATION, say

        facts.update(lead=True, reason=(inp.note or "")[:600], note=" ".join(say(
            NARRATION, "lead.has-the-deploy", getattr(project, "language", None),
            why=why_it_failed).split()))
    if event is CardEvent.SKIPPED:
        # AN ENDING WITHOUT DELIVERY, ON THE CARD'S RECORD (`runtime/endings.py`): a person's skip
        # the action row did not already record, or a pull request closed outside the job
        from beeverforge.runtime import endings

        facts[endings.ENDED] = await asyncio.to_thread(
            endings.stamp_for, project, inp.issue, tracker=tracker, outcome=endings.SKIPPED,
            reason=inp.note or "", by="the workflow", stop=inp.stop)
    by = "the workflow"
    if event is CardEvent.MERGED and inp.merged_by:
        by, facts["merged_by"] = inp.merged_by, inp.merged_by
    moved = await asyncio.to_thread(lambda: transition(
        project, inp.issue, event, by=by, facts=facts, tracker=tracker,
        why=why_it_failed, event_id=inp.event_id or _this_activitys_event(event.value)))
    if event in (CardEvent.MERGED, CardEvent.DELIVERED):
        # A CARD THE DOOR REFUSED, STARTED BY AN ADMIN'S FORCE UNCHANGED, AND BUILT: the refusal
        # was a FALSE HOLD (ready-before-the-lane §4), counted once per card and text
        from beeverforge.runtime import ready

        await asyncio.to_thread(ready.delivered, project, inp.issue)
    if event is CardEvent.SKIPPED:
        # AFTER THE CARD, AND BOUNDED: a daemon that does not finish held the skip itself
        try:
            await asyncio.wait_for(asyncio.to_thread(_no_box_outlives_a_skip, project, inp),
                                   timeout=_A_BOX_GOES_WITHIN)
        except TimeoutError:
            activity.logger.warning("BEEVERFORGE_BOX_LEFT_BEHIND %s#%s was skipped and its box did "
                                    "not go within %ss", inp.project, inp.issue, _A_BOX_GOES_WITHIN)
    if moved.refused:
        # SETTLED ONLY WHEN THE CARD IS WHERE THIS ENDING LEAVES IT, or — a skip's — ended
        # altogether. Anything else is a move that did not happen, and the card says why (#1468)
        done = moved.before is not None and (
            moved.before is after(event, facts)
            or (event is CardEvent.SKIPPED
                and moved.before in (State.CLOSED, State.REMOVED, State.DELIVERED)))
        if done:
            activity.logger.info("settle_ticket: #%s already settled as %s", inp.issue,
                                 event.value)
            return "already-settled"
        activity.logger.warning("settle_ticket: #%s not settled as %s (%s)", inp.issue,
                                event.value, moved.refused)
        await asyncio.to_thread(
            record_refused, project, inp.issue, event, moved.refused, by="the workflow",
            event_id="move_refused-" + (inp.event_id or _this_activitys_event(event.value)
                                        or uuid.uuid4().hex))
        return "refused"
    if moved.outcome("column").startswith("failed"):
        activity.logger.warning(
            "settle_ticket: could not set %s#%s → %s", inp.project, inp.issue, state.value)
        return "failed"
    return state.value


@activity.defn
async def check_deploy_status(inp: DeployStatusInput) -> dict:
    """Read-only: the deploy workflow's outcome on the PR's MERGE commit —
    {"status": success|failure|pending|none, "run_url": ..., "sha": ...}. The abandoned
    deploy-watch polls this and only NOTIFIES; it never gates (ADR-0005). Worker (gh + creds)."""

    def _read() -> dict:
        forge = _forge_of_the_card(ProjectRegistry().get(inp.project), inp.issue)
        sha = forge.merge_commit_sha(pr=inp.pr_url)
        if not sha:  # not merged yet (shouldn't happen post-merge) → nothing to watch
            return {"status": "none", "run_url": None, "sha": None}
        status, url = forge.deploy_run_status(sha=sha, workflow=inp.workflow)
        return {"status": status, "run_url": url, "sha": sha}

    return await asyncio.to_thread(_read)


@activity.defn
async def run_contents(inp: RunContentsInput) -> dict:
    """WHAT THE GREEN RUN PUBLISHED, for the criteria that name it (`runtime/run_contents.py`):
    `{ok, note, told, run, run_url, stage}` — whether every one is confirmed, what the card says,
    what the operators are told (`""` when nothing is theirs), and the finding for the card's
    record. READ-ONLY, bounded, and it tells nobody: the watch says it once. A forge that cannot
    be asked, or built, is "unknown", which is not confirmed."""
    from beeverforge.adapters.forge.base import run_id_of
    from beeverforge.runtime import run_contents as contents

    project = ProjectRegistry().get(inp.project)
    lang = getattr(project, "language", None)
    run = run_id_of(inp.run_url or "")

    def _read():
        try:
            forge = _forge_of_the_card(project, inp.issue)
        except Exception as exc:  # noqa: BLE001 — unknown, with the reason, for the operators
            activity.logger.warning("BEEVERFORGE_RUN_CONTENTS_UNREAD %s#%s — the forge could not "
                                    "be built (%s)", inp.project, inp.issue, str(exc)[:160])
            return contents.Seen(
                undecided=[(e.criterion, list(e.names)) for e in inp.expected],
                unknown=f"the forge could not be asked ({str(exc)[:120]})")
        return contents.look(forge, run=run, expected=inp.expected)

    seen = await asyncio.to_thread(_read)
    url = inp.run_url or ""
    if seen.unknown or seen.missing:
        activity.logger.warning("BEEVERFORGE_RUN_CONTENTS %s#%s run=%s missing=%s unknown=%s",
                                inp.project, inp.issue, run or "?", seen.missing,
                                seen.unknown or "-")
    return {"ok": seen.ok, "run": run, "run_url": url, "stage": contents.stage_of(seen),
            "note": (contents.findings(seen, language=lang) if seen.ok else
                     contents.held_note(seen, env=inp.env, url=url, language=lang)),
            "told": "" if seen.ok else contents.for_operators(
                inp.project, inp.issue, seen, env=inp.env, url=url, language=lang)}


@activity.defn
async def deploy_failure_detail(inp: DeployFailureInput) -> dict:
    """Why the watched deploy on the card's merge commit failed (T3): `{status, run, run_url,
    stage, excerpt, whose}` for the card's record — the telling lines of the log (scrubbed) and
    whose failure it is, which the list of what is stopped and the roles read when asked why. IT
    TELLS NOBODY: the operators are told ONCE, by the watch's own
    notice (`notify_deploy`), which carries the failing stage, its link and the end of its log when
    the watch delivers the card (`later_deploy.for_operators`) — this one used to send a second
    message, in English, for the same failed deploy. The requester is never shown the log: the card
    says the change is merged and being looked at. BEST EFFORT: what could not be read is said in
    the log, and the park stands without it."""
    from beeverforge.adapters.forge.base import run_id_of
    from beeverforge.runtime.failure_evidence import read_deploy_failure

    project = ProjectRegistry().get(inp.project)

    def _read() -> dict:
        forge = _forge_of_the_card(project, inp.issue)
        sha = forge.merge_commit_sha(pr=inp.pr_url)
        status, url = (forge.deploy_run_status(sha=sha, workflow=inp.workflow) if sha
                       else ("none", None))
        run = run_id_of(url or "")
        found = (read_deploy_failure(forge, run=run) if run else None) or {}
        return {"status": status, "run": run, "run_url": url or "",
                "stage": found.get("stage", ""), "excerpt": found.get("excerpt", ""),
                "whose": found.get("whose", ""), "url": found.get("url", "")}

    try:
        seen = await asyncio.to_thread(_read)
    except Exception as exc:  # noqa: BLE001 — the park stands without its reason
        activity.logger.warning("BEEVERFORGE_DEPLOY_FAILURE_UNREAD %s#%s — why the %s deploy did "
                                "not go green could not be read (%s)", inp.project, inp.issue,
                                inp.env, str(exc)[:160])
        # WHAT THE WATCH SAW, NEVER MORE: a deploy never seen to finish is not recorded as failed
        seen = {"status": inp.watched, "run": "", "run_url": "", "stage": "", "excerpt": "",
                "whose": ""}
    return {k: seen[k] for k in ("status", "run", "run_url", "stage", "excerpt", "whose")}


async def _the_failure_told(project, inp, lang: str, plain: str) -> str:
    """The operators' telling of a failed or never-finished last-stage deploy, with what the failing
    run says (`later_deploy.for_operators`); `plain` — the watch's one-line outcome — when nothing
    more could be read of a failure. NEVER RAISES."""
    from beeverforge.adapters.forge.base import run_id_of
    from beeverforge.runtime import later_deploy
    from beeverforge.runtime.failure_evidence import read_deploy_failure

    failing: dict = {}
    run = run_id_of(inp.run_url or "") if inp.status == "failure" else ""
    if run:
        try:
            forge = await asyncio.to_thread(_forge_of_the_card, project, inp.issue)
            failing = await asyncio.to_thread(read_deploy_failure, forge, run=run) or {}
        except Exception as exc:  # noqa: BLE001 — said; the telling goes without the log
            activity.logger.warning("BEEVERFORGE_DEPLOY_FAILURE_UNREAD %s#%s — why the %s deploy "
                                    "did not go green could not be read (%s)", inp.project,
                                    inp.issue, inp.env, str(exc)[:160])
            return later_deploy.for_operators(inp.project, inp.issue, env=inp.env,
                                              failing={"url": inp.run_url or ""}, language=lang,
                                              seen=inp.status)
    if not failing and inp.status == "failure" and not run:
        return plain
    return later_deploy.for_operators(
        inp.project, inp.issue, env=inp.env, language=lang, seen=inp.status,
        failing={"stage": failing.get("stage", ""),
                 "url": failing.get("url") or inp.run_url or "",
                 "excerpt": failing.get("excerpt", "")})


@activity.defn
async def notify_deploy(inp: DeployNotifyInput) -> None:
    """Emit the deploy-watch's outcome via the project's notifier (ADR-0005). A best-effort
    side channel — the merge already happened and the floor is free; this only informs."""
    from beeverforge.factory import notifier_for_project
    from beeverforge.techlead import voice as tl_voice

    project = ProjectRegistry().get(inp.project)
    lang = str(getattr(project, "language", "") or "")
    icon = {"success": "✅", "failure": "❌", "timeout": "⏱️"}.get(inp.status, "ℹ️")
    level = "info" if inp.status == "success" else "error"
    where = f" — {inp.run_url}" if inp.run_url else ""
    # A GREEN DEPLOY IS AN INVITATION, NOT A RECEIPT (#122). The outcome used to be reported as a
    # CI run URL, which answers "was the pipeline green" and says nothing about whether the change
    # is right — so the person who has to look at it was never told where to look. With an address
    # declared, the sentence carries it and asks.
    #
    # AND WITHOUT ONE IT ASKS NOTHING, deliberately: the previous shape of this idea told a client
    # the change was "in the test environment, go and have a look" with no address at all, which is
    # worse than silence because it costs somebody a reply to find out where.
    #
    # NOR WHEN THE CHANGE WAS ONLY DOCUMENTS (2026-12-13): a deploy that goes green after a design
    # record was merged put nothing at that address for anybody to look at.
    documents = (await asyncio.to_thread(_only_documents, project, inp.issue)
                 if inp.status == "success" and inp.url else None)
    invite = ""
    if inp.status == "success" and inp.url and documents is None:
        invite = tl_voice.say(tl_voice.NARRATION, "deploy.invitation", lang, url=inp.url)
        level = "action_required"
    # THE STATUS WORD IS TRANSLATED TOO (#160), and it is the one that carries the news: a
    # Portuguese-speaking client reading "deploy failure" is being told the outcome in a language
    # they did not ask for, at the moment they most need to understand it. An unknown status falls
    # through as itself rather than as a key — the adapter's word is better than a placeholder.
    status = tl_voice.say(tl_voice.NARRATION, f"deploy.status.{inp.status}", lang)
    msg = tl_voice.say(tl_voice.NARRATION, "deploy.outcome", lang, icon=icon,
                       project=inp.project, issue=inp.issue, env=inp.env,
                       status=inp.status if status.startswith("deploy.status.") else status,
                       where=where, invite=invite)
    if inp.delivers and inp.status in ("failure", "timeout"):
        # THE ONE TELLING OF THE OPERATORS for a deploy that was the card's last stage: what the
        # watch saw, the failing stage, its link and the end of its log, in the project's language
        # (read here once; `deploy_failure_detail` tells nobody)
        msg = await _the_failure_told(project, inp, lang, msg)
    if inp.told:
        # GREEN, AND NOT DELIVERED: the run does not have what the card's criteria name, or nobody
        # could look (`run_contents`). The operators are told that, and nobody is invited to look
        msg, level = inp.told, "error"
        if inp.note:
            # a watch that does not settle the card still says on it what is missing
            await asyncio.to_thread(_say_on_the_card, project, _tracker_for(project), inp.issue,
                                    inp.note)
    await asyncio.to_thread(lambda: notifier_for_project(project).notify(message=msg, level=level))
    # THE SECOND SURFACE, from the SAME event (#122, the operator's decision on 2026-08-16:
    # *"os 2 podem comunicar isso… se a empresa não estiver usando [o PO], continua sendo
    # relevante independente do canal"*). The operator half above always runs — it does not depend
    # on the product module being switched on, which is the failure this card was opened for. The
    # client half is additive and silent when there is no client to tell.
    if inp.status == "success" and inp.url and not inp.told and documents is not None:
        await asyncio.to_thread(_say_the_documents_were_filed, project, inp, documents)
    elif inp.status == "success" and inp.url and not inp.told:
        await asyncio.to_thread(_invite_the_client_to_look, project, inp)


def _only_documents(project, issue: str) -> dict[str, str] | None:
    """`{path: where it is read}` when `issue`'s merged change was ONLY documents — or None for one
    that changed code, and for one nobody could read: "could not tell" keeps the invitation, which
    is what is said of every change."""
    from beeverforge.lifecycle.delivered import what_a_change_delivered

    seen = what_a_change_delivered(project, str(issue))
    return dict(seen.documents) if seen is not None and seen.only_documents else None


def _say_the_documents_were_filed(project, inp, documents: dict[str, str]) -> None:
    """The client's half of a green deploy whose change was only documents: NEVER AN INVITATION TO
    TRY ANYTHING. A card somebody is owed is announced by its own delivery, at its files, in the
    conversation that asked (`lifecycle.loops.announce`), so nothing is said here; any other is
    said to the room as filed, with where each document is read. NEVER RAISES, as the invitation."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) \
            or not channel_destination(project, product=True):
        return
    try:
        from beeverforge.adapters.channel import build_channel
        from beeverforge.contracts.refs import canonical_ref
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import DELIVERY, fold
        from beeverforge.product import events, voice
        from beeverforge.product.followup import documents_where

        card = canonical_ref(inp.issue)
        if any(x.kind == DELIVERY and card in events.issues_of(x)
               for x in fold(loop_store.read(project.name))):
            return
        what = ""
        try:
            what = str(getattr(_tracker_for(project).get_ticket(inp.issue), "title", "") or "")
        except Exception as exc:  # noqa: BLE001 — the files are named all the same
            activity.logger.info("could not read #%s's title for what it filed (%s)",
                                 inp.issue, str(exc)[:120])
        _product_post(build_channel(project), project, cfg, voice.document_filed(
            what=what, where=documents_where(list(documents), list(documents.values())),
            language=events.language_of(project)))
    except Exception as exc:  # noqa: BLE001 — additive, never load-bearing
        activity.logger.warning("could not say what %s#%s filed (%s) — the operator was told",
                                inp.project, inp.issue, str(exc)[:160])


def _looked_before(extra_env: dict) -> int:
    return int(extra_env.get("BEEVERFORGE_PROMOTION_WAITED") or 0)


def _waited(inp: PromoteInput | ReleaseInput) -> dict[str, str]:
    """What the box is told of the looks before this one (`PromoteInput.waited`)."""
    return {} if inp.waited is None else {"BEEVERFORGE_PROMOTION_WAITED": str(inp.waited)}


@activity.defn
async def promote_staging(inp: PromoteInput) -> RunResult:
    """Post-merge: observe staging; if green, park at AWAITING_PROD_APPROVAL. Runs the box
    program on the job's REMOTE box (it has the forge credential and the cloned manifest — the
    worker has neither), H12."""
    run_id = activity.info().workflow_run_id
    applied = _this_activitys_event("handed-back")
    return await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied, _run_promotion(
            inp.project, inp.issue, "staging", _waited(inp), run_id, sandbox=inp.sandbox)),
        f"{inp.project}#{inp.issue} staging", stop=Stop(), box=inp,
    )


@activity.defn
async def verify_gate_seal(inp: GateSealInput) -> str:
    """Empty when a human gate's answer carries the panel's seal over exactly these fields for
    THIS workflow; otherwise the reason it does not (`gate_seal`). An activity, never workflow
    code: it reads a key from the environment or the disk, and its verdict must be recorded in
    history so a replay reaches the same decision whatever the key is by then."""
    from beeverforge import gate_seal

    return gate_seal.refusal(inp.seal, inp.kind, activity.info().workflow_id, *inp.fields)


@activity.defn
async def release_prod(inp: ReleaseInput) -> RunResult:
    """Tag → prod on an authenticated human approval, then observe prod (D-12). On the job's
    remote box, like `promote_staging`."""
    run_id = activity.info().workflow_run_id
    applied = _this_activitys_event("handed-back")
    return await _heartbeat_while(
        lambda: _the_worker_applies(inp.project, inp.issue, applied, _run_promotion(
            inp.project, inp.issue, "release",
            {
                "BEEVERFORGE_RELEASE_VERSION": inp.version,
                "BEEVERFORGE_RELEASE_APPROVER": inp.approver,
                "BEEVERFORGE_RELEASE_COMMENT": inp.comment,
                **_waited(inp),
            },
            run_id,
            sandbox=inp.sandbox,
        )),
        f"{inp.project}#{inp.issue} release", stop=Stop(), box=inp,
    )


# --- the autonomous trigger (A1): board scan + workflow start, driven by PollWorkflow ---
def rate_pause_marker(kind: str, reset_epoch: int) -> str:
    """The once-per-window marker's file name, keyed by (tracker kind, reset epoch).

    `rate-pause-<kind>-<epoch>.said`; the kind is reduced to the characters a file name on any
    volume takes, so a stranger's add-on kind cannot name a path. An input with no kind (a
    history written before budgets were read per vendor) keeps the name that shape had,
    `rate-pause-<epoch>.said`, so a marker it wrote before the deploy still counts."""
    slug = "".join(c if c.isalnum() or c in "_-" else "_" for c in (kind or ""))
    return f"rate-pause-{slug}-{reset_epoch}.said" if slug else f"rate-pause-{reset_epoch}.said"


@activity.defn
async def announce_rate_pause(inp: RatePauseInput) -> bool:
    """Tell a human the factory is standing still because the API budget ran out.

    THE SELF-IMPOSED WAIT IS STILL A WAIT. The poller skips a tick to protect the quota — right,
    and invisible: it said so to a workflow log, so the floor went quiet for up to an hour and
    the operator learned about it from an unrelated command failing (2026-08-14: *"what limit?
    não recebi nenhum aviso"*). ADR-0038 D2: a wait is a question, never a state.

    ONCE PER RESET WINDOW PER VENDOR, not once per tick — the poller runs every three minutes
    and an alarm on every one of them is an alarm somebody learns to filter. The marker carries
    the reset epoch, so the NEXT exhaustion (a different window) speaks again — and the tracker
    KIND, because budgets are read per vendor now and two vendors spent in the same window (or
    both reporting no reset, epoch 0) shared one marker: the second stayed silent (found by the
    branch's own review, 2026-08-26). Best-effort throughout: the announcement never decides
    whether the poll may end."""
    from beeverforge.box_prove import PROOF_DIR
    from beeverforge.factory import notifier_for_project

    marker = PROOF_DIR / rate_pause_marker(inp.kind, inp.reset_epoch)
    try:
        if marker.exists():
            return False
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(str(inp.remaining))
    except OSError:
        pass  # a read-only proofs dir must not silence the announcement itself

    from beeverforge.techlead import voice as tl_voice

    said = False
    # COMPOSED PER PROJECT (#160). One text for every project was one language for every project,
    # and this is the broadest unprompted message the platform sends — it reaches every client of
    # the deployment at once. Rendering inside the loop also lets each sentence name the project
    # whose `doctor` would answer it, instead of the `<project>` placeholder a reader has to fill
    # in themselves.
    #
    # THE VENDOR'S NAME IS A PARAMETER, not a word in the sentence — and not a literal in this
    # activity either, which is what it was ("GitHub", right for exactly one tracker). The
    # adapter names itself on the `Budget` it reports and the poller carries that name here.
    #
    # ONLY THE PROJECTS ON THE EXHAUSTED VENDOR are told (`inp.projects`): a Jira project on a
    # mixed deployment is still being scanned, and a message saying its pickups are paused would
    # be false. An empty list is the pre-per-vendor shape and means everybody, so a history
    # written before this field existed replays with the meaning it had.
    for project in ProjectRegistry().list():
        if inp.projects and str(getattr(project, "name", "") or "") not in inp.projects:
            continue
        try:
            lang = str(getattr(project, "language", "") or "")
            name = str(getattr(project, "name", "") or "")
            when = (time.strftime("%H:%M", time.localtime(inp.reset_epoch)) if inp.reset_epoch
                    else tl_voice.say(tl_voice.NARRATION, "rate-pause.soon", lang))
            text = tl_voice.say(tl_voice.NARRATION, "rate-pause", lang,
                                forge=inp.vendor or "API",
                                resource=inp.resource, remaining=inp.remaining, when=when,
                                project=name or "<project>")
            await asyncio.to_thread(
                lambda p=project, t=text: notifier_for_project(p).notify(
                    message=t, level="warning"))
            said = True
        except Exception as exc:  # noqa: BLE001 — a channel is an ADD-ON; never the gate
            activity.logger.warning("could not announce the rate pause for %s (%s)",
                                    getattr(project, "name", "?"), exc)
    return said


@activity.defn
async def tracker_budgets() -> list[dict]:
    """The API budget of every tracker credential the enabled projects use — one row per
    (kind, credential), read through the PORT, so the poller can skip the projects on an
    exhausted vendor and keep scanning the rest.

    IT WAS `github_budget()`, WHICH ASKED ONE VENDOR BY NAME WITH NO PROJECT IN SCOPE. On a Jira
    deployment every tick spawned `gh api rate_limit` and logged a GitHub remedy; on a mixed one a
    spent GitHub quota parked the Jira projects too, because the whole tick was skipped. Each row
    carries `state` (`ok | low | unread | not_reported`), the projects that share the credential,
    and — when the vendor reports one — the numbers and the vendor's own name. `unread` keeps the
    poller failing OPEN: it scans anyway, as it always has, and the floor says the safety net is
    missing rather than pretending the budget is fine."""
    from beeverforge.floor.reading import budgets
    from beeverforge.lifecycle import project as project_record

    rows = await asyncio.to_thread(budgets)
    # A VENDOR QUOTA'S PAUSE AND ITS END ARE IN THE CARD RECORD (#510): once per episode per
    # project, however many ticks it spans; the read itself is unchanged.
    await asyncio.to_thread(project_record.for_budgets, rows)
    return rows


@activity.defn
async def scan_projects() -> list[dict]:
    """Enabled projects that have a board — the poller's work list, from the registry.

    HAVING A BOARD IS ASKED OF THE FACTORY, NOT OF THE CONFIG. This filtered on
    `board_owner`/`board_number`, which are GitHub Projects coordinates — and a Jira project has
    neither, because there its workflow STATUS is the column and the project itself is the board.
    So a Jira deployment was never scanned at all: box proven, credential wired, `DAR-2` sitting
    in TO-DO, and the poller's work list simply did not contain it (F-02, found live 2026-08-05).

    `build_board` already answers this question for every provider — it is the one place that
    knows what a board needs — so the filter asks IT rather than pattern-matching one vendor's
    configuration. The coordinates still travel, because the GitHub path reads them downstream."""
    from beeverforge.adapters.board import build_board
    from beeverforge.contracts.project import before_its_code

    out: list[dict] = []
    held = [p for p in ProjectRegistry().list() if getattr(p, "rounds", "on") != "off"]
    for p in ProjectRegistry().list():
        if not p.enabled:
            continue
        if before_its_code(p):
            # NOT PICKED UP, AND SAID (#992): a product that started before its code has no code
            # repository for a job to work in, so a card would be claimed and then fail in a clone.
            # Its first source (`beeverforge product first-source`) puts it on this list.
            activity.logger.info("BEEVERFORGE_PICKUP_WAITS_FOR_CODE %s has no code repository "
                                 "yet — not polled until its first source", p.name)
            continue
        bo = p.tracker.options.get("board_owner")
        bn = p.tracker.options.get("board_number")
        try:
            has_board = build_board(p) is not None
        except Exception as exc:  # noqa: BLE001 — an unknown provider is reported downstream
            # …by `scan_todo`, which raises naming the known kinds, where there is a person to
            # tell. Dropping the project from the WORK LIST here would take that report away and
            # leave a configured project simply never polled — so it stays in on its coordinates,
            # and the reason it could not be resolved is said once per tick rather than never.
            activity.logger.warning(
                "could not resolve a board for %s (%s) — keeping it in the poll list so the "
                "scan reports the real problem instead of silently never looking",
                p.name, str(exc)[:160])
            has_board = bool(bo and bn)
        if has_board:
            out.append({
                # `or ""` because these are GITHUB coordinates and a Jira project has none.
                # `ScanInput` types them `str`, so passing None through failed validation INSIDE
                # the workflow — which is not one broken project, it is the whole poll tick
                # dying on every tick, for every project. Empty is the honest value: this
                # provider's board is not addressed by coordinates.
                "project": p.name, "board_owner": bo or "", "board_number": bn or "",
                # explicit pickup_status wins; else THE BOARD ANSWERS FOR ITSELF (C-14).
                #
                # That last step used to be the literal "TO-DO", with a comment claiming a
                # Portuguese board needed zero extra config. True for one provider: GitHub's
                # canonical board really is spelled that way. Azure Boards spells it "To Do", so a
                # correctly-configured ADO deployment asked for a column that does not exist and
                # read an empty queue every tick — the silent stall, arriving through the front
                # door of the platform's own default. Each adapter already held the answer; there
                # was no way to ask for it until `pickup_column()` existed.
                "pickup_status": (p.tracker.options.get("pickup_status")
                                  or _pickup_column(p)),
            })
    await _deliver_what_a_green_run_holds(held)
    return out


#: How often the poller's tick looks again at the cards a project's deploy left undelivered:
#: under the poll's own period, so each tick looks and none is skipped by the hourly throttle.
HELD_LOOK_EVERY = 120.0
#: The most the tick waits for those looks, well under the activity's one-minute limit.
HELD_LOOK_BUDGET = 20.0


async def _deliver_what_a_green_run_holds(projects) -> None:
    """THE CARDS A PROJECT'S WATCHED DEPLOY LEFT UNDELIVERED ARE READ AGAIN ON EVERY TICK, FOR
    EVERY PROJECT WHOSE ROUNDS ARE ON, WHATEVER ITS PICKUP SAYS (`later_deploy.read_again`).
    Pickup gates only TAKING new cards from To do; delivering a held card whose pipeline went green
    is not new work. Seen live: with pickup on a held card was delivered by itself two minutes after
    the green run; with pickup off it sat in its column for twelve and only a person's recheck
    delivered it, because this list leaves a pickup-off project out and the hourly round was the
    only other look. Never raises: a look that failed is said by name and the tick goes on."""
    from beeverforge.runtime import later_deploy

    async def look(p) -> None:
        try:
            await asyncio.to_thread(later_deploy.read_again, p, HELD_LOOK_EVERY)
        except Exception as exc:  # noqa: BLE001 — the tick goes on; the hourly round looks too
            activity.logger.warning("BEEVERFORGE_HELD_LOOK_FAILED %s (%s)",
                                    getattr(p, "name", "?"), str(exc)[:160])

    # THE POLL LIST COMES FIRST. This activity has one minute to answer (poller.py), and a slow
    # tracker must never cost the tick its list: the looks get HELD_LOOK_BUDGET between them, and
    # one still running then finishes in its thread, unwaited (its project is throttled meanwhile).
    try:
        await asyncio.wait_for(asyncio.gather(*(look(p) for p in projects)), HELD_LOOK_BUDGET)
    except TimeoutError:
        activity.logger.warning("BEEVERFORGE_HELD_LOOK_SLOW the held cards' looks took over %ss: "
                                "the tick goes on, the looks finish on their own", HELD_LOOK_BUDGET)


def _named_columns(project, *keys: str) -> dict[str, str]:
    """What this project's board calls each of `keys` — the platform's word for a board that cannot
    be built or asked (#502). For a sentence about where a card went, never for a move: a move
    goes through the row's own map (`set_state`), and a name here is only what a person reads."""
    from beeverforge.adapters.board import build_polled_board
    from beeverforge.adapters.board.base import stage_column

    try:
        board = build_polled_board(project)
    except Exception as exc:  # noqa: BLE001 — a name in a note must not cost the split
        activity.logger.info("could not build %s's board to name its columns (%s)",
                             getattr(project, "name", "?"), str(exc)[:160])
        board = None
    return {key: stage_column(board, key) for key in keys}


def _pickup_column(project) -> str:
    """What this project's board calls its pickup column — never a guess this module makes.

    Best-effort by design: this runs inside the poll tick's work-list build, which must not die
    because one project's board could not be constructed. The platform default is the fallback and
    it is the honest one, because a caller downstream reports which column it looked for."""
    from beeverforge.adapters.board import build_polled_board

    try:
        board = build_polled_board(project)
        got = board.pickup_column() if board is not None else ""
    except Exception as exc:  # noqa: BLE001 — one bad project must not stop the whole tick
        activity.logger.warning(
            "could not ask %s's board what it calls its pickup column (%s) — falling back to "
            "the platform's own 'TO-DO', which is only right for a board that calls it that",
            getattr(project, "name", "?"), str(exc)[:160])
        got = ""
    # The last resort is the PLATFORM'S OWN name for the key, read from its neutral home — not a
    # literal, and not GitHub's answer wearing the platform's hat. The warning above still says
    # out loud that a fallback is a guess about somebody else's board.
    #
    # AND IT NO LONGER READS THE `columns` OPTION ON THE WAY (#231). The step between was
    # `(options.get("columns") or {}).get("todo")`, OUTSIDE the `except` above: `options` is
    # `dict[str, str]`, so on a deployment that had declared its names the middle term raised
    # `AttributeError: 'str' object has no attribute 'get'` and took down the whole work-list
    # build — every project, every tick — rather than one project's board. It could only ever
    # have worked for a registry that already held a dict, which the contract does not allow;
    # `build_board` above asks the row, and the row is where that map now lives.
    return got or CANONICAL_COLUMNS["todo"]


#: What holds a slot of the deployment: the jobs, and the box proofs.
_ON_THE_FLOOR = ('WorkflowType IN ("JobWorkflow", "BoxProveWorkflow") AND '
                 'ExecutionStatus = "Running"')


def _the_lanes() -> tuple[dict[str, int], list[str] | None]:
    """`({project: its lane}, the registered names)`; `({}, None)` when the registry cannot be
    read, and every project then keeps to the default lane of one."""
    from beeverforge.runtime import lanes

    try:
        projects = ProjectRegistry().list()
    except Exception as exc:  # noqa: BLE001 — said; a lane nobody could read is one card wide
        activity.logger.warning("BEEVERFORGE_LANES_UNREAD the registry could not be read (%s)",
                                str(exc)[:160])
        return {}, None
    return {p.name: lanes.lane_of(p) for p in projects}, [p.name for p in projects]


async def _free_slots(client) -> int:
    """Free slots on the floor = max_concurrent_jobs() minus the jobs that hold a place (ADR-0065:
    one that waits for a person holds none), the answered jobs that take the next ones, and the box
    proofs: a proof pulls an image and runs the client's whole suite, so it holds a slot while it
    runs (#614). Excludes the deploy-watch children + the poller itself (WorkflowType filter): a
    merged job that spawned a deploy-watch has ALREADY freed the floor (ADR-0005)."""
    from beeverforge.runtime import lane_places
    from beeverforge.runtime.temporal import max_concurrent_jobs

    sized, names = _the_lanes()
    slots = max_concurrent_jobs()
    floor = await lane_places.floor(client, _ON_THE_FLOOR, names=names)
    return max(0, slots - lane_places.used(floor, sized, slots, lane_places.given()))


async def _floor_free() -> int:
    """The free slots on the floor, counted now through the worker's engine client."""
    return await _free_slots(engine_client())


@activity.defn
async def available_slots() -> int:
    """Free slots on the floor — the poller starts at most this many new tickets per tick, so a
    TO-DO batch is picked up ONE at a time in order, never all at once. See `_free_slots`."""
    # EVERY POLLER TICK runs this, and every tick used to open an engine client to count one
    # list — see `engine_client`.
    client = engine_client()
    return await _free_slots(client)


@activity.defn
async def take_a_place(inp: PlaceInput) -> bool:
    """A JOB THAT A PERSON ANSWERED TAKES ITS PLACE AGAIN (ADR-0065): the next one free in its
    project's lane and on the floor, the job that has waited longest first, and before any new card.

    WHILE THERE IS NONE IT FAILS ON PURPOSE, and the engine asks again a minute later, as
    `the_pr_ending` does. An engine that cannot be read is asked again the same way: a place nobody
    could count is not taken."""
    from beeverforge.runtime import lane_places
    from beeverforge.runtime.temporal import max_concurrent_jobs

    job = activity.info().workflow_id
    sized, names = _the_lanes()
    floor = await lane_places.floor(engine_client(), _ON_THE_FLOOR, names=names)
    # THIS JOB IS THE ONE THAT ASKS, whatever its own answer to the query was a moment ago
    floor = replace(floor, jobs=(
        *(j for j in floor.jobs if j.id != job),
        lane_places.Job(id=job, project=inp.project, ref=inp.issue,
                        place=lane_places.ASKED, since=inp.since)))
    why = await asyncio.to_thread(
        lane_places.take, job, inp.project, inp.issue,
        allowed=lane_places.for_its_turn(floor, job, inp.project, lanes=sized,
                                         slots=max_concurrent_jobs()))
    if why:
        raise ApplicationError(f"#{inp.issue} waits for its turn: {why}", type="NoPlaceYet",
                               category=ApplicationErrorCategory.BENIGN)
    activity.logger.info("BEEVERFORGE_PLACE_TAKEN %s #%s goes back to work", inp.project,
                         inp.issue)
    return True


@activity.defn
async def scan_todo(inp: ScanInput) -> list[str]:
    """Issue numbers currently in the board's pickup column (read-only)."""
    from beeverforge.box_prove import (
        announce_gate,
        announce_reproven,
        clear_gate_announcement,
        gate_reason,
    )
    from beeverforge.credentials import tracker_token_for
    from beeverforge.factory import bot_token_provider_for

    project = ProjectRegistry().get(inp.project)

    # THE BOX IS PROVEN BEFORE ANYTHING IS PICKED UP (ADR-0037 D5). Configuration is a declaration
    # and a proof is a fact — about a world that moves, so it expires when the image, the toolbox
    # or this project's own commands change underneath it.
    #
    # HERE rather than in the workflow body, deliberately: this activity already loads the project
    # and already returns `[]` for "no board configured". Putting the gate in the body would be a
    # new command in a workflow with jobs in flight, which breaks replay (TMPRL1100) and needs a
    # `workflow.patched()` gate. This needs neither.
    # The sandbox is resolved HERE, in the activity, rather than carried on `ScanInput`. Adding a
    # field with a `default_factory` that reads the environment would be evaluated inside the
    # workflow body — the determinism rule `adapters/sandbox/registry.py` states — and adding one
    # without a factory means the poller passes it, which is a workflow-body change for nothing.
    from beeverforge.runtime.temporal.io import default_sandbox

    async def _gate(repo: str = "") -> str | None:
        """One repo's gate verdict, OFF the event loop and BOUNDED. `gate_reason` may resolve
        a checkout (a network fetch) and ask docker for a digest; unbounded it was a sync call
        that could hold this worker's whole event loop on one slow remote (adversarial review,
        2026-08-13). On timeout the repo is HELD with the reason said — never silently."""
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(
                    lambda: gate_reason(project, sandbox=default_sandbox(), may_recheck=True,
                                        **({"repo": repo} if repo else {}))),
                timeout=60)
        except Exception as exc:  # noqa: BLE001 — undecided (incl. timeout) is its own verdict
            which = _without_userinfo(repo) or "the project"
            return (f"the box gate could not decide for {which} within its budget "
                    f"({type(exc).__name__}) — holding this repo's cards; retrying next tick")

    # THE DEFAULT REPO'S GATE HOLDS THE DEFAULT REPO'S CARDS — no longer the whole project.
    # Returning [] here held every FOREIGN repo's freshly proven cards on the default repo's
    # expired proof, contradicting the shipped per-repo contract ("front never waits on back's
    # paperwork" — adversarial review, 2026-08-13). The verdict is taken once, used per card.
    default_held = await _gate()
    if default_held:
        announce_gate(inp.project, default_held, registry_name=inp.project)
        await _prove_an_expired_box(inp.project, "", inp.project, default_held)
        # BOTH CONTRACTS, precisely: the original gate never spent board quota on a project
        # that cannot run anything, and the per-repo contract says a proven foreign repo must
        # not wait on the default's paperwork. A foreign card is only ever admitted on a proof
        # that exists on disk — so with the default held and NO foreign proof recorded, nothing
        # could be admitted and the board is not read; one foreign proof appears and the
        # per-candidate loop below takes over.
        from beeverforge import box_prove as _bp

        # ASKED OF `box_prove`, not spelled here: `doctor` asks the same question to decide
        # whether an unreadable API budget is a safety net anybody needs yet, and one condition
        # written twice is how two answers to one question start to drift.
        if not _bp.foreign_proofs_recorded(inp.project):
            # A SILENT [] HERE READ AS "THE DISPATCHER SKIPS MY CARDS" (a rehearsal, 2026-12-20):
            # the cause is a held box proof, and nothing said so outside the gate's own channel.
            activity.logger.info("BEEVERFORGE_PICKUP_HELD_BY_GATE %s: %s", inp.project,
                                 default_held)
            await _let_go_the_waits(project)
            return []
    else:
        announce_reproven(inp.project, registry_name=inp.project)  # only if the worker proved it
        clear_gate_announcement(inp.project)  # so the NEXT breakage speaks

    tok = tracker_token_for(project)
    if not tok:
        prov = bot_token_provider_for(project, "tracker")
        tok = prov() if prov else None
    # Through the FACTORY: `ScanInput` already carries the project, so the poller never needs to
    # know which vendor keeps the columns — the registry decides.
    from beeverforge.adapters.board import build_board

    board = build_board(project, token=tok)
    if board is None:
        activity.logger.warning("no board configured for %s/%s — the pickup queue is empty by "
                                "configuration, not because nothing is waiting",
                                inp.board_owner, inp.board_number)
        await _let_go_the_waits(project)
        return []
    # THE LABELS COME WITH THE COLUMN, AND ONLY WHEN THE PROJECT NAMES SOME (`pickup_priority`):
    # with the setting empty the queue is read exactly as it always was, so the forge sees the
    # same calls; with it, the same read answers each card's labels (`board.base.Labelled`).
    priority = list(getattr(project, "pickup_priority", None) or [])
    # `pickup_requires_any` NEEDS THE SAME READ: its labels ride in the column query too, so the
    # hold costs no call per card, and an empty setting leaves the read as it always was
    required = list(getattr(project, "pickup_requires_any", None) or [])
    labels_of: dict[str, list[str]] = {}
    if priority or required:
        from beeverforge.adapters.board.base import items_with_labels

        queue = await asyncio.to_thread(items_with_labels, board, inp.pickup_status)
        candidates = [ref for ref, _ in queue]
        labels_of = dict(queue)
    else:
        candidates = await asyncio.to_thread(
            lambda: [str(n) for n in board.items_in_status(inp.pickup_status)]
        )
    if not candidates:
        await _let_go_the_waits(project)
        return []
    # A CLOSED ISSUE IN THE PICKUP COLUMN IS A STALE CARD, NOT WORK (found live, 2026-08-04):
    # fx-py-simple#1 merged, its card stayed in TO-DO (the board move had failed on that
    # deployment), and the next tick RE-RAN the delivered ticket — a full agent pass spent to
    # discover there was nothing to do, ending in "gh pr create: No commits between main and
    # sdlc/1", parked ON_HOLD, holding the single-slot floor. Checked here, per candidate,
    # through the tracker port: candidates are at most a handful and only exist on non-quiet
    # ticks, so the quota cost is a few reads exactly when work is about to be spent.
    #
    # THE STALE CARD IS ALSO HEALED, best-effort: filtering alone would re-log the same skip
    # every three minutes for ever, and the card's own issue already says where it belongs.
    tracker = _tracker_for(project)
    # THE CARDS READ HERE ARE KEPT when the queue is to be ordered: what each waits on is in the
    # card the open check already reads, so the order costs no read of its own
    read: dict[str, object] = {}
    open_refs = await _open_refs(tracker, candidates, read=read)
    for ref in [r for r in candidates if r not in open_refs]:
        try:
            healed = await asyncio.to_thread(_a_closed_card_in_the_queue, project, tracker, board,
                                             ref)
        except Exception:  # noqa: BLE001 — healing is a bonus; the filter already protected the money
            activity.logger.info("the stale card #%s could not be healed", ref, exc_info=True)
            healed = "it could not be moved — it will be skipped again next tick"
        activity.logger.warning(
            "BEEVERFORGE_STALE_PICKUP_CARD #%s is closed but sits in %r — not re-running it; %s",
            ref, inp.pickup_status, healed)

    # EACH OPEN CARD'S AREAS ARE RECORDED ON IT (#1162), from the card this scan already read: no
    # card is read again, and none is held for want of an area.
    queue_map = await _the_queue_map_in_its_budget(project)
    area_map = None if queue_map is None else queue_map.areas
    if area_map is not None:
        # …BUT OF A CARD OF ANOTHER REPOSITORY, whose areas are that one's map's to name: its own
        # pre-flight records them
        homes = await asyncio.to_thread(_repositories_of, project, open_refs)
        for ref in open_refs:
            if read.get(ref) is not None and not _elsewhere(project, homes, ref):
                await asyncio.to_thread(_record_the_areas, tracker, read[ref], area_map)

    # A CARD THAT TOUCHES THE SAME AREAS AS ONE RUNNING WAITS, inside the lane's own read of what
    # runs, so no second question is asked of the engine (#1163)
    seen: dict = {}

    async def beside(running: list, lane: int, ordered: list[str]):
        from beeverforge.runtime import lanes

        # WHAT THE LAST PASS HELD, read before this one replaces it: only a card it held on a
        # serial path can have a wait to end (#1323)
        return await not_beside_an_overlapping_card(project, lane, running, ordered, read,
                                                    tracker=tracker, queue_map=queue_map,
                                                    last=lanes.last_holds(project.name),
                                                    record=False, ask_paths=True,
                                                    state_out=seen)

    async def record_waits(kept_now: list[str], cut_waits: dict, held_now: dict,
                           running_now: list, lane_now: int):
        from beeverforge.runtime import lanes

        touched = list(dict.fromkeys([*kept_now, *cut_waits, *held_now]))
        await asyncio.to_thread(
            _record_the_serial_waits, project, tracker, touched, held_now,
            lanes.last_holds(project.name), seen.get("predictions"),
            lane_idle=seen.get("lane_idle", True), lane_full=cut_waits,
            last_lane_full=lanes.last_lane_full(project.name), lane=lane_now)

    # C-18'S HALF OF THE GATE (2026-08-13). The project-level gate at the top answered for the
    # DEFAULT repository — it runs before the board is read, so no card and therefore no repo is
    # known there. A qualified card belongs to ANOTHER repository, with its own manifest, its
    # own toolchain and its own proof; admitting it on the default repo's proof was the gate
    # standing open while looking closed (measured: a `web` card rode the `api` proof). Checked
    # once per distinct foreign repo — candidates are a handful and only exist on non-quiet
    # ticks, the same cost argument the stale-card check above already makes.
    from beeverforge.runtime.card_repo import _is_default_repo
    from beeverforge.runtime.waits import waits_of as card_waits

    admitted: list[str] = []
    held_by_repo: dict[str, str | None] = {}
    for ref in open_refs:
        # A CARD OF ANOTHER REPOSITORY OF THE PRODUCT IS NEVER STARTED HERE (#665): it reached
        # the queue past the door (a drag on the vendor's own board), and is taken out of it
        if await asyncio.to_thread(_taken_out_for_its_repository, project, tracker, board, ref):
            continue
        card_repo, _bare = _ref_repo(project, ref)
        # _is_default_repo, not string equality: an ADO card arrives QUALIFIED
        # (`Deskline/fx-ado`) while the registry row is bare (`fx-ado`) — equality read
        # the default repo as foreign and held its cards on a proof that can never exist
        if _is_default_repo(project, card_repo):
            if not default_held:
                admitted.append(ref)
            continue
        if card_repo not in held_by_repo:
            held_by_repo[card_repo] = await _gate(card_repo)
        key = _checkout_key(project, card_repo)
        if held_by_repo[card_repo]:
            # per-key marker so repos don't overwrite each other; the NOTIFIER is the
            # project's — a composite key is not a registry name
            announce_gate(key, held_by_repo[card_repo], registry_name=inp.project)
            await _prove_an_expired_box(inp.project, card_repo, key, held_by_repo[card_repo])
            continue
        announce_reproven(key, registry_name=inp.project)
        clear_gate_announcement(key)
        admitted.append(ref)
    from beeverforge.runtime import ready

    # A CARD THE DOOR TRIES ONCE AN HOUR (its plan cannot be written) holds no other card behind it
    admitted = [ref for ref in admitted if not ready.rests(inp.project, ref)]
    # THE HOLD COMES FIRST, before the order and the cut of free slots: a card with none of the
    # required labels is not a candidate for either. It STAYS IN `open_refs`, so the cards that
    # wait on it are still held by it, and it is never moved, commented on or labelled.
    admitted = _without_the_cards_missing_a_required_label(inp.project, admitted, labels_of,
                                                           required)
    # A CARD ANOTHER DEPLOYMENT CLAIMED IS NOT WAITING (#749): left out here, before the lane and
    # the floor count it, so it takes no slot this deployment could give a card nobody works
    admitted = await _not_claimed_elsewhere(project, admitted)
    # …AND ONE WHOSE AUTHORISATION A PERSON TOOK BACK is in the queue only until the board moves it
    admitted = await _not_taken_back(project, admitted)
    # ONE ORDER AT EVERY START DOOR — the pickup, the manual scan, a start by name, the ask to
    # queue: HOW THE CARD LAST ENDED IS ASKED FIRST, then what it waits for, then the lane and the
    # floor; the first that refuses says its one sentence and nothing after it is asked. Whether
    # the card is READY is the door before the lane's (`ready.before_the_lane`: the start check,
    # `_what_stops_it`, then the rehearsal): before the card is queued at the ask to queue, and
    # at the three doors that start a job before any job of it exists (`ready_to_start`).
    #
    # A CARD UNCHANGED SINCE ITS LAST RUN ENDED WITHOUT DELIVERING IS NOT STARTED: it is turned
    # away to the backlog with one comment, and never takes the lane. BEFORE WHAT IT WAITS FOR: a
    # card awaiting refinement that also waits for another was told only that it waits, sat in the
    # queue looking ready but for that, and was turned away the day its prerequisite landed
    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,
                                                  board=board)
    free = await _not_while_a_prerequisite_is_open(inp.project, open_refs, admitted, read,
                                                   tracker=tracker)
    depends = {ref: card_waits(read[ref]) for ref in admitted
               if ref not in free and read.get(ref) is not None}
    admitted = free
    # THE ORDER, THEN THE PROJECT'S LANE, THEN THE FLOOR (#473). Each cut keeps the FIRST cards of
    # `admitted`, so the lane keeps the cards `pickup_priority` puts first, as the floor's cut does.
    if priority:
        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)
    admitted = _the_answered_first(inp.project, admitted)
    admitted = ready.the_turned_away_last(inp.project, admitted)
    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,
                                               depends=depends, record_waits=record_waits)
    return await _no_more_than_the_floor_has_free(admitted)


def _the_answered_first(project_name: str, admitted: list[str]) -> list[str]:
    """`admitted`, the cards whose last job ended with no answer first (ADR-0065): a person answered
    them since, and what was begun goes on before what is new. The order is kept within each."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime import kept

    begun = kept.cards(project_name) if admitted else set()
    return sorted(admitted, key=lambda ref: canonical_ref(ref) not in begun)


#: The cards each project's `pickup_requires_any` held at its last scan, as that scan named them —
#: so the log says a card once while it stays held and not on every tick (the poller scans every
#: few minutes). Per worker process: a restart says each held card once more, which is the worst
#: it can do. Replaced by each scan with the cards held NOW, so a card that is labelled and later
#: loses the label is named again.
_held_for_labels_said: BoundedDict[str, set[str]] = BoundedDict(1000)


def _without_the_cards_missing_a_required_label(project_name: str, admitted: list[str],
                                                labels_of: dict[str, list[str]],
                                                required: list[str]) -> list[str]:
    """`admitted`, without the cards that carry none of the project's `pickup_requires_any`.

    A HOLD AND NOTHING ELSE: order is kept, and a held card is only left where it is — no move, no
    comment, no label — until a person labels it. Pure over the labels the column read already
    returned, so it makes no call. Empty `required` is every card and says nothing."""
    from beeverforge.runtime.pickup_order import carries_any, said_needs_label

    if not required:
        _held_for_labels_said.pop(project_name, None)
        return admitted
    kept = [ref for ref in admitted if carries_any(labels_of.get(ref, []), required)]
    held = [ref for ref in admitted if ref not in kept]
    said = _held_for_labels_said.get(project_name) or set()
    for ref in held:
        if ref not in said:
            activity.logger.info("BEEVERFORGE_PICKUP_HELD #%s %s", str(ref).lstrip("#"),
                                 said_needs_label(required))
    _held_for_labels_said[project_name] = set(held)
    return kept


#: What a card was told it waits for, per process: `(project, card, sentence)`. A worker that
#: restarts reads the card's thread before saying it again (`_say_on_the_card`). A BoundedDict: an
#: evicted entry costs one read of that card's thread, never a repeated comment.
_WAITS_SAID: BoundedDict[tuple[str, str, str], bool] = BoundedDict(4096)


#: How many scans in a row a predecessor could not be read before the card that waits for it is told
#: so, and the count for each `(project, card, predecessor)`, gone at the first read that answers.
UNREAD_LOOKS_SAID = 4
_UNREAD_LOOKS: BoundedDict[tuple[str, str, str], int] = BoundedDict(1024)


def _not_found(exc: Exception) -> bool:
    """Whether a read of a card failed because the tracker has no such card — and not because it
    could not be asked just now (a rate limit, a network error), which says nothing about it."""
    if isinstance(exc, (LookupError, FileNotFoundError)):
        return True
    said = str(exc).lower()
    return any(w in said for w in ("not found", "could not resolve", "404", "no such"))


#: How far down a wait follows a split card: its children, their children, and one more level
#: than pre-flight makes (#1147), so a split a person made by hand is followed and a loop ends.
_SPLIT_WAIT_DEPTH = 4

#: The cards closed as not delivered whose children were all read and none was split from them,
#: per `(project, card)`, in this process: such a card is not a split, and its children's titles
#: do not change once it is closed, so a later poll does not read them again. Only a POSITIVE
#: answer is kept — a card whose links could not be read, or a child that could not be, is asked
#: again next poll.
_NOT_A_SPLIT: BoundedDict[tuple[str, str], bool] = BoundedDict(4096)


def the_verdict_on_a_wait(project, named: str, *, tracker, card=None,
                          beside: dict | None = None):
    """`(the factory's verdict on a wait on `named`, its ticket)` — THE ONE READING of one wait, for
    the pickup that decides whether a card starts (`_not_while_a_prerequisite_is_open`) and for
    whoever tells a person or a role what a card waits for (`roles/product_tools.read_card`): what
    one says and the other does are then never two answers.

    `predecessors.read` answers the card, and a split card by the parts the tracker links to it; a
    CHILD SPLIT ONCE MORE (#1147) WHOSE PARTS THE TRACKER DOES NOT LINK TO IT is answered by its own
    parts, found by the split's titles among `beside` (the cards a caller already read), at no read
    of their own. ONLY A SPLIT CHILD: a child is split once more only under a project's size rule
    (`_do_preflight`). NEVER RAISES."""
    from beeverforge.contracts.refs import split_parent_of
    from beeverforge.runtime import predecessors

    verdict, card = predecessors.read(project, named, tracker=tracker, not_found=_not_found,
                                      card=card)
    if (verdict.kind == predecessors.WITHDRAWN and not verdict.part and tracker is not None
            and split_parent_of(getattr(card, "title", ""))):
        split = _the_work_of_a_split_card(tracker, named, card, beside=beside,
                                          project=str(getattr(project, "name", "") or ""))
        if split == "open":
            verdict = predecessors.Verdict(predecessors.OPEN, part=named)
        elif split == "unread":
            verdict = predecessors.Verdict(predecessors.UNREAD,
                                           why="the cards it was split into could not be read")
        elif split == "delivered":
            verdict = predecessors.Verdict(predecessors.DELIVERED)
    return verdict, card


def _the_work_of_a_split_card(tracker, ref: str, card, *, beside: dict | None = None,
                              project: str = "", depth: int = 0,
                              walking: frozenset[str] = frozenset()) -> str | None:
    """What a wait on `card` — closed as not delivered — waits on, when PRE-FLIGHT SPLIT `card`
    (#1147): `None` when it did not (the wait is dead, as before), else the state of the work its
    parts carry, RECURSIVELY — the board's own rule for a split card (`triage.delivered_numbers`):

    - `"open"`: a part down the split is still open (a re-split child's grandchildren not yet
      delivered), so what waits on `card` is held;
    - `"unread"`: a child could not be read this scan, which holds too and is no verdict;
    - `"dead"`: every part down the split is closed, and one of them was closed without delivery
      and was not split itself (or is gone) — the wait can never end, and is said, as any dead
      wait is;
    - `"delivered"`: every part down the split was delivered — the wait is over.

    A SPLIT CLOSES ITS CARD AS NOT DELIVERED, and a wait on that card read the close alone: a later
    sibling that waits on a child which was split once more started beside the grandchildren that
    carry its work, and was told it waited on a card closed without delivery. The split's own
    order holds inside each generation; this is what holds it across one.

    A PART IS A CHILD WHOSE TITLE SAYS IT WAS SPLIT FROM `card` (`split_parent_of`), at every
    level, and nothing else. A native link alone is not a split: an epic a person closed as not
    planned keeps its ordinary sub-issues, and a wait on it is dead whatever they become — read as
    a split, its waiter was held while they were open and started once they shipped.

    WHERE THE CHILDREN ARE FOUND: the tracker's native links, as the splitter's own idempotency
    reads them, and the cards `beside` (the column the scan already read) titled as split from
    `card`, since a link is best-effort and a title is written on every tracker.

    WHAT IT READS: one `get_ticket` per child the column did not already read, stopping at the
    first part still open — and only for a wait on a card closed without delivery. A card whose
    children are all read and none is its part is kept as not a split for `project`
    (`_NOT_A_SPLIT`), and is not read again by a later poll in this process."""
    from beeverforge.contracts.refs import canonical_ref, split_parent_of
    from beeverforge.lifecycle.ports import withdrawn

    me = canonical_ref(ref)
    remembered = (project, me) if project else None
    if remembered and remembered in _NOT_A_SPLIT:
        return None
    column = {canonical_ref(r): c for r, c in (beside or {}).items()}
    children = list(_children_safe(tracker, ref))
    known = {canonical_ref(c) for c in children}
    for other, read_card in column.items():
        if split_parent_of(getattr(read_card, "title", "")) == me and other not in known:
            children.append(other)
            known.add(other)
    if not children:
        return None

    parts = 0
    unread = gone = False
    worst = "delivered"
    for child in children:
        part = column.get(canonical_ref(child))
        if part is None:
            try:
                part = tracker.get_ticket(child)
            except Exception as exc:  # noqa: BLE001 — a card that cannot be read holds, and is said
                if _not_found(exc):
                    gone = True
                    continue
                activity.logger.info("the child %s of %s could not be read (%s): what waits on "
                                     "it is held this poll", child, ref, exc)
                unread = True
                continue
        if split_parent_of(getattr(part, "title", "")) != me:
            continue        # a native child that is not this card's part: an ordinary sub-issue
        parts += 1
        if str(getattr(part, "state", None) or "open").lower() != "closed":
            return "open"   # held: nothing below changes that
        if not withdrawn(part):
            continue        # delivered
        deeper = None
        if depth + 1 >= _SPLIT_WAIT_DEPTH:
            activity.logger.warning("%s was split further than is followed (_SPLIT_WAIT_DEPTH "
                                    "%d): its own close answers", child, _SPLIT_WAIT_DEPTH)
        elif canonical_ref(child) not in walking:
            deeper = _the_work_of_a_split_card(tracker, str(child), part, beside=beside,
                                               project=project, depth=depth + 1,
                                               walking=walking | {me})
        if deeper == "open":
            return "open"
        if deeper == "unread":
            unread = True
        elif deeper != "delivered" and worst == "delivered":
            worst = "dead"  # closed without delivery and not split, or split with a dead part
    if unread:
        return "unread"     # a child not read may be a part still open: no verdict this poll
    if not parts:
        if remembered and not gone:
            _NOT_A_SPLIT[remembered] = True
        return None
    return "dead" if gone else worst


def _say_on_the_card(project, tracker, ref: str, sentence: str) -> None:
    """Say `sentence` on the card `ref` once — in this process, and in its thread across restarts.

    BEST EFFORT AND LOGGED: a card that cannot be told what it waits for still waits, and the scan
    never stops for a comment; the log line names the card. THE COMMENT IS QUEUED past the forge's
    rate limit (#699): it is said once, so nothing else would say it after the reset."""
    key = (project.name, str(ref), sentence)
    if key in _WAITS_SAID:
        return
    try:
        thread = None
        try:
            thread = tracker.comments(ref)
        except Exception as exc:  # noqa: BLE001 — an unread thread repeats at worst, never blocks
            activity.logger.info("the thread of %s could not be read before saying a wait (%s)",
                                 ref, exc)
        if not any(sentence == (getattr(c, "body", "") or "").strip() for c in thread or []):
            says = _queued(project, tracker)
            says.comment(ref, sentence)
    except Exception as exc:  # noqa: BLE001 — the wait holds the card whether or not it was said
        activity.logger.warning("BEEVERFORGE_PICKUP_WAIT_UNSAID %s — the card could not be told "
                                "(%s): %s", ref, exc, sentence)
        return
    _WAITS_SAID[key] = True


async def not_unchanged_since_it_ended(project, admitted: list[str], read: dict[str, object], *,
                                      tracker, board=None, by: str = "the workflow") -> list[str]:
    """`admitted`, without the cards a start door turns away (`runtime/endings.py`): the card's
    last run ended without delivering — it needed refinement, or a person skipped or stopped it —
    nothing lifted that since, its digest is the same and no person has commented on it since.
    Each is put back in the backlog through its door with ONE comment per (card, digest), before
    the lane and the floor count it: it never takes the lane.

    The pickup and the manual scan both ask here (the scan with its own `by`). `read` holds the
    cards the open check already read; a card it does not hold is read once. NEVER HOLDS SILENTLY:
    a history that cannot be read is said in the log by name, and the card starts as it would."""
    from beeverforge.runtime import endings

    kept: list[str] = []
    for ref in admitted:
        ticket = read.get(ref)
        if ticket is None:
            try:
                ticket = await asyncio.to_thread(tracker.get_ticket, ref)
            except Exception as exc:  # noqa: BLE001 — a card that cannot be read starts as it would
                _log.info("%s#%s could not be read to ask how it last ended (%s) — it is judged "
                          "as it always was", project.name, ref, str(exc)[:120])
                kept.append(ref)
                continue
        held = await asyncio.to_thread(endings.held_for, project, ticket, tracker=tracker)
        if held is None:
            kept.append(ref)
            continue
        await asyncio.to_thread(endings.turn_away, project, held, tracker=tracker, board=board,
                                by=by)
    return kept


async def _not_claimed_elsewhere(project, admitted: list[str]) -> list[str]:
    """`admitted`, without the cards another deployment holds the claim of (#749).

    ONLY FOR A PROJECT THAT SHARES ITS BOARD (`Project.shared_board`). Off, it returns before
    building anything, so the pickup makes no call it did not make before.

    READ THROUGH THE FORGE'S PORT, one read per admitted card. A card this deployment holds stays
    (its job resumes or starts again on its own claim); a card nobody holds stays, and its job
    claims it first. A claim that could not be read keeps the card too: the job's own claim is
    what decides, and it refuses rather than guesses. A forge with no atomic create starts
    NOTHING of the project, said each tick: it cannot keep two deployments off one card."""
    from beeverforge.adapters.forge.base import claims_of, display_name
    from beeverforge.runtime import claims

    if not admitted or not claims.shared_board(project):
        return admitted
    forge = _forge_for(project)
    if claims_of(forge) != "atomic":
        activity.logger.warning(
            "BEEVERFORGE_SHARED_BOARD_REFUSED %s shares its board, but %s reports claims: "
            "unsupported — no card is started here; turn shared_board off for this project or "
            "work its board from one deployment", project.name, display_name(forge))
        return []
    me = claims.deployment_id()
    kept: list[str] = []
    for ref in admitted:
        try:
            holder = await asyncio.to_thread(claims.holder_of, project, ref, forge=forge)
        except Exception as exc:  # noqa: BLE001 — the job's own claim decides an unread one
            activity.logger.info("the claim of %s#%s could not be read (%s) — its job claims it "
                                 "before working it", project.name, ref, str(exc)[:160])
            kept.append(ref)
            continue
        if holder is not None and holder.deployment != me:
            activity.logger.info("BEEVERFORGE_PICKUP_CLAIMED_ELSEWHERE %s#%s is claimed by %s — "
                                 "not started here", project.name, ref, holder)
            continue
        kept.append(ref)
    return kept


async def _not_while_a_prerequisite_is_open(project_name: str, open_refs: list[str],
                                            admitted: list[str],
                                            read: dict[str, object], *,
                                            tracker=None, engine=None) -> list[str]:
    """`admitted`, without the cards that wait — their `depends_on`, the decision written on the
    card and never a card their text only names (#1025) — on a card still open (#874, lot 3 S2).

    OPEN IS: in the pickup column (open, whether this scan admits it or not — a card its box gate
    holds still holds what waits on it, down a chain), or running as a job of this project (a card
    in progress or parked). This alone keeps the order between cards, on a lane of one too: a card
    that waits for a person holds no place (ADR-0065).

    AND WHAT IS IN NEITHER PLACE IS DELIVERED, OR IT HOLDS (`runtime/predecessors.py`): open
    elsewhere, merged with its deploy still to come, closed without delivery, not found, or not
    read. CHANGED ON PURPOSE: a wait on a card closed without delivery, or on one the tracker did
    not know, used to be reported and the card started — built without what it needed. It stays in
    its place with the real reason on it until a person says what it waits for; the wait is never
    taken off it here, and the other cards of the queue go on. A card that is held says on its card
    which cards it waits for, once, and why: who decided it, when, from which sentence, and how a
    person changes it (#1025) — the sentence the Tech Lead's decision already said, when it decided
    it, so it is not said twice.

    NO READ OF ITS OWN FOR A LIVE WAIT: what a card waits on is in the card the open check already
    read, and the running jobs are the engine's list the project's lane reads. That list is asked
    only when an admitted card waits on a card that is not in the column. The one read made is of
    a card that is neither in the column nor running.
    A SPLIT PART ALSO WAITS FOR THE WORK OF THE PART BEFORE IT (#1160): a part the tracker shows
    closed counts as delivered only when the forge does not show its pull request closed unmerged —
    never from the issue's close reason alone. Such a part holds the next one, which says so; a
    pull request that cannot be read (or is still open) holds it this tick and says nothing.

    A CIRCLE OF WAITS HOLDS EVERY CARD IN IT, a card that waits for itself included, and what waits
    on it: each is told the circle and that a person ends it (`runtime/circles.py`). They used to
    start all at once, each beside the card it needed.

    `engine` is the client that lists the running jobs when the caller is not an activity (the
    panel's "Scan TO-DO now" button, which holds its own); an activity leaves it out and the
    worker's client is used."""
    from beeverforge.contracts.refs import split_parent_of
    from beeverforge.runtime import circles, predecessors
    from beeverforge.runtime.card_repo import _is_default_repo, as_spelled
    from beeverforge.runtime.waits import said_blocked, said_part_dead, said_waits, unread_of
    from beeverforge.runtime.waits import waits_of as card_waits

    project = ProjectRegistry().get(project_name)
    language = getattr(project, "language", None)

    def key(ref: object) -> str:
        """ONE SPELLING PER CARD: qualified the same way on both sides, so `acme/api#1` and `1`
        are the same card on the default repository, as they are everywhere else."""
        repo, bare = as_spelled(project, ref)
        return (bare if _is_default_repo(project, repo) else f"{repo}#{bare}").upper()

    def written(ref: str) -> dict[str, str]:
        """`{key: the spelling the card wrote}` for what `ref` waits for."""
        return {key(d): str(d) for d in card_waits(read.get(ref))}

    def waits_of(ref: str) -> list[str]:
        return list(written(ref))

    if not any(waits_of(ref) for ref in admitted):
        return admitted
    in_column = {key(ref): ref for ref in open_refs}
    outside = {d for ref in admitted for d in waits_of(ref)} - set(in_column)
    running: set[str] = set()
    if outside:
        from beeverforge.runtime.temporal.view import parse_job_id

        names = [p.name for p in ProjectRegistry().list()]
        # FAILS CLOSED: when the running jobs cannot be listed, whatever error the engine raises
        # reaches the activity, which retries. Answering from the column alone would start a card
        # beside a prerequisite that is running (the project's lane reads the same list, unguarded)
        async for wf in (engine or engine_client()).list_workflows(
                'WorkflowType = "JobWorkflow" AND ExecutionStatus = "Running"'):
            name, ref = parse_job_id(wf.id, known_projects=names)
            if name == project_name and ref:
                running.add(key(ref))
    graph = {key(ref): waits_of(ref) for ref in open_refs}

    #: what each card that is neither in the column nor running was found to be, this scan
    found: dict[str, predecessors.Verdict] = {}

    def holding(ref: str) -> list[str]:
        return [d for d in waits_of(ref)
                if d in in_column or d in running or (d in found and not found[d].delivered)]

    # WHAT THE COLUMN READ ALREADY HOLDS, by card: a closed card that stayed in the column is
    # answered without a read of the tracker
    seen_closed = {key(r): t for r, t in read.items()}
    titles: dict[str, str] = {}            # key -> the title of a card a wait read
    closed_waits: set[str] = set()         # keys of the waits read closed, delivered or not
    delivery: dict[str, str | None] = {}   # key -> what the forge shows of that card's work

    async def delivered(spelled: str) -> str | None:
        """What the FORGE shows of the card `spelled`'s work (#1160), through the port and with no
        provider named: `merged`, `closed` (its pull request was closed unmerged), `open`, `none`
        (it never had one), or None when it could not be read — which is no verdict. A close
        reason alone does not say a card was delivered: a pull request closed unmerged leaves its
        issue open, or closed as completed, or with no reason at all."""
        dep = key(spelled)
        if dep not in delivery:
            verdict: str | None = None
            try:
                repo, _bare = await asyncio.to_thread(_ref_repo, project, spelled)
                where = "" if _is_default_repo(project, repo) else repo
                forge = _forge_for(project)
                url = await asyncio.to_thread(forge.pr_for_head, branch_of(project, spelled),
                                              repo=where)
                if url is not None:
                    state = (await asyncio.to_thread(forge.pr_status, pr=url, repo=where)
                             if url else "none")
                    verdict = state if state in ("merged", "closed", "open", "none") else None
            except Exception as exc:  # noqa: BLE001 — an unread pull request is no verdict: the part waits
                activity.logger.warning("BEEVERFORGE_PICKUP_PART_UNREAD the pull request of %s "
                                        "could not be read (%s): the part after it does not start "
                                        "this tick", spelled, exc)
            delivery[dep] = verdict
        return delivery[dep]

    def sibling(ref: str, dep: str) -> bool:
        """`dep` is another part of the split `ref` is a part of."""
        mine = split_parent_of(getattr(read.get(ref), "title", ""))
        return bool(mine) and split_parent_of(titles.get(dep, "")) == mine

    out: list[str] = []
    for ref in admitted:
        spelled = written(ref)
        held_by = holding(ref)
        if not held_by:
            # WHAT A CARD OUTSIDE THE COLUMN IS, asked only when nothing in the column or running
            # holds this one already: a prerequisite open in Backlog holds it too (card #53 again)
            for dep, named in spelled.items():
                if dep in in_column or dep in running or dep == key(ref) or dep in found:
                    continue
                # THE ONE READING OF A WAIT (`the_verdict_on_a_wait`), which says the same to the
                # roles that tell a person what the card waits for
                found[dep], card = await asyncio.to_thread(
                    the_verdict_on_a_wait, project, named, tracker=tracker,
                    card=seen_closed.get(dep), beside=read)
                titles[dep] = str(getattr(card, "title", "") or "")
                if str(getattr(card, "state", None) or "open").lower() == "closed":
                    closed_waits.add(dep)
                if card is not None and found[dep].kind == predecessors.OPEN:
                    # a circle goes through a card of the backlog as through one of the queue
                    graph.setdefault(dep, [key(d) for d in card_waits(card)])
            held_by = holding(ref)
        for dep in spelled:
            if dep in found and found[dep].kind != predecessors.UNREAD:
                _UNREAD_LOOKS.pop((project_name, ref, dep), None)
        if not held_by:
            # A SPLIT PART DOES NOT START ON A PART THAT WAS NOT DELIVERED (#1160): a part before
            # it that the tracker shows closed as finished counts as delivered only when the forge
            # does not show its pull request closed unmerged — never from the issue's close reason
            # alone. Closed unmerged, it holds this part, which says which part it waits on and
            # why; a pull request that cannot be read (or is still open) holds it this tick and
            # says nothing. A part closed as completed with no pull request at all starts the next
            # one as before, and a part closed without delivery already holds it (above).
            lost, unsure = [], []
            for dep, named in spelled.items():
                if dep not in closed_waits or not sibling(ref, dep):
                    continue
                shown = await delivered(named)
                if shown == "merged":
                    continue
                if shown == "closed":
                    lost.append(named)
                elif shown != "none":
                    unsure.append(named)
            if lost or unsure:
                activity.logger.info("BEEVERFORGE_PICKUP_WAITS %s is not started: the part before "
                                     "it, %s, is not shown delivered", ref,
                                     ", ".join(lost or unsure))
                if lost and tracker is not None:
                    await asyncio.to_thread(_say_on_the_card, project, tracker, ref,
                                            said_part_dead(lost[0], language=language))
                continue
            out.append(ref)
            continue
        is_open = [d for d in held_by if d not in found
                   or (found[d].kind == predecessors.OPEN and not found[d].part)]
        if is_open:
            activity.logger.info("BEEVERFORGE_PICKUP_WAITS %s is not started: it waits on %s, "
                                 "which is still open", ref,
                                 ", ".join(in_column.get(d, d) for d in is_open))
            circle = circles.ahead_of(graph, key(ref))
            if circle and tracker is not None:
                names = ({key(d): str(d) for r in open_refs for d in card_waits(read.get(r))}
                         | in_column)
                await asyncio.to_thread(_say_on_the_card, project, tracker, ref, circles.said(
                    [names.get(d, d) for d in circle], card=ref, language=language))
            elif tracker is not None:
                # A PART BEFORE THIS ONE STILL OPEN BUT WITH ITS PULL REQUEST CLOSED UNMERGED will
                # not end by itself: the card says that, not that it waits (#1160)
                gone = [d for d in is_open if d in found and sibling(ref, d)
                        and await delivered(spelled[d]) == "closed"]
                if gone:
                    await asyncio.to_thread(_say_on_the_card, project, tracker, ref,
                                            said_part_dead(spelled[gone[0]], language=language))
                    continue
                await asyncio.to_thread(
                    _say_on_the_card, project, tracker, ref,
                    said_waits([spelled[d] for d in is_open], language=language,
                               decision=getattr(read.get(ref), "waits_decided", None),
                               unread=unread_of(read.get(ref)),
                               # the reference this scan asks by, never the id the tracker answers:
                               # on a board of two repositories `acme/web#4` is answered as `#4`,
                               # which is the default repository's card
                               card=ref))
            continue
        # NOTHING OPEN HOLDS IT: what does is not coming by itself, or is not known. What only a
        # person ends is said before what ends alone, and a card that could not be read last
        dep = min(held_by, key=lambda d: (found[d].kind == predecessors.UNREAD,
                                          found[d].kind not in predecessors.A_PERSON_ENDS))
        verdict = found[dep]
        activity.logger.warning("BEEVERFORGE_PICKUP_BLOCKED %s is not started: it waits on %s, "
                                "which is %s%s%s", ref, spelled[dep], verdict.kind,
                                f" (its part {verdict.part})" if verdict.part else "",
                                f" — {verdict.why}" if verdict.why else "")
        if verdict.kind == predecessors.UNREAD:
            # ONE READ THAT FAILED IS NOT WORTH A COMMENT; one that goes on failing is the reason
            # the card stands still, and somebody is told
            looks = _UNREAD_LOOKS.get((project_name, ref, dep), 0) + 1
            _UNREAD_LOOKS[(project_name, ref, dep)] = looks
            if looks < UNREAD_LOOKS_SAID:
                continue
        if tracker is not None:
            await asyncio.to_thread(_say_on_the_card, project, tracker, ref,
                                    said_blocked(verdict, spelled[dep], card=ref,
                                                 language=language,
                                                 since=await asyncio.to_thread(
                                                     _since_it_merged, project, spelled[dep])))
    return out


def _since_it_merged(project, ref: str) -> tuple[str, str]:
    """Since when a card that is waited for is merged and not delivered, and who has it
    (`waits.since_when`), for the cards behind it: where the Tech Lead is a session, which has such
    a deploy before any person. Two empty words elsewhere, and for a record that cannot be read."""
    from beeverforge.contracts.tech_lead import is_a_session
    from beeverforge.runtime import endings, waits

    if not is_a_session(project):
        return "", ""
    return waits.since_when(endings.history_of(project, ref))


async def _not_taken_back(project, admitted: list[str]) -> list[str]:
    """`admitted`, without the cards whose authorisation to start was taken back and that the board
    still shows in the queue (`runtime/authorised.py`). Nothing is said on the card: whoever took
    it back was told, and the move is applied again by the hourly round."""
    from beeverforge.runtime import authorised

    kept: list[str] = []
    for ref in admitted:
        why = await asyncio.to_thread(authorised.held_back, project, ref)
        if not why:
            kept.append(ref)
            continue
        activity.logger.warning("BEEVERFORGE_PICKUP_NOT_AUTHORISED %s#%s is not started: %s",
                                project.name, ref, why)
    return kept


def _in_pickup_order(open_refs: list[str], admitted: list[str], labels_of: dict[str, list[str]],
                     read: dict[str, object], priority: list[str]) -> list[str]:
    """`admitted`, ordered by the project's `pickup_priority` (`runtime/pickup_order.py`).

    BEFORE THE FREE-SLOT CUT, so the cut keeps the cards the order puts first. ORDERED OVER EVERY
    OPEN CARD OF THE COLUMN, not only those admitted this tick, so a card the scan does not start
    keeps its place in what the others wait on.

    WHAT THE CARDS THEMSELVES DECLARE WINS over a label: a card is never put ahead of a card of
    the column it waits on (`depends_on`), and a split's parts (`[auto-split of #N]`) keep their
    order — the split writes each part's predecessors into its `depends_on`, and parts of one
    parent are also held in the order they were created, for a part written before it did.

    AND AN ADMITTED CARD THAT WAITS ON A CARD THIS SCAN DOES NOT START IS NOT STARTED EITHER
    (`pickup_order.held_back`). Ordering alone did not keep that: the filter to the admitted cards
    dropped a card its repository's box gate held and kept the card that waits on it, which then
    took the slot. Measured on 2026-12-02 through this activity, before the hold: a column of `7`,
    `acme/web#9` and `8`, `8` labelled `hotfix` and waiting on `acme/web#9`, the box of `acme/web`
    unproven, one free slot — the scan answered `8`. The held card stays in the column, and the
    log names the card it waits for.

    A CARD WHOSE PREREQUISITE IS RUNNING is held before this runs, whatever the slots and with or
    without a `pickup_priority` (`_not_while_a_prerequisite_is_open`, #874); a project's lane can
    still hold a card back (`_within_the_projects_lane`, #473)."""
    from beeverforge.runtime.pickup_order import held_back, start_order, waits_in_column

    # THE ONE ORDER (`pickup_order.start_order`): the board read's `position`, the Tech Lead's
    # queue and the asks to reorder say the order this computes, from the same function
    waits = waits_in_column(open_refs, read)
    order = start_order([(ref, labels_of.get(ref, [])) for ref in open_refs], priority, read)
    chosen = set(admitted)
    held = held_back(order, admitted, waits_on=waits)
    for ref, before in held.items():
        activity.logger.info("BEEVERFORGE_PICKUP_WAITS %s is not started: it waits on %s, which "
                             "is in the pickup column and does not start this scan", ref, before)
    out = [ref for ref in order if ref in chosen and ref not in held]
    if out != admitted:
        activity.logger.info("BEEVERFORGE_PICKUP_PRIORITY %s → %s (pickup_priority: %s)",
                             admitted, out, ", ".join(priority))
    return out


async def _no_more_than_the_floor_has_free(admitted: list[str]) -> list[str]:
    """The cards this scan admits, cut to the slots free NOW. The poller counted its slots before
    it scanned, and a scan of another project may have started a box proof since (#614): a proof
    holds a slot, and a box sized for N lanes never runs a proof beside N jobs. A floor that cannot
    be counted leaves the poller's own count standing."""
    if not admitted:
        return admitted
    try:
        free = await _floor_free()
    except Exception as exc:  # the poller's count stands; this only narrows it
        activity.logger.info("the floor could not be counted after the box gate (%s)", exc)
        return admitted
    return admitted[:free]


#: `queue_map` not given: `not_beside_an_overlapping_card` reads it itself, and only when it holds
_READ_THE_MAP = object()


def _repositories_of(project, refs) -> dict[str, str]:
    """`{ref: the repository its change is in}` — a ref that could not be asked is left out, said in
    the log, and is then taken to be in any of them."""
    out: dict[str, str] = {}
    for ref in refs:
        try:
            out[ref] = _ref_repo(project, ref)[0]
        except Exception as exc:  # noqa: BLE001 — see the docstring
            activity.logger.warning("BEEVERFORGE_REPOSITORY_UNREAD %s#%s: the repository its "
                                    "change is in could not be read (%s)", project.name,
                                    str(ref).lstrip("#"), str(exc)[:120])
    return out


def _elsewhere(project, homes: dict[str, str], ref: str) -> bool:
    """Whether `homes` (`_repositories_of`) puts `ref` in another repository than the project's."""
    from beeverforge.runtime.card_repo import _is_default_repo

    return bool(homes.get(ref)) and not _is_default_repo(project, homes[ref])


async def _the_hot_paths_in_its_budget(project) -> tuple[str, ...]:
    """The hot paths the knowledge refresh last recorded for `project` (#1304 part c), off the
    event loop and bounded. None, a record that cannot be read or no record give none: never a
    refusal, and the hold of (a) stands alone."""
    from beeverforge.runtime import hot_paths

    try:
        got = await asyncio.wait_for(
            asyncio.to_thread(hot_paths.read, project), timeout=30)
    except Exception as exc:  # noqa: BLE001 — no hot paths, never a refusal
        activity.logger.warning("BEEVERFORGE_HOT_PATHS_UNREAD %s (%s) — the hold compares the "
                                "predicted paths alone", getattr(project, "name", "?"),
                                str(exc)[:120])
        return ()
    return tuple(got.get("paths") or ())


async def not_beside_an_overlapping_card(project, lane: int, running: list, admitted: list[str],
                                         read: dict[str, object], *, tracker,
                                         queue_map=_READ_THE_MAP,
                                         last: dict | None = None,
                                         record: bool = True, ask_paths: bool = False,
                                         state_out: dict | None = None) -> tuple[list[str], dict]:
    """`(admitted, holds)`: `admitted` without the cards whose predicted paths or areas overlap a
    running card's, or an earlier card's of this scan, and for each held card the `Hold` that says
    behind which card and in which area or path (#1163, #1304). The running cards are those whose
    jobs hold a place in the lane: one that waits for a person holds none (ADR-0065) and holds no
    card back, unless the card `depends_on` it. So a held card starts by itself on a later scan.

    THE ONE HOLD AT EVERY DOOR THAT STARTS CARDS FROM THE QUEUE (ADR-0007: no path starts a card
    beyond its lane): the poller (`scan_todo`, inside `_within_the_projects_lane`'s read of what
    runs) and the panel's "Scan TO-DO now" (`actions/catalog.py::_scan`, with its own engine
    client's read) both ask it. The button had its own cut and started a card beside the running
    card that touched the same area (review of #1163, F2). `queue_map` not given — the area map
    and the serial paths, one read of the manifest — is read here, in its budget, and only when
    the hold is on. `last` is what the poller's last pass left held (`lanes.last_holds`), None
    when not known: the panel's button reads every card's record it holds or lets go.

    THE PLATFORM READS: the cards of the column (already read by this scan) and each running card
    (one `get_ticket`, bounded, off the event loop). A card that cannot be read — the tracker
    failed or timed out — is `None`: what that touches is a guess nobody makes, so the waiting
    card is HELD with a sentence that says so and nothing is parked or moved.

    PREDICTED PATHS (#1304): with no `areas:` map, a card is compared by the paths it is predicted
    to touch — the sizer's paths recorded for its digest (outliving a move of the commits), else
    those its text and contract name — and a running card also by the paths its branch changed
    (the forge's list of its pull request files). A declared map widens each path to its area; a
    card with `areas:` in its front matter is compared by those; a directory prediction is
    compared only with directories named, never with files beneath it; no predicted path is
    unknown, overlapping everything. A forge or a record that cannot be read is unknown, with the
    reason said, and starts nothing on a guess. With one lane, or the project's `hold_overlap`
    off, `admitted` is returned as it came and none of this is read. `ask_paths` is the poller's
    alone: with a place free, a card held only for having no predicted path has its paths asked
    for beside the scan (`_ask_for_the_paths`); the panel's button reads and asks nothing.

    SERIAL PATHS (#1323): when the manifest names `serial_paths:`, two cards that touch one never
    start together, whatever their areas. A running card's touched paths are read from its pull
    request's files through the forge (one read, shared with the predicted paths above); a card,
    a pull request or a manifest list that cannot be read HOLDS the card that touches a serial path
    (or every card with one ahead, for a refused list), with one sentence naming the cause, and
    nothing is started on a guess or parked. The wait and its end are written on the card's
    record. A manifest with no serial paths records nothing; the serial paths come with the area
    map, in the same read of the manifest (review F4)."""
    from beeverforge import areas as _areas
    from beeverforge.runtime import overlap
    from beeverforge.runtime.waits import waits_of as card_waits

    if not admitted:
        if state_out is not None:
            state_out.setdefault("predictions", {})
            state_out.setdefault("lane_idle", True)
        if record and last:
            await asyncio.to_thread(_record_the_serial_waits, project, tracker, [], {}, last,
                                    None, lane=lane)
        return admitted, {}
    if not overlap.is_on(project, lane):
        if state_out is not None:
            state_out.setdefault("predictions", {})
            state_out.setdefault("lane_idle", True)
        if record and last:
            await asyncio.to_thread(_record_the_serial_waits, project, tracker, [], {}, last,
                                    None, lane=lane)
        return admitted, {}
    if queue_map is _READ_THE_MAP:
        queue_map = await _the_queue_map_in_its_budget(project)
    area_map = None if queue_map is None else queue_map.areas
    derived = tuple(queue_map.derived) if queue_map is not None else ()
    # THE HOT PATHS THE KNOWLEDGE REFRESH RECORDED (#1304 part c), read only when the hold
    # compares paths, and never for a one-lane project (the guard above returned already)
    hot = await _the_hot_paths_in_its_budget(project) if area_map == {} else ()
    # EVERY RUNNING CARD, those still in the column too: one that sits behind a card overlapping
    # it must hold that card, not be held behind it (review of #1163, F1)
    theirs = [str(r) for r in running if r not in (None, "")]
    # THE REPOSITORY EACH IS IN (#1288): two cards of two repositories touch no file in common, and
    # the project's area map names nothing of another one
    homes = await asyncio.to_thread(_repositories_of, project, [*admitted, *theirs])
    its_map = {ref: None if _elsewhere(project, homes, ref) else area_map
               for ref in [*admitted, *theirs]}
    cards: dict[str, object] = {}
    for ref in admitted:
        cards[ref] = read.get(ref)
    for ref in theirs:
        card = read.get(ref)
        try:
            if card is None:
                card = await asyncio.wait_for(
                    asyncio.to_thread(tracker.get_ticket, ref.lstrip("#")), timeout=30)
            cards[ref] = card
        except Exception as exc:  # noqa: BLE001 — an unread card is held on, never guessed at
            activity.logger.warning("BEEVERFORGE_OVERLAP_UNREAD #%s: its areas could not be read "
                                    "(%s) — the cards that would start beside it wait",
                                    ref.lstrip("#"), str(exc)[:120])
            cards[ref] = None
    depends = {ref: card_waits(read.get(ref)) for ref in admitted}
    globs = [] if queue_map is None else queue_map.serial
    refused = [] if queue_map is None else queue_map.refused
    serial_on = bool(globs and not refused)
    # WHAT EACH RUNNING CARD CHANGED ON ITS BRANCH (#1304), read once for the predicted paths and
    # the serial paths alike. A running card with a person's `areas:` is compared by those, so its
    # branch is read only when the serial paths need it.
    known_running = [ref for ref in theirs if cards.get(ref) is not None]
    changed_needed = [ref for ref in known_running
                      if its_map[ref] is not None
                      and (serial_on or not _areas.has_its_own_areas(cards[ref]))]
    changed, changed_causes = await _the_paths_running_cards_changed(project, changed_needed, cards)
    # THE PREDICTED PATHS (#1304): a person's areas, else the sizer's recorded paths for the
    # card's digest (a record that cannot be read is unknown, never a guess), else those its text
    # and contract name; a running card also carries what its branch changed.
    all_refs = list(dict.fromkeys([*admitted, *theirs]))
    record_refs = [ref for ref in all_refs
                   if its_map[ref] is not None
                   and cards.get(ref) is not None
                   and not _areas.has_its_own_areas(cards[ref])]
    verdicts = await _the_recorded_verdicts(project, record_refs)
    predictions: dict[str, object] = {}
    from beeverforge.runtime import hot_paths as _hot

    def predict(ref: str, verdicts) -> object:
        card = cards.get(ref)
        if card is None:
            return None
        if _areas.has_its_own_areas(card):
            return _areas.prediction_of(card, its_map[ref])
        if verdicts is None:
            return _areas.Prediction(
                "unknown", cause="record",
                detail="the record of its predicted paths could not be read")
        sizer = _the_sizer_paths(verdicts, ref, card)
        if ref in theirs:
            running_changed = changed.get(ref)
            changed_unread = None
            if ref in changed_needed and running_changed is None:
                changed_unread = changed_causes.get(ref, ("forge", ""))
            got = _areas.prediction_of(
                card, its_map[ref], sizer_paths=sizer, changed=running_changed,
                changed_unread=changed_unread, derived=derived)
        else:
            got = _areas.prediction_of(card, its_map[ref], sizer_paths=sizer, derived=derived)
            if got.kind == "unknown" and not got.cause:
                # ASKED FOR THIS TEXT, and no path is known yet: the hold says what came of it
                cause, detail = _came_of_asking(project, ref, card)
                if cause:
                    got = _areas.Prediction("unknown", cause=cause, detail=detail)
        if hot:
            got = _hot.touching(got, hot, derived=derived)
        return got

    for ref in all_refs:
        predictions[ref] = predict(ref, verdicts)
    serials: dict[str, list[str] | None] | None = None
    causes: dict[str, tuple[str, str]] = {}
    if globs and not refused:
        serials, causes = await _what_each_card_touches_on_a_serial_path(
            globs, area_map or {}, [ref for ref in admitted if its_map[ref] is not None],
            [ref for ref in theirs if its_map[ref] is not None], cards, changed, changed_causes)
        serials = {**{ref: [] for ref in all_refs if its_map[ref] is None}, **serials}

    def decide():
        return overlap.decide(admitted, theirs, predictions, depends_on=depends, serials=serials,
                              serial_cause=causes, serial_refused=refused or None,
                              repositories=homes)

    kept, held = decide()
    room = max(0, int(lane) - len(running))
    # A CARD HELD ONLY FOR HAVING NO PREDICTED PATH, WITH A PLACE FREE, has its paths asked for,
    # once per text and beside this scan: the next pass compares it by them. Never on a guess: until
    # then, or when nothing came of it, it is held with that said.
    if (ask_paths and len(kept) < room and verdicts is not None
            and not any(getattr(p, "cause", "") == "predicting" for p in predictions.values())):
        for ref, hold in held.items():
            mine, ahead = predictions.get(ref), predictions.get(hold.behind)
            if (hold.area == overlap.UNKNOWN and not hold.cause and ref in record_refs
                    and getattr(mine, "kind", "") == "unknown" and not getattr(mine, "cause", "")
                    # …and not the card ahead being the one nobody can compare with
                    and getattr(ahead, "kind", "unknown") not in ("unknown", "unread")):
                _ask_for_the_paths(project, ref, cards[ref])
                predictions[ref] = predict(ref, verdicts)
                kept, held = decide()
                break
    lane_idle = len(kept) < room
    if hot:
        hot_set = set(hot)
        for ref, hold in list(held.items()):
            if hold.area in overlap.SERIAL_KINDS:
                continue
            mine = predictions.get(ref)
            theirs_card = predictions.get(hold.behind)
            if getattr(mine, "kind", "") != "paths" or getattr(theirs_card, "kind", "") != "paths":
                continue
            shared = tuple(h for h in hot
                           if h in hot_set and h in mine.values and h in theirs_card.values)
            if shared:
                held[ref] = hold._replace(hot=shared)
    if state_out is not None:
        state_out["predictions"] = predictions
        state_out["lane_idle"] = lane_idle
    if record:
        await asyncio.to_thread(_record_the_serial_waits, project, tracker, admitted, held, last,
                                predictions, lane_idle=lane_idle, lane=lane)
    for ref, hold in held.items():
        activity.logger.info("BEEVERFORGE_OVERLAP_WAITS #%s waits behind #%s: %s", ref.lstrip("#"),
                             hold.behind.lstrip("#"), hold.area)
    return kept, held


async def _within_the_projects_lane(project_name: str, admitted: list[str], *, beside=None,
                                    depends: dict[str, list[str]] | None = None,
                                    record_waits=None) -> list[str]:
    """`admitted`, cut to what this project's lane has room for, its first cards kept (#473).

    HERE, in the activity, for the reason the box gate above is here: a change to the workflow body
    breaks replay for jobs in flight, an activity's does not. The lane sits inside the floor: the
    scan cuts what this returns to the slots free now (`_no_more_than_the_floor_has_free`), and the
    poller starts at most its own count of those. A running job is this project's by
    `view.parse_job_id`, which tries the longest registered name first, so a job of `web-admin` is
    never `web`'s.

    A CARD WHOSE JOB ALREADY RUNS IS NOT WAITING. A card stays in the column until its job moves
    it, and a parked job's card can be dragged back there. That job is counted among the running
    ones, so its card is left out of the cut: answered, it took the lane's next place, the start
    skipped it as already started, and a lane of two ran as a lane of one for as long as the card
    stayed (review of #479, measured on this function: `web-1` running, `["1", "2"]` waiting, a
    lane of two, answer `["1"]`)."""
    from beeverforge.runtime import lane_places, lanes

    if not admitted:
        if record_waits is not None:
            await record_waits([], {}, {}, [], 1)  # let go every wait the last pass left
        elif beside is not None:
            await beside([], 1, [])  # still let go any wait the last pass left on a card's record
        # nothing waits on the lane: the board must not keep saying it does
        lanes.record(project_name, {}, depends=depends)
        return admitted
    try:
        lane = lanes.lane_of(ProjectRegistry().get(project_name))
    except KeyError:
        # a project dropped from the registry between the scan and this cut: the activity keeps to
        # the default lane instead of failing and being retried for ever
        activity.logger.warning("BEEVERFORGE_LANE_PROJECT_UNKNOWN %s is not in the registry; "
                                "keeping to the default lane of %d", project_name,
                                lanes.DEFAULT_LANE)
        lane = lanes.DEFAULT_LANE
    names = [p.name for p in ProjectRegistry().list()]
    floor = await lane_places.floor(
        engine_client(), 'WorkflowType = "JobWorkflow" AND ExecutionStatus = "Running"',
        names=names)
    # THE LANE COUNTS THE JOBS THAT WORK (ADR-0065), and after them the answered ones that take the
    # next place. A job that waits for a person counts for neither, and its card, dragged back to
    # the column, is no more waiting than any other card with a job
    running = lane_places.ahead(floor, project_name, lane_places.given())
    has_a_job = {j.ref for j in floor.of(project_name)} | set(running)
    admitted = [ref for ref in admitted if ref not in has_a_job]
    # A CARD THAT TOUCHES THE SAME AREAS AS A RUNNING ONE IS HELD BEFORE THE LANE CUTS, so the free
    # place goes to the next card that does not (#1163). The lane's own waits come after.
    held: dict = {}
    if beside is not None:
        admitted, held = await beside(running, lane, admitted)
    kept, cut_waits = lanes.cut(lane, running, admitted)
    if record_waits is not None:
        await record_waits(kept, cut_waits, held, running, lane)
    waits = {**{ref: [hold.behind] for ref, hold in held.items()}, **cut_waits}
    # WHAT WAITS BEHIND WHAT, left for the board (it reads it in the panel's process).
    lanes.record(project_name, waits, held, depends, lane_full=cut_waits)
    if waits:
        activity.logger.info("BEEVERFORGE_PROJECT_LANE %s: %d of %d running; %d of %d TO-DO "
                             "card(s) wait their turn", project_name, len(running), lane,
                             len(waits), len(waits) + len(kept))
    return kept


async def _prove_an_expired_box(project: str, repo: str, key: str, held: str) -> None:
    """Start ONE box proof for an expired hold, on the worker, through the `box_prove` row (#614).

    ONLY AN EXPIRY (`box_prove.Expired`): a box never proven, a proof that FAILED and a manifest
    not yet merged are held for a person, and proving again would measure the same fault. ONCE PER
    HOLD REASON, keyed as `announce_gate` keys it, so a failing proof is not a loop; the proof's
    own lock and the row's single flight keep it to one at a time, and a proof already running is
    not asked again. ONLY WITH A FREE SLOT: a proof pulls an image and runs the client's whole
    suite, so it holds a slot while it runs (`_free_slots` counts it) and a tick with none waits.

    NEVER RAISES — it runs on the poller's tick, and the hold it comes from already stands."""
    from beeverforge import box_prove as bp

    if not isinstance(held, bp.Expired) or not bp.reprove_enabled():
        return
    try:
        if not bp.reprove_due(key, held) or bp.proof_running(key):
            return
        if await _floor_free() < 1:
            return
        from beeverforge.actions import SYSTEM, perform

        outcome = await perform("box_prove", by=SYSTEM, project=project, repo=repo)
        if not outcome.ok:
            activity.logger.warning("the worker could not start the proof of %s's expired box "
                                    "(%s) — retrying next tick", key, outcome.message)
            return
        bp.note_reprove_started(key, held)
        activity.logger.info("BEEVERFORGE_BOX_REPROVE %s: %s — %s", key, held, outcome.message)
    except Exception:  # the hold stands, and the next tick asks again
        activity.logger.warning("the proof of %s's expired box could not be started", key,
                                exc_info=True)


def _taken_out_for_its_repository(project, tracker, board, ref: str) -> bool:
    """True when no job of this board can work `ref`'s repository (#665, #1288: one its product does
    not declare, or another than the project's own on a board that keeps every card in one
    place): the card is refused through its door — out of the queue, back to a person, with the
    sentence naming where it belongs — and no job starts. WHAT THE PRODUCT DECLARES NOT READ JUST
    NOW leaves the card where it is, and no job starts this tick. False when it runs from here, or
    when the card cannot be read: an unreadable card is the job's to find out, as `_open_refs`
    already decides."""
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.runtime import card_repo

    try:
        held = card_repo.not_run_here(project, getattr(tracker.get_ticket(ref), "belongs_to",
                                                       None))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.info("the pickup could not read #%s for its repository (%s)", ref, exc)
        return False
    if held is None:
        return False
    home = held.home
    if held.kind == card_repo.UNREAD:
        activity.logger.warning("BEEVERFORGE_PICKUP_REPOSITORIES_UNREAD %s#%s belongs to %s, and "
                                "what its product declares could not be read — it stays in the "
                                "queue and is asked again next tick", project.name, ref, home)
        return True
    note = card_repo.said(project, held, ref=ref, door="pickup")
    moved = transition(project, ref, CardEvent.REFUSED, by="the factory", why=note,
                       facts={"note": note, "column": "todo", "before": "todo"},
                       tracker=tracker, board=board)
    activity.logger.warning("BEEVERFORGE_PICKUP_BELONGS_ELSEWHERE %s#%s belongs to %s — not "
                            "started; %s", project.name, ref, home,
                            moved.refused or "taken out of the queue")
    return True


async def _open_refs(tracker, candidates: list[str], *,
                     read: dict[str, object] | None = None) -> list[str]:
    """Which candidates the tracker still considers OPEN.

    Extracted so it can be exercised against the REAL `Ticket`. It could not be before: the check
    was inline, and every test reached it through a double that invented a `state` attribute the
    contract did not have — so the suite was green while the guard could not fire. A guard proven
    against a fake carrying a field the product lacks proves the fake.

    `state=None` (the provider was not asked) reads as OPEN, deliberately: a tracker that cannot
    answer must not silently stop every pickup. The same reasoning applies to an unreadable
    ticket — refusing on a read failure lets one flaky API call halt intake, which is the worse
    of the two failures."""
    out: list[str] = []
    for ref in candidates:
        try:
            ticket = await asyncio.to_thread(tracker.get_ticket, ref)
            if read is not None:
                read[ref] = ticket  # the caller orders the queue by what the card declares
            state = str(getattr(ticket, "state", None) or "open").lower()
        except Exception as exc:  # noqa: BLE001 — an unreadable ticket must not hold the queue
            activity.logger.warning("could not read #%s while scanning TO-DO (%s) — picking it "
                                    "up anyway; the job itself will find out", ref, exc)
            out.append(ref)
            continue
        if state == "open":
            out.append(ref)
    return out


@activity.defn
async def start_jobs(inp: StartJobsInput) -> list[str]:
    """Start a JobWorkflow per ticket (id beeverforge-{project}-{issue}). Idempotent: a ticket
    whose workflow is already running is skipped (WorkflowAlreadyStarted) — the card may
    sit in TODO for a minute until the job moves it. Dragging a completed ticket back to
    TODO intentionally re-runs it (a fresh run id — R8 keeps it from adopting old results)."""
    from beeverforge.runtime.temporal import TASK_QUEUE

    client = engine_client()
    # STAMPED HERE, at launch, because the workflow body may not resolve it: reading the registry
    # or the environment inside a workflow replays differently on a worker started with a different
    # configuration (ADR-0037 D4). Resolved once for the whole batch — every issue in it belongs to
    # the same project, and a per-issue resolve would be N registry reads for one answer.
    # ONE REGISTRY READ, used twice: the image this deployment runs and the language this project
    # speaks first (#124). Both are per-project facts an activity may look up and a workflow may
    # not, which is why they ride on `JobParams` rather than being fetched later.
    project = ProjectRegistry().get(inp.project)
    image = _resolved_image(project, sandbox=inp.sandbox)
    # THE THIRD DOOR, AND THE ONE AN UNATTENDED FACTORY USES (ADR-0049 D3). The poller starts
    # durable jobs here; `start --durable` refused a box that bounds nothing and this did not, so
    # the schedule and the button disagreed about the same job in the same box. Refused ONCE, with
    # the reason, rather than per ticket: the answer is about the box, not about the card.
    from beeverforge.adapters.sandbox.registry import durable_refusal

    if why := durable_refusal(inp.sandbox):
        activity.logger.warning("no job was started for %s — %s", inp.project, why)
        raise ApplicationError(why, non_retryable=True)
    # WHETHER EACH JOB CLAIMS ITS CARD (#749) — the flag only; its worker names the deployment
    from beeverforge.contracts.project import stopped_days
    from beeverforge.contracts.tech_lead import deadline_skips, is_a_session
    from beeverforge.runtime import kept, lane_places
    from beeverforge.runtime.claims import shared_board
    from beeverforge.runtime.temporal.stamp import stamped_at_the_start

    claims_first = shared_board(project)
    # THE BOX'S TRAITS AND THE LANGUAGE, AS EVERY DOOR STAMPS THEM (#1435)
    stamps = stamped_at_the_start(project, inp.sandbox)
    started: list[str] = []
    in_its_place = await _places_for_new_cards(client, inp.project)
    # ITS PLACE AMONG EVERY CARD WAITING IN THE COLUMN (#507), not among the cards this call was
    # handed: one the pre-flight refused or left unverified still holds its place
    in_the_column = await _places_in_the_column(project, inp.pickup_status) if inp.issues else {}
    for issue in inp.issues:
        # THE PREFIX OF THE JOB'S BRANCH (#742), stamped as the image is. A setting that is no
        # prefix is about the deployment: refused for every card, as the box is above. A card whose
        # open pull request could not be asked about waits for the next tick, alone
        try:
            prefix = await asyncio.to_thread(job_branch.for_a_new_job, project, issue)
        except namespace.BadJobBranchPrefix as exc:
            activity.logger.warning("no job was started for %s — %s", inp.project, exc)
            raise ApplicationError(str(exc), non_retryable=True) from exc
        except job_branch.PullRequestUnread as exc:
            activity.logger.warning("BEEVERFORGE_JOB_BRANCH_UNREAD %s#%s: %s", inp.project, issue,
                                    exc)
            continue
        wf_id = f"beeverforge-{inp.project}-{issue}"
        if why := await in_its_place(wf_id, issue):
            # WHAT WAS FREE WHEN THE QUEUE WAS READ IS TAKEN: the door before the lane may take many
            # minutes, and a job a person answered meanwhile goes first. The card keeps its place in
            # the queue, and the next tick asks again
            activity.logger.info("BEEVERFORGE_PLACE_TAKEN_MEANWHILE %s #%s is not started: %s",
                                 inp.project, issue, why)
            continue
        try:
            await client.start_workflow(
                "JobWorkflow",
                JobParams(project=inp.project, issue=issue, sandbox=inp.sandbox, image=image,
                          branch_prefix=prefix, **stamps,
                          adjust_passes=project.adjust_passes, shared_board=claims_first,
                          queue_position=in_the_column.get(str(issue)),
                          deadline_skips=deadline_skips(project),
                          lead_is_a_session=is_a_session(project),
                          stops_have_codes=True,
                          impediment_deadline_days=stopped_days(project),
                          branch_id=await asyncio.to_thread(branch_id_of_a_job, project, issue),
                          **kept.for_the_next_job(inp.project, str(issue))),
                id=wf_id,
                task_queue=TASK_QUEUE,
                # THE ONLY WORKFLOW WITHOUT A CEILING, and the only one that holds a floor. The
                # poller, the product sweep and the tech-lead rounds all carry one for exactly
                # this reason; a job that cannot make progress — a workflow-task failure loop
                # after a deploy, an unregistered activity type — sat running for ever, counted
                # as work by the rounds, holding the single slot.
                #
                # GENEROUS ON PURPOSE. A real job legitimately waits for a human: the merge gate
                # is 14 days by default. This is not a deadline for the WORK, it is the wall a
                # wedged workflow eventually hits, so it is set past the longest legitimate wait
                # rather than near the longest agent pass.
                execution_timeout=job_ends_by(),
            )
            started.append(issue)
            kept.taken_up(inp.project, str(issue))
        except Exception as exc:  # already running for this ticket → correct no-op
            # nothing began, so the place is not this card's: a job that runs already is counted by
            # its own word
            await asyncio.to_thread(lane_places.give_back, wf_id)
            if "AlreadyStarted" not in type(exc).__name__:
                raise
    activity.logger.info("poll started %s for %s", started, inp.project)
    return started


async def _places_in_the_column(project, status: str) -> dict[str, int]:
    """`{ref: 1-based place}` of every card in the pickup column as the board lists it now, or {}
    when it cannot be read: a position nobody could read is absent from the job's row, never
    made up (#507)."""
    try:
        from beeverforge.adapters.board import build_board
        from beeverforge.credentials import tracker_token_for
        from beeverforge.factory import bot_token_provider_for

        token = tracker_token_for(project)
        if not token:
            provider = bot_token_provider_for(project, "tracker")
            token = provider() if provider else None
        board = build_board(project, token=token)
        if board is None:
            return {}
        refs = await asyncio.to_thread(lambda: [str(n) for n in board.items_in_status(status)])
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; the card starts all the same
        activity.logger.info("the pickup column of %s could not be read for its cards' places (%s)",
                             project.name, str(exc)[:160])
        return {}
    return {ref: place for place, ref in enumerate(refs, start=1)}


async def _places_for_new_cards(client, project_name: str):
    """What gives a new card of `project_name` its place as it starts, or says why not: `""` or the
    reason. The floor is read once for a batch, and each place given is written down, so two doors,
    or two cards of one batch, never take the same one. A floor that could not be read leaves the
    scan's own count standing, as it always did."""
    from beeverforge.runtime import lane_places
    from beeverforge.runtime.temporal import max_concurrent_jobs

    sized, names = _the_lanes()
    try:
        floor = await lane_places.floor(client, _ON_THE_FLOOR, names=names)
    except Exception as exc:  # noqa: BLE001 — the scan counted; this only narrows it
        activity.logger.info("the floor could not be counted at the start (%s)", str(exc)[:160])
        floor = None

    async def ask(wf_id: str, issue: str) -> str:
        if floor is None:
            return ""
        return await asyncio.to_thread(
            lane_places.take, wf_id, project_name, str(issue),
            allowed=lane_places.for_a_new_card(floor, project_name, lanes=sized,
                                               slots=max_concurrent_jobs()))

    return ask


# --- the project's tech-lead coordinator (v0: advisory) --------------------------------
def _declared_findings_brief(names: list[str]) -> str:
    """What the tech lead is told about a park for a check whose findings the project declared
    (#1206): the diagnosis's own sentence (`diagnosis.declared_findings_brief`), with the option
    this take recommends instead."""
    from beeverforge.techlead.diagnosis import declared_findings_brief

    return declared_findings_brief(names, then=(
        "Recommend the option that re-reads the checks once the person has dealt with the check."))


def _never_skip_findings(advice, item: CoordinatorItem):
    """THE RULE IN CODE, NOT ONLY IN THE BRIEF (#1206): a take that recommends `skip` for a park
    about a declared check is changed to the option the platform marked recommended, and says so
    in its watch-outs. A model's reading of a brief is not a gate."""
    if advice.recommend.strip().lower() != "skip":
        return advice
    keep = next((str(o.get("key")) for o in item.options if o.get("recommended")), "") or next(
        (str(o.get("key")) for o in item.options if str(o.get("key")).lower() != "skip"), "")
    if not keep:
        return advice
    named = ", ".join(f"'{n}'" for n in item.declared_checks)
    said = (f"`skip` would drop work: the findings of {named} are in the comment the project "
            f"declared for it, so `{keep}` is recommended instead.")
    return advice.model_copy(update={
        "recommend": keep, "watch_outs": f"{said} {advice.watch_outs}".strip()[:400]})


def _do_coordinate(item: CoordinatorItem) -> dict:
    """Reason as the project's tech lead over a parked decision and return a humanized briefing
    + a recommended option. v0 is ADVISORY — it never acts; a human still decides. Also posts
    the briefing on the ticket (a durable channel). Best-effort: {} on any trouble (the decision
    still stands with its raw options)."""
    import tempfile
    from pathlib import Path

    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.adapters.sandbox.registry import judging_worktree
    from beeverforge.contracts import parse_advice
    from beeverforge.product.model import WITHHELD_CREDENTIAL, scrub_credentials

    opts = "\n".join(
        f"- {o.get('key')}: {o.get('label')}"
        + (f" — {o.get('consequence')}" if o.get("consequence") else "")
        + (" (mechanically recommended)" if o.get("recommended") else "")
        for o in item.options
    ) or "- (no explicit options)"
    situation = (
        f"A **{item.kind or 'decision'}** on ticket #{item.issue} (project {item.project}) is "
        f"PARKED and needs a human.\n\n"
        f"Problem: {item.note or item.question}\n\n"
        f"Question to the human: {item.question}\n\n"
        + (f"Context: {item.context}\n\n" if item.context else "")
        + f"Options offered:\n{opts}\n\n"
        + (_declared_findings_brief(item.declared_checks) if item.declared_checks else "")
        + "Give your tech-lead briefing as the json block (summary, recommend <one option key>, "
        "rationale, watch_outs)."
    )
    tmp = Path(tempfile.mkdtemp(prefix="beeverforge-coordinator-"))
    try:
        res = _judge_for(item.project).advise(
            sandbox=judging_worktree(_project_or_none(item.project), root=tmp),
            workspace=Workspace(path=tmp, branch="main", base_branch="main"),
            situation=situation,
        )
        advice = parse_advice(
            _sizer_result_text(res),
            withhold=lambda said: scrub_credentials(said, userinfo=WITHHELD_CREDENTIAL + "@"))
    except Exception as exc:  # noqa: BLE001 — the decision still parks; it just parks unexplained
        activity.logger.warning("could not read the coordinator's advice for %s (%s)",
                                item.issue, str(exc)[:120])
        advice = None
    finally:
        # `tmp` is the sandbox root for the advise call and is dead the moment it returns. Without
        # this the worker — which never restarts — kept one directory per PARKED DECISION forever.
        shutil.rmtree(tmp, ignore_errors=True)
    if advice is not None and item.declared_checks:
        advice = _never_skip_findings(advice, item)
    if advice is None:
        logs.announce(activity.logger, f"BEEVERFORGE_COORDINATOR: no parseable advice for "
                                       f"{item.project}#{item.issue}", logging.WARNING)
        return {}
    try:  # post the humanized take on the ticket (durable, channel-agnostic)
        project = ProjectRegistry().get(item.project)
        tracker = _queued(project, _tracker_for(project))
        rec = next((o for o in item.options
                    if str(o.get("key", "")).lower() == advice.recommend.lower()), None)
        reclabel = rec.get("label") if rec else advice.recommend
        body = (f"**Tech-lead take** — {advice.summary}\n\n"
                f"**Recommends: `{advice.recommend}` · {reclabel}** — {advice.rationale}"
                + (f"\n\n⚠️ Watch out: {advice.watch_outs}" if advice.watch_outs else ""))
        tracker.comment(f"#{item.issue.lstrip('#')}", body)
    except Exception:  # noqa: BLE001 — the comment is a bonus; the advice still signals back
        activity.logger.warning("could not post the coordinator's advice on %s", item.issue)
    return advice.model_dump()


@activity.defn
async def coordinator_advise(item: CoordinatorItem) -> dict:
    """ADR-00XX (the coordinator): the tech lead's humanized briefing on a parked decision.
    v0 advisory — returns {summary, recommend, rationale, watch_outs} (or {} if it can't opine)."""
    return await _heartbeat_while(lambda: _do_coordinate(item),
                                  f"coordinate {item.project}#{item.issue}")  # type: ignore[return-value]


def _the_failing_log(project, inp: HoldSyncInput) -> str:
    """The failing CI log of the parked card's pull request, for the diagnosis (#1022); "" when
    the park has no pull request or the forge cannot say. Said in the log when it cannot, because
    a diagnosis without its log reads thinner than it is."""
    if not inp.pr_url:
        return ""
    try:
        return str(_forge_for(project).failed_ci_logs(pr=inp.pr_url) or "")
    except Exception as exc:  # noqa: BLE001 — the diagnosis is best-effort; the note still stands
        activity.logger.warning("diagnosing %s#%s without the failing log (%s)", inp.project,
                                inp.issue, str(exc)[:160])
        return ""


def _the_declared_findings(project, pr_url: str, names) -> str:
    """What the declared review checks `names` reported for the head of `pr_url`, as the diagnosis
    is told it (`diagnosis.declared_findings_section`); "" when there is no check or no pull
    request. The forge is built here, and a forge that cannot be built is said as an unread
    finding: the diagnosis goes on either way."""
    from beeverforge.runtime.failure_evidence import scrubbed
    from beeverforge.techlead import diagnosis

    names = [str(n) for n in (names or []) if n]
    if not names or not pr_url:
        return ""
    try:
        forge = _forge_reading_declared_checks(project, pr_url)
    except Exception as exc:  # said to the tech lead; the diagnosis goes on
        why = scrubbed(str(exc))[:200]
        activity.logger.warning("the findings of %s could not be read for the diagnosis (%s)",
                                pr_url, why[:160])
        return "".join(diagnosis._said_unread(n, why) for n in dict.fromkeys(names))
    return diagnosis.declared_findings_section(forge, pr_url, names)


def _do_diagnose(inp: HoldSyncInput) -> bool:
    """The tech lead on an IMPEDIMENT (ADR-0015): produce a HandOff and render it to BOTH surfaces
    — a rich ticket comment (durable) and the channel (the voice).

    PUBLISHING ONLY, SINCE C-23. Producing the diagnosis moved to `techlead/diagnosis.py`, because
    this function was the ONLY way to get one: the tech-lead could explain a failure the moment it
    happened and never again, and a human looking at a job that parked yesterday had nowhere to
    ask. That is `beeverforge-tech-lead-layer-gap`, and it is why the `diagnose` action sat in the
    catalog
    as a row that refused.

    THE TWO CALLERS PUBLISH DIFFERENTLY, which is why the split is here and not one layer up. This
    path MUST post, because nobody is watching a job that just parked. An operator asking
    `diagnose` from the panel must not: they are looking at the answer, and a duplicate comment per
    question is how a ticket becomes unreadable.

    Best-effort: returns False on any trouble — the raw [state] note from mark_needs_action still
    stands, so the human is never left with nothing."""
    from beeverforge.contracts import handoff_to_markdown, handoff_to_plain
    from beeverforge.factory import notifier_for_project
    from beeverforge.runtime.told_note import the_park_told
    from beeverforge.techlead import diagnosis

    # AS IT IS TOLD: a model is asked about the note and the stop, and the comment below quotes both
    # the note and what the model answers
    inp = inp.model_copy(update=the_park_told(_what_a_stop_is_told_with(inp)))
    project = ProjectRegistry().get(inp.project)
    tracker = _tracker_for(project)
    # C-18 (the ref may carry the card's own repo) is the TRACKER's problem now: `ticket_url`
    # locates a qualified or bare ref exactly as every other method does, so this no longer
    # unpacks a repo and a number just to concatenate a vendor's URL shape by hand.
    ref = str(inp.issue).strip()
    findings = _the_declared_findings(project, inp.pr_url, inp.declared_checks)

    ho = diagnosis.diagnose(project, issue=inp.issue, state=inp.state,
                            note=diagnosis.with_the_whole_cause(inp.note, inp.failure),
                            tracker=tracker, branch=inp.branch, stop=getattr(inp, "stop", None),
                            ci_log=_the_failing_log(project, inp),
                            declared_checks=list(inp.declared_checks),
                            **({"findings": findings} if findings else {}),
                            **({"asks": inp.asks} if inp.asks else {}))
    if ho is None:
        logs.announce(activity.logger, f"BEEVERFORGE_TECHLEAD: no parseable handoff for "
                                       f"{inp.project}#{inp.issue}", logging.WARNING)
        return False

    posted = False
    try:  # durable record on the ticket
        _queued(project, tracker).comment(ref, handoff_to_markdown(ho, raw_note=inp.note))
        posted = True
    except Exception as exc:  # noqa: BLE001 — the channel below may still carry it
        activity.logger.warning("the diagnosis never reached ticket %s (%s)", ref, str(exc)[:120])
    try:  # the voice — this project's channel (Null when unconfigured → no-op locally)
        # ASK THE TRACKER. This built a github.com URL by hand, so a Jira deployment's park
        # alert — the one clickable line on a message that exists to get a human to act — sent
        # them to an issue that does not exist there.
        try:
            link = tracker.ticket_url(ref)
        except Exception as exc:  # noqa: BLE001 — a missing link must not lose the diagnosis
            # Said out loud: the alert still goes, but WITHOUT the one line a human clicks, and a
            # silent degradation here reads as "the platform does not link tickets".
            activity.logger.warning("no ticket link for %s (%s)", ref, str(exc)[:120])
            link = ""
        notifier_for_project(project).notify(
            message=handoff_to_plain(ho, ref=link), level="action_required")
    except Exception:  # noqa: BLE001 — the ticket comment already carries the diagnosis
        activity.logger.warning("the diagnosis never reached the channel for %s", ref)
    return posted


@activity.defn
async def techlead_ask(inp: AskInput) -> dict:
    """The tech-lead answers a free-text question — on the worker, with the worker's credentials.

    Off the event loop for the same reason `_ask` documented before it moved here:
    `conversation.answer` clones a repository, shells out to `gh` and runs an agent process."""
    project = ProjectRegistry().get(inp.project)
    answer = await asyncio.to_thread(_conversation_answer, project, inp.question,
                                     tuple(inp.can or ()), inp.thread or "", inp.whole)
    return {"text": answer.text, "suggestion": list(answer.suggestion or []),
            "spend": dict(answer.spend or {})}


def _conversation_answer(project, question: str, can: tuple[str, ...] = (), thread: str = "",
                         whole: bool = False):
    from beeverforge.techlead import conversation

    return conversation.answer(project, question, can=can, thread=thread, whole=whole)


@activity.defn
async def product_role_ask(inp: ProductAskInput) -> dict:
    """COMPATIBILITY SHIM for a `ProductAskWorkflow` already in flight — remove after one release.

    `product_ask` is gone (#266 slice 2): the panel's question and the conversation are one row,
    `product_say`, answered by the one turn engine. But a workflow that scheduled THIS activity
    before a deploy replays against the new worker, and an activity type the worker no longer
    registers would leave that workflow retrying its task until somebody terminated it — with the
    old panel process still awaiting its answer. So the type stays registered and answers the only
    honest thing it can without being a second conversation: ask again. It runs no model and
    records nothing; the engine is the one path that does."""
    del inp  # what was asked is asked again, through the one row
    return {"ok": False,
            "error": "the product role's conversation moved while this was being answered — "
                     "nothing was recorded; please ask again.",
            "answer": {"ok": False, "error": "asked during an upgrade"}}


@activity.defn
async def techlead_writes_cards(inp: TechLeadCardsInput) -> list[dict]:
    """What the product role handed to the Tech Lead (a fault, a small change, a card to correct),
    written by the Tech Lead's own turn ON THE WORKER, and told to the conversation that asked.

    NEVER TWICE: a hand-over that ended and was told is marked on the shelf, and the same one run
    again (a retry of the message that asked for it) does nothing. Cut by a worker that went away,
    the turn is run again by its workflow and finds what it wrote (`techlead_orders.py`)."""
    from beeverforge.product.language import of_the_conversation, speaking_in
    from beeverforge.product.stop import TurnStop, holding
    from beeverforge.roles import handing, outbox, prepared, techlead_orders

    project = ProjectRegistry().get(inp.project)
    order = {**inp.order, "id": inp.order.get("id") or handing.order_id()}
    if (outbox.get(project, order["id"]) or {}).get("state") in (outbox.ENDED, outbox.LET_GO):
        await _the_next_change_of_it(project, order)
        return []       # done and told, or taken back before the writing began
    spoken = inp.language
    if not spoken and inp.conversation:
        spoken = await asyncio.to_thread(of_the_conversation, project, inp.conversation)
    project = speaking_in(project, spoken)
    halt, run = TurnStop(), activity.info().workflow_run_id if activity.in_activity() else ""

    def _write(_abandoned=None):
        with holding(halt):
            return techlead_orders.cards_of(project, order, run=run)

    results = (await _turning(_write, f"the Tech Lead writes the work of {order['id']} of "
                                      f"{inp.project}", halt=halt)
               if activity.in_activity() else await asyncio.to_thread(_write))
    queued = prepared.Queued()
    if order.get("build") and not outbox.stopped(project, order["id"]):
        queued = await asyncio.to_thread(
            prepared.queue, project, results, user=inp.actor,
            language=spoken or getattr(project, "language", None),
            key=f"handed-{order['id']}", number=int(order.get("requirement") or 0))
    if outbox.stopped(project, order["id"]):
        # TAKEN BACK WHILE IT WAS WRITTEN: what this turn had written already comes out, and
        # nobody is told that it is ready. NEVER THE CARD IT WAS ABOUT: that one was there before
        await asyncio.to_thread(prepared.take_back, project, [
            ref for ref in prepared._fresh(results) if ref != str(order.get("card") or "")],
                                by=inp.actor, why="they took it back")
        await asyncio.to_thread(prepared.forget_rows, project, f"handed-{order['id']}")
        await _the_next_change_of_it(project, order)
        return [_breakdown_row(r) for r in results or []]
    await _tell_the_hand_over(project, inp, order, results, queued, spoken)
    await asyncio.to_thread(outbox.move, project, order["id"], outbox.ENDED, why="told")
    await asyncio.to_thread(prepared.forget_rows, project, f"handed-{order['id']}")
    await _the_next_change_of_it(project, order)
    return [_breakdown_row(r) for r in results or []]


async def _the_next_change_of_it(project, order: dict) -> None:
    """The change of the same requirement that waited for this one is written now, and reads what
    this one filed (`breaking.release_waiting`)."""
    from beeverforge.product import breaking

    if number := int(order.get("requirement") or 0):
        await asyncio.to_thread(breaking.release_waiting, project, number, False,
                                str(order["id"]))


async def _tell_the_hand_over(project, inp: TechLeadCardsInput, order: dict, results, queued,
                              spoken: str) -> None:
    """The product role says the work is ready, in business words (`prepared.py`); the platform's
    own sentence when it cannot in time. NEVER RAISES: the cards are on the board."""
    if not inp.conversation:
        return
    from beeverforge.product import card_changes, existing_cards
    from beeverforge.product.door import announce
    from beeverforge.roles import news, prepared

    def _compose() -> str:
        def told(text: str, what: str) -> str:
            return prepared.as_a_fact(project, conversation=inp.conversation,
                                      event_id=f"handed-{order['id']}-{what}", text=text,
                                      language=spoken)

        if queued.gone:
            return told(prepared.no_longer_stands(
                project, int(order.get("requirement") or 0), queued.gone, title="",
                taken=queued.taken, language=spoken or None), "gone")
        receipts = existing_cards.receipts_fact(results, project, 0 if order.get("card") else int(
            order.get("requirement") or 0))
        if not prepared.steps_of(results) and not prepared.questions_of(results):
            if receipts:        # THE EXISTING CARDS' RECEIPTS (person.md V1)
                return told("The Tech Lead acted on the cards the requirement has already."
                            + receipts, "receipts")
            if prepared.reasons_of(results):
                # AN ANSWER, NOT A FAILURE: the Tech Lead looked, and wrote no card, and said why:
                # a fact for the product role, which tells it or is silent
                return told(prepared.reasons_fact(results), "reasons")
            return prepared.failed_sentence(project, title="", language=spoken or None,
                                            who_has_it=False, handed=True)
        goes_on = bool(prepared.in_the_queue(project, results)) and not queued.refs
        its = existing_cards.it_is_about(project, order)
        facts = prepared.facts_of(project, title="", about=str(order["said"])[:400],
                                  results=results, queued=queued, build=bool(order.get("build")),
                                  language=spoken, goes_on=goes_on, handed=True,
                                  its=its)
        facts.needs += receipts
        if facts.questions:
            facts.needs += card_changes.lately(project, its)
        # THE PRODUCT ROLE TELLS IT, or nothing is said: never the platform's sentence in its place
        return news.write(project, conversation=inp.conversation,
                          event_id=f"handed-{order['id']}", facts=facts)

    try:
        text = await asyncio.to_thread(_compose)
        if text.strip():        # THE ROLE SAID NOTHING: the platform says nothing in its place
            await announce(project, id=f"handed-{inp.project}-{order['id']}",
                           conversation=inp.conversation, text=text, room=inp.room)
    except Exception:  # noqa: BLE001 — the cards are on the board; the telling is what failed
        activity.logger.exception("BEEVERFORGE_TECHLEAD_CARDS_UNTOLD project=%s conversation=%s",
                                  inp.project, inp.conversation)


@activity.defn
async def techlead_cards_did_not_finish(inp: TechLeadCardsInput) -> bool:
    """The conversation that handed work to the Tech Lead, told that it did not finish: what stays,
    and that the tech lead looks at why when it does. NEVER RAISES."""
    from beeverforge.product.door import announce
    from beeverforge.roles import handing, outbox, prepared

    project = ProjectRegistry().get(inp.project)
    order_id = inp.order.get("id") or handing.order_id()
    if outbox.stopped(project, order_id):
        return True         # THEY TOOK IT BACK: it ended on their word, and nothing says it failed
    # A HAND-OVER THAT FAILED IS ONE THAT FAILED: it goes, and asking again makes a new one
    await asyncio.to_thread(outbox.let_go, project, order_id, "the Tech Lead's writing failed")
    await _the_next_change_of_it(project, {**inp.order, "id": order_id})
    told = await asyncio.to_thread(
        prepared.tell_the_tech_lead, project,
        # WHAT IS NEEDED TO ACT, never a private conversation's words: the card or requirement
        what="work the product role handed to the Tech Lead did not finish: " + (
            f"about card {ref_label(inp.order['card'])}" if inp.order.get("card") else
            f"about REQ-{int(inp.order['requirement']):04d}" if inp.order.get("requirement")
            else "a change with no card or requirement yet; the conversation is named below"),
        conversation=inp.conversation, language=inp.language or None, who=inp.actor)
    if inp.conversation:
        try:
            await announce(
                project, id=f"handed-failed-{inp.project}-{order_id}",
                conversation=inp.conversation, room=inp.room,
                text=prepared.failed_sentence(project, title="", language=inp.language or None,
                                              who_has_it=told, handed=True))
        except Exception:  # noqa: BLE001 — the log holds it; the person is told next time
            activity.logger.exception("BEEVERFORGE_TECHLEAD_CARDS_UNTOLD project=%s", inp.project)
    return True


@activity.defn
async def product_role_break_down(inp: ProductBreakdownInput) -> list[dict]:
    """Turn an accepted requirement into units of work — on the worker, where the agent runs.

    ONE RESULT PER CARD, carried whole. `break_down` answers a LIST of `WriteResult`, and the
    difference between "filed three" and "filed two, and the third already existed" is the whole
    content of the sentence a client reads afterwards — a boolean here would throw it away."""
    from beeverforge.product.stop import TurnStop, holding
    from beeverforge.roles import breakdown, prepared

    project, inp = await _spoken_where_it_was_asked(ProjectRegistry().get(inp.project), inp)
    # THE ROLE'S SESSION WRITES THE CARDS (ADR-0061), whichever door asked: here, so that everything
    # before and after it is the same. Its harness ends with this activity, and the round run again
    # after a lost worker finds what it had done by its run
    halt = TurnStop()
    run = activity.info().workflow_run_id if activity.in_activity() else ""

    # HEARTBEATING, like a turn (review of #390): the breakdown now judges each card it files —
    # minutes of model calls — and a worker that dies mid-breakdown must be noticed at the
    # heartbeat, not at the activity's ceiling
    def _break(_abandoned=None):
        with holding(halt):
            return breakdown.cards_of(
                project, inp.number, actor=inp.actor, asked_for=inp.asked_for,
                conversation=inp.conversation, requester=inp.requester, run=run,
                handed=inp.for_the_tech_lead)

    # A BREAKDOWN THAT FAILS IS TOLD BY THE WORKFLOW (`product_breakdown_did_not_finish`), for
    # whatever ended it — this line is never reached by a worker that died
    results = (await _turning(_break, f"breaking REQ-{inp.number} of {inp.project} into cards",
                              halt=halt)
               if activity.in_activity() else await asyncio.to_thread(_break))
    queued = None
    from beeverforge.roles import outbox

    if outbox.stopped(project, outbox.breakdown_id(project, inp.number)):
        # TAKEN BACK BY THE PERSON: it ends quietly, nothing is queued, nobody is told it failed,
        # and what this turn had written already comes out
        await asyncio.to_thread(prepared.take_back, project, prepared._fresh(results),
                                by=inp.actor, why="they took it back")
        return [_breakdown_row(r) for r in (results or [])]
    if inp.build:
        # THE YES THAT AGREED THE REQUIREMENT SAID IT IS BUILT TOO: what this breakdown wrote new
        # goes in the queue, and nothing else (`prepared.queue`)
        queued = await asyncio.to_thread(
            prepared.queue, project, results, user=inp.actor,
            language=inp.language or getattr(project, "language", None),
            key=f"{inp.number}-{run}" if run else "", number=int(inp.number))
    await _tell_the_breakdown(project, inp, results, queued=queued)
    await _keep_what_was_not_filed(project, inp, results)
    if run:
        await asyncio.to_thread(prepared.forget_rows, project, f"{inp.number}-{run}")
        from beeverforge.roles import outbox

        await asyncio.to_thread(outbox.move, project, outbox.breakdown_id(project, inp.number),
                                outbox.ENDED, why="told")
        # A HAND-OVER KEPT BEHIND THIS BREAKDOWN (person.md P3, `breaking.wait_behind`) is written
        # now, through its own door: it reads what was just filed and changes it, never twice.
        from beeverforge.product import breaking

        await asyncio.to_thread(breaking.release_waiting, project, int(inp.number), True)
    return [_breakdown_row(r) for r in (results or [])]


#: A breakdown front's own fields (#487), carried so the panel says the conversation's summary.
_FRONT_FIELDS = ("front", "because", "waiting_on", "question", "proposed", "part",
                 "criterion", "left_out")


def _breakdown_row(r) -> dict:
    """One breakdown result as the panel receives it.

    THE REFUSAL TRAVELS (#908): a field this dict does not name never reaches the panel, and there
    a front the module declined on purpose read as a failure — `""` is "nobody decided". SO DO THE
    FRONT'S FIELDS (review of PR #867): without them `confirm.breakdown_outcome` fell back to the
    old per-front sentences on the panel while the conversation said one summary (#487)."""
    return {"ok": bool(getattr(r, "ok", False)), "detail": str(getattr(r, "detail", "") or ""),
            "ref": str(getattr(r, "ref", "") or ""), "url": str(getattr(r, "url", "") or ""),
            "existed": bool(getattr(r, "existed", False)),
            # THE CRITERIA A PERSON VERIFIES (#1085): without them the panel could not say that a
            # card it was just told of waits for its requester
            "manual_verify": [str(c) for c in getattr(r, "manual_verify", None) or []],
            "nothing_to_build": bool(getattr(r, "nothing_to_build", False)),
            "refusal": str(getattr(r, "refusal", "") or ""),
            "waits_for_code": bool(getattr(r, "waits_for_code", False)),
            # A FRONT ROUTED TO THE REQUIREMENTS HAS NO REF AND IS NOT A CARD: without this key the
            # panel rebuilt it as an ok row with no ref and counted it among the tasks ("became 4
            # tasks: #26, #27, #28")
            "routed": dict(r.routed) if getattr(r, "routed", None) else None,
            **{name: str(getattr(r, name, "") or "") for name in _FRONT_FIELDS},
            "waiting_at": int(getattr(r, "waiting_at", 0) or 0),
            # A CARD ONLY ITS WRITER CAN MEND: the workflow runs the next round on `retry`, and
            # the panel says the notice the operators were told under
            "retry": bool(getattr(r, "retry", False)),
            "notice": str(getattr(r, "notice", "") or ""),
            "unreached": bool(getattr(r, "unreached", False))}


async def _keep_what_was_not_filed(project, inp: ProductBreakdownInput, results) -> None:
    """The fronts this breakdown did not file, kept where the requirement is shown (#564) — over
    what the requirement's last breakdown left out. NEVER RAISES: the cards are on the board
    whether or not the ledger took it, and the log says it did not."""
    from beeverforge.product import unfiled

    try:
        await asyncio.to_thread(unfiled.record, project, inp.number, results)
    except Exception:  # noqa: BLE001 — the cards stand; only the record of what is missing failed
        activity.logger.exception("BEEVERFORGE_PRODUCT_UNFILED_NOT_KEPT project=%s req=%s",
                                  inp.project, inp.number)


@activity.defn
async def product_breakdown_did_not_finish(inp: ProductBreakdownInput) -> bool:
    """The conversation that started a breakdown, told that it did not finish (#563, review of
    #616). The breakdown's own activity tells it what it filed; but one that raised, a worker that
    died, or a breakdown past its ceiling or its heartbeat never reaches that line, and on one
    attempt the workflow just failed — the conversation heard "started" and then nothing. The
    workflow runs this whenever the breakdown's activity failed, for whatever reason."""
    from beeverforge.roles import outbox, prepared

    project, inp = await _spoken_where_it_was_asked(ProjectRegistry().get(inp.project), inp)
    # SAID AS FAILED IS FAILED: the row goes, and nothing starts it again but the person; one they
    # took back ended on their word, and is not a failure
    row_id = outbox.breakdown_id(project, inp.number)
    if outbox.stopped(project, row_id):
        return True
    await asyncio.to_thread(outbox.let_go, project, row_id, "the work did not finish")
    # THE TECH LEAD, WHO WRITES THE CARDS, IS TOLD, with or without a conversation to tell
    lead = await asyncio.to_thread(
        prepared.tell_the_tech_lead, project, what=(
            f"the work of REQ-{int(inp.number):04d} did not finish: the Tech Lead's session "
            f"ended before it was done, or could not be started"),
        conversation=inp.conversation, language=inp.language or None, who=inp.actor)
    await _tell_the_breakdown(project, inp, None, lead_told=lead)
    return True


async def _spoken_where_it_was_asked(project, inp: ProductBreakdownInput):
    """`(project, inp)` as this breakdown speaks: the language its starter named, the
    conversation's when it named none, the project's when nobody asked in one.

    HELD LIKE A TURN (`product.language.speaking_in`, 2026-12-13). Each card's reason is composed
    by the module and framed by the telling. The telling spoke the conversation's language and the
    module the project's, so the person read "Não registei: …, porque I could not write it…". What
    the breakdown WRITES stays in the project's language (`language.recorded`)."""
    from beeverforge.product.language import of_the_conversation, speaking_in

    spoken = inp.language or (await asyncio.to_thread(of_the_conversation, project,
                                                      inp.conversation)
                              if inp.conversation else "")
    return speaking_in(project, spoken), inp.model_copy(update={"language": spoken or ""})


async def _tell_the_breakdown(project, inp: ProductBreakdownInput, results, *, queued=None,
                              lead_told: bool | None = None) -> None:
    """What a breakdown filed, said in the conversation that started it (#563 slice 18b, ADR-0051
    D18 item 3) — the sentence the turn used to answer with, now that the turn only starts it.
    `results` None is a breakdown that raised. NEVER RAISES: the cards are on the board whether or
    not the telling worked, and the door logs a telling it refused."""
    if not inp.conversation:
        return
    from beeverforge.product.door import announce

    try:
        # THE PRODUCT ROLE SAYS THE WORK IS READY, in business words, and not a list of cards
        text = await asyncio.to_thread(_the_work_is_told, project, inp, results, queued, lead_told)
        if not text.strip():
            return
        # THE HAPPENING'S ID, so a retried telling is one item the conversation drops — and EACH
        # ROUND'S OWN: the rounds of one breakdown share their run, and a second round's telling
        # under the first's id would be dropped as its repeat. The last round keeps the id a
        # breakdown of one round always had
        run = activity.info().workflow_run_id if activity.in_activity() else ""
        again = (f"-left{inp.rounds_left}" if inp.rounds_left else "") + (
            f"-more{inp.gone_on}" if inp.gone_on else "")
        await announce(project, id=f"breakdown-{inp.project}-{inp.number}" + (f"-{run}" if run
                                                                            else "") + again,
                       conversation=inp.conversation, text=text, room=inp.room)
    except Exception:  # noqa: BLE001 — the cards stand; only the telling failed, and says so
        activity.logger.exception("BEEVERFORGE_PRODUCT_BREAKDOWN_UNTOLD project=%s req=%s "
                                  "conversation=%s", inp.project, inp.number, inp.conversation)


def _the_work_is_told(project, inp: ProductBreakdownInput, results, queued,
                      lead_told) -> str:
    """What a person is told when the Tech Lead's work on their requirement ends (`prepared.py`):
    the product role's one message when there is work to say, the platform's own sentence when the
    role cannot write it in time, and nothing when no card came of it. When it did not finish: what
    stays, and who has it."""
    from beeverforge.product import breaking, card_changes, existing_cards
    from beeverforge.product.module import ProductModule
    from beeverforge.roles import news, prepared

    lang = inp.language or getattr(project, "language", None)
    found = ProductModule(project, via="api").context()
    one = found.corpus.by_number(int(inp.number)) if found.available else None
    title = str(getattr(one, "title", "") or f"REQ-{int(inp.number):04d}")
    if results is None:
        return prepared.failed_sentence(project, title=title, language=lang,
                                        who_has_it=bool(lead_told))
    if not prepared.steps_of(results) and not prepared.questions_of(results):
        if not prepared.did_not_finish(results):
            # NOTHING CAME OF IT, AND THE PLATFORM SAYS NOTHING (record 0068): "nothing to build"
            # is what they asked for, and a wait or a refusal is the product role's to tell when
            # it changes something for them
            return ""
        told = prepared.tell_the_tech_lead(
            project, what=f"the work of {title} (REQ-{int(inp.number):04d}) was not written: "
                          f"the Tech Lead's turn ended with no card and no reason",
            conversation=inp.conversation, language=lang, who=inp.actor)
        return prepared.failed_sentence(project, title=title, language=lang, who_has_it=told)
    queued = queued or prepared.Queued()
    if queued.gone:     # READ AGAIN BEFORE THE QUEUE: nothing was queued; the role says why or not
        return prepared.as_a_fact(
            project, conversation=inp.conversation, event_id=f"gone-{inp.project}-{inp.number}",
            text=prepared.no_longer_stands(project, inp.number, queued.gone, title=title,
                                           taken=queued.taken, language=lang),
            language=lang)
    its = existing_cards.it_is_about(project, {"requirement": inp.number})
    facts = prepared.facts_of(project, title=title, results=results, queued=queued,
                              build=inp.build, language=str(lang or ""),
                              goes_on=bool(prepared.in_the_queue(project, results))
                              and not queued.refs,
                              its=its)
    if facts.questions:
        facts.needs += card_changes.lately(project, its)
    # A CHANGE STILL HELD BEHIND THIS VERY BREAKDOWN (person.md U2, `breaking.wait_behind`) has no
    # card of its own yet — named here, from the engine's own record, never left for the role to
    # read as "not yet handed over" and ask about again
    if one is not None and one.is_live:
        facts.needs += breaking.held_note(project, int(inp.number))
    run = activity.info().workflow_run_id if activity.in_activity() else ""
    event = (f"prepared-{inp.project}-{inp.number}" + (f"-{run}" if run else "")
             + (f"-left{inp.rounds_left}" if inp.rounds_left else "")
             + (f"-more{inp.gone_on}" if inp.gone_on else ""))
    # THE PRODUCT ROLE TELLS IT, or nothing is said: never the platform's sentence in its place
    return news.write(project, conversation=inp.conversation, event_id=event, facts=facts)


@activity.defn
async def product_role_answer(inp: ProductAnswerInput) -> dict:
    """Resolve a staged proposal by token — on the worker, where the agent runs.

    THE OUTCOME TRAVELS BESIDE THE SENTENCE, never inferred from it. `answer_staged` names eight
    (`done`, `rejected`, `unauthorized`, `gone`, `replaced`, `expired`, `refused`, `failed`) and
    the caller maps them onto a refusal code; telling them apart by comparing Portuguese prose is
    how a refusal gets recorded as a decision — the reason the gate started returning a pair at
    all (C-33). A `refused` write carries the module's word in `refusal` (#187), so the row answers
    that word's code rather than a guess."""
    project = ProjectRegistry().get(inp.project)

    def _run():
        from beeverforge.product.confirm import answer_staged
        from beeverforge.product.module import ProductModule

        # BUILT HERE, WITH THE CALLER'S `via` — AND THE GATE IS TOLD TOO. The gate builds its own
        # module when handed none, and that default said a chat vendor's name (`api` since #266
        # slice 6); but the module's `via` covers
        # only the module's writes, and the gate's own `may_act` kept its default, so a panel
        # approval was stamped as a Slack one in the only record that says who authorised a
        # change to a client's requirements, by the very call that had built the module right.
        via = inp.via or "api"
        return answer_staged(project, token=inp.token, approved=inp.approved, user=inp.actor,
                             module=ProductModule(project, via=via), via=via,
                             message_id=inp.message_id)

    code, sentence = await asyncio.to_thread(_run)
    from beeverforge.memory.transcript import filed_rows, performed_rows

    # WHAT THE YES FILED (K3) AND PERFORMED, card by card (the review of the fix of 2026-12-12),
    # beside the sentence, for the page that clicked it
    return {"outcome": str(code or ""), "message": str(sentence or ""),
            "refusal": str(getattr(sentence, "refusal", "") or ""),
            "filed": filed_rows(getattr(sentence, "filed", None)),
            "performed": performed_rows(getattr(sentence, "performed", None))}


@activity.defn
async def product_role_queue(inp: ProductQueueInput) -> dict:
    """Propose what should start next — on the worker, where the agent runs.

    THE READINESS AND THE ORDERING TRAVEL SEPARATELY, because they are different kinds of claim:
    the first is arithmetic over the board and is true whatever the model said, the second is the
    judgement. Collapsing them would lose the answer the role most needs to be able to give —
    *"nothing is ready; these eleven need acceptance criteria first"* — and turn it into a
    confident list it invented."""
    project = ProjectRegistry().get(inp.project)
    state, proposal, error = await asyncio.to_thread(_product_queue_proposal, project, inp.limit)

    def _dump(x):
        return x.model_dump(mode="json") if hasattr(x, "model_dump") else x

    return {"error": str(error or ""),
            "readiness": _dump(state) if state is not None else None,
            "proposal": _dump(proposal) if proposal is not None else None}


#: The two card verbs this activity may run. A registry rather than a free string, for the reason
#: every other registry here exists: an unknown verb must be refused by name, not silently do
#: nothing while the caller reports success.
_CARD_VERBS = ("refine", "align")


@activity.defn
async def product_role_card(inp: ProductCardInput) -> dict:
    """`refine` or `align` one card — on the worker, where the agent runs.

    The dict carries the module's `refusal` word (#908): the panel rebuilds the result from these
    keys alone, and without it a card the module declined on purpose ("not yours") answered 500."""
    from beeverforge.product.authoring import NOT_VALID

    if inp.verb not in _CARD_VERBS:
        return {"ok": False, "detail": f"unknown card verb {inp.verb!r} — this deployment does: "
                                       f"{', '.join(_CARD_VERBS)}", "ref": "", "url": "",
                "existed": False, "refusal": NOT_VALID}
    project = ProjectRegistry().get(inp.project)
    result = await asyncio.to_thread(_product_card_write, project, inp)
    return {"ok": bool(getattr(result, "ok", False)),
            "detail": str(getattr(result, "detail", "") or ""),
            "ref": str(getattr(result, "ref", "") or ""),
            "url": str(getattr(result, "url", "") or ""),
            "existed": bool(getattr(result, "existed", False)),
            "refusal": str(getattr(result, "refusal", "") or "")}


def _product_card_write(project, inp: ProductCardInput):
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    # RELEASED, LIKE A TURN'S (#369): each of these composes a view of the product under the
    # repository cache, and a module nobody releases leaves it there until the sweep — two hours
    # of views on the worker's perennial disk, one per call.
    module = ProductModule(project, via="api")
    try:
        if inp.verb == "refine":
            return module.refine(inp.number, actor=inp.actor)
        return module.align_card(inp.number, requirement=inp.requirement, actor=inp.actor)
    finally:
        engine.release(module)


@activity.defn
async def product_role_baseline(inp: ProductBaselineInput) -> dict:
    """The brownfield first pass — on the worker, where the agent runs and the docs repo is.

    THE SENTENCE IS COMPOSED HERE for the same reason its neighbour's is: `voice.baseline_done`
    runs the failure detail through `client_safe_detail` and DELIBERATELY DROPS THE PULL REQUEST
    URL, and a caller that rebuilt the sentence from the raw fields would quietly undo both.

    NO AUTHORISATION HERE. The row asked before dispatching — `baseline` is on the documented list
    of verbs that write without checking, so a second check in this activity would either be
    decoration or a second place for the answer to differ."""
    project = ProjectRegistry().get(inp.project)

    def _run():
        from beeverforge.product.module import ProductModule
        from beeverforge.product.voice import baseline_done

        module = ProductModule(project, via=inp.via or "api")
        cfg = getattr(project, "product", None)
        lang = getattr(project, "language", None)
        name = getattr(cfg, "agent_name", "") or ""
        try:
            result = module.baseline(areas=inp.areas)
        except Exception as exc:  # noqa: BLE001 — a crash here must still reach the person
            activity.logger.exception("the baseline pass crashed for %s", inp.project)
            return {"ok": False, "existed": False, "url": "", "ref": "",
                    "text": baseline_done(ok=False, detail=str(exc)[:200], language=lang,
                                          agent_name=name)}
        return {"ok": bool(result.ok), "existed": bool(result.existed),
                "url": str(result.url or ""), "ref": str(result.ref or ""),
                "text": baseline_done(ok=result.ok, url=result.url, detail=result.detail,
                                      existed=result.existed,
                                      refused=bool(getattr(result, "refusal", "")),
                                      language=lang, agent_name=name)}

    return await asyncio.to_thread(_run)


@activity.defn
async def product_role_needs_action(inp: ProductNeedsActionInput) -> dict:
    """What is parked and whose problem it is — on the worker, where the agent runs.

    THE SENTENCE IS COMPOSED HERE, not by the row, and that is not an accident of convenience:
    `voice.needs_action_report` reads `review.mine()` and `review.handed_back()`, and a `Review`
    that crossed the workflow boundary as JSON has values and no methods. Sending the text back
    keeps ONE composer; rebuilding the object on the far side would be a second one, drifting from
    the first the day somebody changes what counts as `mine`.

    IT WRITES NOTHING — `review_needs_action` hardcodes `may_act=False` at both of its return
    sites, so every decision is an observation. What it spends is model calls, one per parked
    ticket, which is why it is here rather than in the caller's process."""
    project = ProjectRegistry().get(inp.project)

    def _run():
        from beeverforge.product import engine
        from beeverforge.product.module import ProductModule
        from beeverforge.product.voice import needs_action_report

        module = ProductModule(project, via=inp.via or "api")
        try:
            review, error = module.review_needs_action(limit=inp.limit)
        finally:
            engine.release(module)     # the review's view of the product goes with it (#369)
        if review is None:
            return None, "", str(error or "")
        cfg = getattr(project, "product", None)
        text = needs_action_report(review, language=getattr(project, "language", None),
                                   agent_name=getattr(cfg, "agent_name", "") or "")
        return review, text, ""

    review, text, error = await asyncio.to_thread(_run)
    if review is None:
        # THE DIAGNOSIS STAYS ON THIS SIDE. It is loader/board prose written for an operator —
        # English, with the client's own repo slug in it — and the caller turns this into a
        # sentence saying the problem is ours.
        activity.logger.warning("[%s] needs-action could not read the board: %s",
                                inp.project, error[:400])
        return {"ok": False, "error": error, "text": "", "decisions": []}

    return {
        "ok": True, "error": "", "text": text,
        "mine": len(review.mine()), "theirs": len(review.handed_back()),
        "decisions": [{"ticket": getattr(d.verdict, "ticket", None),
                       "cause": str(getattr(d.verdict, "cause", "") or ""),
                       "acted": bool(getattr(d, "acted", False))}
                      for d in (getattr(review, "decisions", None) or ())],
    }


@activity.defn
async def product_role_say(inp: ProductSayInput) -> dict:
    """COMPATIBILITY SHIM for a `ProductSayWorkflow` already in flight — remove after one release.

    The row no longer starts a workflow per message (#266 slice 3): every message goes through the
    door onto its conversation's workflow, which takes one turn at a time (`conversation_turn`).
    But a `ProductSayWorkflow` that scheduled THIS activity before a deploy replays against the new
    worker, and an activity type the worker no longer registers would leave it retrying its task
    until somebody terminated it. So the type stays registered and answers the only honest thing it
    can without being a second way into the conversation: ask again. It runs no turn and records
    nothing — `product_role_ask` did the same one slice earlier."""
    del inp  # what was said is said again, through the door
    return {"ok": False,
            "error": "the product role's conversation moved while this was being answered — "
                     "nothing was recorded; please ask again.",
            "replies": []}


# ── the conversation's turns (#266 slice 3, ADR-0051 D3–D6) ─────────────────────────────────────

#: How often a running turn tells the engine it is alive. `conversation.HEARTBEAT` is how long the
#: engine waits without hearing it before handing the turn to another worker.
_TURN_PULSE = 5.0

#: How long ONE stage signal may take before the turn stops telling (review of #398). A status
#: signal is milliseconds on a healthy engine; one that takes longer than this is an engine the
#: status is not worth waiting on. It bounds the tell only — the heartbeat never waits for a tell
#: at all (`_turning`), so this can be any size without touching the turn's liveness.
_TELL_WITHIN = 10.0

#: How often a running turn asks its conversation whether a person ended it (#1016). A Stop is
#: heard within this, not at the next heartbeat — which the SDK sends no more than once in
#: four-fifths of the heartbeat timeout.
_STOP_POLL = 0.5

#: A QUESTION THAT FAILS IS ASKED AGAIN, later each time: the wait doubles from `_STOP_POLL` up to
#: this many seconds, and one answer brings it back to `_STOP_POLL`.
_STOP_BACKOFF_MAX = 8.0

#: How many failures IN A ROW end the asking for the turn. Twelve of them, with the doubling wait
#: and a five-second question, are one to two minutes of an engine that does not answer.
_STOP_GIVE_UP = 12


def _stop_pause(unanswered: int) -> float:
    """How long after one question the next is put, `unanswered` failures in a row behind it."""
    return min(_STOP_POLL * 2 ** unanswered, _STOP_BACKOFF_MAX)


class _Stages:
    """WHAT THE TURN'S THREAD SAYS IT IS DOING, handed across to the activity's event loop (#395).

    `say` is the turn's progress sink (`engine.turn(..., progress=)`), called on the turn's thread;
    it composes the stage in the person's language (`voice.stage_text`) and hands it to the loop,
    which is the only place a signal can be sent from. Only the LATEST stage is kept: two stages
    said between two looks are one change, and the conversation is told the one that is true now.
    """

    def __init__(self, loop: asyncio.AbstractEventLoop, language: str | None) -> None:
        self._loop = loop
        self._language = language
        self.latest: tuple[str, str] | None = None
        self.told: tuple[str, str] | None = None
        #: THE TEXT THE TURN HAS WRITTEN SO FAR (#1030), told like a stage — the latest only, by
        #: the one tell in flight — with how many times it has changed, so the conversation can
        #: tell a late signal from a later one
        self.text: tuple[int, str] = (0, "")
        self.told_text: tuple[int, str] = (0, "")
        self.moved = asyncio.Event()

    def say(self, stage: str, counts: dict) -> None:
        from beeverforge.product.voice import stage_text

        step = (stage, stage_text(stage, language=self._language, **counts))
        self._loop.call_soon_threadsafe(self._arrive, step)

    def partial(self, text: str) -> None:
        """The turn's answer-in-progress (`product/streaming.py`'s sink), on the turn's thread."""
        self._loop.call_soon_threadsafe(self._write, text)

    def _arrive(self, step: tuple[str, str]) -> None:
        self.latest = step
        self.moved.set()

    def _write(self, text: str) -> None:
        self.text = (self.text[0] + 1, text)
        self.moved.set()


async def _tell_the_conversation(turn: str, stage: str, words: str, partial: str = "",
                                 n: int = 0) -> None:
    """The stage — and the text written so far (#1030) — signalled to the conversation workflow
    that is running this turn (#395): the run that scheduled it, so a stage never lands in a
    conversation that does not know the turn. With the client this worker already holds
    (`engine_client`)."""
    info = activity.info()
    handle = engine_client().get_workflow_handle(info.workflow_id, run_id=info.workflow_run_id)
    await handle.signal("progress", TurnProgress(turn=turn, stage=stage, words=words,
                                                 partial=partial, n=n))


async def _asks_whether_stopped(turn: str) -> bool:
    """Whether a person ended `turn` (#1016), as its conversation says — the question the loop
    that heartbeats asks every `_STOP_POLL` seconds."""
    from datetime import timedelta

    info = activity.info()
    handle = engine_client().get_workflow_handle(info.workflow_id, run_id=info.workflow_run_id)
    return bool(await handle.query("stop_asked", turn, rpc_timeout=timedelta(seconds=5)))


async def _turning(fn, detail: str, *, stages: _Stages | None = None, tell=None, halt=None,
                   asked=None):
    """Run a turn in a thread while heartbeating every few seconds — a worker that dies mid-turn is
    noticed in `conversation.HEARTBEAT`, not at the turn's fifteen-minute ceiling — and, when the
    activity is cancelled, tell the thread, so a turn still waiting for a slot gives up waiting.

    `_heartbeat_while` beats every thirty seconds, which is right for a four-hour pass and is the
    whole of a turn's bound here; this is its short-lived sibling.

    AND IT SAYS WHAT THE TURN IS DOING (#395). The turn used to be a black box from its receipt to
    its answer — minutes, on a live deployment, of a model chain with ~0 s between its calls — and
    the heartbeat said the same sentence throughout. Now each stage the turn reports (`stages`) is
    passed to `tell` the moment it changes — woken by it, not at the next pulse — and appended to
    the heartbeat detail, so the engine's own view of the activity says it too. A `tell` that
    fails is logged once and not tried again for this turn: a status is worth less than the
    answer it sits beside, and a turn is never failed, slowed or retried for one. THE TEXT THE TURN
    HAS WRITTEN (#1030) rides the same tell: the latest of it, with the stage, as keywords the
    tell takes only when there is text — a tell written before the text existed is called as it
    always was.

    THE HEARTBEAT NEVER WAITS FOR A TELL (review of #398). The first cut awaited `tell` in this
    same loop, before the heartbeat and with no timeout: its `except` covered a signal that FAILS,
    not one that is SLOW, so a signal that took eight seconds made the gap between two beats eight
    seconds — measured — and one that took thirty let `conversation.HEARTBEAT` pass, and the engine
    handed the turn to another worker, which RAN IT AGAIN (and, with #397, answered again and
    replaced the answer). A status call could re-run the turn it was describing. Now the loop
    beats FIRST and hands the tell to a task it never awaits; the only thing the loop awaits is
    `asyncio.wait(..., timeout=_TURN_PULSE)`, so the gap between two beats is bounded by
    `_TURN_PULSE` whatever the tell does — provably, not by a timeout that happens to be shorter
    than the heartbeat. At most ONE tell is in flight: a stage that moves while one is out is told
    when it lands (the loop is woken by it, and `latest != told` again). The tell itself is bounded
    by `_TELL_WITHIN`, and one that times out is a tell that failed — logged once, no more tells
    for this turn. A tell still out when the turn ends is cancelled: the answer supersedes it.

    AND IT HEARS A STOP (#1016). `halt` is the turn's stop (`product/stop.py`) and `asked` the
    question put to the conversation — whether a person ended this turn — which the loop puts every
    `_STOP_POLL` seconds, one in flight, never awaited by the beat for the same reason a tell is
    not. A yes requests the halt; the thread sees it at its next checkpoint, and the harness it
    was waiting on is already gone. A QUESTION THAT FAILS IS ASKED AGAIN (review of #1066): one
    query that timed out used to turn Stop off for the rest of the turn, while the person was told
    "stopping". The wait doubles after each failure in a row, up to `_STOP_BACKOFF_MAX`, and an
    answer resets it; only `_STOP_GIVE_UP` failures in a row end the asking, and the log says so
    with `BEEVERFORGE_STOP_NOT_HEARD`.

    AND IT ENDS A TURN THAT REACHED ITS TIME (`halt.ends_within`), the same way, with the turn
    saying that instead (`halt.out_of_time`).

    A CANCELLED ACTIVITY IS NOT A PERSON'S STOP. It ends the harness too (`halt.cancel`), and the
    turn then says nothing: only `halt.request`, which a yes from the conversation makes, has the
    turn say it was stopped."""
    import threading

    abandoned = threading.Event()
    work = asyncio.create_task(asyncio.to_thread(fn, abandoned))
    telling = stages is not None and tell is not None
    out: asyncio.Future | None = None   # the one tell in flight, never awaited by this loop
    asking = halt is not None and asked is not None
    ask: asyncio.Future | None = None   # the one question in flight, the same
    asked_at = float("-inf")
    unanswered = 0                      # the questions that failed since the last answer
    try:
        while not work.done():
            if out is not None and out.done():
                failed = out.exception() if not out.cancelled() else None
                out = None
                if failed is not None:  # a status must never cost the turn
                    telling = False
                    activity.logger.info("the turn's stage could not be told to its "
                                         "conversation (%s) — the turn goes on untold",
                                         (str(failed) or type(failed).__name__)[:200])
            if ask is not None and ask.done():
                said = None if ask.cancelled() else ask.exception()
                stopped = (not ask.cancelled() and said is None and ask.result() is True)
                ask = None
                if said is not None:
                    unanswered += 1
                    why = (str(said) or type(said).__name__)[:200]
                    if unanswered >= _STOP_GIVE_UP:
                        asking = False
                        activity.logger.warning(
                            "BEEVERFORGE_STOP_NOT_HEARD: the conversation could not be asked "
                            "whether the turn was stopped, %d times in a row (%s) — a Stop "
                            "pressed from now on is not heard, and the turn runs to its end",
                            unanswered, why)
                    elif unanswered == 1:
                        activity.logger.info("the conversation could not be asked whether the "
                                             "turn was stopped (%s) — it is asked again", why)
                else:
                    unanswered = 0
                    if stopped:
                        asking = False
                        await asyncio.to_thread(halt.request, "asked")
            if halt is not None and (halt.left() or 0) < 0 and not halt.is_set():
                activity.logger.error("BEEVERFORGE_PRODUCT_TURN_TOO_LONG %s reached its time and "
                                      "is ended; the person is told", detail)
                await asyncio.to_thread(halt.out_of_time)
            fresh = (telling and out is None and stages.latest is not None
                     and stages.latest != stages.told)
            written = telling and out is None and stages.text != stages.told_text
            if fresh:
                stages.told = stages.latest
            if written:
                stages.told_text = stages.text
            told = stages.told[1] if stages is not None and stages.told else ""
            activity.heartbeat(f"{detail} — {told}" if told else detail)
            if fresh or written:
                step = stages.told or ("", "")
                more = ({"partial": stages.told_text[1], "n": stages.told_text[0]}
                        if stages.told_text[0] else {})
                out = asyncio.ensure_future(asyncio.wait_for(tell(*step, **more),
                                                             timeout=_TELL_WITHIN))
            now = asyncio.get_running_loop().time()
            if asking and ask is None and now - asked_at >= _stop_pause(unanswered):
                asked_at = now
                ask = asyncio.ensure_future(asyncio.wait_for(asked(), timeout=_TELL_WITHIN))
            waiting = {work}
            moved = None
            if telling:
                stages.moved.clear()
                moved = asyncio.ensure_future(stages.moved.wait())
                waiting.add(moved)
            if out is not None:
                waiting.add(out)
            if ask is not None:
                waiting.add(ask)
            await asyncio.wait(waiting, timeout=min(_TURN_PULSE, _STOP_POLL) if asking
                               else _TURN_PULSE, return_when=asyncio.FIRST_COMPLETED)
            if moved is not None and not moved.done():
                moved.cancel()
        return work.result()
    finally:
        for flight in (out, ask):
            if flight is not None and not flight.done():
                flight.cancel()
            elif flight is not None and not flight.cancelled():
                flight.exception()   # one that failed as the turn ended: seen, not logged as unread
        if not work.done():
            abandoned.set()
            if halt is not None:
                # THE ACTIVITY WAS CANCELLED (a shutdown, a workflow that gave up): the harness the
                # thread is waiting on dies with it, rather than running on for nobody. NOBODY
                # PRESSED STOP, so this is `cancel` and the turn does not say "Stopped"
                halt.cancel("its activity was cancelled")
            work.cancel()


@activity.defn
async def conversation_turn(inp: TurnInput) -> dict:
    """One turn of a conversation, on the worker — the ONE turn engine, inside the ceiling.

    THE CEILING IS TAKEN HERE, before the engine is asked anything (`product/cap.py`, ADR-0051 D4):
    a slot of the turn's PRODUCT and one of the deployment, held for the turn and given back however
    it ends. A turn waiting for a slot is still a turn of its conversation — the conversation shows
    it busy, and past the bound it is handed off like any long turn.

    WHAT COMES BACK is the turn's replies without its receipts: the door acknowledged the message
    the moment it arrived, so a receipt said again beside the answer would say nothing new."""
    project = ProjectRegistry().get(inp.project)
    again = _again()
    # WHAT THE TURN IS DOING, told to its conversation while it works (#395) — in the language the
    # person wrote in, the project's when the door did not say
    stages = _Stages(asyncio.get_running_loop(),
                     inp.language or getattr(project, "language", None) or None)

    async def _tell(stage: str, words: str, partial: str = "", n: int = 0) -> None:
        if partial:     # the role's words; the stage is the platform's own (ADR-0070)
            from beeverforge.memory import sealed
            from beeverforge.product import engine_words

            try:
                partial = await asyncio.to_thread(sealed.seal, inp.product, inp.conversation,
                                                  partial, place=engine_words.PARTIAL,
                                                  make=not keyed)
            except sealed.Unopenable:       # deleted while the turn runs: its words go nowhere
                partial, n = "", 0
        await _tell_the_conversation(inp.id, stage, words, partial, n)

    async def _asked() -> bool:
        return await _asks_whether_stopped(inp.id)

    said = await asyncio.to_thread(_opened, inp)
    if said is None:
        return {"replies": []}
    keyed = await asyncio.to_thread(_keyed, inp)
    # THE TURN'S STOP (#1016): the one object the turn's thread, the harness it started and this
    # loop share. It is requested when the conversation says a person ended the turn, and
    # cancelled, which kills the same and says nothing, when this activity is cancelled.
    # AND IT HAS A TIME: the turn ends itself there, before the engine's own limit
    from beeverforge.product.stop import TURN_SECONDS, TurnStop

    halt = TurnStop()
    halt.ends_within(TURN_SECONDS)
    replies = await _turning(lambda abandoned: _conversation_turn(project, said,
                                                                  abandoned=abandoned,
                                                                  again=again,
                                                                  progress=stages.say,
                                                                  partial=stages.partial,
                                                                  halt=halt),
                             f"the product role's turn in {inp.conversation}",
                             stages=stages, tell=_tell, halt=halt, asked=_asked)
    return await asyncio.to_thread(_answered, inp, replies, keyed)


def _opened(inp: TurnInput) -> TurnInput | None:
    """The turn as the worker reads it: what was said and the files' names opened with the
    conversation's key (ADR-0070). None when the conversation was deleted while it waited."""
    from beeverforge.memory import sealed
    from beeverforge.product import engine_words

    opener = sealed.Opener(inp.product, inp.conversation)
    try:
        return inp.model_copy(update={
            "text": engine_words.open_text(opener, inp.text),
            "attachments": engine_words.open_attachments(opener, inp.attachments)})
    except sealed.Unopenable as exc:
        activity.logger.warning("BEEVERFORGE_PRODUCT_TURN_GONE conversation=%s — %s",
                                inp.conversation, exc)
        return None


def _keyed(inp: TurnInput) -> bool:
    """Whether the conversation has its key as its turn begins, made now for one that came in with
    nothing sealed. What the turn says is then sealed with that key or not at all: a conversation
    deleted while it is answered would otherwise be given a new one, and its answer kept."""
    from beeverforge.memory import sealed
    from beeverforge.product import engine_words

    # what came in sealed was just opened with the key, and one deleted since gets no other
    return engine_words.came_sealed(inp.text, inp.attachments) \
        or sealed.key_ready(inp.product, inp.conversation)


def _answered(inp: TurnInput, replies, keyed: bool) -> dict:
    """A turn's replies as they go back to the conversation: without receipts, their words sealed
    (ADR-0070). None when the conversation was deleted while it was answered."""
    from beeverforge.memory import sealed
    from beeverforge.product import engine_words

    dumped = [r.model_dump(mode="json") for r in replies if r.kind != "receipt"]
    try:
        return {"replies": engine_words.seal_replies(inp.product, inp.conversation, dumped,
                                                     make=not keyed)}
    except sealed.Unopenable as exc:
        activity.logger.warning("BEEVERFORGE_PRODUCT_TURN_GONE conversation=%s — %s",
                                inp.conversation, exc)
        return {"replies": []}


def _again() -> bool:
    """Whether this activity is running AGAIN — an attempt after one that did not finish (#394).
    Read on the activity's own task, where its context is; False outside an activity."""
    try:
        return activity.info().attempt > 1
    except RuntimeError:
        return False


def _said(inp) -> dict:
    """The message's arrival moment, as `Message.at` takes it (#394) — none for an input that
    carries none (admitted before it existed), and the message stamps the worker's clock."""
    return {"at": inp.at} if getattr(inp, "at", "") else {}


def _conversation_turn(project, inp: TurnInput, *, abandoned=None, again: bool = False,
                       progress=None, partial=None, halt=None):
    """The turn, as the engine's neutral `Message`, with the module it answers with.

    THE TRANSPORT TRAVELS TO THE GATE. `inp.via` is what the door was told (`panel`, `cli`, the
    chat adapter's own); it builds the module AND reaches every gate the turn meets, so the release
    behind a "funcionou o #12" records where the approver spoke from. An empty one — a caller that
    did not say — is the worker's own name for itself, `api`, and never the channel's.

    `inp.id` IS THE MESSAGE'S OWN ID — the last of the messages this turn answers — so every reply
    names what it answers, and the conversation marks each of `inp.ids` answered by it.

    Imported inside the call, like every other agent path here: `beeverforge.product.module` pulls
    in the corpus loader and the authoring stack, and a worker that cannot import them must still
    start and say so per-activity rather than fail at registration.

    `progress` is the sink the turn's stages are told to (#395, `_Stages.say`); None tells
    nobody. `partial` is the sink of the text the answer has so far (#1030, `_Stages.partial`),
    and `halt` the turn's stop (#1016, `product/stop.py`): a turn A PERSON stopped while it WAITS
    FOR ITS SLOT is answered as stopped — a raise would be retried, and a stop is not a failure.
    One whose activity was cancelled while it waits raises as it always did: nobody stopped it."""
    from beeverforge.product import cap, engine
    from beeverforge.product.engine import Message, turn
    from beeverforge.product.module import ProductModule

    via = inp.via or "api"
    name = getattr(project, "name", "") or ""
    message = Message(id=inp.id, project=name, conversation=inp.conversation,
                      room=inp.room, speaker=inp.speaker, text=inp.text,
                      in_reply_to=inp.in_reply_to, source=inp.source,
                      fingerprint=inp.fingerprint, via=via,
                      context=dict(inp.context),
                      attachments=tuple(dict(a) for a in inp.attachments),
                      **_said(inp))
    try:
        with cap.ceiling().hold(inp.product, abandoned=_Either(abandoned, halt)):
            return turn(project, message, module=ProductModule(project, via=via), again=again,
                        progress=progress, partial=partial, halt=halt)
    except cap.Abandoned:
        # `requested` is a PERSON's stop only: a wait given up because the activity was cancelled
        # is not answered as stopped
        if halt is None or not halt.requested:
            raise
        # A RETRIED TURN MAY HAVE WRITTEN IN THE ATTEMPT THAT DIED (#1016): stopped while it waits
        # for its slot, it does not say that nothing was recorded
        return engine.stopped_replies(project, message, again=again, arrived=False, wrote=again,
                                      late=halt.late)


class _Either:
    """Set when either of two events is — what a wait for a slot is given, so a turn that waits
    is released by its activity being abandoned AND by a person's stop."""

    def __init__(self, *events) -> None:
        self._events = [e for e in events if e is not None]

    def is_set(self) -> bool:
        return any(e.is_set() for e in self._events)


@activity.defn
async def techlead_session_turn(inp: TechLeadStopInput) -> str:
    """One stop told to a project's tech lead, where the tech lead is a session (#1294): what it
    wrote when it was done with it. Heartbeats like a conversation's turn, and ends the harness when
    it is cancelled."""
    from beeverforge.product.stop import TurnStop, TurnStopped, holding
    from beeverforge.roles import techlead_session
    from beeverforge.roles.wakes import Wake

    project = ProjectRegistry().get(inp.project)
    if not techlead_session.chosen(project):
        return ""           # switched off since it was started: the next look hands the stop back
    halt, again = TurnStop(), _again()

    def work(abandoned) -> str:
        del abandoned       # nothing waits for a slot here: the workflow is one per project
        try:
            with holding(halt):
                return techlead_session.wake(
                    project, Wake(key=inp.key, text=inp.text, card=inp.card), before=inp.before,
                    again=again)
        except TurnStopped:
            activity.logger.warning("BEEVERFORGE_TECHLEAD_TURN_ENDED project=%s stop=%s: the "
                                    "session was switched off while it worked", inp.project,
                                    inp.key)
            return ""

    said = ""
    await _the_job_hears(inp, LOOKING)
    try:
        said = await _turning(work, f"the tech lead on {inp.key}", halt=halt,
                              asked=_switched_off(inp.project))
        return said
    finally:
        # AN ANSWER GIVES IT ANOTHER HOUR, and a turn that ended with none does not: the job tells
        # a person when the hour runs out
        await _the_job_hears(inp, LOOKED if str(said or "").strip() else SILENT)


async def _the_job_hears(inp: TechLeadStopInput, word: str) -> None:
    """A word of the session's turn to the job whose stop it is about (`JobWorkflow.the_lead_says`),
    when a job is what stopped. Never raises: the job counts its own hour whatever it hears."""
    from beeverforge.roles.wakes import about_of
    from beeverforge.runtime.temporal import view

    if not (about := about_of(inp.key)):
        return
    try:
        await asyncio.wait_for(view.the_lead_says(
            engine_client(), inp.project, inp.card, word=word, about=about), timeout=30)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.info("the job on %s#%s did not hear that the tech lead is %s (%s)",
                             inp.project, inp.card, word, str(exc)[:160])


#: How often a running turn of a tech lead reads whether its project still runs one.
_SWITCH_LOOK = 10.0


def _switched_off(project_name: str):
    """The question a running turn is asked (`_turning`): whether the project's tech lead is no
    session any more. ITS HANDS STOP WHEN A PERSON SAYS SO, and not up to an hour later: the turn
    in hand would go on merging and pushing on a project that had switched it off."""
    looked = time.monotonic()

    async def asked() -> bool:
        from beeverforge.roles import techlead_session

        nonlocal looked
        if time.monotonic() - looked < _SWITCH_LOOK:
            return False
        looked = time.monotonic()
        return await asyncio.to_thread(
            lambda: not techlead_session.chosen(ProjectRegistry().get(project_name)))

    return asked


#: The projects whose tech lead is being looked at on a thread right now. A look that hangs is ended
#: for the engine by its limit (`techlead_session.LOOK_LIMIT`) but not on its thread: the next
#: round must not open a second one behind it, or an hour of a slow board is twenty threads.
_LOOKING: set[str] = set()


@activity.defn
async def tech_lead_projects() -> list[str]:
    """The enabled projects whose tech lead is a session: the ones a round looks at, each in an
    activity of its own (`TechLeadWakeWorkflow`); and those where it is one no more and left
    something to put right (`session_off`), whatever their pickup says."""
    from beeverforge.roles import session_off, techlead_session

    return [p.name for p in ProjectRegistry().list()
            if (p.enabled and techlead_session.chosen(p)) or session_off.owed(p)]


@activity.defn
async def wake_tech_lead(project_name: str) -> str:
    """One project's tech lead, looked at once: the stop it is told of now, if there is one
    (`techlead_session.next_stop`); the key of that stop, "" when there is none. What this reads
    is this project's own, and what hangs costs this project this round and nobody else
    (`TechLeadWakeWorkflow` gives each its own limit). Nothing here starts, moves or answers a
    card."""
    from temporalio.exceptions import WorkflowAlreadyStartedError

    from beeverforge.roles import session_off, techlead_session, what_stopped
    from beeverforge.roles.wakes import about_of
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal.techlead_session import (
        TechLeadSessionWorkflow,
        workflow_id,
    )

    if project_name in _LOOKING:
        activity.logger.warning("BEEVERFORGE_TECHLEAD_WAKE_STILL_LOOKING %s: the last look has "
                                "not ended, none is opened behind it", project_name)
        return ""
    project = ProjectRegistry().get(project_name)
    chosen = techlead_session.chosen(project)
    client = engine_client()
    _LOOKING.add(project_name)
    try:
        if not chosen:
            await asyncio.to_thread(session_off.hand_back, project)
            return ""
        if not project.enabled:
            # ITS PICKUP IS OFF, so its session looks at nothing: what it had first is its people's
            await asyncio.to_thread(session_off.paused, project)
            return ""
        found = await asyncio.to_thread(techlead_session.next_stop, project)
    except Exception as exc:  # noqa: BLE001 — one project's trouble is that project's
        activity.logger.warning("BEEVERFORGE_TECHLEAD_WAKE_FAILED %s (%s)", project_name,
                                str(exc)[:200])
        return ""
    finally:
        _LOOKING.discard(project_name)
    if found is None:
        return ""
    stop, before = found
    try:
        # THE FACTS WHOLE, read now that it is told: a job's failure, or what a run says of itself
        stop = (await asyncio.to_thread(what_stopped.with_the_run, project, stop) if stop.run else
                techlead_session.with_the_failure(
                    stop, await _the_failure_behind(client, project_name, stop.card)
                    if about_of(stop.key) else ""))
        await client.start_workflow(
            TechLeadSessionWorkflow.run,
            TechLeadStopInput(project=project_name, key=stop.key, text=stop.text,
                              card=stop.card, before=before),
            id=workflow_id(project_name), task_queue=TASK_QUEUE)
    except WorkflowAlreadyStartedError:
        return ""               # it is on a stop already: this one is told at a later round
    except Exception as exc:  # noqa: BLE001 — one project's trouble is that project's
        activity.logger.warning("BEEVERFORGE_TECHLEAD_WAKE_FAILED %s (%s)", project_name,
                                str(exc)[:200])
        return ""
    return stop.key


async def _the_failure_behind(client, project: str, card: str) -> str:
    """The whole text of the failure a card's job is parked on, asked of the job itself: the floor
    never carries it (`view._without_the_failure`). "" when there is none or it did not answer."""
    from datetime import timedelta

    from beeverforge.runtime.temporal.view import job_handle

    if not card:
        return ""
    try:
        park = await job_handle(client, project, card).query(
            "awaiting_action", rpc_timeout=timedelta(seconds=5))
    except Exception as exc:  # noqa: BLE001 — the stop is told without it, and the log says so
        activity.logger.info("the failure behind %s #%s could not be read (%s)", project, card,
                             str(exc)[:160])
        return ""
    return str((park or {}).get("failure") or "")


@activity.defn
async def conversation_fast(inp: TurnInput) -> dict:
    """A message the door marked as a read before there was one way to converse, still in a
    conversation's history: a session answers it with a model, so it is a turn like any other."""
    project = ProjectRegistry().get(inp.project)
    said = await asyncio.to_thread(_opened, inp)
    if said is None:
        return {"replies": []}
    keyed = await asyncio.to_thread(_keyed, inp)
    replies = await asyncio.to_thread(_conversation_turn, project, said, again=_again())
    return await asyncio.to_thread(_answered, inp, replies, keyed)


@activity.defn
async def conversation_overheard(inp: OverheardInput) -> dict:
    """A message in a group that was NOT addressed to the role, KEPT — and nothing more (#266
    slice 6, ADR-0051 D14, decision 3).

    Recorded in the product's memory under its conversation, marked as not addressed to the role,
    so the explicit recall finds it (`product_recall`) and no turn's prompt ever reads it
    (`transcript.recent` and `recall.recall` leave it out unless asked). No model, no ceiling slot,
    no reply — this is not a turn. A record that did not land RAISES, so the conversation retries
    it: kept and searchable is the promise."""
    from beeverforge.memory import sealed, transcript
    from beeverforge.product import engine_words

    project = ProjectRegistry().get(inp.project)
    try:
        text = await asyncio.to_thread(
            engine_words.open_text, sealed.Opener(project, inp.conversation), inp.text)
    except sealed.Unopenable:
        return {"kept": False}      # deleted since it was said: nothing of it is kept
    ts = await asyncio.to_thread(
        transcript.record, project, thread=inp.conversation, role="person", text=text,
        actor=inp.speaker, channel=inp.room, message_id=inp.id, in_reply_to=inp.in_reply_to,
        addressed=False, at=inp.at)
    if not ts:
        raise RuntimeError(f"the message {inp.id} not addressed to the role was not recorded")
    return {"kept": True}


@activity.defn
async def conversation_report(inp: ReportInput) -> dict:
    """The answer of a turn that outlived its bound, BACK THROUGH THE DOOR (ADR-0051 D6).

    An internal event — the replies, already recorded by the engine that produced them — sent to
    the conversation through the door's own path for the factory (`door.report`; `receive` refuses
    an event since #267 slice 3), with the client this worker already holds. A refusal RAISES, so
    the report is retried; the event's id is derived from the turn's, so a retry that did land
    the first time is one event, not two."""
    from beeverforge.memory import sealed
    from beeverforge.product import door, engine_words
    from beeverforge.product.engine import Reply

    project = ProjectRegistry().get(inp.project)
    opened = await asyncio.to_thread(
        engine_words.open_replies, sealed.Opener(project, inp.conversation), inp.replies)
    if inp.replies and not opened:
        return {"accepted": True, "duplicate": False}   # deleted while the turn ran
    replies = tuple(Reply.model_validate(r) for r in opened)
    ack = await door.report(project, id=inp.id, conversation=inp.conversation, room=inp.room,
                            in_reply_to=inp.in_reply_to, replies=replies,
                            client=engine_client(),
                            keyed=any("sealed" in reply for reply in inp.replies))
    if not ack.accepted:
        raise RuntimeError(f"the door refused the late answer: {ack.reason}")
    return {"accepted": True, "duplicate": ack.duplicate}


def _product_queue_proposal(project, limit: int):
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    try:
        return module.propose_queue(limit=limit)
    finally:
        engine.release(module)     # its view of the product goes with it (#369)


@activity.defn
async def diagnose_impediment(inp: HoldSyncInput) -> bool:
    """ADR-0015 — the tech lead's diagnosis of a parked impediment, posted to the ticket + Slack.
    Best-effort and bounded; the raw note stands if it can't opine. Worker (agent + gh + creds)."""
    return await _heartbeat_while(lambda: _do_diagnose(inp),
                                  f"diagnose {inp.project}#{inp.issue}")  # type: ignore[return-value]


def _metrics_sink():
    """The metrics sink this deployment configured (observability/registry.py).

    Which one is a REGISTRY decision now, not a conditional here: `BEEVERFORGE_METRICS_SINK` names
    it
    outright, and absent that the answer is inferred exactly as it always was — DynamoDB when
    `BEEVERFORGE_METRICS_TABLE` is set by terraform, else Null. Still one place, so the activity
    stays
    simple and tests can monkeypatch it; the difference is that a deployment can now say `sqlite`
    without a code change, which is what the local distribution needs.

    THE WORKER'S NAME FOR THE DOOR, AND NOBODY ELSE'S (#178). Six sites of the attended half —
    the transcript, the messages, the people store, the chat's spend, the product role's — reached
    across the runtime for THIS wrapper, and this module imports `temporalio`: so on an install
    made without the `runtime` extra they recorded nothing, and `beeverforge people invite`, the
    panel's own login on a local-identity deployment, answered `No module named 'temporalio'`.
    They call the door itself now. This stays a function that asks the door AT CALL TIME rather
    than a name bound to it at import, so one patch on the door (`tests/the_sink_door.py`) reaches
    the activities and the attended half alike — two patch points is how the tests for those six
    sites came to patch a name their subjects could only reach by paying for the engine's client."""
    from beeverforge.observability.registry import deployment_metrics_sink

    return deployment_metrics_sink()


@activity.defn
async def record_job_metrics(inp: JobMetricsInput) -> None:
    """Persist per-invocation + job-summary cost telemetry (observability.metrics → the panel's
    cost dashboard: spend by period / model / harness). One item per agent run + one job summary.
    BEST-EFFORT: a telemetry write must NEVER affect the job (the sink already swallows write
    errors; this also shields the build/serialize). Worker (has AWS creds +
    BEEVERFORGE_METRICS_TABLE)."""
    # THE ROWS THEMSELVES ARE `observability/job_record.record_job`, because the ATTENDED driver
    # has to write exactly these and used to write none at all (see that module). What stays here
    # is this boundary's own business: the thread offload and the activity-level swallow.
    from beeverforge.observability.job_record import record_gate_runs, record_job

    def _do() -> None:
        record_job(project=inp.project, issue=inp.issue, ts=inp.ts, state=inp.state,
                   title=inp.title, wall_s=inp.wall_s, total_cost_usd=inp.total_cost_usd,
                   pr_url=inp.pr_url, knowledge=inp.knowledge, agent_runs=inp.agent_runs,
                   spent_turns=inp.spent_turns, effort_budget_turns=inp.effort_budget_turns,
                   lanes=inp.lanes, queue_position=inp.queue_position)
        record_gate_runs(project=inp.project, issue=inp.issue)

    try:
        await asyncio.to_thread(_do)
    except Exception:  # noqa: BLE001 — telemetry is additive; never let it fail the job
        activity.logger.warning("record_job_metrics failed for %s#%s", inp.project, inp.issue)


async def _former_coordinator(client, project: str) -> str | None:
    """The id of OpenFactory 0.7's coordinator for `project` when it is RUNNING, else None.

    UNTIL 1.0 (`FORMER_WORKFLOW_ID_PREFIX`). 0.7 ran its tech-lead as
    `openfactory-coordinator-<project>`, and a deployment upgraded in place keeps it running on
    0.7's queue, which the worker still polls. A signal-with-start on BeeverForge's id would start
    a second coordinator beside it, and both would brief the same decision; so while 0.7's runs,
    it is signalled and no new one is started. NOT_FOUND is the usual answer and says nothing;
    any other failure to ask is said, and BeeverForge's coordinator is used."""
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.service import RPCError, RPCStatusCode

    from beeverforge.runtime.temporal import FORMER_WORKFLOW_ID_PREFIX

    former = f"{FORMER_WORKFLOW_ID_PREFIX}coordinator-{project}"
    try:
        described = await client.get_workflow_handle(former).describe()
    except RPCError as exc:
        if exc.status != RPCStatusCode.NOT_FOUND:
            activity.logger.warning("could not ask whether 0.7's coordinator %s runs (%s) — "
                                    "BeeverForge's is used", former, exc)
        return None
    except Exception as exc:  # noqa: BLE001 — an unknown answer falls back to our own, said
        activity.logger.warning("could not ask whether 0.7's coordinator %s runs (%s) — "
                                "BeeverForge's is used", former, exc)
        return None
    return former if described.status == WorkflowExecutionStatus.RUNNING else None


@activity.defn
async def notify_coordinator(item: CoordinatorItem) -> None:
    """SignalWithStart the project's ALWAYS-ALIVE coordinator with a parked decision — starts it
    if not running (idempotent by the deterministic id beeverforge-coordinator-<project>), else just
    delivers the signal. Best-effort: a coordinator hiccup must never block the parked job."""
    from beeverforge.runtime.temporal import TASK_QUEUE

    item = await _as_told(item, "note", "question", "context")

    # ASKED OUTSIDE THE `try`, deliberately. What the `try` forgives is the ENGINE — a coordinator
    # that cannot be reached must not block the parked job. The seam never fails for the engine's
    # reasons, only for ours (not an activity, or a `def` one), and that sentence must not be
    # reduced to "notify_coordinator failed" in a log nobody reads.
    client = engine_client()
    try:
        if former := await _former_coordinator(client, item.project):
            await client.get_workflow_handle(former).signal("on_decision", item)
            return
        await client.start_workflow(
            "CoordinatorWorkflow", CoordinatorInput(project=item.project),
            id=f"beeverforge-coordinator-{item.project}", task_queue=TASK_QUEUE,
            start_signal="on_decision", start_signal_args=[item],
        )
    except Exception:  # noqa: BLE001 — the decision is already visible; advice is additive
        activity.logger.warning("notify_coordinator failed for %s#%s", item.project, item.issue)


@activity.defn
async def notify_coordinator_say(inp: CoordinatorSayInput) -> None:
    """SignalWithStart the project's coordinator with a narrated lifecycle update — a panel toast
    AND the project's Slack channel, so the tech-lead voices the whole lifecycle (ADR-0015).

    NEEDS_ACTION IS SENT HERE, not left to the diagnosis. It used to be skipped to avoid a
    double-send, on the reasoning that `diagnose_impediment` would post the full HandOff — which
    made the ONLY alert for a parked job a side effect of an expensive, failure-prone operation
    whose failure is deliberately swallowed. On 2026-07-27 that diagnosis could not run (its agent
    could not authenticate and its GitHub reads were throttled), so #478 parked and the channel
    stayed silent for eighteen hours while the floor was held and nothing else ran.

    An alert that depends on a model call and a repo clone is not an alert. This one needs neither:
    the ticket number, the reason and what to do. The diagnosis still follows when it can, and reads
    as the detail on an alert people have already seen rather than as the first they hear of it.

    `deploy` stays skipped — `notify_deploy` already speaks it."""
    from beeverforge.runtime.temporal import TASK_QUEUE

    inp = await _as_told(inp, "text")       # it quotes the note of the job it speaks of
    client = engine_client()  # outside the `try`, for `notify_coordinator`'s reason
    try:
        if former := await _former_coordinator(client, inp.project):
            await client.get_workflow_handle(former).signal("say", args=[inp.text, inp.kind])
        else:
            await client.start_workflow(
                "CoordinatorWorkflow", CoordinatorInput(project=inp.project),
                id=f"beeverforge-coordinator-{inp.project}", task_queue=TASK_QUEUE,
                start_signal="say", start_signal_args=[inp.text, inp.kind],
            )
    except Exception:  # noqa: BLE001
        activity.logger.warning("coordinator say failed for %s", inp.project)
    if inp.kind in ("pickup", "merge", "needs_action"):  # the tech-lead's voice in Slack
        try:

            from beeverforge.factory import notifier_for_project

            project = ProjectRegistry().get(inp.project)
            msg = inp.text  # e.g. "▶ Picking up #425" — enrich with the TITLE so it reads on mobile
            m = _ref_in(inp.text)
            if m:
                try:
                    title = _tracker_for(project).get_ticket(m).title
                    if title:
                        msg = f"{inp.text} — {title}"
                except Exception:  # noqa: BLE001 — the title is a bonus; fall back to the number
                    activity.logger.debug("no title for %s; announcing the number alone",
                                          inp.text[:40])
            level = "warning" if inp.kind == "needs_action" else "info"
            # `about` IS THE WHOLE FIX AND IT GOES THROUGH THE PROTOCOL. This message names a
            # ticket in prose and asks for an answer; without telling the provider WHICH ticket,
            # a reply in the alert's own thread — "skip", the verb this very alert asks for —
            # resolves to nothing, because the number lives only in text the parser never sees.
            #
            # Declared here and LINKED by the provider, rather than the core reaching into Slack
            # to register a thread id: the core does not know what a thread is, and a test enforces
            # that it never learns (test_provider_seams). A provider with no message identity
            # ignores `about` and the caller degrades to requiring the number typed out.
            about = m or ""
            await asyncio.to_thread(
                lambda: notifier_for_project(project).notify(
                    message=msg, level=level, about=about))
        except Exception:  # noqa: BLE001 — the panel toast already fired; Slack is additive
            activity.logger.warning("coordinator say -> the project's notifier failed for %s",
                                    inp.project)


#: A ticket ref as it appears in a sentence the platform wrote — `#425`, `DAR-3`, `CONT-412`,
#: or `owner/name#12`. Anchored to a word boundary so prose around it does not bleed in.
_REF_IN_TEXT = _re_module.compile(
    r"(?:(?<=\s)|^)("
    r"[A-Za-z0-9][A-Za-z0-9._-]*/[A-Za-z0-9][A-Za-z0-9._-]*#[A-Za-z0-9]+"   # owner/name#12
    r"|#\d+"                                                                # #425
    r"|[A-Za-z][A-Za-z0-9]*-\d+"                                            # DAR-3, CONT-412
    r")\b"
)


def _ref_in(text: str) -> str:
    r"""The ticket this sentence is about, or "".

    THIS WAS `re.search(r"#(\d+)")`. On a Jira or Azure DevOps deployment — refs like `CONT-412`
    — it never matched, so `about` was always empty and the needs-action alert arrived with no
    ticket identity attached. The comment beside `about` already says what that costs: "a reply in
    the alert's own thread — `skip`, the verb this very alert asks for — resolves to nothing".

    So the escalation worked and its executable option was not executable from where it was
    offered: the letter of the invariant kept, the spirit broken, and only on the trackers we do
    not run ourselves. Same class as #69, which this codebase fixed in `techlead_watch` and left
    here.

    The `#` is stripped from a bare numeric ref because that is what every tracker method takes."""
    m = _REF_IN_TEXT.search(f" {text or ''}")
    return m.group(1).lstrip("#") if m else ""


def _record_requests(dest: Path, wanted: list, *, project: str, repo: str) -> tuple[list, list]:
    """Record the requested gaps `wanted` into the bundle at `dest`; return what was recorded and
    the requests that may now be marked taken.

    A MANIFEST THAT CANNOT BE READ TAKES NO REQUEST: nothing was recorded, so none is marked
    taken — they stay pending for the round after the file is fixed."""
    from beeverforge.knowledge.gaps import record_in_bundle
    from beeverforge.knowledge.okf import ManifestUnreadable

    try:
        recorded = record_in_bundle(dest, wanted) if wanted else []
    except ManifestUnreadable as exc:
        activity.logger.warning("BEEVERFORGE_KNOWLEDGE_REQUESTS_NOT_RECORDED project=%s "
                                "repo=%s %s", project, repo, exc)
        recorded, wanted = [], []
    if recorded:
        activity.logger.info("BEEVERFORGE_KNOWLEDGE_REQUESTS_RECORDED project=%s repo=%s "
                             "gaps=%d", project, repo, len(recorded))
    return recorded, wanted


def _published(renewal) -> str:
    """The word of a round that published: with how many concepts it re-authored, when any."""
    return f"published+concepts:{renewal.rewritten}" if renewal.rewritten else "published"


def _no_concepts_said(word: str, project, repo: str, dest: Path, renewal) -> str:
    """`word`, followed by `; <sentence>` when the bundle this round publishes for `repo` holds no
    concept.

    A PRODUCT WITH NO CONCEPTS IS SAID (#493). The refresh regenerates the map and re-authors the
    concepts that exist; it never makes the first ones — only the onboarding backfill does — so a
    product onboarded after its code could sit with none while this ran every six hours, silent.
    A renewal that failed or found a manifest it cannot read is not an absence (ADR-0045), and
    says nothing of concepts here: its own line says what happened.
    A COUNT THAT FAILS IS LOGGED, AND `word` STANDS: the round has already pushed, so a count
    that raised must never turn a published refresh into "failed"."""
    from beeverforge.knowledge import okf
    from beeverforge.onboarding import renew
    from beeverforge.product import readable

    if renewal.mode in ("failed", renew.MANIFEST_UNREADABLE, renew.CORRECTIONS_UNREADABLE):
        return word
    product = getattr(project, "product", None)
    if product is None or not getattr(product, "enabled", True):
        # ONLY A PRODUCT (the review of #866): every project starts with no concepts and the map is
        # on by default (ADR-0035), so a warning on each of them is one nobody reads — and the
        # remedy it names, the product onboarding, does not apply to a project with no product.
        return word
    try:
        counted = okf.read_concepts(dest)
    except Exception:  # the round's word stands; only the note about concepts is lost
        activity.logger.warning("could not count the concepts of %s for %s — the refresh's "
                                "outcome stands", repo, project.name, exc_info=True)
        return word
    if counted:
        return word
    sentence = readable.no_concepts_said(project.name, [repo])
    activity.logger.warning("BEEVERFORGE_KNOWLEDGE_NO_CONCEPTS project=%s repo=%s %s",
                            project.name, repo, sentence)
    return f"{word}; {sentence}"


def _not_checked_out(repo: str, branch: str = "") -> str:
    """A code repository that could not be checked out is a FAILURE of this round, never a project
    with no code ("no-repo"): the round is tried again, and the operators hear why the map stays
    behind."""
    return (f"failed; {repo} could not be checked out{f' at {branch}' if branch else ''} — the "
            f"worker's log says why at BEEVERFORGE_CACHE")


def _record_the_hot_paths(project, checkout: Path | None = None, branch: str = "") -> str:
    """Learn and keep `project`'s hot paths from its base branch's history (#1304 part c), with the
    knowledge refresh (after a merge and on its schedule). NEVER RAISES: a history too short or
    unreadable is a record with no paths and its cause said, never a refusal, and a project with
    one lane reads and computes nothing here."""
    from beeverforge.runtime import hot_paths

    try:
        if isinstance(project, str):
            project = ProjectRegistry().get(project)
        return hot_paths.record_for(project, checkout=checkout, branch=branch)
    except Exception as exc:  # noqa: BLE001 — learning hot paths never fails a refresh
        activity.logger.warning("BEEVERFORGE_HOT_PATHS_UNREAD %s (%s)",
                                getattr(project, "name", project), str(exc)[:160])
        return hot_paths.UNREAD


def _do_refresh_knowledge(inp: KnowledgeRefreshInput) -> str:
    """The Knowledge Pipeline (§11), post-merge: regenerate the module map from the base branch's
    NEW state and publish it into the project's CONTEXT repository (D-2/D-3 — never the client's
    own source repo). Returns a short outcome word for the log — "off" / "no-repo" /
    "no-context" / "unchanged" / "published" / "failed". "unchanged" and "published" carry
    `; <sentence>` when the source's bundle holds no concept, naming the onboarding backfill that
    makes them and how to run it (#493, `_no_concepts_said`); "failed" carries its cause there.

    A ROUND IS JUDGED BY WHAT IT LEFT (`knowledge/judged.py`, #1460): at its end, against its
    checkout, what is live is read back and asked the readers' own question. A map they will not be
    given is "failed", with why in words — the engine tries again, then tells the operators once.
    And what the renewal left behind is remembered in the bundle; when it stops going down the
    operators are told once (`knowledge/behind.py`), on the channel they hear the map on.

    IN A CHECKOUT OF ITS OWN (`rounds.cache_key`): it runs beside the next job, whose worktree is
    cut from the project's.

    Opt-in (`manifest.knowledge_map`) and best-effort throughout: this runs AFTER the ticket has
    merged, so nothing it does may fail the job or hold the floor. The two properties that make
    it safe to run on every merge:

    - **It converges.** The bundle is built from commit X and published as a NEW commit, so the
      provenance stamps always differ. `write_bundle` compares the DERIVED content instead and
      writes nothing when the sources are unchanged, so a refresh triggered by the previous
      refresh is a no-op instead of an endless commit chain (§22 D-5).
    - **It doesn't disturb the client.** Publishing goes into the context repository the platform
      itself created — never the client's `main` — so it fires no deploy and puts no client PR
      behind (see `beeverforge.knowledge.pipeline`).

    "no-context": the project has no `product.docs_repo` — never onboarded with a context
    repository, or onboarded before one existed. A real, legitimate state (the doctor already
    treats a missing context repo as a PASS-with-note, not a FAIL) — checked FIRST, before the
    source repo is even resolved, so a never-onboarded project doesn't pay for a clone it can't
    use, the same way the source-repo check below short-circuits before the source is synced.
    """
    from datetime import UTC, datetime

    from beeverforge.adapters.forge.registry import clone_url_for
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.knowledge import build_bundle, rounds, write_bundle
    from beeverforge.knowledge.bundle import (
        BUNDLE_DIRNAME,
        MANIFEST_FILE,
        MODULES_FILE,
        BundleOverCeiling,
    )
    from beeverforge.knowledge.judged import why_not_served
    from beeverforge.knowledge.pipeline import (
        discard_fetched_bundle,
        fetch_published_bundle,
        okf_subpath,
        publish_bundle,
    )
    from beeverforge.loader import load_manifest
    from beeverforge.runtime.repo_cache import RepoCache

    project = ProjectRegistry().get(inp.project)
    # WHAT THE ROUND FOUND IS KEPT FOR THE HEALTH ANSWER (`knowledge/freshness.py`): the core that
    # answers `/api/v1/health` cannot see this checkout, so the round says whether the map matches
    # the code — and a project that keeps no map says that, so it is a fact and not "unknown".
    from beeverforge.knowledge import freshness

    docs_repo = (getattr(getattr(project, "product", None), "docs_repo", "") or "").strip()
    if not docs_repo:
        freshness.note_not_kept(project, "no-context")
        return "no-context"
    # A PRODUCT THAT STARTED BEFORE ITS CODE (#992) has no code to map — "no-repo", before a
    # clone: a local row names its own name as its `repo` whether or not a repository is behind it
    from beeverforge.contracts.project import before_its_code

    if before_its_code(project):
        freshness.note_not_kept(project, "no-repo")
        return "no-repo"

    # SYNC BEFORE READING THE MANIFEST. `project.repo_path` is a REGISTRY value — on Fargate it is
    # where the entrypoint clones to; on the WORKER it names no real directory at all. Loading the
    # manifest from it raises "no manifest at /work/<project>/.beeverforge/project.yaml" before
    # this ever reaches a checkout, which is why no bundle was ever published: the refresh died on
    # its first line every time, silently, because the caller treats a failure here as best-effort.
    #
    # This is the SAME bug `_do_preflight` above already carries a comment about. It was fixed
    # there and repeated here.
    repo = (project.forge.repo if project.forge else None) or project.tracker.repo or ""
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    if not repo:
        freshness.note_not_kept(project, "no-repo")
        return "no-repo"
    url = clone_url_for(project, repo, token=token)
    # THE SAME RUNTIME CREDENTIAL AS THE SOURCE URL ABOVE, DELIBERATELY NOT
    # `onboard.py::context_clone_url` — that resolver's own docstring warns the onboarding
    # credential and the runtime credential can resolve to DIFFERENT credentials with different
    # repository visibility on some deployments. This activity is a runtime actor like the rest
    # of the job path, not onboarding, so it must match `product/module.py`'s runtime pattern.
    context_url = clone_url_for(project, docs_repo, token=token)
    subpath = okf_subpath(repo)
    # base_branch isn't known until the manifest loads, so the first sync asks for the registry's
    # declared base and otherwise for NOTHING, letting the clone land where the repository points
    # (#162). The comment above is right that this was `_do_preflight`'s bug repeated here — and
    # the repetition included the `"main"`, which is not a guess costing a fetch: on a `master`
    # repository `--branch main` names nothing and the refresh dies on its first line, which is
    # exactly the silence the comment above describes.
    from beeverforge.loader import load_manifest_base_branch
    from beeverforge.runtime.repo_cache import current_branch

    rounds.at("checking out the code repository")
    key = rounds.cache_key(project.name)
    repo_path = RepoCache().sync(key, url, load_manifest_base_branch(project, default=""))
    if repo_path is None:
        return _not_checked_out(repo)

    manifest = load_manifest(project.model_copy(update={"repo_path": str(repo_path)}))
    if not manifest.knowledge_map:
        # NOTHING PAID FOR A PROJECT THAT KEEPS NO MAP AND HAS NO HOLD (#1304 review F1): a
        # one-lane project, or one with `hold_overlap: false`, leaves "off" before a second sync
        # and before any history is read.
        from beeverforge.runtime import lanes, overlap

        try:
            keep_hot_paths = overlap.is_on(project, lanes.lane_of(project))
        except Exception as exc:  # noqa: BLE001 — a lane not known is the default, one
            activity.logger.info("BEEVERFORGE_HOT_PATHS_NONE %s: the lane could not be read (%s)",
                                 getattr(project, "name", "?"), str(exc)[:120])
            keep_hot_paths = False
        if not keep_hot_paths:
            freshness.note_not_kept(project, "off")
            return "off"
    declared = manifest.declared_base_branch     # the FILE's word, never the schema default
    if declared and declared != current_branch(repo_path):
        repo_path = RepoCache().sync(key, url, declared)
        if repo_path is None:
            if not manifest.knowledge_map:
                # NO MAP TO CALL BEHIND: a failed sync costs only the hot-path step (#1304 review
                # N1) — the round is "off", as ADR-0063 §2 says, never a failed refresh.
                freshness.note_not_kept(project, "off")
                return "off"
            return _not_checked_out(repo, declared)
    # THE HOT PATHS (#1304 part c): learned with the refresh, of the base branch's history, even
    # when the project keeps no code map — deterministic, no model, any language, nothing declared
    _record_the_hot_paths(project, Path(repo_path), declared or current_branch(repo_path))
    if not manifest.knowledge_map:
        freshness.note_not_kept(project, "off")
        return "off"

    published: Path | None = None
    over: BundleOverCeiling | None = None
    try:
        # Bring the ALREADY-published bundle into the tree first, so `write_bundle` compares
        # against what is live. Without this a fresh clone has no bundle, every refresh looks
        # like a change, and the convergence guarantee above evaporates.
        rounds.at("reading the published map")
        published = fetch_published_bundle(context_url, subpath=subpath)
        # THE MAP THAT IS LIVE, AGAINST THE CODE AS IT IS NOW, before anything is rebuilt: a merge
        # made outside the factory shows here, and stays shown if this round dies before its end
        freshness.note(project, published, Path(repo_path), round_word=freshness.READING)
        dest = Path(repo_path) / BUNDLE_DIRNAME
        shutil.rmtree(dest, ignore_errors=True)
        if published is not None:
            # ONLY THE MAP'S TWO FILES BEFORE THE BUILD. `knowledge/` sits inside the tree the map
            # surveys, and the extension survey excludes exactly these two by name — so anything
            # else copied here first (the OKF's `okf.yaml`, `concepts/*.md`, `index.md`) was counted
            # as unread files OF THE CLIENT'S REPOSITORY, a self-report polluted by our own output
            # since the concepts moved in beside the map. And it broke convergence: a renewal that
            # writes `index.md` made the next build see one more `.md`, differ, and publish again,
            # forever. Measured 2026-09-04 by the renewal's own guard.
            dest.mkdir(parents=True, exist_ok=True)
            for name in (MODULES_FILE, MANIFEST_FILE):
                if (published / name).is_file():
                    shutil.copy2(published / name, dest / name)

        head = subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(repo_path), "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=30, check=False)
        commit = head.stdout.strip() if head.returncode == 0 else ""
        now = datetime.now(UTC).isoformat()
        rounds.at("mapping the code")
        bundle = build_bundle(Path(repo_path), commit=commit, generated_at=now)
        try:
            map_changed = write_bundle(bundle, Path(repo_path)) is not None
        except BundleOverCeiling as exc:
            # A map its own readers would refuse is not published: the one before it stays live,
            # so this round counts it as unchanged (#543), said once, where the size is known.
            activity.logger.warning("knowledge refresh for %s: %s", inp.project, exc)
            map_changed, over = False, exc
        # THE CONCEPTS MOVE WITH THE CODE (ADR-0045; `onboarding/renew.py`). The map above is
        # regenerated for free; a concept that the checker shows no longer matches this checkout is
        # re-authored here, under the project's budget, with the backfill's own harness — and the
        # merge is the moment: the checkout is already here and the change is already known. The
        # scheduled tick reaches this same line, so a change made outside the factory is caught by
        # the next tick rather than never. Best-effort like everything after the merge.
        from beeverforge.onboarding.renew import renew_concepts

        if published is not None:
            # NOW the rest of what is live — the concepts, their manifest, the index — beside the
            # map, so the renewal reads what is published and the publish carries everything.
            for entry in published.iterdir():
                if entry.name in (MODULES_FILE, MANIFEST_FILE):
                    continue
                if entry.is_dir():
                    shutil.copytree(entry, dest / entry.name, dirs_exist_ok=True)
                else:
                    shutil.copy2(entry, dest / entry.name)
        rounds.at("checking what is described against the code")
        renewal = renew_concepts(project, dest, Path(repo_path), commit=commit, generated_at=now)
        activity.logger.info("concept renewal for %s: %s", inp.project, renewal.summary())
        _tell_what_could_not_be_renewed(project, repo, renewal)
        # WHAT THE PRODUCT ROLE ASKED TO HAVE DESCRIBED (ADR-0052 D22, `knowledge/requests.py`):
        # code it read to answer somebody and no concept covered. Taken HERE, at the pipeline's own
        # entry, and written by the pipeline — the role never writes a bundle — as `no-concept`
        # gaps merged by key into the manifest this round publishes. Only into a bundle that was
        # published: the request was judged against one, and a source with none owes a backfill.
        from beeverforge.knowledge import requests as asked

        inbox = asked.inbox_for(project)
        wanted = asked.pending(inbox, repo) if published is not None else []
        recorded, wanted = _record_requests(dest, wanted, project=inp.project, repo=repo)
        if not map_changed and not renewal.wrote and not recorded:
            # nothing new among them: each is in the manifest already, or described since
            asked.taken(inbox, repo, [g.key for g in wanted], at=now)
            rounds.at("judging what is live")
            why = why_not_served(published, Path(repo_path), over=over)
            freshness.note(project, published, Path(repo_path),
                           round_word="failed" if why else "unchanged", served_why=why)
            if why:
                return f"failed; {_NOT_SERVED}: {why}"
            return _no_concepts_said("unchanged", project, repo, dest, renewal)
        from beeverforge.credentials import bot_identity

        rounds.at("publishing the map")
        rounds.check()                     # given up meanwhile: the round after this one publishes
        bot = bot_identity()
        ok = publish_bundle(dest, context_url, project=project, subpath=subpath,
                            source_commit=commit,
                            author=(bot.name or "beeverforge-bot",
                                    bot.email or "beeverforge-bot@local"))
        if not ok:
            return ("failed; the context repository did not take the map (its push was refused, or "
                    "the product's other writes held it too long)")
        # TAKEN ONLY ONCE PUBLISHED: a push that failed leaves them pending for the next round
        asked.taken(inbox, repo, [g.key for g in wanted], at=now)
        # SAID ONCE PUBLISHED, and before the judgement: the memory that says it was said is live
        _tell_what_is_behind(project, repo, renewal)
        rounds.at("judging what is live")
        why = _what_is_live_is_not_served(context_url, subpath, Path(repo_path), over)
        # WHAT WAS PUBLISHED, JUDGED AS THE READERS JUDGE WHAT IS LIVE: `dest` is the map pushed,
        # so its commit and time are the ones the live map now carries
        freshness.note(project, dest, Path(repo_path),
                       round_word="failed" if why else "published", served_why=why)
        if why:
            return f"failed; {_NOT_SERVED}: {why}"
        return _no_concepts_said(_published(renewal), project, repo, dest, renewal)
    except Exception as exc:  # noqa: BLE001 — a word with its cause; the activity raises on it
        activity.logger.warning("knowledge refresh failed for %s", inp.project, exc_info=True)
        return f"failed; {str(exc) or type(exc).__name__}"
    finally:
        discard_fetched_bundle(published)
        # Never leave OUR generated bundle in the shared repo cache: the next job's worktree
        # would inherit it as an untracked file and `git add -A` would commit the map into that
        # ticket's PR. Restore-then-clean rather than a blind delete, because a project may
        # legitimately keep `knowledge/` COMMITTED in its own repo (Phase 1's shape) — there the
        # directory is tracked content that must survive us having written into it.
        # Hooks off (#182, #384's review): this is the shared repo cache, and a `post-checkout`
        # hook planted there fired on exactly this `checkout -- <dir>`.
        for args in (["checkout", "--", BUNDLE_DIRNAME], ["clean", "-fdq", BUNDLE_DIRNAME]):
            subprocess.run(["git", *gitpin.HOOKLESS, "-C", str(repo_path), *args],
                           capture_output=True, timeout=60, check=False)


_NOT_SERVED = "the code map published for this refresh is not one its readers will be given"


def _what_is_live_is_not_served(context_url: str, subpath: Path, checkout: Path,
                                over) -> str:
    """Why the map live after the publish is not one its readers will be given against
    `checkout` (`knowledge/judged.py`), "" when it is. Read back from the context repository, not
    from the directory that was pushed: what readers get is what the repository holds."""
    from beeverforge.knowledge.judged import why_not_served
    from beeverforge.knowledge.pipeline import discard_fetched_bundle, fetch_bundle

    live = fetch_bundle(context_url, subpath=subpath)
    try:
        if live.unreadable:
            return f"what is live could not be read back ({live.unreadable})"
        return why_not_served(live.path, checkout, over=over)
    finally:
        discard_fetched_bundle(live.path)


def _tell_what_could_not_be_renewed(project, source: str, renewal) -> None:
    """The operators told, with the reason, when a round could renew nothing because a file it
    must read first could not be read — said whether or not the round publishes anything, since
    that is exactly the round that publishes nothing. Once per worker
    (`ready.tell_the_operators`)."""
    from beeverforge.onboarding import renew
    from beeverforge.runtime import ready

    if getattr(renewal, "mode", "") in (renew.MANIFEST_UNREADABLE, renew.CORRECTIONS_UNREADABLE):
        reason = getattr(renewal, "reason", "") or renewal.mode
        # the key holds the reason WITHOUT the path it names: the same fault in a checkout at
        # another directory is the same notice
        matter = _re_module.sub(r"`[^`]*`", "`…`", " ".join(str(reason).split()))
        ready.tell_the_operators(
            project, "", ready.descriptions_not_renewed_said(project, source=source, reason=reason),
            once=f"descriptions_not_renewed {source} {renewal.mode} {matter}")


def _tell_what_is_behind(project, source: str, renewal) -> None:
    """The areas behind, logged every round; the operators told once, when the renewal says the
    number stopped going down (`knowledge/behind.py`)."""
    from beeverforge.runtime import ready

    left = getattr(renewal, "behind", None) or {}
    if left:
        activity.logger.info("BEEVERFORGE_KNOWLEDGE_BEHIND %s %d area(s) — %s", source, len(left),
                             ", ".join(f"{a}: {w}" for a, w in sorted(left.items()))[:400])
    memory = getattr(renewal, "memory", None)
    if getattr(renewal, "tell", False) and memory is not None:
        ready.tell_the_operators(project, "", ready.descriptions_behind_said(
            project, source=source, memory=memory))


def _refresh_the_system_layer(inp: KnowledgeRefreshInput) -> str:
    """The product's system layer (ADR-0052 D17, #268), derived across every declared source and
    published at `.okf/system/` in the context repository — the same refresh, one level up.

    It rides the module map's refresh rather than a workflow step of its own: the triggers are the
    same (after a merge, and on the schedule), the bound is the same, and a new activity in the
    workflow would need a replay marker for nothing the workflow decides. Best-effort like the map:
    its outcome is a log line, and a failure never reaches the job."""
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.knowledge.system.refresh import refresh_system

    project = ProjectRegistry().get(inp.project)
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    return refresh_system(project, token=token)


@activity.defn
async def refresh_knowledge(inp: KnowledgeRefreshInput) -> str:
    """ADR/§11 — regenerate + publish the project's module map after a merge, then the product's
    system layer. Opt-in, bounded, best-effort: a failure here never touches the merged ticket.
    Worker (git + App creds).

    The map's outcome is what the activity returns; the system layer's is logged. A project that
    declared no knowledge (`off`) or has no context repository (`no-context`) gets neither.

    A MAP THAT COULD NOT BE REFRESHED RAISES, WITH ITS CAUSE, so the engine tries it again and the
    operators hear why (`KnowledgeRefreshWorkflow`). It answered the word "failed", which completed
    the activity: nothing was tried again, and the reason stayed in a log.

    INSIDE ITS OWN LIMIT (`knowledge/rounds.py`): the authoring ends in time to publish what it
    wrote, whatever limit the caller gave, and the step it is on is its heartbeat. Cancelled or
    timed out, it ends the agent pass in flight and publishes nothing: a thread cannot be
    cancelled, and one that ran on published beside the attempt that replaced it."""
    from beeverforge.knowledge import rounds

    if await _of_a_project_not_held(inp.project):
        return "no-project"
    live = activity.in_activity()
    limit = (activity.info().start_to_close_timeout if live else None) or rounds.ROUND_CEILING
    round_ = rounds.Round(rounds.authoring_seconds(limit))

    def both() -> str:
        with rounds.running(round_), rounds.alone(inp.project):
            outcome = _do_refresh_knowledge(inp)
            if outcome == "no-context":
                _record_the_hot_paths(inp.project)
            if outcome in ("off", "no-context"):
                return outcome
            try:
                round_.check()
                round_.at("mapping the product across its repositories")
                system = _refresh_the_system_layer(inp)
            except Exception:  # noqa: BLE001 — the map stands on its own; its next round retries
                activity.logger.warning("system layer refresh failed for %s", inp.project,
                                        exc_info=True)
                system = "failed"
            round_.at("done")
            activity.logger.info("system layer for %s: %s", inp.project, system)
            return outcome

    work = asyncio.ensure_future(asyncio.to_thread(both))
    try:
        while not work.done():
            if live:
                activity.heartbeat(round_.step)
            await asyncio.wait({work}, timeout=rounds.HEARTBEAT_EVERY_SECONDS)
        outcome = work.result()
    except asyncio.CancelledError:
        # off the loop: ending a pass waits for its processes to be gone
        asyncio.get_running_loop().run_in_executor(None, round_.give_up)
        raise
    except Exception as exc:  # noqa: BLE001 — every failure leaves with its cause, redacted
        outcome = f"failed; {str(exc) or type(exc).__name__}"
        activity.logger.warning("knowledge refresh failed for %s", inp.project, exc_info=True)
    word, _, why = outcome.partition("; ")
    if word == "failed":
        from beeverforge.runtime.boxed_job import redact

        raise ApplicationError(redact(why or "the refresh gave no reason")[:500],
                               type="KnowledgeRefreshFailed")
    return outcome


@activity.defn
async def tell_the_operators_the_map_is_behind(inp: KnowledgeBehindInput) -> None:
    """THE CODE MAP COULD NOT BE REFRESHED, every try spent: said once to the people who run this
    deployment, with the cause and the merge it is behind (`ready.tell_the_operators`). The job
    that merged has long ended, so this is the only place left that can say it."""
    from beeverforge.runtime import ready

    def _tell() -> None:
        project = ProjectRegistry().get(inp.project)
        ready.tell_the_operators(project, inp.issue, ready.map_behind_said(
            project, issue=inp.issue, why=inp.why, tries=inp.tries,
            interrupted=inp.interrupted, step=inp.step))

    await asyncio.to_thread(_tell)


#: How long one scheduled pass reads documents for. Inside the activity's ten minutes, so a pass
#: over a product with years of documents stops on its own, says what it left, and the next tick
#: goes on from there — a model call started just before the budget ends still has room.
DOCUMENT_PASS_SECONDS = 7 * 60


def _a_product_of(inp: KnowledgeRefreshInput):
    """The registry project `inp` names, when it has a product role — else None."""
    try:
        project = ProjectRegistry().get(inp.project)
    except KeyError:
        return None
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True):
        return None
    return project


def _do_ingest_documents(inp: KnowledgeRefreshInput) -> str:
    """The product's context repository, read on the knowledge pipeline's schedule (#269 slice 1):
    every document added or changed since the last pass becomes a record, alone, and every one
    that cannot be read is recorded with why (`product/documents/ingest.py`).

    THROUGH THE PRODUCT ROLE'S OWN CHECKOUT (`ProductModule.context`): the same documentation
    repository, at the same branch, with the same credential, that a turn reads — so what the role
    was handed and what was ingested are one tree. Returns the pass's sentence, or a word:
    "off" (no product role), "no-context" (no checkout of its context repository).

    AND THE PRODUCT'S INDEX BROUGHT UP TO THEM (#269 slice 2), with every vector the turns left to
    make: what was just read is searchable at the next turn, by its words and its meaning, without
    that turn paying for it. Best-effort — a turn syncs what it needs anyway.

    THE PASS ITSELF IS `product/refresh.py`'s (#1004), the one an asked refresh runs too
    (`refresh_product_knowledge`), so what the schedule hands the index an asked pass hands it as
    well; it records how it went, which `product_status` reads."""
    from beeverforge.product import refresh as knowledge

    project = _a_product_of(inp)
    if project is None:
        return "off"
    done = knowledge.documents_and_index(project, by=knowledge.SCHEDULE,
                                         budget_seconds=DOCUMENT_PASS_SECONDS)
    if done.outcome == knowledge.NO_CONTEXT:
        return "no-context"
    if done.outcome == knowledge.FAILED:
        return "failed"
    activity.logger.info("the index of %s: %s", inp.project, done.index or "; ".join(done.degraded))
    return done.documents


@activity.defn
async def ingest_documents(inp: KnowledgeRefreshInput) -> str:
    """#269 — the product's documents, read after the module map on the same schedule. Bounded
    and best-effort: a pass that fails or runs out of time is continued by the next one."""
    return await asyncio.to_thread(lambda: _do_ingest_documents(inp))


def _do_refresh_product_knowledge(inp: KnowledgeRefreshInput) -> str:
    """The product's knowledge brought up to date NOW, because somebody asked (`product_refresh`,
    #1004): the scheduled pass's documents and index, and the board of every registry project of
    the product besides (`product/refresh.py`). Returns the pass's sentence, or "off" when the
    project lost its product role between the ask and the pass."""
    from beeverforge.product import refresh as knowledge

    project = _a_product_of(inp)
    if project is None:
        activity.logger.warning("a knowledge refresh was asked of %s, which has no product role "
                                "now — nothing was read", inp.project)
        return "off"
    done = knowledge.documents_and_index(project, by=knowledge.ASKED,
                                         budget_seconds=DOCUMENT_PASS_SECONDS, boards=True)
    return done.sentence() + _sources_with_no_concepts_said(project, done)


def _sources_with_no_concepts_said(project, done) -> str:
    """`"; <sentence>"` naming every declared source the product role reads no concept of, with the
    onboarding backfill that makes them (#493) — else "", and "" after a pass with no context or
    one that failed. Best-effort: a read that fails is logged and says nothing, the pass's
    sentence stands as it was."""
    from beeverforge.product import readable
    from beeverforge.product import refresh as knowledge
    from beeverforge.product.module import ProductModule

    if done.outcome in (knowledge.NO_CONTEXT, knowledge.FAILED):
        return ""
    try:
        docs = ProductModule(project, via="api").context().docs_path
        missing = readable.missing_concepts(Path(docs)) if docs else []
    except Exception:  # what the role reads is told, never a failed refresh
        activity.logger.warning("could not read what the product role of %s reads", project.name,
                                exc_info=True)
        return ""
    if not missing:
        return ""
    sentence = readable.no_concepts_said(project.name, missing)
    activity.logger.warning("BEEVERFORGE_KNOWLEDGE_NO_CONCEPTS project=%s repo=%s %s",
                            project.name, ", ".join(missing), sentence)
    return "; " + sentence


@activity.defn
async def refresh_product_knowledge(inp: KnowledgeRefreshInput) -> str:
    """#1004 — an asked refresh of a product's knowledge, on the worker. It reads documents, and a
    document's summary is a model's, so it HEARTBEATS while it runs (`_turning`): a worker that dies
    mid-pass is noticed within `refresh.PASS_HEARTBEAT`, not at the pass's ceiling."""
    return await _turning(lambda _abandoned: _do_refresh_product_knowledge(inp),
                          f"refreshing the knowledge of {inp.project}")


def _record_a_proof_that_raised(project, inp: BoxProveInput, exc: Exception) -> None:
    """A proof that raised is recorded as a failed one, so the previous green proof stops standing
    for a box nobody could measure: `gate_reason` then says the last proof FAILED, with the cause
    in the record. A branch's proof (`ref`) is a measurement that never recorded, and a failure to
    record is logged — the raise that follows is the signal, and it must not be replaced."""
    from beeverforge import box_prove
    from beeverforge.runtime.boxed_job import redact

    if inp.ref:
        return
    try:
        key = project.name
        if inp.repo:
            from beeverforge.runtime.card_repo import repository_view

            _, key = repository_view(project, inp.repo)
        cause = redact(f"{type(exc).__name__}: {exc}")[:200]
        box_prove.save(box_prove.Proof(
            project=key, image=inp.image, ok=False, at=box_prove._now(),
            findings=[box_prove.Finding(
                "proof", False, f"the proof raised ({cause})",
                f"look at the worker's log, then run `beeverforge box prove {project.name}`")]))
    except Exception:
        activity.logger.warning("the failed box proof of %s could not be recorded", inp.project,
                                exc_info=True)


def _do_prove_box(inp: BoxProveInput, abandoned=None) -> str:
    """One project's box proven on the worker, because somebody asked through the `box_prove` row
    (#237): `box_prove.prove_the_box`, the body the shell's own `box prove` runs, recorded where
    the poller and the doctor read it. Returns the run's sentence — a project unregistered since
    the ask is said, never raised: the row already answered, and nobody is waiting on a raise.

    `abandoned` is set by `_turning` when the engine gave the activity up — the workflow's ceiling
    passed, which a manifest whose setup and gate limits add up to more than it will reach. The
    proof then stops running commands, lets go of the key and records nothing, so a proof the
    workflow has already failed cannot later replace the record or keep a second one out."""
    from beeverforge import box_prove

    try:
        project = ProjectRegistry().get(inp.project)
    except KeyError:
        activity.logger.warning("a box proof was asked of %s, which is not registered now — "
                                "nothing was proven", inp.project)
        return f"{inp.project} is not registered now — nothing was proven"
    try:
        run = box_prove.prove_the_box(project, repo=inp.repo, ref=inp.ref, image=inp.image,
                                      sandbox=inp.sandbox, abandoned=abandoned)
    except Exception as exc:
        if abandoned is None or not abandoned.is_set():
            _record_a_proof_that_raised(project, inp, exc)
        raise
    activity.logger.info("BEEVERFORGE_BOX_PROOF %s: %s", run.key, run.sentence())
    return run.sentence()


@activity.defn
async def prove_box(inp: BoxProveInput) -> str:
    """#237 — an asked box proof, on the worker. It pulls an image and runs the client's whole
    suite, so it HEARTBEATS while it runs (`_turning`): a worker that dies mid-proof is noticed
    within `box_prove.PROOF_HEARTBEAT`, not at the proof's ceiling."""
    return await _turning(lambda abandoned: _do_prove_box(inp, abandoned),
                          f"proving the box of {inp.project}")


def _do_onboard(inp: OnboardInput, abandoned=None) -> dict:
    """One project's onboarding on the worker, because somebody asked through the `onboard` row
    (#237): `onboard.onboard_the_product`, the body the shell's own `onboard` runs, journaling every
    step where the panel's events route reads it. Returns the run's document — a project
    unregistered since the ask is said, never raised: the row already answered, and nobody is
    waiting on a raise. The context step performs `product_init` as whoever asked, and each
    preview's proposal is opened in their name (`previews_opened_as`), never the worker's.

    `abandoned` is set by `_turning` when the engine gave the activity up, as `_do_prove_box`'s is:
    the onboarding then starts no other step, and journals what it did not reach (#586)."""
    # in here: `policy` reads files as it is imported, which a workflow may not do
    from beeverforge import actions
    from beeverforge.actions.catalog import previews_opened_as
    from beeverforge.onboarding import onboard
    from beeverforge.policy.vocabulary import ADMIN

    try:
        project = ProjectRegistry().get(inp.project)
    except KeyError:
        activity.logger.warning("an onboarding was asked of %s, which is not registered now — "
                                "nothing was onboarded", inp.project)
        return {"project": inp.project, "run": None, "ok": False, "changed": False,
                "proposed": False, "repos": [], "context": None,
                "detail": f"{inp.project} is not registered now — nothing was onboarded"}
    # THE BOX THE ROW STAMPED IS THE ONE EVERY REPOSITORY IS PROVEN IN (#587), and it is asked about
    # again here: the row asked in the panel's environment, and whether this machine is its
    # operator's own (`own_work`) is this worker's to say — a `worktree` box would run every
    # source's `setup:` and gates on its host with nothing bounding them (ADR-0049 D3)
    from beeverforge.adapters.sandbox.registry import durable_refusal

    why = durable_refusal(inp.sandbox)
    if why:
        activity.logger.warning("an onboarding of %s was not started on this worker: %s",
                                inp.project, why)
        return onboard.not_started(project, why)
    by = actions.Actor(id=inp.asked_by or "worker", display=inp.display or inp.asked_by,
                       via=inp.via, admin=True, roles=frozenset({ADMIN}),
                       scopes=None if inp.scopes is None else frozenset(inp.scopes))
    document = onboard.onboard_the_product(
        project, repos=onboard.repositories(project, inp.sources), with_preview=inp.with_preview,
        sandbox=inp.sandbox, skip_context=inp.skip_context,
        create_context=onboard.through_product_init(by), open_preview=previews_opened_as(by),
        abandoned=abandoned, approved_by=by.display or by.id, resume=inp.resume)
    activity.logger.info("BEEVERFORGE_ONBOARD %s: %s", inp.project, document["detail"])
    return document


@activity.defn
async def onboard_product(inp: OnboardInput) -> dict:
    """#237 — an asked onboarding, on the worker. It proves every repository in the box and may
    backfill with agent passes, so it HEARTBEATS while it runs (`_turning`): a worker that dies
    mid-onboarding is noticed within `onboard.ONBOARD_HEARTBEAT`, not at its ceiling."""
    return await _turning(lambda abandoned: _do_onboard(inp, abandoned),
                          f"onboarding {inp.project}")


#: How long one scheduled pass distils conversations for — each is a model call, so a few, and the
#: rest at the next tick. Inside the activity's ten minutes with a call's worth of room.
DISTIL_PASS_SECONDS = 5 * 60


def _do_distil_conversations(inp: KnowledgeRefreshInput) -> str:
    """The product's conversations that went quiet, distilled into its context repository
    (#269 slice 3, ADR-0053 D4, `product/distil.py`) — BEFORE the documents are read on the same
    tick, so what was distilled is ingested and searchable at once.

    The conversation lines are the product's recall index, refreshed here from the transcript —
    every registry project of the product and their rows from before the move — and the context
    repository is the product role's own checkout, as the documents' pass reads it. Returns the
    pass's sentence, or a word: "off" (no product role), "no-context" (no checkout)."""
    from beeverforge.memory import recall, transcript
    from beeverforge.paths import project_memory_dir
    from beeverforge.product.distil import distil
    from beeverforge.product.index.retrieval import said_of
    from beeverforge.product.module import ProductModule
    from beeverforge.product.sessions import take_summaries_out

    try:
        project = ProjectRegistry().get(inp.project)
    except KeyError:
        return "off"
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True):
        return "off"
    try:
        module = ProductModule(project, via="api")
        ctx = module.context()
        if not ctx.available or not ctx.docs_path:
            return "no-context"
        try:
            take_summaries_out(project, module=module)
        except Exception as exc:  # noqa: BLE001 — still noted, and the next round asks again
            activity.logger.warning(
                "BEEVERFORGE_PRODUCT_SUMMARIES_NOT_TAKEN_OUT product=%s (%s) — the summaries of "
                "deleted private conversations are still in the context repository; every round "
                "asks again", inp.project, str(exc)[:200])
        recall.refresh(project.name, project_memory_dir(project),
                       partition=transcript.partition(project))
        report = distil(project, module=module, root=Path(ctx.docs_path), said=said_of(project),
                        budget_seconds=DISTIL_PASS_SECONDS)
    except Exception:  # noqa: BLE001 — a pass that failed is run again at the next tick
        activity.logger.warning("the conversations of %s could not be distilled", inp.project,
                                exc_info=True)
        return "failed"
    return f"{report.sentence()}; {_remember_conversations(project)}"


def _remember_conversations(project) -> str:
    """The same tick reads the conversations that have been quiet for half an hour for the role's
    memory of its people and its product (`product/remember.py`, lot 6, ADR-0060) - a second
    cheap-model pass OUTSIDE any turn, of its own bound. A pass that failed is a word and the next
    tick reads again; it never fails the distillation that ran before it."""
    from beeverforge.product.index.retrieval import said_of
    from beeverforge.product.remember import run

    try:
        return run(project, said=said_of(project), budget_seconds=DISTIL_PASS_SECONDS).sentence()
    except Exception:  # noqa: BLE001 - said, and read again at the next tick
        activity.logger.warning("BEEVERFORGE_PRODUCT_REMEMBER_FAILED the conversations of %s could "
                                "not be read for the role's memory", project.name, exc_info=True)
        return "memory: failed"


def _do_remember_more(inp: KnowledgeRefreshInput) -> dict:
    """ANOTHER PASS OF THE ROLE'S MEMORY, because the one before said lines were still unread
    (`product/remember.py`): the knowledge tick runs this again while `more` is true, bounded by
    the workflow, so a conversation that grew faster than one pass reads is caught up within the
    tick and not in a week. `{"said": the pass's sentence, "more": whether to run it again}`.
    It reads the recall index as the pass before left it - the lines said since are the next tick's.
    A pass that failed is `more: False` and a word: the tick that follows reads again."""
    from datetime import UTC, datetime, timedelta

    from beeverforge.product.index.retrieval import said_of
    from beeverforge.product.remember import read_lag, run

    try:
        project = ProjectRegistry().get(inp.project)
        # NOTHING DUE, NOTHING PAID: the pass inside the distillation has just measured the
        # backlog; when it left no line unread this one does not load the recall index again
        try:
            held = read_lag(project) or {}
        except Exception:  # noqa: BLE001 - an unread record is not 'nothing due'
            activity.logger.warning("BEEVERFORGE_PRODUCT_REMEMBER_LAG_UNREAD the record of the "
                                    "memory of %s could not be read; the pass reads", inp.project,
                                    exc_info=True)
            held = {}
        at = _the_moment(held.get("at"))
        if at is not None and not held.get("lines") and \
                (datetime.now(UTC) - at) < timedelta(hours=1):
            return {"said": "memory: nothing due", "more": False}
        report = run(project, said=said_of(project), budget_seconds=DISTIL_PASS_SECONDS)
    except Exception:  # noqa: BLE001 - said, and read again at the next tick
        activity.logger.warning("BEEVERFORGE_PRODUCT_REMEMBER_FAILED the conversations of %s could "
                                "not be read for the role's memory", inp.project, exc_info=True)
        return {"said": "memory: failed", "more": False}
    return {"said": report.sentence(), "more": bool(report.more)}


def _the_moment(ts):
    from datetime import UTC, datetime

    try:
        moment = datetime.fromisoformat(str(ts or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@activity.defn
async def tell_the_operators_the_memory_is_behind(inp: KnowledgeRefreshInput) -> None:
    """THE ROLE'S MEMORY IS A DAY OR MORE BEHIND ITS CONVERSATIONS after the tick has ended its
    passes: said once to the people who run this deployment, as the code map's being behind is
    (`tell_the_operators_the_map_is_behind`), in numbers and one moment, never a word anybody said.
    Once for as long as the backlog lasts (`remember.mark_told`); the record forgets it when the
    memory has caught up."""
    from beeverforge.observability import factory_health
    from beeverforge.product import remember
    from beeverforge.runtime import ready

    def _tell() -> None:
        project = ProjectRegistry().get(inp.project)
        hours = factory_health.thresholds()["product_memory_warn_hours"]
        record = remember.late(project, warn_hours=hours)
        if record is None:
            return
        # KEPT AS SAID ONLY WHEN A CHANNEL TOOK IT: a notice that did not go out is tried again at
        # the next tick
        if ready.tell_the_operators(project, "", ready.memory_behind_said(
                project, hours=hours, record=record)):
            remember.mark_told(project)

    await asyncio.to_thread(_tell)


@activity.defn
async def remember_conversations(inp: KnowledgeRefreshInput) -> dict:
    """The role's memory read again while it is behind - a cheap model call per span, so it
    HEARTBEATS between them (`_turning`): a worker that dies mid-pass is noticed within the
    workflow's heartbeat, not at the activity's ceiling."""
    return await _turning(lambda _abandoned: _do_remember_more(inp), f"memory of {inp.project}")


@activity.defn
async def distil_conversations(inp: KnowledgeRefreshInput) -> str:
    """#269 slice 3 — the product's quiet conversations distilled, on the knowledge refresh's tick,
    before its documents are read. Bounded and best-effort, like the documents' pass."""
    return await asyncio.to_thread(lambda: _do_distil_conversations(inp))


#: Where a sweep remembers what it already reported. The metrics table, because it is already
#: there, already read by the panel, and survives the worker being replaced — which an in-process
#: memory does not, and a sweep that forgets on every deploy re-reports everything.
_SWEEP_KIND = "product_sweep"

#: What the tech-lead's last round already said. Same mechanism as the sweep's memory and for the
#: same reason: a watcher with no memory repeats itself, and a channel that repeats itself is one
#: nobody reads on the hour that matters.
_WATCH_KIND = "techlead_watch"

#: TWO memories now ride this kind, one per thing the hourly round remembers, so every reader of it
#: must say WHICH. Read by kind alone, the orphan repair's row is the newest `techlead_watch` row
#: on the rounds that follow a repair, it carries no `said`, and the watcher would read it as "I
#: have never mentioned anything" — repeating every standing finding on the hour.
_WATCH_ROLE = "_watch_"
_REPOINT_ROLE = "_repoint_"


def _watch_history(project_name: str) -> dict[str, float]:
    """`finding key → how far it had gone when we last mentioned it`."""
    try:
        from beeverforge.api.metrics_view import scan_records

        rows = [r for r in scan_records()
                if r.get("kind") == _WATCH_KIND
                and str(r.get("role") or _WATCH_ROLE) == _WATCH_ROLE
                and str(r.get("pk") or r.get("project") or "") == project_name]
        if not rows:
            return {}
        rows.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
        raw = (rows[0].get("extra") or {}).get("said") or ""
        out: dict[str, float] = {}
        for part in str(raw).split("|"):
            key, _, value = part.rpartition("=")
            if key:
                try:
                    out[key] = float(value)
                except ValueError:
                    continue
        return out
    except Exception as exc:  # noqa: BLE001
        # No memory means every round reports everything again — noisy, but never silent, which is
        # the right way round for this failure. Still worth saying so somebody can fix it.
        activity.logger.warning("techlead watch: could not read what the last round said (%s) — "
                                "this round may repeat itself", exc)
        return {}


def _remember_watch(project_name: str, said: dict[str, float]) -> None:
    try:
        from datetime import UTC, datetime

        from beeverforge.observability.metrics import MetricRecord

        _metrics_sink().record(MetricRecord(
            project=project_name, ticket=_WATCH_ROLE, ts=datetime.now(UTC).isoformat(),
            kind=_WATCH_KIND, role=_WATCH_ROLE,
            extra={"said": "|".join(f"{k}={v}" for k, v in sorted(said.items()))}))
    except Exception as exc:  # noqa: BLE001 — remembering is an optimisation, never the job
        activity.logger.warning("techlead watch: could not record what it said for %s (%s) — the "
                                "next round may repeat it", project_name, exc)


#: A row that says only "this store took a write". It records no sweep and carries no findings, so
#: every reader of `_SWEEP_KIND` skips it; its whole job is to give the NEXT round's read something
#: to come back with, since a read that returns nothing proves nothing.
_SWEEP_PROBE = "probe"


def _sweep_rows(project_name: str) -> list[dict] | None:
    """This project's sweep memory, newest first — or `None` when the read proved nothing.

    THREE ANSWERS, NOT TWO, because one caller cannot live on two. `scan_records` degrades to `[]`
    on a throttled scan, absent credentials or a table that is not there yet, which is the same
    shape as a store that has genuinely never been written. To the findings memory those two mean
    the same thing — report something twice. To the arrival they are opposites: one is a client who
    has never met this role, the other is a client who has been working with her for weeks.

    THE PROOF IS THE TABLE ANSWERING AT ALL, not this project having a row in it. The table is
    shared by every project, every job, every agent run and every client message, so a completely
    empty return is the one state a failed read cannot be told apart from — and a return with any
    row in it is a read that demonstrably works, which makes the absence of this project's rows an
    observation rather than a guess.
    """
    try:
        from beeverforge.api.metrics_view import scan_records

        rows = scan_records()
    except Exception as exc:  # noqa: BLE001
        activity.logger.warning("product sweep: could not reach the memory store for %s (%s)",
                                project_name, exc)
        return None
    if not rows:
        return None
    mine = [r for r in rows
            if r.get("kind") == _SWEEP_KIND
            and str(r.get("pk") or r.get("project") or "") == project_name
            and not (r.get("extra") or {}).get(_SWEEP_PROBE)]
    mine.sort(key=lambda r: str(r.get("ts") or ""), reverse=True)
    return mine


def _last_sweep_keys(project_name: str) -> list[str]:
    """What the previous sweep found, as `ticket:kind` fingerprints. `[]` on any trouble — the cost
    of forgetting is one repeated report, which is far cheaper than a sweep that fails."""
    rows = _sweep_rows(project_name)
    if rows is None:
        # An unreadable history means every finding looks NEW, so the sweep reports the whole
        # backlog as if it just appeared — the exact noise the "only what changed" rule prevents.
        activity.logger.warning("could not read what the last sweep reported for %s — this sweep "
                                "may repeat findings that are not new", project_name)
        return []
    if not rows:
        return []
    raw = (rows[0].get("extra") or {}).get("findings") or ""
    return [k for k in str(raw).split(",") if k]


def _sweep_history(project_name: str) -> dict | None:
    """The last sweep's snapshot of the board, `{}` when this project has provably never been
    swept, and `None` when the store proved nothing at all.

    A count on its own says how bad things are; the same count next to last week's says whether
    anybody is winning. That is the difference between a report and a trend, and it costs one extra
    field on a record already being written.

    THIS ROW IS ALSO THE ONLY COPY OF "I HAVE ALREADY INTRODUCED MYSELF TO THIS CLIENT", which is
    why its absence is split in two. Every other fact the sweep and the rounds remember is
    re-derived from live state every pass — the board says what is rotten, the corpus says what is
    promised, the ledger says what is unanswered — so losing one of those costs a repetition.
    Nothing anywhere says whether this role has ever spoken to this client. An absence read as "we
    have never met" is therefore not a repetition; it is a first-contact message to somebody who
    has been working with her for weeks."""
    rows = _sweep_rows(project_name)
    if rows is None:
        return None
    if not rows:
        return {}
    # A row that carried nothing is still a sweep that happened. The arrival is decided on the ROW
    # existing, never on what it holds, or a memory row that lost its fields greets the client
    # again on the strength of its own emptiness.
    return (rows[0].get("extra") or {}) or {"backlog": ""}


def _probe_sweep_memory(project_name: str) -> None:
    """Leave behind a row that says only "this store took a write".

    A round that cannot tell an empty memory from an unreadable one never introduces itself, and
    for a client whose factory has recorded nothing yet that state would otherwise be permanent —
    nothing else would put a first row in the table for them, and the arrival would be owed for
    ever. The next round reads this one, which is the read proving itself, finds no sweep recorded,
    and arrives one cadence late. That delay is the entire price of never greeting a stranger who
    is not one."""
    try:
        from datetime import UTC, datetime

        from beeverforge.observability.metrics import MetricRecord

        _metrics_sink().record(MetricRecord(
            project=project_name, ticket="_sweep_", ts=datetime.now(UTC).isoformat(),
            kind=_SWEEP_KIND, role="_sweep_", extra={_SWEEP_PROBE: "1"}))
    except Exception as exc:  # noqa: BLE001 — a probe must never fail the schedule it rides on
        activity.logger.warning("product sweep: could not probe the memory store for %s (%s) — "
                                "this project's arrival stays owed", project_name, exc)


def _remember_sweep(project_name: str, keys: list[str], ts: str, backlog: int = 0) -> None:
    try:
        from beeverforge.observability.metrics import MetricRecord

        _metrics_sink().record(MetricRecord(
            project=project_name, ticket="_sweep_", ts=ts, kind=_SWEEP_KIND, role="_sweep_",
            extra={"findings": ",".join(keys), "backlog": str(backlog)}))
    except Exception as exc:  # noqa: BLE001 — remembering is an optimisation, never the job
        # Except for the one fact this row is the only copy of. A lost findings list costs a
        # repeated report; a lost FIRST row costs a client their second first-contact message,
        # because nothing else records that this role has already arrived.
        activity.logger.error("BEEVERFORGE_PRODUCT_SWEEP_UNREMEMBERED project=%s (%s) — this round "
                              "is not "
                              "in the memory; the next one repeats it, and if this was the arrival "
                              "it introduces itself again", project_name, exc)


@activity.defn
async def product_sweep(project_name: str) -> str:
    """The product role's scheduled look at the board, posted to its own channel (ADR-0019).

    READ-ONLY, on a schedule exactly as it is on request: this role has the least context precisely
    when it is told to look at everything at once, and a card it moved at 6am is a card somebody
    has to un-move.

    STAYS QUIET WHEN THERE IS NOTHING TO SAY. A daily message that says "nothing out of place" every
    day for three weeks trains people to skip it, and then it is invisible on the day it matters.
    """
    if await _of_a_project_not_held(project_name):
        return "no-project"

    def _do() -> str:
        from datetime import UTC, datetime

        from beeverforge.product.module import ProductModule
        from beeverforge.product.voice import triage_report

        project = ProjectRegistry().get(project_name)
        cfg = getattr(project, "product", None)
        # `channel_destination`, not a bare coordinate (C-25 review): the coordinate was one
        # vendor's rule, and it silenced every panel-channel deployment — provider shipped, gate
        # never passed.
        if cfg is None or not getattr(cfg, "enabled", True) \
                or not channel_destination(project, product=True):
            return "off"

        module = ProductModule(project)

        # THE FIRST SWEEP IS AN ARRIVAL, not a report. Nobody has met this role yet, and a first
        # message that opens with six board findings is a stranger handing you a list.
        from beeverforge.adapters.channel import build_channel

        channel = build_channel(project)
        history = _sweep_history(project_name)
        if history is None:
            # THE ONE THING THIS SWEEP MAY NOT GUESS. A store that answered nothing at all looks
            # exactly like one that has never been written, and reading the second as the first
            # sends a client who has been working with this role for weeks her first-contact
            # message — every cadence, for as long as the read stays broken.
            #
            # NOTHING IS SAID AT ALL on such a round, not merely the arrival. Every message below
            # is gated on a memory in the table that just answered nothing: the report would
            # restate the whole backlog as new, and the follow-through dedupes against a ledger in
            # the same table. Skipping the round costs a week of latency and no facts — the board,
            # the corpus and the ledger are all re-read next pass — while the two repairs that
            # cannot wait a week (the proposal rescue, the orphaned cards) ride the HOURLY round.
            activity.logger.error(
                "BEEVERFORGE_PRODUCT_SWEEP_MEMORY_UNPROVEN project=%s — the memory store answered "
                "nothing, so this round cannot tell a new client from one it has already met; "
                "saying nothing this pass", project_name)
            _probe_sweep_memory(project_name)
            return "memory-unproven"
        if not history:
            # POST FIRST, remember after: a non-empty history routes every later sweep to the
            # triage path, so committing the marker before a failed intro would mean the client's
            # first-ever message from this role is a bare board report a cadence later. A dropped
            # intro leaves history empty and the next sweep introduces again.
            if not _product_post(channel, project, cfg, module.introduce()):
                return "intro-dropped"
            _remember_sweep(project_name, [], datetime.now(UTC).isoformat())
            return "introduced"

        report, error = module.triage_board()
        if report is None:
            activity.logger.warning("product sweep: %s could not read the board (%s)",
                                    project_name, error)
            return "unreadable"

        # ONLY WHAT IS NEW. Without this the same findings arrive every single run until somebody
        # fixes them, which is how a scheduled report becomes wallpaper — and then it is invisible
        # on the day it says something that matters.
        previous = _last_sweep_keys(project_name)
        fresh = report.since(previous)

        # ── FOLLOW THROUGH runs on EVERY sweep that could read the board — including the quiet
        # ones. It used to sit behind the freshness returns below, which coupled closing, chasing
        # and "está pronto" to whether NEW rot appeared that week: the week somebody finally wrote
        # the missing criteria was, by construction, a week with nothing new — so the question
        # stayed open for ever and the thank-you was never said. Quiet weeks are exactly when
        # follow-through is the only thing worth doing.
        followed = _product_followup(project, module, report, cfg)

        if not fresh.observations:
            # Nothing needed posting, so remembering the keys claims nothing about the channel —
            # it only prunes resolved findings and refreshes the backlog count.
            _remember_sweep(project_name, report.keys(), datetime.now(UTC).isoformat(),
                            backlog=len(report.observations))
            if not previous:
                return f"clean {followed}"   # first look, nothing wrong: no report to post
            return f"nothing-new {followed}"

        # what did NOT change is reported as counts, not re-listed: a backlog must not vanish by
        # standing still, and forty repeated ticket numbers are what nobody reads twice
        seen = set(previous)
        standing: dict[str, int] = {}
        for o in report.observations:
            if f"{o.ticket}:{o.kind}" in seen:
                standing[o.kind] = standing.get(o.kind, 0) + 1

        from beeverforge.product import events

        text = triage_report(fresh, language=events.language_of(project),
                             agent_name=getattr(cfg, "agent_name", "") or "",
                             standing=standing)
        # The keys commit ONLY after the report lands. Committed first, a dropped post turned
        # every fresh finding into "standing" for the next sweep — reported to nobody, ever,
        # with the loop that would heal it blinded by its own memory.
        if not _product_post(channel, project, cfg, text):
            return f"report-dropped:{len(fresh.observations)} {followed}"
        _remember_sweep(project_name, report.keys(), datetime.now(UTC).isoformat(),
                        backlog=len(report.observations))
        return f"reported:{len(fresh.observations)} {followed}"

    try:
        return await asyncio.to_thread(_do)
    except Exception:  # noqa: BLE001 — a sweep must never fail a schedule into a retry storm
        activity.logger.exception("product sweep failed for %s", project_name)
        return "error"

def _invite_the_client_to_look(project, inp) -> None:
    """The client's half of a green deploy: their words, their channel, the same address (#122).

    ADDITIVE AND SILENT. No product module, no channel, no client — no message, and the operator
    already has theirs. This is why the invitation is published from the deploy watch rather than
    from `product/`: a capability that only exists when an optional module is switched on is the
    defect this card was opened for, one layer up.

    IT NAMES THE TICKET WHEN THERE IS NO REQUIREMENT BEHIND IT. The client-facing delivery loop
    opens only for work filed FROM a requirement, and a ticket somebody dragged into TO-DO — the
    ordinary way a team adopting this works — never opens one. Keying the invitation off that loop
    would have made it unreachable for exactly the flow the pilot runs.

    NEVER RAISES: the deploy happened and the operator was told. Nothing about the second audience
    may cost the first one its message."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True):
        return
    destination = channel_destination(project, product=True)
    if not destination:
        return  # no client to tell; the operator's notification already went out
    try:
        from beeverforge.adapters.channel import build_channel
        from beeverforge.product import events, voice

        # THE TITLE, NOT THE NUMBER — and best-effort, because a tracker that will not answer must
        # cost the client a vaguer sentence, never the message.
        what = ""
        try:
            what = str(getattr(_tracker_for(project).get_ticket(inp.issue), "title", "") or "")
        except Exception as exc:  # noqa: BLE001
            activity.logger.info("could not read #%s's title for the client's invitation (%s)",
                                 inp.issue, str(exc)[:120])
        text = voice.deploy_invitation(what=what, url=inp.url,
                                       language=events.language_of(project))
        _product_post(build_channel(project), project, cfg, text)
    except Exception as exc:  # noqa: BLE001 — the client half is additive, never load-bearing
        activity.logger.warning(
            "could not invite the client to look at %s#%s on %s (%s) — the operator was told",
            inp.project, inp.issue, inp.env, str(exc)[:160])


def _product_post(channel, project, cfg, text: str, *, asks: str = "") -> bool:
    """Say it to the product's room AND remember having said it — but only what was actually said.

    Every proactive post — the introduction, the triage report, a delivery notice, a question, a
    chase — went out through bare `channel.say` and into no record at all. So when a person
    answered her question, the first turn of that conversation (HER question) was the one turn her
    memory did not hold: she asked, was answered, and did not know what about. Keyed by where it
    was posted (`channel_destination`): the product's room — the project's name on the panel, the
    add-on's own address on a chat add-on, which is where that add-on keys a bare message too.

    THROUGH THE DOOR, NOT BESIDE IT (#267 slice 3, ADR-0051 D13). A post that went straight to the
    channel landed in the room whenever it was sent — in the middle of somebody's answer being
    written. It goes through the room's conversation now (`events.to_room` → `door.announce`),
    recorded the moment the door takes it and published when its turn comes, like every other
    proactive message; a
    transport shows what its conversations publish (the panel's socket; a chat add-on through
    `door.watch`). `channel` is kept for the callers that hand one over, and no longer spoken
    through.

    Returns whether the door TOOK it — never raises. THE ONE SEAM every caller must gate its
    record on: a post the door did not take leaves no ledger row at the call site, so the item
    stays eligible for the next sweep instead of being remembered as asked/announced/reported to
    a room that never heard it (ADR-0021 — memory closes on observation, never on self-report).

    `asks` is what the post asks (`product/last_asked.py`): a platform question names itself, so
    a bare yes right after it answers it."""
    from beeverforge.product import events

    del channel, cfg  # the product's room is read from the project, like every other gate here
    if not events.to_room(project, text, asks=asks):
        activity.logger.error(
            "BEEVERFORGE_PRODUCT_POST_DROPPED project=%s channel=%s chars=%d — the door did not "
            "take it; the item stays eligible for the next sweep",
            getattr(project, "name", ""), events.room_of(project), len(text))
        return False
    return True


def _product_followup(project, module, report, cfg) -> str:
    """Close what the board resolved, apply again what was not announced, land what was proposed.

    Separated from the sweep body because it is a different job with a different failure mode: the
    report going wrong makes a message worse, this going wrong makes her forget, and the second is
    the one that has to be visible."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, waiting
    from beeverforge.product import followup

    ledger = loop_store.read(project.name)
    open_now = waiting(ledger, owner=followup.OWNER)

    # 1. CLOSE what the world resolved. A question whose finding is gone was answered by the world,
    #    which is the only kind of answer that counts (see followup.py).
    settled = _the_board_answered(project, ledger, open_now, report)
    # 2. WHAT GOT DELIVERED IS THE CARD'S DOOR'S TO SAY, NEVER THIS SWEEP'S (#414). Every way a card
    #    reaches Done — its job's settle at the merge, the box's hand-back at its last stage, a
    #    person's close, a close observed on the vendor's own screen — is a transition whose
    #    `Loops("deliver")` announces what the card completes, to the conversation its requester
    #    asked in, recorded once per card; THE DELIVERY LOOP CLOSES AND THE ACCEPTANCE LOOP OPENS
    #    there (ADR-0025). This sweep was the catch-all beside it, a second announcer reading the
    #    board; its second chance is the door's own now — `converge`, which applies again an
    #    announcement the board or the conversation did not take, as the hourly round does.
    asking = {x.key for x in waiting(ledger, owner=followup.OWNER) if x.kind == ACCEPTANCE}
    _the_door_converges(project)
    ledger = loop_store.read(project.name)
    accepting = [x for x in waiting(ledger, owner=followup.OWNER)
                 if x.kind == ACCEPTANCE and x.key not in asking]

    # THE PLATFORM WRITES NO QUESTION AND NO REMINDER in a conversation (record 0065): the role is
    # told at the next message what is still unanswered.

    # 3. LAND any proposal that is not in the base yet (ADR-0032) — also run on the HOURLY
    #    tech-lead rounds (see techlead_watch), because this failure is client-visible within one
    #    message while this sweep's cadence is a week.
    _land_product_proposals(project, token=module.token or "")

    return f"closed:{len(settled)} accepting:{len(accepting)}"


def _the_board_answered(project, ledger, open_now, report) -> list:
    """Close the product role's QUESTIONS the board resolved — a question whose finding is gone was
    answered by the world, the only kind of answer that counts (`followup.answered`). Returns the
    rows written.

    APART FROM THE SWEEP ON PURPOSE (#414): these are the role's questions about the board, not a
    promise about a card. The door's guard reads a function that names a card's loops (a
    delivery, a card question) and closes a loop as a promise kept beside the door; this one names
    neither, so it is seen for what it is, and a delivery closed here would be seen too."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import close_by_observation
    from beeverforge.product import followup

    live = {f"{o.ticket}:{o.kind}" for o in report.observations}
    settled = close_by_observation(ledger, followup.answered(open_now, live))
    if settled:
        loop_store.write(project.name, settled)
    return settled


def _the_door_converges(project) -> list[str]:
    """`lifecycle.converge`, on the weekly sweep: what the card's door applied and the world did
    not take — a delivery the board could not be read for, an announcement the conversation
    refused — applied again, logged. The sweep's second chance for a delivery is the door's own
    (#414). Never raises: the sweep's other steps are not its price."""
    try:
        from beeverforge.lifecycle import converge

        said = converge(project)
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("the weekly sweep could not converge the card door (%s)",
                                str(exc)[:160])
        return []
    for line in said:
        activity.logger.info("card transition converged: %s", line)
    return said


def _land_product_proposals(project, *, token: str | None = None) -> list[str]:
    """Get every `req/*` proposal branch INTO the docs base (ADR-0032 recovery). Never raises.

    An unmerged proposal is client-visible within ONE message — the role denies its own
    requirement ("não encontrei o requisito N") until the branch lands — so this repair cannot
    ride only the weekly product sweep: that left up to seven days of denial, and none at all
    while the board was unreadable (the sweep skips follow-through entirely then). It runs on the
    HOURLY tech-lead rounds too, deliberately decoupled from both the board read and the sweep.

    IT RAN EVERY ROUND AND SWEPT NOTHING, and a live Azure deployment said so hourly for a day:
    `BEEVERFORGE_PRODUCT_SWEEP_NO_FORGE repo=<the docs repository>`. #95 gave the sweep four
    acts that each name a repository and #97 gave the module an adapter that can, but this call
    site — the only one there is — went on handing it a `token` the sweep accepts and ignores, so
    it answered `None` before looking at a single branch. `land_open_proposals`' own docstring
    named the fix and named this file as the one it could not edit; this is that edit. The adapter
    is the MODULE's, so the sweep reads the documentation repository with this project's own
    credential on whatever forge the project runs — which is what the port was for."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) or not getattr(cfg, "docs_repo", ""):
        return []
    try:
        from beeverforge.product.authoring import land_open_proposals
        from beeverforge.product.corpus import PROPOSED
        from beeverforge.product.module import ProductModule

        # ONE module for both arguments, built with the token the caller already resolved: `.token`
        # still falls back to the deployment's credential when it is given none, and `_forge()`
        # offers that same token to the registry — whose Azure row refuses an ambient one and mints
        # its own, which is why offering it is right on every row.
        module = ProductModule(project, token=token)
        rescued = land_open_proposals(
            docs_repo=cfg.docs_repo,
            forge=module._forge(),
            token=module.token or "",
            base=getattr(cfg, "docs_branch", "main"),
            # the folder a proposal may touch and still land unattended (#265 §6.4): the one the
            # product declares, never a guess — an unreadable context keeps the default, and a
            # proposal in another folder is then left open and said, never merged
            requirements_dir=module.context().requirements_dir,
            # the review request it opens is read in the project's language (#535)
            language=getattr(project, "language", None),
            # …and no new text is put under a decision taken about the one before it
            settled=frozenset(r.number for r in module.context().corpus.requirements
                              if r.status != PROPOSED))
        if rescued:
            activity.logger.warning("BEEVERFORGE_PRODUCT_PROPOSAL_RESCUE project=%s landed %s "
                                    "proposal(s) into the base: %s",
                                    getattr(project, "name", ""), len(rescued),
                                    ", ".join(rescued))
        # `None` is the sweep's word for "I did not run", and it says that itself, at ERROR, naming
        # the repository — repeating it here would only double the line an operator greps for. What
        # THIS function answers is what landed, and the annotation has always said so.
        return rescued or []
    except Exception as exc:  # noqa: BLE001 — a rescue never breaks the round it rides on
        # A rotated token, a renamed docs repo or a worker image without `gh` makes this raise on
        # EVERY hourly round, and the client meets the failure inside one message: the role denies
        # its own requirement. Unnamed and uncaused, that is one warning an hour that nobody can
        # act on and no alert can be built from — the same silence the orphan repair below already
        # had to be taught out of.
        activity.logger.error("BEEVERFORGE_PRODUCT_PROPOSAL_LAND_FAILED project=%s (%s) — open "
                              "proposals "
                              "are not in the base, so the role denies requirements it wrote",
                              getattr(project, "name", ""), exc, exc_info=True)
        return []


#: How many facts one memory row carries before the rest are dropped. A row is one DynamoDB item;
#: unbounded it eventually exceeds the item limit, the write starts failing, and a memory that
#: cannot be written is a client who hears the same announcement every hour. It bounds ONE round's
#: delta, not the memory — dropping is loud (see `_remember_repoint`) because a dropped fact is a
#: repair nobody will ever be told about.
_REPOINT_MEMORY_LIMIT = 500


def _repoint_facts(raw) -> list[tuple[str, int | None]]:
    """`card:requirement` pairs out of one stored field.

    A bare `510` is the FIRST shape this memory was written in, when the card alone was the key.
    Rows in that shape exist in the live table, and the requirement such an entry was announced at
    is the one the same row recorded as repaired — so the caller resolves it there rather than
    dropping it, which would re-announce a repair the client already heard about.

    THE CARD IS THE PROVIDER'S OWN STRING (C-05). It was `int(card)` behind an `.isdigit()` filter,
    so a `CONT-412` board's every fact was skipped on read AND could never be written — the memory
    was structurally empty on any tracker that does not number its tickets, and a memory that is
    always empty announces every repair for ever. Rows already in the live table are numeric and
    read back as `"510"`, which is exactly what `Ticket.number` carries for the same card, so the
    shapes meet without a migration."""
    out: list[tuple[str, int | None]] = []
    for part in str(raw or "").split("|"):
        card, _, requirement = part.partition(":")
        if not card.strip():
            continue
        out.append((card.strip(), int(requirement) if requirement.strip().isdigit() else None))
    return out


def _repoint_memory(project_name: str) -> tuple[dict[str, int], set[tuple[str, int]]]:
    """`{card: the requirement it now cites}` for every repair made, and every `(card, requirement)`
    the client has actually been told about.

    TWO FACTS, NOT ONE, and the whole point is that they can disagree: the repair is observed from
    the board write, the announcement only from the channel confirming the post. Collapsed into a
    single "done" flag, a repair whose message was dropped is either announced twice or never — and
    never is the one that ships silently, because the repair is idempotent and the second run finds
    nothing left to notice.

    THE PAIR IS THE KEY, NOT THE CARD. Supersession recurs — this client's chain already runs
    0002→0004→0006, three replacements in one day — so a card being repointed a SECOND time is the
    ordinary course of things, not an edge. Keyed by the card alone, that second repair counts as
    already announced the moment it is made: thirteen cards move onto a promise the client has never
    heard named, carrying criteria written against a text two supersessions old, and the paragraph
    that is the whole point of the message is never said.

    EVERY ROW, NOT THE NEWEST. A row is a DELTA of what one round learned and the memory is their
    union. `scan_records` swallows its own failures and returns `[]`, so an unreadable table is
    indistinguishable here from an empty one; read as a snapshot, the next round's write would
    REPLACE a row recording repairs the client was never told about — and nothing could rediscover
    them, the cards having stopped being orphans the moment they were repaired. Accumulated, a read
    that came back empty costs a round's delay and at worst one repeated sentence, never a fact.
    """
    repaired: dict[str, int] = {}
    announced: set[tuple[str, int]] = set()
    try:
        from beeverforge.api.metrics_view import scan_records

        rows = [r for r in scan_records()
                if r.get("kind") == _WATCH_KIND
                and str(r.get("role") or "") == _REPOINT_ROLE
                and str(r.get("pk") or r.get("project") or "") == project_name]
        rows.sort(key=lambda r: str(r.get("ts") or ""))
        for row in rows:
            extra = row.get("extra") or {}
            # oldest → newest, so the citation in force is the LAST repair recorded for that card
            here = {c: r for c, r in _repoint_facts(extra.get("repaired")) if r is not None}
            repaired.update(here)
            for card, requirement in _repoint_facts(extra.get("announced")):
                resolved = requirement if requirement is not None else here.get(card)
                if resolved is not None:
                    announced.add((card, resolved))
        return repaired, announced
    except Exception as exc:  # noqa: BLE001
        # Forgetting here is not silence: the repair still runs (it is idempotent), the rows stay
        # where they are, and the client is told again or told next hour. Repeating an announcement
        # is the harmless side of this failure, which is why it is the side it falls on — and it is
        # only harmless because the write below never replaces what this read could not see.
        activity.logger.warning("BEEVERFORGE_PRODUCT_ORPHANS_MEMORY_UNREAD project=%s (%s) — the "
                                "client "
                                "may hear about one of these repairs twice", project_name, exc)
        return repaired, announced


def _UNSTORABLE(ref: str) -> bool:
    """Whether a ref cannot survive this memory's `card:req|card:req` encoding."""
    return "|" in str(ref) or ":" in str(ref)


def _remember_repoint(project_name: str, repaired: dict[str, int],
                      announced: set[tuple[str, int]]) -> None:
    """Append what THIS round learned. One row is a delta; `_repoint_memory` unions them.

    DELTAS, NOT A SNAPSHOT, because a snapshot row supersedes the memory: a round whose read came
    back empty for any reason would erase repairs nobody has been told about, and a repaired card is
    no longer an orphan for a later round to rediscover. This one's facts exist nowhere else once
    the board is repaired, so the row is the only copy.

    WHICH IS NOT A LICENCE FOR THE SIBLINGS TO SNAPSHOT. `_watch_history` and `_last_sweep_keys`
    hold facts that ARE re-derived from live state every round, so a lost row there costs a
    repetition — but the row `_last_sweep_keys` reads is also the only record that this role has
    already introduced itself to this client, and that fact is derived from nothing at all. What
    makes a memory safe to lose is never the mechanism; it is what the round does with the answer,
    and the arrival is guarded where that decision is made (see `_sweep_history`)."""
    if not repaired and not announced:
        return
    try:
        from datetime import UTC, datetime

        from beeverforge.observability.metrics import MetricRecord

        # A REF THAT WOULD CORRUPT THE ROW IS DROPPED LOUDLY, not written. `|` and `:` are this
        # field's own punctuation, and a provider free to issue arbitrary strings may put either in
        # a ticket id — one such ref would not merely lose itself, it would split into two
        # unrecognisable facts and desynchronise the whole memory.
        illegal = sorted({c for c in repaired if _UNSTORABLE(c)}
                         | {c for c, _ in announced if _UNSTORABLE(c)}, key=ref_sort_key)
        if illegal:
            activity.logger.error("BEEVERFORGE_PRODUCT_ORPHANS_MEMORY_UNSTORABLE project=%s "
                                  "cards=%s — these refs carry this memory's own separators, so "
                                  "they cannot be remembered and will be announced again",
                                  project_name, ",".join(ref_label(c) for c in illegal))
        repaired = {c: r for c, r in repaired.items() if not _UNSTORABLE(c)}
        announced = {(c, r) for c, r in announced if not _UNSTORABLE(c)}
        if not repaired and not announced:
            return
        kept_repaired = dict(sorted(repaired.items(),
                                    key=lambda kv: ref_sort_key(kv[0]))[:_REPOINT_MEMORY_LIMIT])
        kept_announced = sorted(announced,
                                key=lambda pair: ref_sort_key(pair[0]))[:_REPOINT_MEMORY_LIMIT]
        dropped = (len(repaired) - len(kept_repaired)) + (len(announced) - len(kept_announced))
        if dropped:
            activity.logger.error("BEEVERFORGE_PRODUCT_ORPHANS_MEMORY_FULL project=%s dropped=%d "
                                  "fact(s) "
                                  "— those cards were repaired and nobody will be told",
                                  project_name, dropped)
        extra = {}
        if kept_repaired:
            extra["repaired"] = "|".join(f"{c}:{r}" for c, r in kept_repaired.items())
        if kept_announced:
            extra["announced"] = "|".join(f"{c}:{r}" for c, r in kept_announced)
        _metrics_sink().record(MetricRecord(
            project=project_name, ticket=_REPOINT_ROLE, ts=datetime.now(UTC).isoformat(),
            kind=_WATCH_KIND, role=_REPOINT_ROLE, extra=extra))
    except Exception as exc:  # noqa: BLE001 — remembering is an optimisation, never the job
        activity.logger.warning("could not record the card repairs for %s (%s) — the next round "
                                "may announce them again", project_name, exc)


#: What the client hears when cards that cited a retired requirement were put back on the live one.
#: THE POINT OF THE MESSAGE is the second paragraph: the criteria on those cards were written
#: against a text that is no longer the promise, and the person who accepted the new promise is the
#: only one who can say whether they still want what those cards describe. Announcing the repair
#: without that is bookkeeping nobody needed to read.
#:
#: It names the requirement in force and the cards, and nothing else — the retired number, the
#: mapping and the writes are in the operator log, where somebody is paid to care about them.
_ORPHANS_REPOINTED = {
    "pt-BR": {
        "one": ("{head}Fiz um acerto por conta própria, e vocês precisam saber antes de qualquer "
                "trabalho começar: uma frente ainda se apoiava num texto anterior, que já não "
                "vale — passou a se apoiar no requisito {new}, que é a promessa em vigor "
                "({cards}).\n\nO que ela diz que precisa ser verdade para dar por pronta continua "
                "escrito como estava, do tempo do texto anterior. Não mexi nisso de propósito: "
                "mudaria o que vai ser construído, e isso é decisão de vocês. Se já não fizer "
                "sentido do jeito que está, é só dizer."),
        "many": ("{head}Fiz um acerto por conta própria, e vocês precisam saber antes de qualquer "
                 "trabalho começar: {n} frentes ainda se apoiavam num texto anterior, que já não "
                 "vale — passaram a se apoiar no requisito {new}, que é a promessa em vigor "
                 "({cards}).\n\nO que cada uma delas diz que precisa ser verdade para dar por "
                 "pronta continua escrito como estava, do tempo do texto anterior. Não mexi nisso "
                 "de propósito: mudaria o que vai ser construído, e isso é decisão de vocês. Se "
                 "alguma já não fizer sentido do jeito que está, é só dizer."),
    },
    "en": {
        "one": ("{head}I made a correction on my own, and you should know before any work starts: "
                "one piece of work still rested on an earlier text that no longer holds — it now "
                "rests on requirement {new}, which is what we promise today ({cards}).\n\n"
                "What it says has to be true before we call it done is still written the way it "
                "was, from back when the text was the other one. I left that alone on purpose: "
                "rewriting it would change what gets built, and that is your call. If it no "
                "longer makes sense as it stands, just say so."),
        "many": ("{head}I made a correction on my own, and you should know before any work "
                 "starts: {n} pieces of work still rested on an earlier text that no longer "
                 "holds — they now rest on requirement {new}, which is what we promise today "
                 "({cards}).\n\nWhat each of them says has to be true before we call it done is "
                 "still written the way it was, from back when the text was the other one. I "
                 "left that alone on purpose: rewriting it would change what gets built, and "
                 "that is your call. If any of them no longer makes sense as it stands, just "
                 "say so."),
    },
}


def _card_ref(ref: str) -> str:
    """The card a `WriteResult` is about, from the `#510` its writer put in `ref`. `""` when the
    result names nothing — which pairs with no orphan, so an unnamed write is never announced.

    THE PROVIDER'S OWN STRING (C-05), and this used to reduce it to the digits it contained. That
    was not merely wrong for a `CONT-412` board, which it silently dropped: the cards it produced
    were INTS and the orphans it was matched against are `Ticket.number`, which is a `str`. So
    `card in written` compared a string to a set of integers and was FALSE on every board, on every
    vendor — the repair ran, and every round reported "clean" and blamed a race that had not
    happened. Measured before this line changed: two cards repaired, nothing remembered, nothing
    said, `BEEVERFORGE_PRODUCT_ORPHANS_UNPAIRED` logged about a window that never opened."""
    return str(ref or "").strip().lstrip("#").strip()


def _repointed_text(cards: list[str], requirement: int, *,
                    language: str | None, agent_name: str) -> str:
    """The sentence for ONE requirement in force, and the cards that now rest on it.

    Both templates say "a promessa em vigor" in the singular because that is what is true of any one
    card. A round that repairs two retired chains — ordinary, since chains are independent and the
    debt also accumulates across rounds whose post was dropped — earns two sentences, not a list of
    numbers glued into a sentence written for one. Taking the requirement as an argument is what
    makes the plural unwritable rather than merely unwritten."""
    from beeverforge.product.voice import _pick

    # the client's phrasebook resolves the code by its variant (#491): `pt` read this in English
    table = _pick(_ORPHANS_REPOINTED, language)
    # SORTED AS REFS AND RENDERED AS THE PROVIDER WRITES THEM (C-05). `sorted` on strings puts
    # "#10" before "#9", and `f"#{c}"` turns a Jira `CONT-412` into `#CONT-412` — punctuation
    # nobody on that board uses and a ref a reader cannot paste back.
    ordered = sorted(cards, key=ref_sort_key)
    return table["one" if len(ordered) == 1 else "many"].format(
        head=f"{agent_name}: " if agent_name.strip() else "",
        n=len(ordered),
        new=requirement,
        cards=", ".join(ref_label(c) for c in ordered))


async def _offer_the_release_to_the_client(project, client) -> str:
    """Ask the client to try what is parked waiting to go live — the staging bridge (board #6).

    THE CADENCE IS THE POINT. The weekly product sweep is where every other follow-up lives; this
    one cannot be there, because a parked release HOLDS THE PIPELINE. The change is built, staging
    is green, and nothing moves until somebody looks — so a week of silence is a week of a factory
    that finished and did not ship, which is exactly the stall this platform exists to make
    impossible. Hourly, on the tech-lead's rounds, beside the other two repairs that earned the
    same argument.

    IT RUNS HERE AND POSTS THERE. The tech-lead's round is where the live workflows are already
    listed, so asking costs no second Temporal sweep — but the message goes to the PRODUCT channel
    through the one seam that reaches it. The two surfaces stay apart (ADR-0026); only the code
    that observes is shared.

    OPENED ONLY IF THE ASK LANDED, the rule the delivery announcement already learned the hard way:
    a loop recorded for a post nobody received turns the 20h chase into the client's first-ever
    message about the release — a reminder about something they were never told.

    AND THE PERSON WHO ASKED FOR IT HEARS IT WHERE THEY ASKED (#448 slice 4). The room is asked
    exactly as before; once it was, the card's requester is told in their own conversation
    (`events.to_try_at_the_stage`, once per run of the job), and only when they were is a second
    copy of the question opened there — so their answer, given where they asked, is read, and the
    room's turns never see their copy. Neither is asked again while either copy is open; a verdict
    that counts closes both (`engine._maybe_release`). A telling the door did not take opens no copy
    of theirs: the room's question is visible from their conversation too, so their answer still
    lands.

    THROUGH THE CARD'S DOOR (#448 slice 6, ADR-0055 amended 2026-10-05): each asking is the card's
    `staged`, whose ACT is the room's question — so a card the door refuses, or one it cannot read,
    is asked nothing, and a question that did not land records and opens nothing — and whose row
    opens the room's copy, tells the requester and opens theirs (`table.consequences`).
    """
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import waiting
    from beeverforge.product import events, followup, release

    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) \
            or not channel_destination(project, product=True):
        return ""     # no client to ask; the panel's operator path is untouched and still works
    try:
        pending = await release.parked_for_release(client, project.name)
    except Exception as exc:  # noqa: BLE001 — a round must not die because Temporal blinked
        activity.logger.info("release watch: could not list parked jobs (%s)", exc)
        return ""
    if not pending:
        return ""     # silent when there is nothing to ask — the expected case almost every hour

    from beeverforge.adapters.channel import build_channel

    channel = build_channel(project)
    ledger = await asyncio.to_thread(loop_store.read, project.name)
    open_now = waiting(ledger, owner=followup.OWNER)
    # ALREADY ASKED IS NOT ASK AGAIN. Without this the same release is announced every hour until
    # somebody answers — the fastest way to teach a client to mute the channel that is trying to
    # give them a release button.
    asked = {followup.is_release(x) for x in open_now}
    name = getattr(cfg, "agent_name", "") or ""
    # THE DEPRECATED FALLBACK. `staging_url` is one string on the DEPLOYMENT's registry, with no
    # command that writes it and no way to name more than one stage; the manifest declares an
    # address per environment and the job carries the answer back from the box that read it
    # (#122). Kept working for deployments that already set it, and said out loud when it is what
    # ends up being used, because a value nobody can find is a value nobody can correct.
    fallback = str(getattr(cfg, "staging_url", "") or "")
    tracker = _tracker_for(project)
    offered: set[str] = set()
    theirs = 0
    for issue, declared, run in pending:
        if str(issue) in asked:
            continue
        where = declared or fallback
        if not declared and fallback:
            activity.logger.info(
                "%s#%s has no `url:` in its manifest — falling back to the deployment's "
                "`staging_url`, which is deprecated", project.name, issue)
        requirement = followup.requirement_behind(issue, open_now)
        text = followup.release_question(
            requirement=requirement,
            where=where, agent_name=name,
            language=await asyncio.to_thread(events.language_of, project))

        def _the_room_is_asked(text: str = text, issue: str = str(issue)) -> str | None:
            """The asking's act: the room's question, posted — the transition is recorded only
            once it landed, so nothing is opened for a post nobody received. The line asks the
            release's acceptance (K2)."""
            from beeverforge.product.last_asked import ACCEPTANCE, mark

            asks = mark(ACCEPTANCE, f"release-{issue.lstrip('#')}")
            return None if _product_post(channel, project, cfg, text, asks=asks) else \
                "not landed"

        # THE CARD'S `staged`, ONE PER ASKING: its act asks the room, and its row opens the room's
        # copy, tells the requester (once per run) and opens THEIR copy only if they were told
        # (#448 slice 4) — a question of theirs recorded for a telling that never reached them would
        # be chased, in their conversation, as the first they ever heard of it
        moved = await asyncio.to_thread(
            lambda issue=issue, where=where, run=run, requirement=requirement,
            ask=_the_room_is_asked: transition(
                project, str(issue), CardEvent.STAGED, by="the tech-lead's round",
                facts={"asked_at": _now_iso(), "run": run, "where": where,
                       "requirement": requirement, "note": "",
                       "room": channel_destination(project, product=True)},
                act=ask, tracker=tracker))
        if moved.refused or moved.answer is not None:
            activity.logger.info("release watch: %s#%s was not asked (%s)", project.name, issue,
                                 moved.refused[:160] or moved.answer)
            continue
        said = dict(moved.effects)
        if said.get("loops:release:ask", "").startswith(("asked", "the room was asked")):
            offered.add(str(issue))
        theirs += said.get("loops:release:ask-theirs", "") == "asked them"
    # ONE ISSUE ASKED IN TWO PLACES IS ONE OFFER: the log and the count are of releases, not rows
    if offered:
        activity.logger.warning(
            "BEEVERFORGE_RELEASE_OFFERED project=%s issues=%s requesters=%d — the client was asked "
            "to try it; their answer is what releases", project.name, sorted(offered), theirs)
    return f"release-asked:{len(offered)}"


def _close_unfiled_of_retired(project) -> str:
    """The open loops of parts with no card, of the requirements that are out of force, closed with
    why (`unfiled.settle_retired`). Never raises. HOURLY, and silent when there is nothing to close:
    the product's list already leaves them out at the read, so this is the record catching up."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) or not getattr(cfg, "docs_repo", ""):
        return "off"
    try:
        from beeverforge.product import unfiled
        from beeverforge.product.module import ProductModule

        ctx = ProductModule(project).context()
        if not getattr(ctx, "available", False):
            return "unread"
        return f"closed:{len(unfiled.settle_retired(project, ctx.corpus))}"
    except Exception as exc:  # noqa: BLE001 — a repair must never break the round it rides on
        activity.logger.error("BEEVERFORGE_UNFILED_RETIRED_FAILED project=%s (%s) — the parts of "
                              "requirements out of force stay recorded until the next round",
                              getattr(project, "name", "?"), exc)
        return "error"


def _start_what_a_yes_owed(project) -> int:
    """The work a person's yes asked to have prepared and that never began, started through the
    one door under its one id (`outbox.pump`). Never raises. HOURLY, and silent
    when nothing is owed."""
    from beeverforge.roles import outbox

    try:
        return len(outbox.pump(project))
    except Exception as exc:  # noqa: BLE001 — the round's other steps are not its price
        activity.logger.warning("BEEVERFORGE_ROLE_OWED_START_UNREAD project=%s (%s)",
                                getattr(project, "name", "?"), str(exc)[:160])
        return 0


def _hold_the_cards_of_an_earlier_text(project) -> str:
    """The cards not started that ask for an earlier text of a requirement in force, kept from
    starting until they are written again (`new_text.hold_the_behind`). Never raises.

    HOURLY, as the repair of citations above, and for its reason: the yes that writes a requirement
    anew does this itself, and what it left behind — a worker that died between the two writes, a
    tracker that refused one, a text that reached the base through a review request an hour later —
    is a card the floor can start building from a text its person took back. Silent when there is
    none."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) or not getattr(cfg, "docs_repo", ""):
        return "off"
    name = getattr(project, "name", "?")
    try:
        from beeverforge.product import new_text
        from beeverforge.product.module import ProductModule

        held, refused = new_text.hold_the_behind(ProductModule(project))
        if held or refused:
            activity.logger.warning(
                "BEEVERFORGE_PRODUCT_EARLIER_TEXT_HELD project=%s cards=%s refused=%s — written "
                "from a text of their requirement that was written anew since", name,
                ",".join(held) or "none", ",".join(refused) or "none")
        return f"held:{len(held)} refused:{len(refused)}"
    except Exception as exc:  # noqa: BLE001 — a repair must never break the round it rides on
        activity.logger.error("BEEVERFORGE_PRODUCT_EARLIER_TEXT_UNREAD project=%s (%s) — a card of "
                              "a text that was taken back may start until the next round", name,
                              str(exc)[:200])
        return "error"


def _settle_waits_by_the_platform(project) -> str:
    """The waits written as the title of a part that exactly one card carries, written as that card
    (`unfiled_waits.settle_by_the_platform`). Never raises. HOURLY, and silent when nothing waits on
    a title: a card held by words for a part its requirement's successor carries is started by the
    next poll, not by a person's answer."""
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) or not getattr(cfg, "docs_repo", ""):
        return "off"
    try:
        from beeverforge.product import unfiled_waits

        found = unfiled_waits.settle_by_the_platform(project)
        written = sum(len(one.written) for one in found)
        if written:
            activity.logger.warning(
                "BEEVERFORGE_WAITS_SETTLED_BY_THE_PLATFORM project=%s cards=%d — each waited on "
                "the title of a part that exactly one card carries", project.name, written)
        return f"settled:{written}"
    except Exception as exc:  # noqa: BLE001 — a repair must never break the round it rides on
        activity.logger.error("BEEVERFORGE_WAITS_SETTLE_FAILED project=%s (%s) — the cards that "
                              "wait on a part's title stay as they are until the next round",
                              getattr(project, "name", "?"), exc)
        return "error"


def _repoint_product_orphans(project) -> str:
    """Cards left citing a requirement that is no longer live, put back on the one that replaced
    it — and the client told, once, that it happened. Never raises.

    HOURLY, ON THE TECH-LEAD'S ROUNDS, not on the weekly product sweep, and the cadence is chosen
    by blast radius: a card citing a retired text is something the floor can start building against
    within the hour, under a printed rule telling the agent not to go beyond that requirement. A
    weekly healer repairs the citation after the work was already built against the wrong promise.
    Same round, same argument, as the proposal rescue above — and, like it, deliberately upstream of
    Temporal and of the floor queries, so a Temporal outage cannot also stop this.

    SILENT WHEN THERE IS NOTHING TO REPAIR: no post, no log line, no board write, no channel built.
    A repair that reports every hour is wallpaper by the second day, and this one is expected to
    find nothing almost every time it runs.

    THE READ-ONLY QUESTION IS ASKED FIRST. `orphaned_cards` is deterministic and costs no model
    call; `repoint_orphans` writes. Gating on the query is what makes the quiet path provably free
    of writes, and it is also the only place the successor number is available — a WriteResult does
    not carry it and the client's sentence is about nothing else.

    THE REPAIR IS GATED ON THE BOARD, THE ANNOUNCEMENT ON THE CHANNEL. Gating both on the channel
    left a project with a docs repo and a board but no product channel citing a retired text for
    ever, and saying nothing about it — the floor still builds from those cards. What a project
    without somebody to tell loses is the message, not the repair; the debt is kept, so a channel
    configured later still hears it.
    """
    cfg = getattr(project, "product", None)
    if cfg is None or not getattr(cfg, "enabled", True) or not getattr(cfg, "docs_repo", ""):
        return "off"
    name = getattr(project, "name", "")
    try:
        from beeverforge.product.module import ProductModule

        module = ProductModule(project)
        orphans = module.orphaned_cards()
        repaired, announced = _repoint_memory(name)

        done = 0
        refused = 0
        if orphans:
            # NO ACTOR: nobody asked for this. Re-pointing a citation is bookkeeping the platform
            # owes, and putting a person's id on it would attribute a write to someone who never
            # made it — the same lie in the opposite direction from the writes that need one.
            #
            # THIS IS THE UNGATED WRITE, and it is the only one this factory makes into a client's
            # board with no human anywhere. The exemption to "nothing irreversible without a yes"
            # is declared beside the rule it departs from — the AUTHORITY block of
            # `beeverforge/product/module.py` — together with the boundary that makes it safe: it
            # changes
            # which requirement a card CITES and nothing else. Nothing here may hand it a card or a
            # requirement; the moment a caller chooses the target, the argument above stops holding.
            results = module.repoint_orphans()
            # PAIRED BY THE CARD EACH RESULT NAMES, never by position. There is one result per card
            # WRITTEN, and a card whose citation already read correctly is skipped without one — so
            # the two lists are different lengths and a positional pair would name the wrong cards
            # to the client while leaving the repaired ones unannounced for ever.
            written = {_card_ref(getattr(r, "ref", "")) for r in results
                       if getattr(r, "ok", False)} - {""}
            fresh = {card: successor for (card, _cited, successor) in orphans
                     if card in written}
            refusals = [r for r in results if not getattr(r, "ok", False)]
            refused = len(refusals)
            # COUNTED FROM THE WRITES, NAMED WHERE THEY CAN BE: a refusal whose result names no
            # card must still be reported, or the one shape of this failure that carries no label
            # is also the one that passes in silence.
            named = sorted({_card_ref(getattr(r, "ref", "")) for r in refusals} - {""},
                           key=ref_sort_key)
            if refusals:
                # A ROUND THAT REPAIRED NOTHING IS NOT A CLEAN BOARD, and nothing else here would
                # say so: with every write refused there is no repair to log, no fact to remember
                # and no sentence to send, so the whole round used to pass in silence and report
                # itself clean. Every one of these writes goes through ONE credential to ONE
                # repository, which is why the ordinary shape of this failure is all of them at
                # once — an exhausted quota, a rotated token, a permission removed — repeating
                # hourly while the floor is free to pick up any of these cards and build against a
                # promise nobody holds. The per-card cause is on the product logger; what was
                # missing here is that it happened at all.
                activity.logger.error(
                    "BEEVERFORGE_PRODUCT_ORPHANS_REFUSED project=%s refused=%d of=%d cards=%s "
                    "— the "
                    ""
                    "board "
                    "would not take the repair, so they still cite a requirement that was retired",
                    name, refused, len(orphans),
                    ",".join(ref_label(c) for c in named) or "unnamed")
            unpaired = sorted(written - set(fresh), key=ref_sort_key)
            if unpaired:
                # The board is asked once and written once, and it changes in between: a card whose
                # citation is edited onto the retired text inside that window is repaired without
                # this round ever seeing which requirement it moved onto, and it is not an orphan
                # for the next round to find. The sentence cannot be written truthfully, so the
                # write is at least never silent. The window closes only where the write accepts the
                # list it was asked about — `repoint_orphans` takes none, and a WriteResult carries
                # no successor to recover it from here.
                activity.logger.error(
                    "BEEVERFORGE_PRODUCT_ORPHANS_UNPAIRED project=%s cards=%s — repaired on the "
                    "board "
                    "after this round read it, so they are neither remembered nor announced",
                    name, ",".join(ref_label(c) for c in unpaired))
            if fresh:
                done = len(fresh)
                activity.logger.warning(
                    "BEEVERFORGE_PRODUCT_ORPHANS_REPOINTED project=%s cards=%s now citing %s",
                    name, ",".join(ref_label(c) for c in sorted(fresh, key=ref_sort_key)),
                    ",".join(f"REQ-{r}" for r in sorted(set(fresh.values()))))
                repaired.update(fresh)
                # PERSISTED BEFORE THE POST, because the board write already happened. Recorded
                # after it, a dropped announcement would leave a repair nothing owes a message for
                # — and the next round cannot rediscover it, the cards having stopped being orphans
                # the moment they were repaired.
                _remember_repoint(name, fresh, set())

        # "clean" IS A CLAIM ABOUT THE BOARD, so it is only ever said by a round that has one:
        # every refusal is carried into the report, or an hourly repair that achieves nothing reads
        # exactly like an hourly repair that had nothing to do.
        parts: list[str] = []
        if done:
            parts.append(f"repointed:{done}")
        if refused:
            parts.append(f"refused:{refused}")

        owed = {card: req for card, req in repaired.items() if (card, req) not in announced}
        if not owed:
            return " ".join(parts) or "clean"

        if not channel_destination(project, product=True):
            # NOBODY TO SAY IT TO is a chat add-on given no room for the product; the panel always
            # has one, the project's own (the C-25 rule every other say-path here keeps).
            # Only when something was repaired THIS round: owed survives every round until there is
            # somebody to say it to, and an hourly line about a standing debt is the wallpaper this
            # repair is written not to produce.
            if done:
                activity.logger.warning(
                    "BEEVERFORGE_PRODUCT_ORPHANS_UNANNOUNCED project=%s cards=%s — this "
                    "project has "
                    ""
                    "no "
                    "product channel, so nobody was told the promise under them changed",
                    name, ",".join(ref_label(c) for c in sorted(owed, key=ref_sort_key)))
            return " ".join([*parts, f"unannounced:{len(owed)}"])

        from beeverforge.adapters.channel import build_channel
        from beeverforge.product import events

        channel = build_channel(project)
        said: set[tuple[str, int]] = set()
        dropped = 0
        # ONE MESSAGE PER REQUIREMENT IN FORCE, so each sentence is true of every card it names.
        for requirement in sorted(set(owed.values())):
            cards = sorted((card for card, req in owed.items() if req == requirement),
                           key=ref_sort_key)
            if _product_post(channel, project, cfg, _repointed_text(
                    cards, requirement, language=events.language_of(project),
                    agent_name=getattr(cfg, "agent_name", "") or "")):
                said |= {(card, requirement) for card in cards}
            else:
                dropped += len(cards)
        if said:
            _remember_repoint(name, {}, said)
            parts.append(f"announced:{len(said)}")
        if dropped:
            parts.append(f"announce-dropped:{dropped}")
        return " ".join(parts)
    except Exception as exc:  # noqa: BLE001 — a repair must never break the round it rides on
        # A build_channel or a registry entry that raises makes this dead EVERY hour, with cards
        # citing a retired requirement the whole time. Without the cause and a marker to alert on,
        # that is one unattributable warning an hour and nothing anybody can act on.
        activity.logger.error("BEEVERFORGE_PRODUCT_ORPHANS_FAILED project=%s (%s) — cards "
                              "may still "
                              ""
                              "cite "
                              "a requirement that was retired", name, exc, exc_info=True)
        return "error"


def _finding_reminders(project_name: str, ledger: list, language: str = "") -> list:
    """Open review findings, as findings the round will report — chased once, then left visible.

    A loop that opens and nothing ever closes is the failure this whole module warns about, so the
    close here is an explicit human `ack #N` rather than an invented observation: a merged ticket
    carrying a critical review has no state change left to watch.

    `language` IS PASSED IN (#160): `report()` renders `detail` and `action` verbatim, so a
    finding composed here in one language survives the whole trip to the channel. Every other
    finding in that same list already came from `watch()`, which is localized — so a round could
    print four sentences in the project's language and this one in Portuguese."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CHASED, FINDING, chase_due, waiting
    from beeverforge.techlead import voice as tl_voice
    from beeverforge.techlead.watch import STUCK, Finding

    open_findings = waiting(ledger, kind=FINDING, owner=OWNER)
    if not open_findings:
        return []
    ages = {(FINDING, x.subject, x.about): _hours_since(x.ts) for x in open_findings}
    chased = chase_due(ledger, hours_open=ages, after_hours=24.0, ts=_now_iso())
    chased = [x for x in chased if x.kind == FINDING and x.state == CHASED]
    if chased:
        loop_store.write(project_name, chased)
    return [
        Finding(
            # The subject verbatim (#69). `int(...) if isdigit() else None` dropped the ticket
            # entirely for a Jira/ADO ref, and `report()` renders `*#{ticket}*` only when it is
            # truthy — so the reminder lost the one number it was about, while the very next line
            # still told somebody to reply `ack CONT-412`.
            kind=STUCK, ticket=str(loop.subject) or None,
            resumable=False, progress=_hours_since(loop.ts),
            detail=tl_voice.say(tl_voice.NARRATION, "finding.unacked.detail", language,
                                detail=(loop.context or {}).get("detail", "")[:160]),
            action=tl_voice.say(tl_voice.NARRATION, "finding.unacked.action", language,
                                ticket=loop.subject),
        )
        for loop in chased
    ]


def _hours_since(iso: str) -> float:
    from datetime import UTC, datetime

    try:
        then = datetime.fromisoformat(iso)
        if then.tzinfo is None:
            then = then.replace(tzinfo=UTC)
        return max(0.0, (datetime.now(UTC) - then).total_seconds() / 3600.0)
    except (ValueError, TypeError):
        # An unreadable timestamp must never make something look old enough to chase — that would
        # ping somebody about a question asked a minute ago.
        activity.logger.info("could not read when a loop opened (%r) — not chasing it", iso)
        return 0.0


def _this_activitys_event(event: str) -> str:
    """An event id for a transition this activity applies: its workflow run and its own activity
    id, so a retried activity is answered from the card's record and never decided twice (ADR-0055
    D5). `""` outside an activity — a direct call lets the door derive one."""
    try:
        info = activity.info()
    except RuntimeError:
        return ""
    return f"{event}-{info.workflow_run_id}-{info.activity_id}"


def _pass_event(pass_number: int) -> str:
    """The id of one adjust pass's transition: the run's activity id and the pass, so a retried
    activity is answered from the record and a second pass is never mistaken for the first. `""`
    outside an activity, where the door derives one."""
    run = _this_activitys_event("adjusted")
    return f"{run}-pass{pass_number}" if run else ""


def _where_a_closed_card_goes(project, tracker, board, ref: str) -> JobState:
    """Where the stale-pickup healer moves a closed card (#413): Backlog for a card the tracker
    says was closed as NOT delivered, Done otherwise.

    HOW IT WAS CLOSED, NOT THAT IT WAS. The healer moved every closed card to Done, so a card
    withdrawn as NOT PLANNED was filed as delivered work — `done`, the report that must stay
    trustworthy. Where the tracker says so (`lifecycle.ports.withdrawn`: the local board and GitHub
    keep the reason), the card goes to Backlog, where the tracker's own not-delivered close puts
    one. Where it cannot say, the card goes to Done as it always did: the merged card left in
    TO-DO that this healer was written for (2026-08-04) is the common case, and a row that keeps
    no reason gives no ground to move it anywhere else."""
    from beeverforge.lifecycle.ports import withdrawn

    try:
        ticket = tracker.get_ticket(ref)
    except Exception:  # noqa: BLE001 — unread is "cannot say": what it always did
        activity.logger.info("could not read how #%s was closed", ref, exc_info=True)
        return JobState.DONE
    return JobState.SKIPPED if withdrawn(ticket) else JobState.DONE


def _a_closed_card_in_the_queue(project, tracker, board, ref: str) -> str:
    """The stale-pickup healer's card, THROUGH ITS DOOR (ADR-0055 D8, #414). A card closed while
    it sat in the pickup column is a close the platform did not make there — every close of ours
    takes the card out of the queue's column on every row — so it is handed to the door as an
    observed `closed`: its promise cancelled and its requester told when it was withdrawn, exactly
    as a close through the platform; and the board follows the close, filing the card where the
    close puts it (`table.consequences`), with the map every other move speaks (C-14).

    TWO CLOSES ARE NOT A PERSON'S, and neither is handed over: one the record already holds (the
    door refuses it, and says so), and a SPLIT card's — the splitter closes it as not delivered
    and its children carry its work, so its promise is not cancelled (`triage.delivered_numbers`).
    Returns what happened, for the healer's line."""
    from beeverforge.lifecycle import OBSERVED, CardEvent, transition

    if _children_safe(tracker, ref):
        return "it was split, and its children carry its work — left where it is"
    target = _where_a_closed_card_goes(project, tracker, board, ref)
    moved = transition(project, ref, CardEvent.CLOSED, by=OBSERVED,
                       facts={"delivered": target is JobState.DONE, "column": "todo",
                              "before": "todo"},
                       tracker=tracker, board=board)
    if moved.refused:
        return f"not moved: {moved.refused}"
    # THE COLUMN AS THIS BOARD CALLS IT (#502): the line names where the close put the card, and a
    # renamed board has no `Done` for the operator to find
    from beeverforge.adapters.board.base import stage_column

    where = stage_column(board, "done" if target is JobState.DONE else "backlog")
    return f"moving the card to {where} ({moved.outcome('column') or 'nothing to move'})"


def _converge_card_transitions(project) -> None:
    """`lifecycle.observe`, then `lifecycle.converge`, on the hourly round, logged — see their call
    in `techlead_watch`. OBSERVED FIRST (ADR-0055 D8, #414): a card closed on the vendor's own
    screen is a transition the record did not hold, and what follows it is converged like any
    other's."""
    from beeverforge.lifecycle import converge, observe

    for line in observe(project):
        activity.logger.info("card change observed: %s", line)
    for line in converge(project):
        activity.logger.info("card transition converged: %s", line)
    # THE TRACKER WRITES A RATE LIMIT QUEUED (#699, review of #708): a project with no next job
    # applied its queue never; the hourly round applies it within the hour after the reset
    from beeverforge.factory import drain_queued_effects

    try:
        applied = drain_queued_effects(project, tracker_for=_tracker_for)
    except Exception as exc:  # noqa: BLE001 — the round's other steps are not its price
        activity.logger.warning("the queued tracker effects could not be drained (%s)",
                                str(exc)[:160])
        return
    if applied:
        activity.logger.info("queued tracker effects applied after the reset: %d", applied)


@activity.defn
async def techlead_watch(project_name: str) -> str:
    """The tech-lead's rounds (ADR-0020 §3): look at the floor, say what is stuck, resume what the
    factory already knows how to fix.

    Reads the live workflows rather than a stored snapshot, because the question is what is
    happening NOW — and a park that nobody answered is invisible to every other path here: no event
    fires again after the one that created it.

    Silent when there is nothing to say. A watcher that reports "all fine" every hour is one nobody
    reads on the hour that matters."""
    if await _of_a_project_not_held(project_name):
        return "no-project"

    from datetime import UTC, datetime

    from beeverforge.contracts.tech_lead import a_session_looks, is_a_session
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import (
        REMEDY,
        RESUME_DUE,
        close_by_observation,
        open_loop,
        reassert_waiting,
        waiting,
    )
    from beeverforge.runtime.temporal import max_concurrent_jobs
    from beeverforge.runtime.temporal import view as tv_view
    from beeverforge.runtime.temporal.view import job_handle as tv_job_handle
    from beeverforge.runtime.temporal.view import parse_job_id as tv_parse_job_id
    from beeverforge.runtime.told_note import park_told
    from beeverforge.techlead.classify import REQUIREMENT as CAUSE_REQUIREMENT_PARK
    from beeverforge.techlead.classify import classify, remedy_for
    from beeverforge.techlead.memory import learn_from, remedy_verdicts, temper
    from beeverforge.techlead.memory import signature as mem_signature
    from beeverforge.techlead.watch import (
        RESUME_FAILED,
        RESUMED,
        AtAGate,
        FloorState,
        Parked,
        report,
        watch,
        what_the_oldest_stop_holds,
        worth_saying,
    )

    try:
        project = ProjectRegistry().get(project_name)
    except Exception as exc:  # noqa: BLE001
        # A schedule exists for a project the registry cannot resolve: the rounds will return
        # "no-project" every hour, for ever, and look exactly like a quiet floor.
        activity.logger.error("techlead watch: project %r is not in the registry (%s) — these "
                              "rounds do nothing and nobody is watching that floor",
                              project_name, exc)
        return "no-project"

    # ADR-0032 recovery on the HOURLY cadence, BEFORE anything that can fail this round (the
    # Temporal read, the floor queries): an unmerged proposal makes the product role deny its own
    # requirement within one client message, and the weekly sweep was its only healer.
    await asyncio.to_thread(_land_product_proposals, project)

    # Cards still citing a requirement that was replaced, before the floor can pick one up and
    # build against a promise nobody holds any more. Same position and the same reason: upstream of
    # everything that can fail this round.
    await asyncio.to_thread(_repoint_product_orphans, project)
    await asyncio.to_thread(_hold_the_cards_of_an_earlier_text, project)

    # A requirement that is out of force asks nobody for the parts of it that have no card
    await asyncio.to_thread(_close_unfiled_of_retired, project)

    # A wait in words for a part that one card carries is written as that card
    await asyncio.to_thread(_settle_waits_by_the_platform, project)

    # THE WORK A YES PROMISED TO PREPARE, whose start a lost worker never made, is started now
    await asyncio.to_thread(_start_what_a_yes_owed, project)

    # WHAT A CARD'S DOOR RECORDED AND COULD NOT APPLY (ADR-0055 D5) — the tracker blinked, the
    # engine was away — applied again while its transition is still the card's latest, superseded
    # otherwise. Upstream of nothing, and it never raises.
    await asyncio.to_thread(_converge_card_transitions, project)

    if not a_session_looks(project):
        # NO NOTICE IS LEFT WITH A SESSION THAT IS GONE: what it had goes to the people
        from beeverforge.ops import notice

        await asyncio.to_thread(notice.back_to_people, project)

    # A MERGED CARD A LATER GREEN DEPLOY CONTAINS IS DELIVERED (T3) — upstream of nothing, and it
    # never raises. What people write on the cards is not this round's: each comment starts its own
    # answer (`runtime/temporal/card_comments.py`)
    await _the_rounds_deliveries(project)

    # A JOB THE ENGINE ENDED AT ITS CEILING is said before anything moves its card (ADR-0065): the
    # card stays with the people. It never raises.
    await _what_the_engine_ended(project, engine_client())

    # A CARD A WORK COLUMN HOLDS WITH NO JOB BEHIND IT goes back to the backlog by itself, so the
    # lane frees with nobody there (a stopped job left its card In progress; only a drag freed it).
    # Upstream of nothing, and it never raises.
    await _the_rounds_strandings(project)

    client = engine_client()

    # The staging bridge (board #6), on this round because a parked release holds the pipeline and
    # the weekly sweep would let it hold it for a week. Best-effort and upstream of nothing: a
    # failure here must not cost the floor report, which is what this activity is for.
    try:
        await _offer_the_release_to_the_client(project, client)
    except Exception as exc:  # noqa: BLE001
        activity.logger.warning("could not offer the parked release to the client (%s)", exc)

    parked: list[Parked] = []
    #: the jobs that wait for a person, whose own time may be nearly over
    on_people: list[tuple[str, object]] = []
    long_running: list[tuple[str, float]] = []
    at_a_gate: list[AtAGate] = []
    at_the_merge_gate: list[tuple[str, str]] = []
    running = elsewhere = 0
    #: tickets whose state we POSITIVELY observed this round: parked, or running-and-answering.
    #: A query that failed contributes nothing — for the memory pass below, "could not see" must
    #: never be readable as anything at all.
    observed_tickets: set[str] = set()
    now = datetime.now(UTC)

    #: EVERY registered project, not just this one — read ONCE, outside the loop.
    #:
    #: `parse_job_id` splits a workflow id on the known project names, LONGEST FIRST. Handing it
    #: only `[project_name]` would defeat the very guard it exists for: with `["acme"]` alone,
    #: `beeverforge-acme-web-478` parses as project `acme`, ticket `web-478`, and this project's
    #: rounds
    #: would count — and RESUME — a sibling project's job. With both names present, `acme-web`
    #: matches first and the id is correctly not ours. A test asserts exactly this.
    known_projects = [p.name for p in ProjectRegistry().list()]

    async for wf in client.list_workflows(
        'WorkflowType = "JobWorkflow" AND ExecutionStatus = "Running"'
    ):
        # `parse_job_id` RATHER THAN A LOCAL REGEX (#69). The regex here was
        # `^beeverforge-{project}-(\d+)$` — digits only — so on a Jira/ADO deployment (`CONT-412`)
        # it
        # matched no workflow at all and this whole subsystem went blind: `parked` stayed empty,
        # and since `_idle_minutes` derives idleness FROM `parked`, the idle-floor finding could
        # not fire either. The rounds returned "clean" every hour while the floor was held.
        #
        # The shared parser carries the very guard this regex's own comment cited as its reason to
        # exist — it splits on the REGISTERED project names, longest first, so
        # `beeverforge-acme-web-478`
        # cannot be read as project `acme` (see `runtime/temporal/view.py`, whose round-trip
        # property is asserted in tests/test_non_numeric_refs_reach_the_api.py). Passing
        # `known_projects` explicitly keeps this pure of a registry read on a hot path.
        project_of, ticket = tv_parse_job_id(str(wf.id), known_projects=known_projects)
        if project_of != project_name or not ticket:
            elsewhere += 1
            continue
        running += 1
        try:
            handle = client.get_workflow_handle(wf.id)
            state = await handle.query("awaiting_action")
        except Exception as exc:  # noqa: BLE001 — a job that cannot answer is left alone
            # Counted as running, which is the safe side; but if every job stops answering, the
            # rounds see a busy floor and never report the parks holding it.
            activity.logger.info("techlead watch: %s did not answer (%s) — counted as running",
                                 wf.id, exc)
            continue
        observed_tickets.add(ticket)
        if (state or {}).get("kind") == ITS_TURN:
            continue    # a person answered it, and it goes on by itself at the next place free
        hours_running = (now - wf.start_time).total_seconds() / 3600 if wf.start_time else 0.0
        if not state:
            # A GATE ANSWERS EXACTLY LIKE A WEDGED JOB, and that cost the pilot the worst message
            # this platform has sent (2026-08-16). `awaiting_action` is the PARK query — the merge
            # gate and the production gate have their own, and `view.answer_merge_gate` says so in
            # as many words: *"THE MERGE GATE IS NOT A PARK … `awaiting_action` is None"*. So a
            # pull request waiting overnight for its author was counted as RUNNING, crossed
            # `LONG_RUNNING_HOURS`, and was announced as *"rodando há 10h sem parar nem terminar —
            # não consegui identificar a causa"*, with two verbs its gate does not accept, to the
            # person it was waiting for.
            #
            # ASKED FROM ONE LIST (`view.HUMAN_GATES`), so a gate added to the workflow cannot be
            # invisible here — a guard derives that list from the workflow's own queries.
            gate, payload = "", {}
            for query, name in tv_view.HUMAN_GATES.items():
                try:
                    answer = await handle.query(query)
                except Exception as exc:  # noqa: BLE001 — one unanswered gate is not a verdict
                    activity.logger.info("techlead watch: %s did not answer %s (%s)",
                                         wf.id, query, exc)
                    continue
                if answer:
                    gate = name
                    payload = answer if isinstance(answer, dict) else {}
                    break
            if gate == "merge" and payload.get("auto"):
                # ARMED AUTO-MERGE IS WAITING FOR A BUILD, NOT FOR A PERSON. It sits in the same
                # watch and answers the same query; without this line the round would tell somebody
                # *"o portão é de vocês"* about a job nobody can advance.
                gate = "ci"
            if gate == "merge" and payload.get("pr_url"):
                # A PULL REQUEST WAITING ON A PERSON — the product role's event once it has waited
                # 48 h (#267 slice 3), counted from the first round that saw it here; and not while
                # it waits on the Tech Lead's session
                # …NOR WHILE A PASS OF THE FACTORY STILL RUNS ON IT: it waits for the pass to end
                if not the_lead_has_it(payload) and not payload.get("working"):
                    at_the_merge_gate.append((ticket, str(payload.get("pr_url"))))
            if gate:
                on_people.append((ticket, wf))
                running -= 1  # waiting on a person is not work
                # A BUILD IS WAITED FOR IN THE STUCK HOURS, which count no wait for a person
                waited = (await tv_view.hours_at_work(handle, wf.start_time) if gate == "ci"
                          else hours_running)
                at_a_gate.append(AtAGate(
                    ticket=ticket, hours=waited, gate=gate,
                    deaf=tv_view.gate_cannot_hear(payload) if gate == "merge" else ""))
                continue
            # RUNNING AND ANSWERING, so not parked — but a job in a workflow-task failure loop
            # answers exactly like this, for ever, holding the single slot while counted as work.
            # Nothing else could see it: the idle finding requires `running == 0`.
            #
            # ASKED OF `view.wedged_hours`, NOT RE-DERIVED (#164). That function is the rule — "a
            # function rather than an expression, because it is a rule and rules get tested" — and
            # this line reproduced two of its three conditions with the third (`action is None`)
            # standing in as the `if not state` above. Two derivations of one rule is how the Stop
            # button and the alarm come to disagree about the same job, which is the defect
            # `is_wedged` was extracted to end.
            stuck = await tv_view.wedged_hours(
                handle, {"action": None, "start_time": wf.start_time}, live=True)
            if stuck is not None:
                long_running.append((ticket, stuck))
            continue
        on_people.append((ticket, wf))
        running -= 1  # parked is not running
        # THE WORKFLOW WROTE IT AND CANNOT SCRUB, and a tool that failed quotes its own command
        # line: it is cleaned here, where the round first reads it
        state = await park_told(state)
        parked.append(Parked(ticket=ticket, hours=hours_running, note=str(state.get("note") or ""),
                             kind=str(state.get("kind") or "impediment"),
                             attempts_spent=int(state.get("attempts_spent") or 0),
                             # WHAT THE PARK SAID IT IS (`RunResult.hold_cause`), so this
                             # round reads a declaration instead of re-deriving the cause
                             # from a note that quotes a check's name and a vendor's
                             # remedy. "" for every park that did not say.
                             cause=str(state.get("cause") or ""),
                             # …AND THE STOP AS DATA (`contracts/stop.py`): then no word of the
                             # note is read to say what it is
                             stop=state.get("stop"),
                             # WHEN THE ENGINE ITSELF WILL RESUME IT (#146). The park has carried
                             # this since #140 and the rounds never read it, so a job minutes from
                             # resuming on its own was announced to a client as needing a decision
                             # — while the panel, reading the same payload, said the opposite.
                             wakes_at=str(state.get("wakes_at") or ""),
                             at_deadline=str(state.get("at_deadline") or ""),
                             # WHEN IT STOPPED, and whether a person is asked a decision on it:
                             # what the Tech Lead's loop reads of a park (`techlead/loop.py`)
                             parked_at=str(state.get("parked_at") or ""),
                             decision=bool(state.get("decision")),
                             # THE WHOLE CAUSE of a job that failed past its retries: `note` is
                             # the short sentence and the reason is at the END of this text
                             failure=str(state.get("failure") or "")))

    # NO JOB ENDS WITHOUT A WORD (ADR-0065): the engine ends any job at its ceiling, and one that
    # cannot say so itself is said here the day before
    await _what_the_engine_ends(project, client, on_people, now)

    # THE PRODUCT ROLE'S EVENT, BESIDE THE TECH-LEAD'S ROUND: the round already listed who waits
    # at the merge gate, so asking costs nothing more — and the answer goes to the requester's
    # conversation, not to the floor (`events.pull_requests_at_the_gate`). Best-effort: the floor
    # report is what this activity is for.
    await asyncio.to_thread(_pull_requests_waiting, project, at_the_merge_gate)

    queued = await asyncio.to_thread(_queued_tickets, project)
    from beeverforge.runtime import lanes

    # WHAT A STOP HOLDS (#1026): the queue waits behind a job that the factory tries again by
    # itself, which keeps its place; behind a stop that waits for a person wait only the cards that
    # depend on it (ADR-0065).
    depends = await asyncio.to_thread(lanes.recorded, project_name, "depends")
    what_the_oldest_stop_holds(parked, queued, depends)
    state = FloorState(parked=parked, running=running, queued=queued,
                       long_running=long_running, at_a_gate=at_a_gate,
                       idle_minutes=_idle_minutes(parked, running),
                       recent_causes=await asyncio.to_thread(_recent_causes, project_name),
                       will_stop=await asyncio.to_thread(_queued_cards_that_will_stop, project),
                       # THE ROUNDS RUN WHATEVER THE PICKUP SAYS (2026-12-13): a floor whose pickup
                       # is off is idle by choice, never a broken pickup
                       pickup_on=bool(getattr(project, "enabled", True)),
                       waiting=[card for card, on in depends.items() if on],
                       room=elsewhere < max_concurrent_jobs())

    # ── MEMORY FIRST (ADR-0021). Before deciding anything, close what the world already resolved.
    #
    # ONLY POSITIVE EVIDENCE CLOSES. The first version closed by ABSENCE — "not parked right now"
    # was read as "worked" — and a reviewer built two damning counterexamples from it: a deploy
    # mid-round makes the query fail, the ticket drops out of the parked set, and a still-broken
    # remedy is credited a success; or the resume simply un-parks the job for the ninety minutes
    # its agent pass runs, the next round sees it "not parked", and every slow-recurring failure
    # books `worked` for ever. One false `worked` poisons `hopeless()` permanently — it requires
    # worked == 0 — so the factory would retry a useless remedy at full price, indefinitely,
    # each attempt looking like diligence. The same not-seen-equals-fixed disease was fixed on the
    # product board the same day. Verdicts now:
    #     parked, same signature            → did-not-work
    #     parked, same cause, new wording   → still PENDING (same disease, different rash —
    #                                         neither credit nor blame on a string drift)
    #     parked, different cause           → worked (that failure, at least, is gone)
    #     gone from the floor              → ask Temporal for the workflow's TERMINAL state
    #     running / unqueryable            → still PENDING; absence is not an outcome
    parked_now = {p.ticket: (mem_signature(p.note),
                             classify(p.note, cause=p.cause, stop=p.stop).cause)
                  for p in parked}
    ledger = await asyncio.to_thread(loop_store.read, project_name)
    # A PERSON ANSWERED A PARK'S QUESTION since the last tick: resume that job, once, here
    owed = {str(x.subject).lstrip("#") for x in waiting(ledger, kind=RESUME_DUE)}
    due_rows = await _resume_what_is_due(client, project_name, ledger, parked_now)
    if due_rows:
        await asyncio.to_thread(loop_store.write, project_name, due_rows)
        ledger = ledger + due_rows
    # A JOB A RESTART CUT AND NOBODY TRIED AGAIN is resumed here, once, whatever the Tech Lead's
    # mode and the pickup say: it is nobody's to solve, and what is waiting in its history may be a
    # timer of days (`watch.cut_by_a_restart`)
    resumed_by_the_net, cut_again = await _resume_what_a_restart_cut(
        client, project, parked, skip=owed)
    netted = {str(t).lstrip("#") for t in resumed_by_the_net}
    state.cut_again = cut_again
    if is_a_session(project):
        # WHERE THE TECH LEAD IS A SESSION THE ROUND KEEPS HOUSE AND NOTHING ELSE: every stop is
        # the session's, which is told of it at once and answers for it; a round that resumed one
        # beside it, or spoke of it to people, would be a second tech lead. It looks once, for the
        # hour a stop waits to run out also where nothing else looks
        if cut_again or not netted:      # a job the net just resumed is not handed to the
            await wake_tech_lead(project_name)   # session this round; one cut AGAIN still is
        return "housekeeping"
    open_remedies = waiting(ledger, kind=REMEDY, owner=OWNER)
    # end-states for tickets gone from the floor, prefetched so the DECISION is a pure function
    # a test can hold row by row (remedy_verdicts) instead of logic buried in this activity
    terminal: dict[str, str] = {}
    for loop in open_remedies:
        # `str(...)`, not `_as_int(...)`: the ledger already stores the subject as the provider's
        # own string, and the int conversion mapped every non-numeric ref to 0 — falsy, so the
        # `if ticket` below skipped it, `terminal` was never populated, and every open remedy on a
        # Jira deployment stayed PENDING for ever (#69).
        ticket = str(loop.subject)
        if ticket and ticket not in parked_now and ticket not in observed_tickets \
                and ticket not in terminal:
            terminal[ticket] = await _terminal_outcome(client, project_name, ticket)
    verdicts = remedy_verdicts(open_remedies, parked_now=parked_now,
                               observed=observed_tickets, terminal=terminal)
    settled = close_by_observation(ledger, verdicts)

    # Keep every still-waiting loop inside the store's read window (see reassert_waiting): an open
    # obligation that ages out of view evaporates without a close, a log, or an ack.
    still_open = reassert_waiting(ledger + settled)
    if settled or still_open:
        await asyncio.to_thread(loop_store.write, project_name, settled + still_open)
        ledger = ledger + settled
    history = learn_from(ledger)

    # THE PROJECT SPEAKS FIRST HERE — a scheduled round nobody asked for — so it is the
    # configured language, never a question's (#124).
    lang = str(getattr(project, "language", "") or "")
    findings = watch(state, language=lang)

    # Review findings nobody has acknowledged yet, due for their one reminder. Computed BEFORE the
    # clean-floor return below: the first version lived after it, which quietly made the reminder
    # conditional on the floor ALSO having some unrelated problem — a merged ticket carrying a
    # critical finding would only ever be chased on a day something else happened to break too.
    reminders = await asyncio.to_thread(_finding_reminders, project_name, ledger, lang)

    if not findings and not reminders:
        # Nothing wrong now, so nothing is being watched — and the memory has to be cleared, or a
        # problem that comes back later is suppressed by an entry from the last time it happened.
        await asyncio.to_thread(_remember_watch, project_name, {})
        return "clean"

    # ── ACT FIRST, on EVERY finding — deduplication governs speech, never remediation. The first
    # version tempered-then-resumed only what survived worth_saying, which coupled the factory's
    # one remedy to its politeness: a resume whose signal failed at 21h could not be retried until
    # the 6h repeat threshold let the finding be MENTIONED again. Whether to try again is the
    # memory's decision (temper/hopeless); how often to talk about it is the channel's.
    resumed = []
    outcomes: dict[str, str] = {}
    opened: list = []
    acted: list = []
    parked_tickets = {p.ticket for p in parked}
    for finding in findings:
        # ONLY A PARKED FINDING IS TEMPERED OR RESUMED (sweep B5, 2026-08-16). The classifier and
        # the memory reason over a PARK NOTE; for a wedged or gate-held job there is none, so this
        # loop classified the empty string — UNKNOWN cause — and OVERWROTE the crafted message
        # with escalation boilerplate offering `resume`/`skip`, two verbs the engine refuses for
        # a job that is not parked. That boilerplate is the exact text of the false 10h alarm the
        # pilot received about his own healthy pull request.
        if finding.ticket not in parked_tickets:
            continue
        if str(finding.ticket).lstrip("#") in netted:
            continue            # the net resumed it this round: never by two roads
        # WHAT THE RECORD SAYS COMES FIRST. A remedy that has failed twice on this same failure
        # with no successes is not tried a third time — it is escalated, carrying what was learned.
        # This is the whole point of having a memory: it can only make the factory more cautious.
        sig = _sig_of(finding, parked)
        # temper() is the ONE integration point between history and a remedy — the same function
        # the tests exercise. An inline re-implementation here (which is what v1 did) is how the
        # tested behaviour and the shipped behaviour quietly stop being the same thing.
        here = next((p for p in parked if p.ticket == finding.ticket), None)
        verdict_now = classify(here.note if here else "", cause=here.cause if here else "",
                               stop=here.stop if here else None)
        spent = here.attempts_spent if here else 0
        # THE REQUIREMENT PARK ASKS THE RECORD FIRST (flow v2 S4): a job parked because the ticket
        # itself is unclear or contradictory is a question, and the product role is asked it
        # before a person is. The question is asked once per park (`once`); when the record
        # settles it the parked job is resumed on the card as it now stands, and when it cannot
        # the requester is asked, on the card.
        if verdict_now.cause == CAUSE_REQUIREMENT_PARK and here is not None:
            asked = await asyncio.to_thread(_ask_about_a_requirement_park, project,
                                            finding.ticket, here.note)
            if asked is not None and asked.took_the_card:
                finding.resumable = False
                finding.action = asked.note
                if asked.outcome == "answered":
                    sent, owed = await _resume_or_owe_the_settled_park(
                        client, project_name, finding.ticket)
                    if sent:
                        resumed.append(finding.ticket)
                        outcomes[finding.key] = RESUMED
                    else:
                        outcomes[finding.key] = RESUME_FAILED
                        opened.extend(owed)
                acted.append(finding)
                continue
        tempered = temper(
            remedy_for(verdict_now, already_spent=spent, language=lang), history.get(sig),
            language=lang)
        if finding.resumable and tempered.action != "retry":
            from beeverforge.techlead.memory import MEMORY
            from beeverforge.techlead.voice import say as tech_say

            finding.resumable = False
            finding.action = tempered.say or (tempered.reason
                                              + tech_say(MEMORY, "needs_a_person", lang))
        if not (finding.resumable and finding.ticket):
            continue
        # One open remedy per (ticket, signature) at a time: a resume already in flight from the
        # last round — its job still running its agent pass — must not be stacked with another.
        if any(str(x.subject) == finding.ticket and x.about == sig for x in open_remedies):
            continue
        try:
            # 0.7's job too, until 1.0 (`job_handle`): the rounds found it by `parse_job_id`
            handle = tv_job_handle(client, project_name, finding.ticket)
            # `args=[...]`, NOT two positionals. `WorkflowHandle.signal` is
            # `(signal, arg=UNSET, *, args=[])` — `args` is keyword-only, so a second value
            # passed positionally is a TypeError before anything reaches the server. This was
            # the bug: the tech-lead's ONE remediation, pressing resume, raised on every
            # attempt in every deployment, and the handler logged no exception, so the round
            # reported the impediment and looked like it had acted on it.
            await handle.signal("act_on_impediment", args=["resume", ""])
            resumed.append(finding.ticket)
            outcomes[finding.key] = RESUMED
            acted.append(finding)
            # Opened as PENDING, never as a success — a later round decides by looking. The
            # cause travels with it so "same disease, different wording" stays undecidable
            # instead of being miscredited as a cure.
            opened.append(open_loop(
                REMEDY, str(finding.ticket), owner=OWNER, about=sig, ts=_now_iso(),
                context={"note": finding.detail[:200],
                         "cause": next((c for t, (g, c) in parked_now.items()
                                        if t == finding.ticket), "")}))
        except Exception as exc:  # noqa: BLE001 — saying it still matters if the signal missed
            # WHY it failed is the whole message. "could not resume #478" told an operator
            # nothing they could act on, and hid a TypeError for as long as it existed.
            activity.logger.warning(
                "techlead watch: could not resume #%s (%s: %s) — the impediment stays parked "
                "and a person has to press it", finding.ticket, type(exc).__name__, exc)
            # The channel is told the truth: it tried, it could not, a person must.
            outcomes[finding.key] = RESUME_FAILED
            acted.append(finding)

    if opened:
        await asyncio.to_thread(loop_store.write, project_name, opened)

    # ── THE TECH LEAD'S LOOP (#1294, `techlead/loop.py`), on what this round leaves to a
    # person: every park it did not resume, and every job that has not moved. OFF — the default —
    # it is not even imported; in SHADOW it records on each card what it would do and changes
    # nothing said here; ON, a play it ran is said as done, and a stop it escalates carries who
    # acts and what they do instead of the bare "needs you". Never raises: the round's report is
    # what this activity is for.
    handled = await asyncio.to_thread(_the_tech_leads_loop_on_the_floor, project, parked,
                                      long_running, set(resumed) | netted
                                      | {str(t).lstrip("#") for t, _h in cut_again})
    for finding in findings:
        mine = handled.get(str(finding.ticket or "").lstrip("#"))
        if mine is None:
            continue
        if mine.route == "tech-lead" and mine.result == "pending":
            outcomes[finding.key] = RESUMED
            if finding not in acted:
                acted.append(finding)
        elif mine.route in ("person", "maintainers") and mine.report is not None:
            finding.resumable = False
            finding.action = mine.report.brief()

    # ── SPEECH. Deduplicate the unchanged findings; what was ACTED ON this round is always said
    # (a quiet action is indistinguishable from no action), and the ack reminders ride along —
    # never resumable, the ticket already merged; the only button left is a person's `ack`.
    said = await asyncio.to_thread(_watch_history, project_name)
    acted_keys = {f.key for f in acted}
    quiet = [f for f in findings if f.key not in acted_keys]
    to_say, remember = worth_saying(quiet, said)
    await asyncio.to_thread(_remember_watch, project_name, remember)
    to_say = acted + to_say + reminders
    if not to_say:
        return f"nothing-new resumed:{len(resumed)}"

    text = report(to_say, agent_name="Tech lead", outcomes=outcomes, language=lang)
    channel = channel_destination(project)
    if channel:
        from beeverforge.adapters.channel import build_channel

        await asyncio.to_thread(
            lambda: build_channel(project).say(project=project, channel=channel, text=text))
    return f"reported:{len(to_say)} resumed:{len(resumed)}"


def _the_tech_leads_loop_on_the_floor(project, parked, long_running, resumed: set) -> dict:
    """`{ticket: Handled}` for each stop of the floor the Tech Lead's loop handled this round —
    `{}` when its switch on this project is off (`contracts/tech_lead.py`), and when anything
    failed, said in the log. CALLED FROM A THREAD: the plays act through the catalogue on the
    process's standing loop (`techlead/loop.py::catalogue_acts`)."""
    from beeverforge.contracts import tech_lead as authority

    try:
        mode = authority.loop_mode(project)
        if mode == authority.OFF:
            return {}
        from beeverforge.ops import notice
        from beeverforge.techlead import loop

        stops_now = loop.floor_stops(str(getattr(project, "name", "") or ""), parked,
                                     long_running, skip=resumed)
        acts = loop.catalogue_acts() if mode == authority.ON else None
        return {stop.card: loop.handle_stop(stop, project=project, acts=acts,
                                            withdraw=notice.withdraw_for_the_tech_lead)
                for stop in stops_now}
    except Exception as exc:  # noqa: BLE001 — the round reports as before
        activity.logger.warning("BEEVERFORGE_TECHLEAD_LOOP_FAILED project=%s (%s) — the round "
                                "reports as before", getattr(project, "name", "?"), exc)
        return {}


async def _resume_what_is_due(client, project_name: str, ledger, parked) -> list:
    """Pay the resumes the sweep recorded as due (`RESUME_DUE`): the rows that close what was sent.

    Each due card's job is resumed through `_resume_what_the_record_settled` — the round's one other
    resume site — once: a landed resume closes the debt as `resumed`, a job no longer parked closes
    it as `not-parked` (nothing to resume), and a failed send leaves it due, said in the log, for
    the next tick. `parked` maps the parked tickets, as the round spelled them, to their data."""
    from beeverforge.memory.ledger import RESUME_DUE, close_by_observation, waiting

    due = waiting(ledger, kind=RESUME_DUE)
    spelled = {str(t).lstrip("#"): t for t in parked}
    observed: dict = {}
    for loop in due:
        ticket = spelled.get(str(loop.subject).lstrip("#"))
        if ticket is None:
            observed[(loop.kind, loop.subject, loop.about)] = "not-parked"
            continue
        sent = await _resume_what_the_record_settled(client, project_name, str(ticket))
        if not sent:
            continue
        outcome = "resumed"
        observed[(loop.kind, loop.subject, loop.about)] = outcome
    return close_by_observation(due, observed)


async def _resume_or_owe_the_settled_park(client, project_name: str, ticket: str) -> tuple:
    """Resume the job parked for a requirement the record just settled; when the signal cannot be
    sent, the debt is a `RESUME_DUE` row, so the next round pays it (`_resume_what_is_due`) even
    though the card is already back in TO-DO and the question is already asked. Returns
    `(sent, rows_to_write)`."""
    if await _resume_what_the_record_settled(client, project_name, ticket):
        return True, []
    return False, [_a_resume_is_due(ticket, about="the-record", ts=_now_iso(), by="the record")]


def _belongs_to_the_same_cut_job(key: str, ticket: str, began) -> bool:
    """`key` (one of `cut-resumed.json`'s: `ticket@parked_at`) is a resume of THIS job no earlier
    than `began` — read as the MOMENT it names, never as its text. "Z" and "+00:00", with or
    without microseconds, name the same instant; a bare text compare does not treat them so."""
    from datetime import UTC, datetime

    found, _, stamp = key.partition("@")
    if found != str(ticket):
        return False
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return False
    return (when if when.tzinfo else when.replace(tzinfo=UTC)) >= began


async def _resume_what_a_restart_cut(
        client, project, parked, skip=frozenset()) -> tuple[list[str], list[tuple[str, float]]]:
    """Resume, ONCE FOR EACH JOB, the parked jobs `watch.cut_by_a_restart` finds, but for `skip`
    (the round's other resume sites take those) and a project switched off. A job a restart cut
    AGAIN after that is not run a third time: it comes back as `(ticket, hours)` to be told to
    whom it belongs. Kept is the moment each stopped (`cut-resumed.json`); a job began once, so a
    stop is of the same job while it lives. `(resumed, cut again)`."""
    import json
    from datetime import UTC, datetime, timedelta

    from beeverforge.paths import project_memory_dir
    from beeverforge.runtime.temporal.view import job_handle as tv_job_handle
    from beeverforge.techlead.watch import cut_by_a_restart

    if not getattr(project, "enabled", True):
        return [], []           # the project takes no work: nothing of it is run
    path = project_memory_dir(project) / "cut-resumed.json"
    try:
        done = set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        done = set()
    sent, again = [], []
    for job in cut_by_a_restart(parked, now=datetime.now(UTC)):
        if str(job.ticket).lstrip("#") in skip:
            continue
        key = f"{job.ticket}@{job.parked_at}"
        began = datetime.now(UTC) - timedelta(hours=job.hours, minutes=5)
        if any(_belongs_to_the_same_cut_job(k, job.ticket, began) for k in done):
            again.append((str(job.ticket), job.hours))
            continue
        try:
            await tv_job_handle(client, project.name, job.ticket).signal(
                "act_on_impediment", args=["resume", ""])
        except Exception as exc:  # noqa: BLE001 — said; the next round tries again
            activity.logger.warning("BEEVERFORGE_CUT_JOB_NOT_RESUMED #%s (%s: %s)", job.ticket,
                                    type(exc).__name__, exc)
            continue
        done.add(key)
        sent.append(job.ticket)
        activity.logger.warning("BEEVERFORGE_CUT_JOB_RESUMED project=%s #%s: a restart cut it and "
                                "nobody tried it again", project.name, job.ticket)
    if sent:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(sorted(done)), encoding="utf-8")
        except OSError:
            activity.logger.warning("BEEVERFORGE_CUT_JOB_RECORD_LOST project=%s", project.name)
    return sent, again


async def _resume_what_the_record_settled(client, project_name: str, ticket: str) -> bool:
    """Resume the job parked for the requirement, now that the product's record settled what it was
    parked on and the card carries the answer (flow v2 S4). Its own function, not a second resume in
    the round: the round resumes what it flagged resumable, and this is the one other thing it may
    resume — a park whose question the record answered, and nothing else. False, said in the log,
    when the signal could not be sent: the card carries the answer and a person presses resume."""
    from beeverforge.runtime.temporal.view import job_handle as tv_job_handle

    try:
        handle = tv_job_handle(client, project_name, ticket)
        await handle.signal("act_on_impediment", args=["resume", ""])
        return True
    except Exception as exc:  # noqa: BLE001 — said: the card carries the answer
        activity.logger.warning("BEEVERFORGE_RESUME_FAILED: the question of #%s was answered but "
                                "resuming its job failed (%s: %s) — retried on the next round",
                                ticket, type(exc).__name__, exc)
        return False


def _ask_about_a_requirement_park(project, ticket_id: str, note: str):
    """The park's question, put to the record and, past it, to the requester — once per park
    (flow v2 S4). The question is the park's own sentence in the card's language; its identity is
    the sentence, so the hourly round that finds the same park again asks nothing. None when the
    card could not be read, said in the log."""
    from beeverforge.techlead import voice as tl_voice

    lang = str(getattr(project, "language", "") or "")
    tracker = _tracker_for(project)
    try:
        ticket = tracker.get_ticket(ticket_id)
    except Exception as exc:  # noqa: BLE001 — a card that cannot be read is not asked about
        activity.logger.warning("BEEVERFORGE_ASK_NO_CARD: could not read #%s to ask about its park "
                                "(%s)", ticket_id, str(exc)[:120])
        return None
    repo, _ = _ref_repo(project, ticket_id)
    question = tl_voice.say(tl_voice.NARRATION, "ask.park-question", lang,
                            note=" ".join((note or "").split())[:300])
    return _ask_the_record_first(project, tracker, ticket, [question], trigger="requirement",
                                 lang=lang, repo=repo, once=True)


@activity.defn
async def open_review_loop(inp: ReviewLoopInput) -> str:
    """Record that something shipped carrying a review the factory did not act on (ADR-0021).

    Opened, not closed: the tech-lead's next round chases it once, and it closes when a person
    acknowledges. The alternative — announcing it and moving on — is what happened to #478, where a
    critical finding was produced, was correct, and reached nobody."""
    def _do() -> str:
        from beeverforge.memory import store as loop_store
        from beeverforge.memory.ledger import FINDING, open_loop

        loop = open_loop(
            FINDING, str(inp.issue), owner=OWNER, about=inp.decision, ts=_now_iso(),
            context={"detail": inp.detail[:400], "score": str(inp.score), "pr": inp.pr_url},
        )
        written = loop_store.write(inp.project, [loop])
        return f"opened:{written}"

    return await asyncio.to_thread(_do)


async def _terminal_outcome(client, project_name: str, ticket: str) -> str:
    """What actually happened to a job that is no longer on the running floor — or "" if we
    cannot tell, in which case the remedy loop stays PENDING rather than guessing.

    This is the positive-evidence half of "the ticket moved on": COMPLETED means the resume
    genuinely carried the job home; FAILED or TIMED_OUT means it did not survive; a human
    terminating or cancelling is neither — the loop closes neutral (`abandoned`), which
    `learn()` counts as neither success nor failure, so it can never tip `hopeless()` either
    way."""
    from temporalio.client import WorkflowExecutionStatus

    from beeverforge.techlead.memory import DID_NOT_WORK, WORKED

    try:
        from beeverforge.runtime.temporal.view import job_handle

        # 0.7's job too, until 1.0 (`job_handle`)
        desc = await job_handle(client, project_name, ticket).describe()
    except Exception as exc:  # noqa: BLE001 — cannot see → no verdict; PENDING is the honest state
        activity.logger.info("techlead memory: could not learn how #%s ended (%s) — its remedy "
                             "stays pending", ticket, exc)
        return ""
    status = desc.status
    if status == WorkflowExecutionStatus.COMPLETED:
        return WORKED
    if status in (WorkflowExecutionStatus.FAILED, WorkflowExecutionStatus.TIMED_OUT):
        return DID_NOT_WORK
    if status in (WorkflowExecutionStatus.TERMINATED, WorkflowExecutionStatus.CANCELED):
        return "abandoned"
    return ""  # still RUNNING under another id shape, or CONTINUED_AS_NEW — no verdict


#: Who owns the loops this activity opens. A string rather than a role object: the ledger is read
#: by other passes, and an owner they can filter on has to survive a scan.
OWNER = "techlead"


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


def _sig_of(finding, parked: list) -> str:
    """The failure fingerprint behind a finding, so history is looked up on WHAT BROKE rather than
    on which ticket it broke. The same throttling on #478 and #503 must reach one history, or a
    recurring problem is remembered as unrelated one-offs and nothing is ever learned."""
    from beeverforge.techlead.memory import signature

    for job in parked:
        if job.ticket == finding.ticket:
            return signature(job.note)
    return signature(finding.detail)


async def _what_the_engine_ends(project, client, on_people: list, now) -> None:
    """THE JOBS THE ENGINE ENDS WITHIN A DAY (`JOB_EXECUTION_CEILING_DAYS`) while they wait for a
    person and cannot say it themselves — one already waiting when this was installed, whose own
    timer is years away — said like any stop nobody answered, once (`runtime/unanswered.py`). NEVER
    RAISES: what could not be said is in the log."""
    from datetime import timedelta

    life = timedelta(days=JOB_EXECUTION_CEILING_DAYS)
    for card, wf in on_people:
        if getattr(wf, "start_time", None) and now > wf.start_time + life - timedelta(days=1):
            await _say_the_engine_ends(project, client, card, wf, ended=False)


async def _what_the_engine_ended(project, client) -> None:
    """THE JOBS THE ENGINE ENDED AT THEIR CEILING in the last two days, whatever they were doing,
    said on their cards, which stay where they are, with their work kept. Each once. NEVER
    RAISES."""
    from datetime import UTC, datetime, timedelta

    from beeverforge.runtime.temporal import view as tv_view

    try:
        names = [p.name for p in ProjectRegistry().list()]
        since = (datetime.now(UTC) - timedelta(days=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
        ended = [(tv_view.parse_job_id(str(wf.id), known_projects=names), wf)
                 async for wf in client.list_workflows(
                     f'WorkflowType = "JobWorkflow" AND ExecutionStatus = "TimedOut" AND '
                     f'CloseTime > "{since}"')]
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_STOP_UNSAID %s — the jobs the engine ended could not "
                                "be read (%s)", project.name, str(exc)[:160])
        return
    for (owner, card), wf in ended:
        if owner == project.name and card:
            await _say_the_engine_ends(project, client, card, wf, ended=True)


async def _say_the_engine_ends(project, client, card: str, wf, *, ended: bool) -> None:
    """One job's ending at its ceiling, said (`unanswered.say`): never for a run that is not in that
    state, and never on a card somebody moved on since. NEVER RAISES."""
    from datetime import timedelta

    from beeverforge.observability.job_record import record_ending
    from beeverforge.runtime import unanswered
    from beeverforge.runtime.temporal import view as tv_view
    from beeverforge.runtime.told_note import told

    try:
        handle = client.get_workflow_handle(wf.id, run_id=wf.run_id)
        described = await handle.describe()
        if tv_view.status_label(described.status) != ("timed_out" if ended else "running"):
            return
        if ended and tv_view.status_label(
                (await client.get_workflow_handle(wf.id).describe()).status) == "running":
            return          # another job of the card runs since
        try:
            did = dict(await handle.query("what_it_did") or {})
        except Exception as exc:  # noqa: BLE001 — a job that does not answer is said without it
            activity.logger.info("what the job of #%s had done could not be asked (%s)", card,
                                 str(exc)[:120])
            did = {}
        if did.get("told") and not ended:
            return
        note, _failure = await told(did.get("note"))
        line = await asyncio.to_thread(
            unanswered.say, project, StopEndsInput(
                project=project.name, issue=card, run=tv_view.chain_of(described), ended=ended,
                until=(wf.start_time + timedelta(days=JOB_EXECUTION_CEILING_DAYS)).isoformat(),
                note=note, operators_only=bool(did.get("operators_only")), by_time=ended,
                pr_url=str(did.get("pr_url") or ""), work=did.get("work") if ended else None),
            tracker=_queued(project, _tracker_for(project)), only_if_held=True)
        if not line:
            return
        if ended:       # …and the journal, which the job never wrote its last line in
            record_ending(project, card, JobState.ON_HOLD.value, by="the workflow",
                          note=note or "it had lived the longest a job may")
        await notify_coordinator_say(CoordinatorSayInput(project=project.name, text=line,
                                                         kind="needs_action"))
    except Exception as exc:  # noqa: BLE001 — see the docstring
        activity.logger.warning("BEEVERFORGE_STOP_UNSAID %s #%s — that its job %s could not be "
                                "said (%s)", project.name, card, "ended" if ended else "ends",
                                str(exc)[:160])


def _idle_minutes(parked: list, running: int, now=None) -> float:
    """How long the floor has had nothing moving: since the LAST job stopped, not since the oldest
    began. A parked job is not work, so a board full of parks reads as idle, which is what it is."""
    from datetime import UTC, datetime

    if running or not parked:
        return 0.0
    now = now or datetime.now(UTC)

    def stands(p) -> float:
        try:
            return (now - datetime.fromisoformat(p.parked_at)).total_seconds() / 60
        except (TypeError, ValueError):
            return 60.0 * p.hours
    return min(stands(p) for p in parked)


def _queued_cards_that_will_stop(project) -> list:
    """The queued cards the start check says cannot start (#1026), through the seam that returns
    `[]` while readiness is absent. An unreadable queue is said in the log and says nothing here."""
    from beeverforge.techlead import sight
    from beeverforge.techlead.conversation import tracker_for
    from beeverforge.techlead.watch import WillStop

    if sight._readiness_module() is None:
        return []
    cards, why = sight.todo_cards(project)
    if cards is None:
        activity.logger.warning("techlead watch: could not read the queue (%s) -- no card is "
                                "announced as one that will stop", why)
        return []
    judged: set[str] = set()
    try:
        found = sight.queue_not_ready(project, cards, tracker=tracker_for(project),
                                      language=str(getattr(project, "language", "") or ""),
                                      judged=judged)
    except Exception as exc:  # noqa: BLE001 — one unreadable queue must not fail the whole round
        activity.logger.warning("techlead watch: could not judge the queue (%s) -- no card is "
                                "announced as one that will stop", str(exc)[:160])
        return []
    # A BLOCK ONLY A PERSON CAN SETTLE IS ALSO A CONVERSATION (flow v2 lot 5): a `soon` session,
    # opened once per card and situation, settled when the card starts or the block clears
    from beeverforge.product import action_sessions

    action_sessions.sync_expected(project, found, cards, judged=judged, complete=not why,
                                  language=str(getattr(project, "language", "") or ""))
    return [WillStop(ticket=n.ref, title=n.title, reason=n.reason) for n in found]


async def _the_rounds_strandings(project) -> None:
    """The cards a work column (In progress, In review) holds with no job behind them, put back in
    the backlog (`settle_stranded`, work columns only), and the ones whose change MERGED with no
    job behind it taken to their delivery (`finish_merged`). The engine is asked for each card
    itself before it is moved, so a job that began a moment ago is never taken from. A needs-action
    column is left to the act's own dry run, as before. Logged; never raises: the round goes on."""
    # in here: `policy` reads files as it is imported, which a workflow may not do
    from beeverforge import actions
    from beeverforge.policy.vocabulary import OPERATOR

    try:
        out = await actions.perform("settle_stranded", project=project.name, apply=True,
                                    only_work=True, finish_merged=True, by=actions.Actor(
                                        id="techlead", display="the Tech Lead", via="techlead",
                                        admin=True, roles=frozenset({OPERATOR}),
                                        scopes=None))
    except Exception as exc:  # noqa: BLE001 — the round goes on; said by name
        activity.logger.warning("BEEVERFORGE_SETTLE_STRANDED_FAILED %s (%s)", project.name,
                                str(exc)[:160])
        return
    if not out.ok:
        activity.logger.warning("BEEVERFORGE_SETTLE_STRANDED_REFUSED %s (%s)", project.name,
                                out.message[:160])
    elif (out.data or {}).get("moved"):
        activity.logger.info("BEEVERFORGE_STRANDED_CARDS_FREED %s: %s", project.name,
                             ", ".join(f"#{c['ref']}" for c in out.data["moved"]))
    if (out.data or {}).get("finished"):
        activity.logger.info("BEEVERFORGE_MERGED_CARDS_FINISHED %s: %s", project.name,
                             ", ".join(f"#{c['ref']}" for c in out.data["finished"]))


async def _the_rounds_deliveries(project) -> None:
    """The cards its watched deploy left undelivered, read again against the later runs of the
    pipeline (`recheck_held`, T3). Logged; never raises: the round goes on."""
    # in here: `policy` reads files as it is imported, which a workflow may not do
    from beeverforge import actions
    from beeverforge.policy.vocabulary import OPERATOR

    try:
        out = await actions.perform("recheck_held", project=project.name, by=actions.Actor(
            id="techlead", display="the Tech Lead", via="techlead", admin=True,
            roles=frozenset({OPERATOR}), scopes=None))
    except Exception as exc:  # noqa: BLE001 — the round goes on; said by name
        activity.logger.warning("BEEVERFORGE_RECHECK_HELD_FAILED %s (%s)", project.name,
                                str(exc)[:160])
        return
    if not out.ok:
        activity.logger.info("techlead watch: the held cards of %s were not read again (%s)",
                             project.name, out.message[:160])
    elif (out.data or {}).get("delivered"):
        activity.logger.info("BEEVERFORGE_DELIVERED_BY_A_LATER_RUN %s: %s", project.name,
                             ", ".join(f"#{c}" for c in out.data["delivered"]))


def _queued_tickets(project) -> list[str]:
    """What is waiting in TO-DO — the other half of "the floor is idle and could be working".

    RETURNS STRINGS, converting at this boundary (#69). `readiness().todo` is still `list[int]`
    and stays that way here: that is `product/queue.py`, whose int-vs-ref classification is C-05's
    remaining scope and must not be changed as a side effect of this fix. The tech-lead subsystem
    speaks the provider's own ref end to end, so the conversion belongs at the seam between them
    rather than being smeared through either side.

    THE TOKEN IS NOT OPTIONAL. Called with none, `gh` runs unauthenticated and the read fails with
    "please run gh auth login"; the empty list that came back was indistinguishable from an empty
    TO-DO, so the tech-lead's idle-floor finding could never fire. It was observed in production
    doing exactly that. Resolved the same way `ProductModule.token` resolves it, and for the same
    reason: every real caller constructs this with nothing."""
    from beeverforge.credentials import deployment_tracker_token, tracker_token_for
    from beeverforge.product.board import read_board
    from beeverforge.product.queue import readiness

    # THE TRACKER'S AXIS, because a board IS a tracker object — `product/board._credential` says so
    # in writing and this site asked the forge anyway. It survived because that function tries
    # `tracker_token_for` first and only consults the caller's token after, so the wrong axis was
    # a last resort rather than the first. On a deployment whose two axes differ it is still the
    # wrong question, and the answer it produces is an empty board rather than an error.
    # EVERY CARD (`limit=0`): one queued weeks ago and not touched since waits like the others
    token = tracker_token_for(project) or deployment_tracker_token(project) or None
    tickets, error = read_board(project, token=token, limit=0)
    if error:
        # An unreadable board is not an empty board. Reporting "nothing queued" here would tell the
        # tech-lead the floor has nothing to do — the exact opposite of what an unreadable board
        # means, and a lie it would then act on.
        activity.logger.warning(
            "techlead watch: could not read the board (%s) — this round cannot tell whether the "
            "floor is idle with work waiting, so it will not claim either way", error)
        return []
    # BY KEY, AS THIS BOARD NAMES ITS COLUMNS (#502): read by the platform's `TO-DO`, a board whose
    # queue is `A Fazer` had nothing queued, and the idle-floor finding fired beside a full queue
    from beeverforge.product.board import stages_for

    return [str(n) for n in readiness(tickets, stages=stages_for(project, tickets,
                                                                 token=token)).todo]


def _recent_causes(project_name: str) -> dict[str, int]:
    """How many DIFFERENT tickets failed each way lately. Three tickets failing the same way is one
    problem wearing three numbers, and no single diagnosis can see that."""
    from beeverforge.techlead.classify import classify

    try:
        from beeverforge.api.metrics_view import scan_records

        seen: dict[str, set] = {}
        for row in scan_records():
            if row.get("kind") != "job" or not row.get("note"):
                continue
            if str(row.get("pk") or row.get("project") or "") != project_name:
                continue
            cause = classify(str(row.get("note"))).cause
            seen.setdefault(cause, set()).add(str(row.get("ticket")))
        return {c: len(t) for c, t in seen.items()}
    except Exception as exc:  # noqa: BLE001 — a pattern we cannot see is not a reason to be silent
        # Losing this loses recurrence detection specifically: three tickets failing the same way
        # stop being one systemic cause and go back to looking like three unrelated parks.
        activity.logger.warning("could not read recent failure causes (%s) — this round cannot "
                                "spot a repeating cause", exc)
        return {}
