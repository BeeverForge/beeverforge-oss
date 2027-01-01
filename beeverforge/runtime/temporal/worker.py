"""The Temporal worker — hosts the workflow + activities and executes them.

Run it where the credentials live (the bot key, the Claude token): the worker
mints tokens and drives sandboxes. In dev it connects to a local dev-server
(free, no account); on deploy the SAME code points at Temporal Cloud + Fargate —
only the connection target changes (address/namespace/TLS via env).

    python -m beeverforge.runtime.temporal.worker            # → localhost:7233, ns 'default'
    TEMPORAL_ADDRESS=... TEMPORAL_NAMESPACE=... python -m beeverforge.runtime.temporal.worker
"""

from __future__ import annotations

import asyncio
import logging
import signal
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

try:
    from temporalio.worker import Worker
except ModuleNotFoundError as _exc:
    # RUN AS THE MODULE THIS DOCSTRING NAMES, on an install without the `runtime` extra, the first
    # thing a person read was a raw `ModuleNotFoundError: No module named 'temporalio'` (#178, the
    # leftover #174 named). As a program it refuses in the one sentence every surface gives for
    # that condition; as an IMPORT it still raises, because whoever imported it has an `except`
    # of its own and a `SystemExit` out of an import would walk straight through it.
    if __name__ != "__main__" or (_exc.name or "").split(".")[0] != "temporalio":
        raise
    from beeverforge.runtime.host import CLIENT_MISSING

    raise SystemExit(f"✗ the worker cannot start: {CLIENT_MISSING}") from None

from beeverforge import former_names
from beeverforge.namespace import BadJobBranchPrefix, job_branch_prefix, operator_path
from beeverforge.observability import health
from beeverforge.runtime.temporal import (
    FORMER_TASK_QUEUE,
    TASK_QUEUE,
    max_concurrent_activities,
    retire,
)
from beeverforge.runtime.temporal.activities import (
    a_commit_from_outside,
    adjust_pr,
    announce_rate_pause,
    answer_review_threads,
    available_slots,
    back_up_product_state,
    card_adjusted,
    card_pass_granted,
    card_question_sweep,
    check_ci_status,
    check_deploy_status,
    check_pr_merged,
    check_pr_status,
    claim_card,
    close_pr,
    complete_the_commit,
    conversation_fast,
    conversation_overheard,
    conversation_report,
    conversation_turn,
    coordinator_advise,
    deploy_failure_detail,
    diagnose_impediment,
    distil_conversations,
    end_for_refinement,
    fetch_ticket_title,
    file_documents,
    force_merge_pr,
    gather_context,
    go_on_after_main,
    ingest_documents,
    keep_what_a_skip_leaves,
    look_at_the_main_line,
    mark_needs_action,
    merge_cannot_be_pinned,
    merge_pr_now,
    merge_pr_saying_why,
    notify_coordinator,
    notify_coordinator_say,
    notify_deploy,
    onboard_product,
    only_the_factorys,
    open_review_loop,
    pr_ended_by,
    pr_head_sha,
    pr_mergeable_state,
    preflight_check,
    preview_down,
    preview_logs,
    preview_materialise,
    preview_plan,
    preview_up,
    preview_watch,
    product_breakdown_did_not_finish,
    product_role_answer,
    product_role_ask,
    product_role_baseline,
    product_role_break_down,
    product_role_card,
    product_role_needs_action,
    product_role_queue,
    product_role_say,
    product_sweep,
    promote_staging,
    prove_box,
    publish_work_history,
    purge_expired_records,
    read_ci_checks,
    ready_to_start,
    reap_previews,
    record_job_metrics,
    record_outcome,
    refresh_knowledge,
    refresh_pr_description,
    refresh_product_knowledge,
    release_claim,
    release_prod,
    remember_conversations,
    repair_ci,
    rerun_declared_check,
    review_pr,
    run_contents,
    run_its_checks_on_todays_main,
    run_job,
    run_the_expired_build_again,
    say_the_re_review,
    say_who_acts,
    scan_projects,
    scan_todo,
    settle_conflict,
    settle_ticket,
    split_ticket,
    start_jobs,
    stop_job,
    take_a_place,
    tech_lead_projects,
    techlead_ask,
    techlead_cards_did_not_finish,
    techlead_session_turn,
    techlead_watch,
    techlead_writes_cards,
    tell_a_stop_ends,
    tell_the_operators_the_map_is_behind,
    tell_the_operators_the_memory_is_behind,
    tell_the_requester,
    tell_the_requester_it_merged,
    the_claim_id,
    the_commit_it_is_at,
    the_pr_ending,
    tracker_budgets,
    update_pr_branch,
    verify_gate_seal,
    wake_tech_lead,
    what_holds_the_merge,
    withdraw_the_arming,
    work_history_projects,
)
from beeverforge.runtime.temporal.card_comments import (
    CARD_COMMENT_ACTIVITIES,
    CardCommentsWorkflow,
    CardCommentWorkflow,
)
from beeverforge.runtime.temporal.card_tests import CARD_TEST_ACTIVITIES, CardTestsWorkflow
from beeverforge.runtime.temporal.connection import (
    EngineNotDeclared,
    EngineNotListening,
    address,
    connect_at_birth,
    namespace,
)
from beeverforge.runtime.temporal.conversation import ConversationWorkflow
from beeverforge.runtime.temporal.interceptors import AboutItsProject
from beeverforge.runtime.temporal.merge_turn import MERGE_TURN_ACTIVITIES, MergeTurnWorkflow
from beeverforge.runtime.temporal.poller import PollWorkflow
from beeverforge.runtime.temporal.queues import KIND_QUEUES, ByKind
from beeverforge.runtime.temporal.techlead_session import (
    TechLeadSessionWorkflow,
    TechLeadWakeWorkflow,
)
from beeverforge.runtime.temporal.vocabulary import WORKER_ROLE
from beeverforge.runtime.temporal.workflow import (
    AskWorkflow,
    BoxProveWorkflow,
    CardQuestionSweepWorkflow,
    ClaimReleaseWorkflow,
    CoordinatorWorkflow,
    DeploymentProbeWorkflow,
    DeployWatchWorkflow,
    GateKeyProbeWorkflow,
    JobWorkflow,
    KnowledgeRefreshWorkflow,
    MetricsBackupWorkflow,
    MetricsPurgeWorkflow,
    OnboardWorkflow,
    PreviewReapWorkflow,
    PreviewWorkflow,
    ProductAnswerWorkflow,
    ProductAskWorkflow,
    ProductBaselineWorkflow,
    ProductBreakdownWorkflow,
    ProductCardWorkflow,
    ProductKnowledgeRefreshWorkflow,
    ProductNeedsActionWorkflow,
    ProductQueueWorkflow,
    ProductSayWorkflow,
    ProductSweepWorkflow,
    TechLeadCardsWorkflow,
    TechLeadWatchWorkflow,
    WorkHistoryWorkflow,
)

log = logging.getLogger("beeverforge.worker")

#: `WORKER_ROLE` — what this half of the deployment calls itself when it announces its build
#: (#135) — is DEFINED in `vocabulary.py` and imported at the top (#178): `beeverforge doctor`
#: reads the word to say which half runs a different build, and importing THIS module for one
#: string costs `temporalio`.

# EVERY activity the workflows can call must be in this list, or the worker raises
# NotFoundError at run time (a new activity that's imported but never registered is invisible
# until it's invoked in prod — how the poller's budget read slipped through once). The worker
# registration guard holds it: the workflows' referenced activities must all be here.
WORKER_ACTIVITIES = [
    run_job, stop_job, check_pr_merged, check_pr_status, check_ci_status, read_ci_checks,
    rerun_declared_check,
    pr_ended_by,  # #766: who merged a pull request outside the job, for its note
    the_pr_ending,  # …and whether it ended, asked on its own for as long as the job waits
    repair_ci, check_deploy_status, deploy_failure_detail, notify_deploy, fetch_ticket_title,
    run_contents,  # what a green run published, for the criteria that name it
    promote_staging, release_prod, scan_projects, scan_todo, start_jobs,
    take_a_place,  # ADR-0065: the place a job a person answered goes back to work in
    tell_a_stop_ends,  # …and a stop nobody answered, said before its job ends and when it has
    keep_what_a_skip_leaves,  # …and the documents of a card a person set aside
    # The check a human gate's answer must pass before a release or a merge acts on it. A gate
    # that cannot run it drops every answer, so an unregistered one is a factory nobody can
    # approve anything on.
    verify_gate_seal,
    available_slots, preflight_check, split_ticket, tracker_budgets,
    # ready-before-the-lane: the pickup's door, between the scan and the start — a card the
    # pre-flight does not verify never takes a lane. Registered, or every tick fails at it.
    ready_to_start,
    # ADR-0048 — the gather after the sizing and the sweep that reads the answers. REGISTERED,
    # not just defined: a workflow calling an unregistered activity raises NotFoundError at run
    gather_context, card_question_sweep,
    # the poller's own pause, said out loud — an activity the workflow calls on a
    # tick nobody is watching, which is exactly the shape that must be registered
    announce_rate_pause,
    pr_mergeable_state, pr_head_sha, update_pr_branch, run_the_expired_build_again, force_merge_pr,
    merge_cannot_be_pinned,
    # a card held by a red main line: the look at the line, its own work run on it, its checks
    look_at_the_main_line, go_on_after_main, run_its_checks_on_todays_main, withdraw_the_arming,
    # #68 — the three answers to a human-gated merge. REGISTERED, not just defined:
    # an activity the worker does not know about fails at the moment a human finally
    # answers the gate, hours later, with an unknown-activity-type error.
    # …and #181's fourth: re-review. Same rule — a person presses it hours later, and an
    # unregistered activity fails at exactly that moment.
    merge_pr_now, merge_pr_saying_why, complete_the_commit, the_commit_it_is_at,
    what_holds_the_merge,
    # #1303, F2: whether a pass a restart cut may be taken for a correction — a person waiting on
    # a card a worker just restarted would otherwise wait on an activity nobody runs
    only_the_factorys, a_commit_from_outside,
    close_pr, adjust_pr, review_pr, settle_conflict,
    answer_review_threads,  # …and #1273's: the threads a pass answered, replied to and resolved
    # K8: what a re-review came to, said on the card — the same rule as the line above
    say_the_re_review,
    refresh_pr_description,
    say_who_acts,
    coordinator_advise, notify_coordinator, notify_coordinator_say,
    # #749 — a job's claim on its card, the first thing a job of a shared board does, and the id
    # it claims as, for a doctor run in the panel
    claim_card, the_claim_id,
    # #750 — a job's claim released at its exit, and by the worker for a job that is gone
    release_claim,
    mark_needs_action, settle_ticket, record_outcome, diagnose_impediment, record_job_metrics,
    # a run that found its card needs refinement ends the job: the card back in the backlog,
    # awaiting refinement with the product owner, and the lane free
    end_for_refinement,
    # #401 — the requester told the change is theirs to try, from the merge watch
    tell_the_requester,
    # #413 — an adjust pass ends the way the first did: the door's `adjusted`. REGISTERED with the
    # merge-gate answers' reason: a person presses Adjust hours later, and an unknown activity
    # type fails at exactly that moment
    card_adjusted,
    # the record of a grant the job took, minutes or days after it started
    card_pass_granted,
    # #448 — and told it went in, the moment it merged, whoever merged it
    tell_the_requester_it_merged,
    # T7 — the documents a card delivers, filed into the product's context repository
    file_documents,
    refresh_knowledge, product_sweep, techlead_watch, open_review_loop,
    # …and a map that could not be refreshed, every try spent, said to the operators
    tell_the_operators_the_map_is_behind,
    # #269 — the product's documents, read on the knowledge refresh's own tick, and its quiet
    # conversations distilled just before them (slice 3)
    ingest_documents, distil_conversations, remember_conversations,
    tell_the_operators_the_memory_is_behind,
    # #1004 — a product's knowledge brought up to date when somebody asks, not only on the tick
    refresh_product_knowledge,
    # #237 — one project's box proven when somebody asks through the `box_prove` row
    prove_box,
    # #237 — one project's repositories onboarded when somebody asks through the `onboard` row
    onboard_product,
    # the tech-lead's chat runs WHERE AGENTS AUTHENTICATE — the panel dispatches here
    techlead_ask,
    # …and so does the product role's drafting, for the same reason and by the same route (#98).
    product_role_ask,
    # …and the breakdown that turns an accepted requirement into cards (#98), and the telling of
    # one that did not finish to the conversation that started it (review of #616).
    product_role_break_down,
    product_breakdown_did_not_finish,
    # …and what the product role hands to the Tech Lead to write as cards (`TechLeadCardsWorkflow`)
    techlead_writes_cards,
    techlead_cards_did_not_finish,
    product_role_queue,
    product_role_card,
    product_role_baseline,
    product_role_needs_action,
    # kept for the `ProductSayWorkflow`s in flight, answering "ask again" (#266 slice 3)
    product_role_say,
    # …and every conversation's turn, its read-only answers and the late answer sent back through
    # the door — the conversation's own activities (#266 slice 3, ADR-0051 D3–D6)
    conversation_turn, conversation_fast, conversation_report,
    # …and a stop told to a project's tech lead, where the tech lead is a session: the round that
    # sees it, and the turn that works on it (#1294, ADR-0061)
    tech_lead_projects, wake_tech_lead, techlead_session_turn,
    # …and keeping what a group said that was not addressed to the role: recorded, never a turn
    # (#266 slice 6, ADR-0051 D14)
    conversation_overheard,
    # …and answering a staged proposal, because a yes on an `accept` chains into the breakdown and
    # a yes on an `align` ends in a model call — which kind a token names is only knowable after
    # the entry is read, so the whole act runs where agents authenticate (#105).
    product_role_answer,
    # ADR-0050 — the previews' end. Registered for the rule at the top of this list: the schedule
    # fires it every ten minutes on a worker nobody is watching.
    reap_previews,
    # #201 — the metrics store's expired rows, deleted from the file on the same rule: a schedule
    # fires it every six hours.
    purge_expired_records,
    # lot 6 — the daily archive of what cannot be rebuilt, scheduled only while a directory is set
    # and registered always, on the rule at the top of this list.
    back_up_product_state,
    # #934 — each project's work-item history, and (#935) its change requests and releases,
    # published through the sink on the same rule: a schedule of its own fires it, one activity
    # per project.
    work_history_projects, publish_work_history,
    # …and a preview on demand: a person presses start on a card hours after the job moved on,
    # and an unregistered step fails at exactly that moment.
    preview_materialise, preview_plan, preview_up, preview_watch, preview_logs, preview_down,
    # …and a person's comment on a card: read every minute, acknowledged, worked out and posted.
    *CARD_COMMENT_ACTIVITIES,
    # …and the project's pipeline run for a card's tests, after a person's yes.
    *CARD_TEST_ACTIVITIES,
    # …and the line of jobs ready to merge into one repository (#1324).
    *MERGE_TURN_ACTIVITIES,
]


#: Every workflow the worker runs, on `TASK_QUEUE` (and on 0.7's queue).
WORKER_WORKFLOWS = [
    JobWorkflow, PollWorkflow, DeployWatchWorkflow, CoordinatorWorkflow,
    ProductSweepWorkflow, TechLeadWatchWorkflow, AskWorkflow,
    CardQuestionSweepWorkflow,
    ProductAskWorkflow, ProductBreakdownWorkflow, TechLeadCardsWorkflow,
    ProductQueueWorkflow, ProductCardWorkflow,
    ProductSayWorkflow, ProductNeedsActionWorkflow,
    ProductBaselineWorkflow, ProductAnswerWorkflow,
    PreviewReapWorkflow, PreviewWorkflow, MetricsPurgeWorkflow,
    MetricsBackupWorkflow,
    # each project's work-item history, through the sink (#934)
    WorkHistoryWorkflow,
    # what people wrote on the cards, and the answer to each comment
    CardCommentsWorkflow, CardCommentWorkflow,
    # the project's pipeline, run for the evidence of a card's tests
    CardTestsWorkflow,
    # one repository's merges, one at a time (#1324)
    MergeTurnWorkflow,
    KnowledgeRefreshWorkflow,
    # an asked refresh of a product's knowledge, one flight per product (#1004)
    ProductKnowledgeRefreshWorkflow,
    # an asked box proof, one flight per key and ref (#237)
    BoxProveWorkflow,
    # an asked onboarding, one flight per project (#237)
    OnboardWorkflow,
    # one per conversation with the product role (#266 slice 3)
    ConversationWorkflow,
    # one per project whose tech lead is a session, per stop (#1294)
    TechLeadSessionWorkflow,
    # …and the look that finds the stops, on a schedule of its own
    TechLeadWakeWorkflow,
    # `beeverforge doctor`'s question: does this worker accept the key there?
    GateKeyProbeWorkflow,
    # `beeverforge doctor`'s other question: which id does this worker claim as?
    DeploymentProbeWorkflow,
    # a claim released as this worker, for a stopped job or a closed card (#750)
    ClaimReleaseWorkflow]


def _workers(client, queues: tuple[str, ...]) -> list:
    """A worker for each queue of `queues`, which run the workflows, and one for each kind of long
    activity (`queues.py`), which runs no workflow. EVERY ONE SERVES EVERY ACTIVITY: an activity
    scheduled under an earlier table is still found where it waits."""
    async def one_failed(_exc: BaseException) -> None:
        # the SDK then shuts that one down on the retire's grace: what runs is cut as by a stop
        retire.cut_after(built, DRAIN_SECONDS)

    built = [Worker(
        client,
        task_queue=queue,
        workflows=WORKER_WORKFLOWS if queue in queues else [],
        activities=WORKER_ACTIVITIES,
        # EVERY ACTIVITY WHOSE INPUT NAMES A PROJECT LOGS ABOUT IT (#681): with JSON log lines,
        # each record a job, a check or a sweep writes says the project and its product.
        interceptors=[retire.AsACut(), AboutItsProject(), ByKind()],
        # EACH QUEUE HAS ITS OWN SLOTS (#1297). One slot made every activity wait behind the
        # hours-long run_job (2026-07-23: a deploy check queued 49 minutes), and one shared eight
        # still let builds and rounds hold an answer to a person.
        max_concurrent_activities=max_concurrent_activities(queue),
        # THE RETIRE'S, the longer of the two: a stop's `DRAIN_SECONDS` is kept by `retire`
        graceful_shutdown_timeout=timedelta(seconds=retire.seconds()),
        on_fatal_error=one_failed,
    ) for queue in (*queues, *KIND_QUEUES)]
    return built


def _a_thread_for_every_slot(queues: tuple[str, ...]) -> None:
    """Size the pool the activities share. `asyncio.to_thread` runs nearly all of each one, and
    its own pool is the machine's CPUs plus four: on two CPUs, six builds held every conversation
    whatever its queue (#1297). Two for each slot, because an activity may ask for a second
    thread while the first one works."""
    slots = sum(max_concurrent_activities(queue) for queue in (*queues, *KIND_QUEUES))
    asyncio.get_running_loop().set_default_executor(
        ThreadPoolExecutor(max_workers=2 * slots, thread_name_prefix="activity"))


#: The longest a first sentence may be and still be preferred to the fixed slice. A "sentence"
#: this long is not one — it is a paragraph that happens to contain `". "` — and printing it
#: whole is the unbounded log line this helper exists to prevent.
_SENTENCE_CAP = 1000


def _readable(exc: BaseException, cap: int = 200) -> str:
    """The reason, bounded — WHICHEVER FORM SAYS MORE, never cut in half.

    A FIXED SLICE DISCARDED THE REMEDY. The platform's own refusals are written for a person:
    the first clause names what was refused and everything after it says what to do about it, so
    `str(exc)[:200]` kept the complaint and dropped the fix — measured the day the channel
    refusal grew a remedy longer than the cut (2026-08-26), which is the only reason anybody
    looked.

    AND THEN KEEPING THE SENTENCE COST MORE THAN THE SLICE EVER DID. Preferring the first
    sentence unconditionally is the same defect facing the other way: a vendor SDK raises
    `Request failed. status=503 body={…}` — 392 characters whose first sentence is fourteen —
    and the diagnostic became the word "failed", with the status code and the body gone. That is
    strictly less than the slice this helper replaced, in the one place an operator reads it.

    So the two forms COMPETE and the longer wins: a refusal whose remedy runs past the cut keeps
    its whole sentence; a dump whose first sentence says nothing keeps `cap` characters of the
    part that does. Bounded either way — never past `_SENTENCE_CAP + 1`."""
    reason = str(exc)
    if len(reason) <= cap:
        return reason
    truncated = reason[:cap]
    first, dot, _rest = reason.partition(". ")
    sentence = f"{first}." if dot and len(first) <= _SENTENCE_CAP else ""
    return sentence if len(sentence) > len(truncated) else truncated


def start_channel_listeners(projects) -> list:
    """One channel adapter per DISTINCT kind the registry's projects speak through, each with its
    listeners started; the adapters are returned so the caller can HOLD them.

    WHY THE REGISTRY AND NOT ONE DEPLOYMENT-WIDE ANSWER. This used to be `build_channel()` with
    no project, which `channel_kind` resolves to the panel for any deployment — so the Slack
    Socket Mode listeners (chat replies, approve/reject clicks) were reached by nothing from the
    day the default flipped to the panel (2026-08-06) until 2026-08-26, while the worker image
    still installed the Slack extra "for the embedded tech-lead chat". A deployment-wide variable
    would have been the same defect one step later: nobody sets it, it resolves to the panel, and
    every existing Slack deployment (which declares only per-project coordinates) stays mute with
    nothing reporting the absence. The projects are the source of truth for which kinds exist —
    one Slack project and one add-on project is two adapters, and that is not a single value.

    ONE ADAPTER PER KIND, not per project: Slack's `start_listeners` already iterates the registry
    itself and opens one socket per project, so a second call per project would double every
    listener. An add-on whose listeners are per project does the same inside its own adapter.

    NO PROJECTS → THE PANEL, which is the surface that always exists: `build_channel()` with
    nothing in hand. A kind the registry refuses, or an adapter whose listeners fail to start, is
    LOGGED BY NAME and skipped — the durable worker serves jobs regardless, and the absence of a
    listener has a sentence in the log rather than a silence in a chat."""
    from beeverforge.adapters.channel import build_channel, channel_kind

    kinds: list[str] = []
    by_kind: dict[str, object] = {}
    for project in projects:
        kind = channel_kind(project)
        if kind not in by_kind:
            by_kind[kind] = project
            kinds.append(kind)
    if not kinds:
        kinds, by_kind = ["panel"], {"panel": None}

    held: list = []
    for kind in kinds:
        try:
            adapter = build_channel(by_kind[kind])
            adapter.start_listeners()
        except Exception as exc:  # noqa: BLE001 — one channel's failure is a line, not a dead worker
            log.error("the %r channel's listeners did not start (%s) — the worker is up and will "
                      "run jobs, but nothing is listening on that channel", kind, _readable(exc))
            continue
        log.info("channel %r listening", kind)
        held.append(adapter)
    return held


def stop_channel_listeners(adapters) -> None:
    """Ask each held adapter that can to stop listening (`StoppableChannel`), so that a retiring
    worker and the one that replaced it do not both answer a message. Never raises."""
    for adapter in adapters:
        stop = getattr(adapter, "stop_listeners", None)
        if stop is None:
            continue
        try:
            stop()
        except Exception as exc:  # noqa: BLE001 — one channel's failure is a line, not a cut retire
            log.error("the %r channel's listeners did not stop (%s) — this retiring worker may "
                      "still answer there until it exits",
                      getattr(adapter, "kind", None) or type(adapter).__name__, _readable(exc))


#: How long a worker told to stop waits for what it is running before it cancels it. Short work (an
#: answer, a merge, a write on a card) ends inside it. A build does not: it is cancelled as a
#: shutdown, which ends its agent and lets its job go on from that step on the next worker.
#: Whatever stops the process must wait longer than this and the minute a cancelled pass takes to
#: end (`stop_grace_period` in the compose file).
DRAIN_SECONDS = 60


async def serve(workers, channels=()) -> None:
    """Run the workers until one ends, or until SIGTERM — and then stop taking work and wait for
    what runs (`DRAIN_SECONDS`). Without this the signal killed the process where it stood: every
    activity was found only by its heartbeat stopping, or by its ceiling.

    SIGUSR1 RETIRES THEM (#1297): the same, except that what runs is waited for as long as
    `retire.seconds()`, while another worker takes the new work, and `channels`' listeners are
    stopped. A SIGTERM during a retire stops as it always does."""
    asked = asyncio.Event()
    loop = asyncio.get_running_loop()
    retiring, short = False, retire.ended_short()
    cuts: list[asyncio.TimerHandle] = []

    def stop() -> None:
        log.info("asked to stop: taking no new work, and waiting up to %ss for what is running",
                 DRAIN_SECONDS)
        cuts.append(retire.cut_after(workers, DRAIN_SECONDS))
        asked.set()

    def retire_them() -> None:
        nonlocal retiring
        if asked.is_set():
            return
        retiring = True
        log.info("BEEVERFORGE_RETIRING: taking no new work; %s activities still running are let "
                 "finish, for at most %ss", retire.held(workers), retire.seconds())
        health.retiring()
        # A THREAD OF ITS OWN: one that hangs must not hold the loop the running work is on
        threading.Thread(target=stop_channel_listeners, args=(channels,), daemon=True,
                         name="stop-listeners").start()
        asked.set()

    handlers = {signal.SIGTERM: stop}
    if hasattr(signal, "SIGUSR1"):
        handlers[signal.SIGUSR1] = retire_them
    try:
        for signum, handler in handlers.items():
            loop.add_signal_handler(signum, handler)
    except (NotImplementedError, RuntimeError):     # no signal handlers on this platform
        await run_together(workers)
        return
    try:
        await run_together(workers, asked)
        if retiring and (cut_short := retire.ended_short() - short):
            log.warning("BEEVERFORGE_RETIRE_CUT: this worker ends, and %s activities it held were "
                        "cut; their jobs go on, on another worker", cut_short)
        elif retiring:
            log.info("BEEVERFORGE_RETIRED: nothing is left running, this worker ends")
    finally:
        for cut in cuts:
            cut.cancel()
        for signum in handlers:
            loop.remove_signal_handler(signum)


async def run_together(workers, asked_to_stop: asyncio.Event | None = None) -> None:
    """Run every worker until ONE of them ends, then end the rest — and raise what it raised.

    One worker's `run` ending, by returning or by raising, always ended this process; with a
    second worker on 0.7's queue (until 1.0) that must stay true. `asyncio.gather` did not do it:
    a worker that raised left the other polling until the loop was torn down, and one that
    returned left the process up on half its queues. So: wait for the first to end, cancel the
    others (a Temporal worker's `run` shuts it down when cancelled), wait for them to finish, and
    hand back the first one's outcome. Cancelled from outside, every worker is cancelled too."""
    tasks = [asyncio.ensure_future(worker.run()) for worker in workers]
    asked = asyncio.ensure_future(asked_to_stop.wait()) if asked_to_stop else None
    try:
        done, _pending = await asyncio.wait([*tasks, *([asked] if asked else [])],
                                            return_when=asyncio.FIRST_COMPLETED)
        if asked in done:
            # ALL OF THEM, AND WAITED FOR: the first to finish draining must not cancel the other's
            await asyncio.gather(*(worker.shutdown() for worker in workers))
            done = set(tasks)
    finally:
        if asked:
            asked.cancel()
        # whatever ends them here (Ctrl-C, one of them ending) gives what runs a stop's time
        cut = retire.cut_after(workers, DRAIN_SECONDS)
        for task in tasks:
            task.cancel()
        # what the others raise on their way down is not the cause; the first one's is
        await asyncio.gather(*tasks, return_exceptions=True)
        cut.cancel()
    for task in done:
        task.result()


def _queues(poll_former: bool) -> tuple[str, ...]:
    """The queues that get a worker: this deployment's, and OpenFactory 0.7's when the boot
    decided the 0.7 install on the engine is the one this deployment upgrades (#739)."""
    if poll_former:
        return (TASK_QUEUE, FORMER_TASK_QUEUE)
    return (TASK_QUEUE,)


def _former_queue_said(queues: tuple[str, ...]) -> str:
    """What the worker's first line adds about 0.7's queue: only that it is polled, when it is."""
    if FORMER_TASK_QUEUE in queues:
        return f" (and OpenFactory 0.7's {FORMER_TASK_QUEUE}, until 1.0)"
    return ""


async def main() -> None:
    # #863: only the working directory's own `.env`, never one found by searching upwards from
    # the package (a bare `load_dotenv()`), nor from the working directory (`find_dotenv(usecwd=
    # True)` still walks to the root); then the operator file, which only fills what is unset.
    load_dotenv(Path.cwd() / ".env")  # bot credentials + Claude token for the activities
    load_dotenv(operator_path("env"))
    # …and an OpenFactory 0.7 `.env`'s names, read under the new ones (#264). `born` carried
    # the container's own environment before the log was set up; this carries the file's.
    former_names.warn(former_names.carry_over())
    # A REFUSED GATE OVERLAY STOPS THE WORKER BEFORE ANY WORK (ADR-0058 D1). The CLI callback
    # refuses `beeverforge worker`, but compose and `beeverforge up` start this module directly,
    # so the same refusal must stop that door too instead of running without the deployment's floor.
    from beeverforge.observability import logs
    from beeverforge.policy import gate_overlay

    overlay = gate_overlay.doctor_state()
    if overlay.status == "refused":
        raise logs.exiting(log, f"the worker cannot start: {overlay.message}")
    # SO DOES A FILE NO BOX MAY BE HANDED (`box_ca`): every job would stop at its box's start
    from beeverforge.adapters.sandbox import box_ca

    if (named := box_ca.configured()) and (why := box_ca.problem(named)):
        raise logs.exiting(log, f"the worker cannot start: {why}")
    # A PREFIX NO JOB BRANCH CAN HAVE (#742) is said at boot and stops no boot: the jobs already
    # running carry theirs, and each door that starts one refuses with this same sentence
    try:
        job_branch_prefix()
    except BadJobBranchPrefix as exc:
        log.error("BEEVERFORGE_JOB_BRANCH_PREFIX_REFUSED no job starts here: %s", exc)
    # NO KEY IS WRITTEN TO DISK AT BOOT (#742). An App key handed over as content used to be copied
    # into a temp file here; the minter takes the content (`credentials.app_private_key` reads it
    # first, through the credential store), so the copy was read by nothing.
    # C-12: the registry the worker DRIVES is writable and outlives the image; the image only
    # carries a seed. Copy it in on first boot, and never over projects that are already there —
    # otherwise every deploy silently reverts whatever was registered at runtime.
    from beeverforge.registry import seed_registry

    seed_registry()
    # WHERE THE KEY OF THE CONVERSATIONS COMES FROM (ADR-0070), said at every start
    from beeverforge.memory import sealed
    from beeverforge.runtime.temporal import sealing

    sealed.say_at_start(log)
    # A WORKER WITHOUT THE KEY TAKES NO WORK: it could not read what waits for it, and each task it
    # took and failed would be an attempt spent
    if sealed.sealing_on():
        try:
            sealing.key()
        except OSError as exc:
            raise sealed.NoInstallationKey(
                f"the keys folder {sealed.keys_dir()} could not be read or written "
                f"({exc.strerror or exc}): the worker needs it before it takes work") from exc
    # ADR-0037 D2: the harness toolbox, copied out of the image into the volume the BOXES mount.
    # Same shape as the registry seed above and for the same reason — the image carries it, the
    # volume outlives the image — and idempotent, so a restart is not an 800 MB re-copy.
    #
    # Never fatal. A worker built without the toolbox stage must still start; the absence shows up
    # as a named finding in `beeverforge box prove`, not as a process that refuses to boot and says
    # nothing about why.
    from beeverforge.runtime.toolbox import populate as populate_toolbox

    try:
        populate_toolbox()
    except Exception as exc:  # noqa: BLE001 — a broken toolbox is a diagnosis, not a dead worker
        log.warning("could not populate the harness toolbox (%s) — boxes will have none, and "
                    "`beeverforge box prove` will say so", str(exc)[:200])
    # ADR-0015 v2: embed the tech-lead's chat listeners in the worker process (it's already
    # long-lived + has the registry, the App key, and the Claude token). Best-effort — a channel
    # hiccup never touches the durable worker. The ADAPTERS are what is held: each owns the
    # connections it opened, so keeping them alive keeps those alive.
    from beeverforge.registry import ProjectRegistry

    try:
        projects = ProjectRegistry().list()
    except Exception as exc:  # noqa: BLE001 — a malformed registry must not be a mute worker
        log.error("could not read the project registry to start the channel listeners (%s) — "
                  "only the panel will listen until it is fixed", str(exc)[:200])
        projects = []
    channels = start_channel_listeners(projects)  # held: they own the listeners
    # rows that waited through a restart are sent without waiting for the next job (#507)
    from beeverforge.observability import forward_sender

    forward_sender.start()
    # WHETHER THIS WORKER IS ALIVE AND CAN WORK, asked without a credential (#681). It serves no
    # HTTP of its own, so `BEEVERFORGE_HEALTH_PORT` makes it answer `/healthz` and `/readyz` — on
    # THIS loop, so a worker whose loop is stuck does not answer. OPENED HERE, AFTER THE STEPS
    # ABOVE AND NOT BEFORE THEM: they run on this loop and hold it (the toolbox's first copy is
    # ~800 MB), and a listener opened before them accepted connections and answered nothing, so a
    # liveness probe read a booting worker as a hung one (review of #818, measured). From here on
    # the loop awaits, so the port answers while the worker waits for its engine, and `/readyz`
    # says whether the engine answers. A supervisor gives a first boot time to copy — the compose
    # file's `start_period`; nothing answers on the port until then.
    from beeverforge.observability import logs

    _health = await health.listen()  # noqa: F841 — held: it serves for as long as the worker runs
    # WAITED FOR, BOUNDED (#135): started beside its engine, this dialled before the engine had
    # bound its port, died on the refusal, and took the set down. `connect_at_birth` says why the
    # wait is the worker's and why it asks the socket rather than the client's error text.
    client = await connect_at_birth()  # dev-server or Temporal Cloud, per env

    # Reconcile the schedules a deploy is responsible for (poller, tech-lead rounds, product
    # sweeps). Idempotent by construction. Best-effort so a Temporal hiccup never stops the worker
    # from serving jobs — but NEVER silent: a factory whose tech-lead does no rounds looks exactly
    # like a factory with nothing to report, and that is the whole failure #478 was made of.
    # SAY WHICH BUILD THIS IS, where the panel can read it (#135). Both containers mount the same
    # state volume and each could only ever print its OWN stamp — so a stack rebuilt by halves
    # looked entirely healthy: the pilot rebuilt his worker, pressed F5, and read a page served by
    # an image twenty-eight hours older, reporting the older world, with nothing on screen able to
    # say so.
    from beeverforge import namespace as _ns

    log.info("this worker runs build %s", _ns.announce_build(WORKER_ROLE) or "(not a built image)")

    from beeverforge.runtime.temporal.schedule import decide_former, ensure_all

    # WHETHER THE OPENFACTORY 0.7 INSTALL ON THIS ENGINE IS THE ONE THIS DEPLOYMENT UPGRADES
    # (#739), decided ONCE, here, before any worker starts: a worker that reached another
    # install's engine deleted its schedules and polled its queue. Never raises; a decision that
    # could not be made retires nothing and polls nothing, and says so.
    former = await decide_former()
    try:
        for line in await ensure_all(former=former):
            log.info("schedule %s", line)
    except Exception as exc:  # noqa: BLE001 — serving jobs matters more than reconciling schedules
        log.error(
            "COULD NOT RECONCILE SCHEDULES (%s) — the worker is up and will run jobs, but the "
            "tech-lead rounds and the product sweep may not be scheduled at all. Nothing will "
            "report their absence; check the Temporal UI.", exc)

    # (A second, watch-only reconcile stood here. `ensure_all` above already calls
    # `ensure_techlead_watch`, and has since f1d9fb2 — the duplicate was added on a mistaken
    # reading that nothing called it, and reconciled half of what the line above reconciles.)

    # A WORKER PER QUEUE (#1297: and one for each kind of long activity, `_workers`).
    # TWO OF THEM RUN THE WORKFLOWS UNTIL 1.0 (#264): this deployment's own queue, and OpenFactory
    # 0.7's, where a deployment upgraded in place against the same engine still has the workflows
    # 0.7 started and the activities they scheduled. A Temporal worker polls exactly one task
    # queue, so the former one gets a worker of its own, built from the same lists — a workflow
    # 0.7 started replays here and schedules its activities and children on the queue it runs on,
    # so the former queue needs every type the new one knows. Nothing starts work on it
    # (`FORMER_TASK_QUEUE` says why), so on a fresh deployment its worker simply never gets a task.
    # ONLY THIS DEPLOYMENT'S OWN 0.7 INSTALL (#739): with another install's schedules on the engine,
    # or none of them listed, the former queue is that install's and gets no worker here.
    queues = _queues(former.poll_former)
    _a_thread_for_every_slot(queues)
    workers = _workers(client, queues)
    # Printed for a person, as it always was — or, with JSON log lines, logged, so stdout carries
    # JSON too: a container's log is stdout and stderr together (review of #818).
    logs.announce(log, f"beeverforge worker up · {address()} · ns={namespace()} · "
                       f"queue={TASK_QUEUE}{_former_queue_said(queues)} · "
                       f"long work on {', '.join(KIND_QUEUES)}")

    # THE CLAIMS THIS DEPLOYMENT HOLDS WITH NO JOB RUNNING ARE RELEASED (#750): a claim whose job
    # ended while the worker was down, or whose release failed, holds its card against every
    # deployment sharing the board, and no clock ever frees it. BESIDE THE WORKERS, NOT BEFORE
    # THEM: each release is a slow forge call, and a worker that waited for a long list took no
    # work meanwhile. A job that claims a card again holds it under its own run, and each release
    # names the holder it listed, deployment AND run, so it never removes that claim. Never fatal,
    # and never silent: each release is one line, and a forge that did not answer is said.
    from beeverforge.runtime import claims as _claims

    async def reconcile_claims() -> None:
        try:
            await _claims.release_orphans(client)
        except Exception as exc:  # noqa: BLE001 — serving jobs matters more than reconciling claims
            log.error("COULD NOT RECONCILE THE CLAIMS THIS DEPLOYMENT HOLDS (%s) — doctor lists "
                      "any held with no job running, and `claim_release` frees one", exc)

    reconciling = asyncio.create_task(reconcile_claims())  # held, so it is not collected
    try:
        await serve(workers, channels)
    finally:
        reconciling.cancel()
        await asyncio.gather(reconciling, return_exceptions=True)


async def born() -> None:
    """`main()`, with the one failure that is about TIMING said as a sentence (#135).

    BOTH ENTRY POINTS COME THROUGH HERE — this module run with `-m`, which is what `beeverforge
    up` and the compose file start, and `beeverforge worker` — so an engine that never started
    listening ends the worker the same way whichever started it: the sentence on stderr, exit 1,
    and no traceback. #135 was filed with the traceback; what `up` prints under it is `✗ worker
    exited (1) — stopping the rest`, and the line above that one should say why.

    AND THE LOG IS SET UP HERE, for the same reason (#675): one format with a time, a level and a
    name, and the platform's INFO kept, whichever way the worker was started. With JSON lines,
    any other failure that ends the start is one JSON line too, its traceback inside it:
    `configure` hands the exception nobody catches to the log (fourth review of #818)."""
    from beeverforge.memory.sealed import NoInstallationKey
    from beeverforge.observability import logs

    # AN OPENFACTORY 0.7 ENVIRONMENT IS READ UNDER ITS NEW NAMES (#264) — carried BEFORE the log
    # is set up, because `OPENFACTORY_LOG_FORMAT` is how a 0.7 deployment asked for JSON lines,
    # and said after it, so the warning is a line of that log.
    carried = former_names.carry_over()
    logs.configure()
    former_names.warn(carried)
    try:
        await main()
    # AN ENGINE NOBODY DECLARED is the other refusal at birth (#163), said the same way (#73):
    # `connect_at_birth` asks `address()` before it waits, and its message is the sentence.
    except (EngineNotListening, EngineNotDeclared, NoInstallationKey) as exc:
        raise logs.exiting(log, f"worker: {exc}") from None


if __name__ == "__main__":
    asyncio.run(born())
