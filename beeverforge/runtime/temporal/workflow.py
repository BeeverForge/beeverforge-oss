"""JobWorkflow — the generic SDLC lifecycle as a durable Temporal workflow.

This is the SAME lifecycle the JobRunner has always expressed, now orchestrated
durably: implement→validate→review→PR, then (where a live pipeline exists) a
human-gated staging→prod promotion. The workflow body is deterministic — all
side effects go through activities — which is exactly what lets Temporal resume
it from the last completed step after a crash, and park it for days awaiting a
human's prod approval without polling or a lost job.

One workflow for every project; project-specific behavior comes from the config
the activities load (docs/architecture.md; the cloud realisation's runtime document ships
with the beeverforge-aws add-on package).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Coroutine, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from types import MappingProxyType
from typing import Any

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import (
    ActivityError,
    ApplicationError,
    FailureError,
    TimeoutType,
    WorkflowAlreadyStartedError,
    is_cancelled_exception,
)
from temporalio.exceptions import TimeoutError as TimedOut
from temporalio.workflow import ParentClosePolicy

with workflow.unsafe.imports_passed_through():
    from beeverforge import after_merge
    from beeverforge.adapters.sandbox.timeouts import ACTIVITY_CEILING

    # #237 — an asked box proof's bounds, beside the proof they bound: plain `timedelta`s
    from beeverforge.box_prove import PROOF_CEILING as BOX_PROOF_CEILING
    from beeverforge.box_prove import PROOF_HEARTBEAT as BOX_PROOF_HEARTBEAT
    from beeverforge.contracts import (
        DecisionOption,
        DecisionRequest,
        JobState,
        ReviewResult,
        RunResult,
        refinement,
    )

    # WHAT EACH STOP IS, beside its sentence: a table, and no I/O
    from beeverforge.contracts import stop as stops
    from beeverforge.contracts.checks import (
        ASK,
        INCONCLUSIVE,
        NOTHING_RAN,
        PROCESS,
        REPAIR,
        STALE,
        CiDecision,
        advisory_note,
        nothing_ran_note,
    )
    from beeverforge.contracts.decision import SKIP
    from beeverforge.contracts.project import (
        ADJUST_INSTRUCTION_CHARS,
        ADJUST_PASSES,
        ADJUST_PASSES_CEILING,
    )
    from beeverforge.contracts.review import not_a_verdict
    from beeverforge.contracts.review_threads import ThreadAnswer
    from beeverforge.contracts.run import (
        A_CHANGE_ASKED_FOR,
        A_CRITERION_SETTLED,
        A_PASS_AT_THE_MERGE,
        A_REPAIR_PASS,
        AFTER_THE_WAIT,
        FAILURE_MAX,
        FROM_THE_FORGE,
        GOES_ON,
        IN_CONFLICT,
        ITS_CHECKS_ARE_UNREAD,
        MENDED_BY_HAND,
        NOTHING_VERIFIES_IT,
        OLD_RED_REBASE_PARK,
        PUSHED_SINCE_IT_WAS_READ,
        THE_CARD_WAITED,
        THE_FACTORYS_CORRECTIONS,
        THE_FORGE_REFUSED,
        THE_NEW_REVIEW_LEFT_IT,
        THE_PULL_REQUEST_WAS_ALREADY_OPEN,
        ConflictRecord,
        DeliveredDocument,
        FinishedChange,
        KeptWork,
        LeftToAPerson,
        MainLine,
        MergeHold,
        PassAccount,
    )
    from beeverforge.contracts.state import (
        A_CANCELLED_JOB,
        AWAITING_REFINEMENT,
        KEEPS_ITS_CLAIM,
        REFINEMENT_ENDED,
    )
    from beeverforge.contracts.tech_lead import answers_for_itself
    from beeverforge.gate_seal import GRANT_PASS

    # a refresh of the code map's own limit, beside the round it bounds: plain `timedelta`s
    from beeverforge.knowledge.rounds import ROUND_CEILING as KNOWLEDGE_ROUND_CEILING
    from beeverforge.knowledge.rounds import ROUND_HEARTBEAT as KNOWLEDGE_ROUND_HEARTBEAT
    from beeverforge.lifecycle.handed_back import recorded_park
    from beeverforge.namespace import job_branch

    # #237 — an asked onboarding's bounds, beside the run they bound: plain `timedelta`s
    from beeverforge.onboarding.onboard import ONBOARD_CEILING, ONBOARD_HEARTBEAT

    # #1200: whether NOT VERIFIED alone holds a result — pure, of the result, so a poll carries
    # the result only when the project's named check may settle it
    from beeverforge.orchestrator import gate_on_base
    from beeverforge.orchestrator.merge_policy import a_check_may_settle, rejects

    # #1004 — an asked refresh's bounds, beside the pass they bound: plain `timedelta`s
    from beeverforge.product.refresh import PASS_CEILING as KNOWLEDGE_PASS_CEILING
    from beeverforge.product.refresh import PASS_HEARTBEAT as KNOWLEDGE_PASS_HEARTBEAT
    from beeverforge.product.voice import when_said

    # #448 slice 3: whether the reading standing now still admits a merge nobody presses — pure,
    # on the `verdict` query's own shape, so replay reads the same answer it recorded
    from beeverforge.review import holds, settles
    from beeverforge.review import left as what_is_left
    from beeverforge.review.holds import AFTER_A_PASS
    from beeverforge.review.verdict import of_result, still_admits_the_merge
    from beeverforge.roles.wakes import NO_ANSWER
    from beeverforge.runtime import ci_park
    from beeverforge.runtime.temporal.activities import (
        a_commit_from_outside,
        adjust_pr,
        answer_review_threads,
        back_up_product_state,
        card_adjusted,
        card_pass_granted,
        card_question_sweep,
        check_ci_status,
        check_deploy_status,
        check_pr_status,
        claim_card,
        close_pr,
        complete_the_commit,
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
        settle_conflict,
        settle_ticket,
        split_ticket,
        stop_job,
        take_a_place,
        techlead_ask,
        techlead_cards_did_not_finish,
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
        update_pr_branch,
        verify_gate_seal,
        wake_tech_lead,
        what_holds_the_merge,
        withdraw_the_arming,
        work_history_projects,
    )
    from beeverforge.runtime.temporal.attempts import AGAIN, once
    from beeverforge.runtime.temporal.io import (
        BREAKDOWN_GOES_ON,
        BREAKDOWN_RE_RUNS,
        BREAKDOWN_ROUNDS,
        HELD_WHATEVER_A_CHECK_SAYS,
        REVIEW_THREAD,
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
        DeployWatchInput,
        FiledDocuments,
        FileDocumentsInput,
        GateSealInput,
        GatherInput,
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
        PassGrantedInput,
        PlaceInput,
        PrDescriptionInput,
        PreflightInput,
        PrEndingInput,
        PreviewParams,
        PreviewPlanInput,
        PreviewStepInput,
        PreviewUpInput,
        PreviewWatching,
        ProductAnswerInput,
        ProductAskInput,
        ProductBaselineInput,
        ProductBreakdownInput,
        ProductCardInput,
        ProductNeedsActionInput,
        ProductQueueInput,
        ProductSayInput,
        PromoteInput,
        ReadyForYouInput,
        ReleaseInput,
        ReReviewSaidInput,
        RerunCheckInput,
        ReviewLoopInput,
        ReviewPassInput,
        RunContentsInput,
        RunJobInput,
        SplitInput,
        StopEndsInput,
        TechLeadCardsInput,
        TicketRef,
        WhoActsInput,
        WhoseCommitsInput,
        mergeable_state_at,
        settled_at,
    )
    from beeverforge.runtime.temporal.merge_turn import (
        Turn,
        TurnInput,
        ask_for_the_merge_turn,
        withdraw_the_merge,
    )

    # WHAT THE STANDING PR WAIT IS ON, in one definition the page can read (#148, #178). It was
    # defined in this file until #178, and this file imports `temporalio` — so the panel's page,
    # which prints the sentence, answered 500 on an install without the `runtime` extra. Imported
    # HERE, inside the sandbox pass-through, like the phrasebook below: a pure function of one
    # bool, so replay reads the same words it recorded. `workflow.merge_wait_note` stays a name.
    from beeverforge.runtime.temporal.vocabulary import (
        ASKED,
        GIVES_UP,
        HELD,
        ITS_TURN,
        LEAD_ASKED,
        LEAD_GAVE_UP,
        LEAD_HAS_IT,
        LEAD_THEIRS,
        LEAD_UNHEARD,
        LOOKED,
        LOOKING,
        NOT_AT_THE_GATE,
        SEAL_REFUSED,
        SILENT,
        TURN_IS_WAITED,
        WAITING,
        adjusts_spent_note,
        merge_wait_note,
        pr_unverified_note,
        release_passes_spent_note,
        why_no_grant,
    )
    from beeverforge.techlead import CODE as CAUSE_CODE
    from beeverforge.techlead import ENVIRONMENT as CAUSE_ENVIRONMENT
    from beeverforge.techlead import REQUIREMENT as CAUSE_REQUIREMENT
    from beeverforge.techlead import TREE as CAUSE_TREE
    from beeverforge.techlead import (
        TRY_AGAIN_SECONDS,
        TRY_FOR_SECONDS,
        classify,
        conflict_question,
        given_up,
        next_try,
        one_try,
        remedy_for,
        typed,
        unanswered,
    )

    # THE LIFECYCLE'S OWN PHRASEBOOK (#160). Eleven sentences were welded into this file, half of
    # them Portuguese and half English, so one client heard "Dividi o #12" and another "staging did
    # not verify" — both unprompted, neither in the language the project declares. Imported HERE,
    # inside the sandbox pass-through, because rendering is a dict lookup plus `format`: pure, and
    # therefore replay-safe. The language is `params.language`, a field for exactly this reason.
    from beeverforge.techlead import voice as tl_voice
    from beeverforge.util.causes import describe, describe_whole
    from beeverforge.util.cut import line_of

def _a_stop(params: JobParams | None, code: str, *, note: str = "",
            tried: dict[str, int] | None = None, **data: object) -> stops.Stop | None:
    """The entry of a stop the WORKFLOW makes (`contracts/stop.py`); `note` is what the thing that
    failed said, for a kind that goes by it.

    NONE IN A JOB BEGUN BEFORE STOPS HAD A CODE: what a stop is read as decides what the job does
    next, and a history replays what it read. A field of the job's own input says it
    (`JobParams.stops_have_codes`), so nothing is added to any history."""
    if params is None or not params.stops_have_codes:
        return None
    return typed(stops.of(code, tried=tried, **data), note)


#: What a merge that does not land stops on, by how `_decide_merge` was asked about it.
_HOLDS_THE_MERGE = {"check": stops.MERGE_HELD_BY_A_CHECK, "behind": stops.BEHIND_ITS_BASE,
                    "dirty": stops.FORGE_WILL_NOT_MERGE}


def _the_head_a_pass_pushed(passed: RunResult) -> str:
    """The last commit a factory pass's own account names (`PassAccount.head`), or "" when the
    pass names none — an older box, whose result falls back to the next clean read as before."""
    for row in reversed(passed.agent_passes or []):
        head = getattr(row, "head", "") or ""
        if head:
            return head
    return ""


def _the_commit_it_read(result: RunResult) -> str:
    """The commit the review in `result` read, or "" when nothing names it. `read_at` and
    `read_commit` are named only where a session or the policy merges; where a person does, it is
    the head the run or the pass pushed with its review."""
    return (result.read_at or result.read_commit or result.validated_head
            or _the_head_a_pass_pushed(result))


def _who_is_named(parked: RunResult, author: str) -> str:
    """Whom a park's notice is addressed to: the card's creator, as ` @name` — or nobody, for a
    park that is the operators' alone (`RunResult.operators_only`), which the creator can do
    nothing about."""
    return f" @{author}" if author and not parked.operators_only else ""


def _the_handle_a_park_resumes_with(parked: RunResult) -> str | None:
    """What the next run is handed to resume `parked`: its own session handle, or the marker for
    a park written before a finished change was recorded (#574), whose gates run again."""
    if (parked.state is JobState.ON_HOLD and parked.finished is None and parked.pr_url
            and "validations then failed" in (parked.note or "")):
        return OLD_RED_REBASE_PARK
    return parked.resume_handle


def _goes_on_with_no_builder(parked: RunResult) -> bool:
    """Whether a resume of `parked` runs no builder: it files the documents again (T7), or runs
    the end-to-end suite again."""
    code = parked.stop.code if parked.stop else ""
    return bool(parked.documents_unfiled) or code.startswith("end-to-end-")


def _quoted(exc: BaseException, params: JobParams, limit: int) -> str:
    """An error as the note of a stop quotes it, cut at a word; the whole is beside the note
    (`RunResult.failure`).

    AT THE CHARACTER IN A JOB BEGUN BEFORE STOPS HAD A CODE, as `_read_as` is for every job: that
    one is read by its note."""
    return describe(exc, limit=limit, whole_words=params.stops_have_codes)


def _read_as(exc: BaseException, limit: int) -> str:
    """The text the class of a failure's stop is read from (`typed`): cut where it always was,
    whatever the note shows. The class decides what the job does next, and half a word can be what
    a rule matched ("rate limit" of "rate limits"), so another cut would replay as other commands
    (TMPRL1100)."""
    return describe(exc, limit=limit, whole_words=False)


def _the_park_of_a_failed_run_job(exc: BaseException, params: JobParams) -> RunResult:
    """What a `run_job` that failed past its own retries parks as: a timed-out attempt's park
    (`_an_attempt_past_its_limit`), else the failure named, as it always was."""
    return _an_attempt_past_its_limit(exc, params) or RunResult(
        ticket_id=params.issue, state=JobState.ON_HOLD,
        note=f"job errored after retries: {_quoted(exc, params, 150)}",
        failure=describe_whole(exc, limit=FAILURE_MAX),
        stop=_a_stop(params, stops.JOB_FAILED, note=_read_as(exc, 150)),
    )


def _the_hour(named: str | None, now: datetime) -> datetime | None:
    """The hour a usage limit says it ends, when it says it whole: a date and a time. "3 pm" names
    no day and no clock, so it is shown and never waited on."""
    try:
        at = datetime.fromisoformat(str(named or ""))
    except ValueError:
        return None
    at = at if at.tzinfo else at.replace(tzinfo=UTC)
    return at if "T" in str(named) and now < at <= now + _AN_HOUR_IS_BELIEVED_WITHIN else None


def _an_attempt_past_its_limit(exc: BaseException, params: JobParams) -> RunResult | None:
    """The park of a `run_job` that ran past its StartToClose ceiling on a LOCAL box (#259), or
    None for any other failure.

    ITS WORK IS KEPT ON THE BRANCH, SO RESUME STARTS FROM THE BRANCH. The attempt's own runner,
    told by its heartbeat loop that the attempt timed out while this workflow goes on, commits and
    pushes what the agent wrote before its worktree goes (`activities._keep_the_work`). This park
    carries the handle that makes Resume restore that branch (`FROM_THE_FORGE`) instead of
    starting from the base. A branch nothing reached is no harm: `prepare` falls back to the base.

    THE SENTENCE SAYS ONLY WHAT THIS WORKFLOW KNOWS (review of #503). The keep's outcome is not
    in its hands: the activity's result is lost with the timeout, and when the server timed the
    attempt out first this park is made while the runner may still be pushing (bounded by
    `_A_TIMED_OUT_ATTEMPT_KEEPS_WITHIN`). So it says the work is kept on the branch WHEN the push
    lands, and the journal's `BEEVERFORGE_ATTEMPT_KEPT` line says whether it did. A Resume pressed
    before the push lands starts from what the branch holds then; the late push is then refused
    by that run's lease and copied to `<branch>-kept-<sha>` before the run pushes (#11), so
    neither pass's work is replaced unseen.

    A REMOTE BOX keeps nothing this way — its runner is not this worker's — so its timeout parks
    as any other failure. A PERSON DECIDES, rather than the self-heal: the pass that timed out ran
    for the whole ceiling, and running it again unattended can spend the same again."""
    cause = exc.cause if isinstance(exc, ActivityError) else None
    if not isinstance(cause, TimedOut) or cause.type != TimeoutType.START_TO_CLOSE:
        return None
    if params.traits().remote:
        return None
    branch = job_branch(params.branch_id or params.issue, change=params.change,
                        prefix=params.branch_prefix)
    return RunResult(
        ticket_id=params.issue, state=JobState.ON_HOLD, branch=branch,
        # NO NUMBER: a job begun before an upgrade ran under the ceiling its history recorded
        note=("the attempt ran past its time limit and was ended; "
              f"what it had written is kept on `{branch}` once its push lands (the journal says "
              "whether it did), and Resume continues from that branch — from the base if nothing "
              "reached it"),
        resume_handle=FROM_THE_FORGE,
        stop=_a_stop(params, stops.PASS_OVER_TIME, branch=branch, limit=ACTIVITY_CEILING // 3600),
    )
# Promotion steps are read-mostly and their one write (create_tag) is idempotent
# (find-or-create), so transient GitHub/network failures during a release can be
# retried safely — exactly where resilience matters most.
_RETRY = RetryPolicy(maximum_attempts=4, initial_interval=timedelta(seconds=2))
_THREE = RetryPolicy(maximum_attempts=3)
_TWICE = RetryPolicy(maximum_attempts=2)
# The Fargate job is idempotent by job tag (a retry re-attaches to the running task or
# reconciles a finished one), so it CAN retry — recovering from a dead/expired worker.
_RETRY_REATTACHING = RetryPolicy(maximum_attempts=5, initial_interval=timedelta(seconds=10))
# A job that PAUSED (agent hit a rate-limit / usage cap) is resumed DURABLY by the
# workflow itself — it sleeps (parked, no compute) and re-runs. This is the only correct
# home for resume: an external scheduler might not be running (that was the silent-stall
# bug). Bounded so a permanently-limited account can't loop forever.
_PAUSE_BACKOFF = timedelta(minutes=30)
# The resume backoff GROWS while the whole pool stays rate-limited (30→60→90→120…), capped —
# so a pool-wide usage exhaustion doesn't re-launch the agent every 30 min and re-burn the very
# tokens it's waiting on (partner-reported). (A perfect fix is C2's cheap session-resume; this
# paces it meanwhile.)
_PAUSE_BACKOFF_MAX = timedelta(hours=2)
_MAX_PAUSE_RESUMES = 48  # bounded retrying before giving up to ON_HOLD
#: Past this, a park's timeout is not a deadline — it is the caller saying "hold until a human
#: answers" (a decision park passes ten years for exactly that reason). A surface given the raw
#: number would print a date in the next decade as though somebody had set it; given `None` it
#: says what is true, which is that nothing will move this on its own (#140).
_HELD_UNTIL_ANSWERED = timedelta(days=30)
# CI-aware auto-merge (ADR-0004): watch the open PR's CI; on red, repair (bounded, mirrors
# the gate-repair cap) instead of leaving --auto armed forever. Poll gently — CI is minutes.
_CI_POLL = timedelta(minutes=2)
#: What a job that entered the merge watch BEFORE an answer was heard on every path (#184) says
#: while its checks are red: it replays the sequence it recorded, in which nothing reads the gate
#: on that path. Published into the merge wait and refused at `view.gate_cannot_hear`, so the
#: buttons are not offered over a path that would accept the click and never act on it.
_DEAF_WHILE_RED = (
    "this job entered the merge watch before an answer could be heard while its checks are "
    "failing, so none can reach it right now — merge or close the pull request on the forge "
    "itself, or answer once the checks stop failing")
_CI_REPAIR_MAX = 2
#: How many passes one watch gives a pull request that conflicts with its base before a person is
#: asked (#1303): each is a paid builder pass, and a base that moves again is another of them.
_CONFLICT_PASS_MAX = 2
#: The patch a job must carry to make them: one that was already asking a person goes on asking.
_A_CONFLICT_IS_SETTLED_BY_A_PASS = "a-conflict-gets-a-pass-before-a-person"
#: HOW LONG THE WATCH WAITS FOR A DECLARED REVIEW CHECK TO SPEAK ABOUT A HEAD (#1206): for the
#: comment to name the head a repair pushed, or for a re-run to give a verdict. A review queues
#: behind others and reads a whole diff, so this is longer than a build; past it a person is asked,
#: with the reason. Restarted when the pull request's head moves.
_FINDINGS_WAIT = timedelta(minutes=45)
#: How long the merge watch waits for a first check to report before it says that nothing ran
#: (#184). A pull request a second old has had no time to be looked at — GitHub registers its
#: workflows' checks within a minute or so of the push — so silence is waited on first; past this
#: it is a fact a person merging needs, and the machine's own merge is handed to them.
_NOTHING_RAN_GRACE = timedelta(minutes=10)
# How many times to auto-update a BEHIND PR before escalating. Other developers keep advancing
# main, so our single PR can fall behind repeatedly; we bring it up to date (self-heal) up to
# this many times, then hand it to a human — never a silent forever-wait (owner invariant).
_REBASE_MAX = 6
#: How often a required build whose result expired when the base moved is asked for again: for one
#: head on one base, and for one head whatever the base does. Then a person is told.
_AN_EXPIRED_BUILD_IS_ASKED_FOR, _ONE_HEADS_BUILDS_ARE_ASKED_FOR = 3, 6
#: THE MARKER OF AN ORDER THAT FORGETS WHAT WAS READ BEFORE IT, suffixed with the order it is: a job
#: that asked for an expired build right after an order replays it.
_AN_ORDER_FORGETS_THE_READING = "an-order-forgets-the-expired-reading-before-it"
#: THE MARKER OF A BUILD ASKED FOR WHILE THE MERGE WAITS ON A PERSON, suffixed with the look that
#: read it expired: a job at its gate before this replays the looks it made, and its next one asks.
_A_PERSONS_GATE_ASKS_TOO = "an-expired-build-is-run-again-at-a-persons-gate"
#: THE MARKER OF A GATE THAT LEAVES A BUILD FOR THE ORDER, suffixed with how many were asked for
#: before it: a job that asked for more of them replays each one it recorded.
_A_PERSONS_GATE_ASKS_ONCE = "a-persons-gate-asks-for-one-heads-expired-build-once"
#: What a park hears besides `resume` and `skip`: nothing, for every park but the merge watch's
#: question about a pull request that went to people (#746, `_hears_adjust`) and the one on a pull
#: request whose last gates were red (#574, `_hears_merge`). Read-only, because it is every park's
#: default.
_HEARS_NOTHING: Mapping[str, object] = MappingProxyType({})
#: The marker of the park on red gates that hears a `merge` (#574, `_hears_merge`).
_RED_GATES_HEAR_A_MERGE = "a-park-on-red-gates-hears-a-merge"
# After the PR has been open a while, WIDEN the merge-watch poll. A human-gated PR can sit for
# days; at the 2-min poll that is ~11.6k Temporal history events/day, crossing the server's
# hard ~51.2k-event ceiling around day ~4-5 — which TERMINATES the workflow before the 14-day
# merge deadline it promises (no ON_HOLD, no notify). The wider poll keeps 14 days well under
# the ceiling; the fast window preserves prompt auto-merge + CI-repair right after PR-open — and
# right after anything that makes the pull request move soon (`JobWorkflow._it_moves_soon`).
_CI_FAST_WINDOW = timedelta(hours=1)
_CI_SLOW_POLL = timedelta(minutes=15)
#: The marker the fast window is opened again under, with the move that opened it. A job already in
#: the watch replays the moves it recorded without it, at the looks it recorded, and its next move
#: opens the window: one marker for all would be answered for ever by the first one replayed.
_IT_MOVES_SOON = "the-watch-is-quick-again"
#: THE PATCH THE MERGE WATCH NAMES THE CHECKED COMMIT UNDER (#1303). A history recorded before it
#: has no marker: it replays its old branch (never a self-heal opened by a pass's head, never the
#: refusal's reads of the pull request and its head) and keeps its old spacing on the next poll.
_A_MERGE_NAMES_THE_COMMIT = "a-merge-is-of-the-commit-that-was-checked"
#: How much of why a job stopped is kept for the card's next job (`KeptWork.stopped_on`).
_STOPPED_ON_CHARS = 2000
#: How much of what the factory itself writes for a pass — the Tech Lead's, the base brought in —
#: reaches the builder. What a person typed has the doors' own bound (`ADJUST_INSTRUCTION_CHARS`).
_FACTORY_PASS_CHARS = 2000
#: The patch a run's last gate is asked under, once, whether it hears "not yet" (#448 slice 4). A
#: run parked there before it existed replays without it — deaf, and saying so.
_NOT_YET_AT_THE_LAST_GATE = "a-not-yet-at-the-last-gate-is-another-change"
#: The patch a LATER change of a card is asked under before it starts its deploy watch (#448 slice
#: 4, from the review of #503): the change's number is in the watch's id from then on. Asked only
#: for a change past the first, so a first change records no marker and keeps the id it always had.
_A_LATER_CHANGE_WATCHES_ITS_OWN_DEPLOY = "a-later-change-watches-its-own-deploy"
#: The patches a job's pull request merged or closed OUTSIDE it is read under (#766): before a pass
#: runs again in the same job, and where the merge watch sees a close. Asked only where a pull
#: request is known and the read could change what happens, so no other job records a marker.
_ENDED_OUTSIDE_BEFORE_A_PASS = "a-pr-ended-outside-ends-the-next-pass"
_A_CLOSE_ENDS_THE_WATCH = "a-pr-closed-outside-ends-the-watch"
#: The patch the review threads a pass answered are answered under (#1273), asked only where there
#: is one to answer, so a job whose passes answered none records no marker. A history written by a
#: worker that did not have this step holds the pass's `threads` and no step for them, and is
#: replayed without one.
_ANSWER_THE_THREADS = "a-passs-review-threads-are-answered"
#: The patch a job claims its card under, before anything else it does (#749). Asked only by a job
#: whose input says its board is shared, so a job of a board nobody shares records no marker.
_CLAIM_THE_CARD_FIRST = "claim-the-card-first"
#: The patch a job releases its claim under, at its one exit (#750). Asked only by a job whose board
#: is shared and whose ending is not a park, so no other job records a marker.
_RELEASE_THE_CLAIM_AT_THE_END = "release-the-claim-at-the-end"
#: THE ENDINGS THAT KEEP THE CARD'S CLAIM (#750) — `contracts.state.KEEPS_ITS_CLAIM`, the one set
#: the worker's boot and doctor read too.
_PARKS_KEEP_THE_CLAIM = KEEPS_ITS_CLAIM

#: THE MARKER OF A RUN THAT FOUND ITS CARD NEEDS REFINEMENT AND ENDED THE JOB instead of parking it
#: on the lane (`JobWorkflow._ends_for_refinement`): a job parked before it replays its park.
_REFINEMENT_ENDS_THE_JOB = "refinement-ends-the-job"

#: THE MARKER OF A RE-REVIEW THAT IS SAID ON THE CARD AND DECIDES THE MERGE AGAIN (K8 of the call of
#: 2026-12-11), suffixed with the pass it is (`-1`, `-2`, …): a job whose re-review ran before it
#: replays that pass as it was, and its NEXT one — asked after the deploy — takes the new arm,
#: because `patched()` is memoized per id for the rest of a run.
RE_REVIEW_DECIDES = "a-re-review-is-said-and-decides-the-merge"
#: THE MARKER OF A STOP TRIED AGAIN SOON BECAUSE A SERVICE DID NOT ANSWER, suffixed with the stop it
#: is (`-1`, `-2`, …) and asked only at such a stop: a job parked on one before this replays the
#: way it parked, and its next one is tried again.
_A_SERVICE_IS_TRIED_AGAIN = "a-service-that-did-not-answer-is-tried-again-soon"
#: THE MARKER OF A STOP RUN ONCE MORE BEFORE ANYBODY IS ASKED (`_one_more_run`), suffixed with the
#: stop it is, and asked only where one is due: a job parked on such a stop before this replays it.
_A_STOP_IS_RUN_ONCE_MORE = "a-stop-is-run-once-more-before-a-person"
_A_STOP_THAT_PASSED_IS_SAID = "a-stop-that-passed-by-itself-is-said-on-the-card"
#: …BUT NOT ONE OF A JOB SOMEBODY CANCELLED. Asked only of such a job, after the marker above, so a
#: history that ran it again replays as it did.
_A_CANCELLED_JOB_IS_NOT_RUN_AGAIN = "a-cancelled-job-is-not-run-once-more"
#: A STOP GOES TO THE TECH LEAD'S SESSION BEFORE ANY PERSON, where the project has one. Asked only
#: of a job of such a project, and once: it holds for the job's whole life.
_THE_LEAD_HEARS_FIRST = "the-tech-lead-hears-first"
#: THE MARKER OF A COMMENT HANDED WHOLE TO THE TECH LEAD'S ANSWER: each comment of a
#: parked card was cut at 400 characters. A question begun before it is answered as it was.
_A_COMMENT_IS_QUOTED_WHOLE = "a-comment-is-quoted-whole-1"
#: What a park answers when the session did not settle it: a person is told now.
_A_PERSONS = "a-persons"
#: How long the job waits for the look that wakes the session; the round looks again by itself.
_A_LOOK_ENDS_WITHIN = timedelta(minutes=2)
#: A product admin's grant of one more pass at the merge gate (`JobWorkflow.grant_pass`)
_A_PASS_IS_GRANTED_AT_THE_GATE = "a-pass-is-granted-at-the-gate"
#: THE MARKER OF THE ONE PASS THAT BRINGS A MOVED BASE INTO A PULL REQUEST before a person is asked
#: about the conflict, suffixed with the look that found it: a job that asked before this replays
#: its question.
_A_CONFLICT_GETS_A_PASS = "a-conflict-at-the-watch-gets-a-pass"
_A_PASS_AFTER_A_WAIT_TAKES_MAIN_IN = "a-pass-after-a-wait-takes-main-in"
_A_PASS_SAYS_WHERE_IT_BEGAN = "a-pass-says-where-it-began"
#: THE MARKER OF A CARD THAT WAITS FOR THE MAIN LINE (`RunResult.waits_for_main`), asked only where
#: a run or a repair says that it does.
_THE_MAIN_LINE_IS_WAITED_FOR = "a-red-main-line-is-waited-for"
#: How long after the last look at a main line that did not move it is asked again all the same: an
#: advisory is withdrawn, and a service comes back, without a commit.
_MAIN_IS_ASKED_AGAIN = timedelta(hours=1)
#: …and that gap doubles with each run on a line that stays red, up to this one: a line red for two
#: weeks was run 311 times, one whole suite an hour, each taking the lane's place.
_MAIN_IS_ASKED_AT_MOST = timedelta(hours=24)
#: Markers of what a wait for the main line does after its first day, and of what follows it.
_A_WAITED_CARD_IS_TOLD_ITS_MERGE_IS_THEIRS = "a-card-that-waited-is-told-its-merge-is-theirs"
_A_NEW_REVIEW_FOLLOWS_A_WAIT = "no-review-from-before-a-wait-decides"
_A_WAITED_READING_AWAITS_THE_PASS = "a-reading-after-a-wait-waits-for-the-pass-before-it-calls"
_A_FIRST_REVIEW_AWAITS_THE_PASS = "a-first-review-waits-for-the-pass-before-it-calls"
#: ADR-0003, "One exception, 2026-12-20": a pass a restart cuts is a correction like any other —
#: read again whole, from the commit first read — ONLY where it is then known that nobody but the
#: factory touched the branch while it stood stopped.
_A_CUT_PASS_IS_A_CORRECTION = "a-pass-cut-by-a-restart-is-a-correction"
#: …and a pull request found open with such a pass out is told by its OWN road, once its reading
#: settles or at once when no reading decides — never by the generic telling, and never by nobody
_A_FOUND_OPEN_IS_TOLD_BY_ITS_ROAD = "a-pull-request-found-open-is-told-by-its-own-road"
#: ADR-0003, "Who is told": nobody, before the new review has read. A Tech Lead's pass that
#: changed nothing is told at once no longer — a correction may still be due or running (a red
#: build about to be repaired, a conflict about to be mended), and its reading decides and tells
#: with its own reasons; if none ever comes, the Tech Lead's own next look, finding nothing left
#: to send, tells with the reasons it already had (#1303, rehearsal merge-3, card #230).
_THE_UNSETTLED_PASS_WAITS_FOR_WHAT_FOLLOWS = "an-unsettled-pass-waits-for-what-follows"
#: #1303, F2, tier one: a pass that completed and is known to have pushed has its head recorded,
#: for a LATER pass a restart cuts to answer for without asking the forge.
_A_PUSHED_HEAD_IS_RECORDED = "a-pushed-head-is-recorded-for-a-later-pass-to-answer-for"
_THE_WAIT_MARKS_THE_CARD = "a-wait-for-main-marks-the-card-a-persons"
#: The gate of a card that waits for the main line is shown before the watch first looks at that
#: line, so a person can order the merge in between. The first look then marked the card a person's
#: over an order that stood, where the same order given a moment later kept the merge: whoever
#: ordered it was told a day on that the merge was theirs, and was not told that a pass took the
#: order back. Asked only of a job in that case, so no other history records it (TMPRL1100).
_AN_ORDER_BEFORE_THE_FIRST_LOOK_STANDS = "an-order-before-the-first-look-stands"
_A_SILENT_FORGE_KEEPS_THE_WATCH = "a-forge-that-does-not-answer-keeps-the-watch"
_A_LONG_WAIT_IS_TOLD = "a-wait-for-main-of-a-day-is-told-once"
_A_RED_CHECK_OF_ITS_OWN_ENDS_THE_WAIT = "a-red-check-of-its-own-ends-the-wait-for-main"
_THE_MAIN_LINE_IS_ASKED_LESS_OFTEN = "the-main-line-is-asked-less-often-while-it-stays-red"
#: A merge the machine makes is asked of the forge as any merge is, never past its policies: the
#: refusals are counted, and a person is told at the third, with the forge's words.
_THE_ORDINARY_ROAD_MERGES = "a-merge-the-machine-makes-is-asked-the-ordinary-way"
_REFUSALS_BEFORE_THE_FORGE_IS_TOLD = 3
#: How long a card whose own pull request passes the forge's checks waits for a main line that is
#: red in the factory's box alone; and how many runs on that line may break before somebody is told.
_MAIN_IS_RED_TOO_LONG, _MAIN_RUNS_MAY_BREAK = timedelta(hours=24), 3
#: How often, in one job, a build that is red only on the main line as it was is run again before
#: it is repaired: a line that moves all day would else keep a repair from ever being made.
_OLD_REDS_ARE_RUN_AGAIN = 2
#: A run that stopped within this paid for no agent's pass worth the name: trying it again is free.
#: One that ran longer, and kept nothing to go on from, costs a whole pass each time, and keeps the
#: bound those always had (`techlead.remedy_for`).
_A_RUN_THAT_COST_NOTHING = timedelta(minutes=10)
#: A stop this long after the last try, in a job that went back to watching its pull request, is
#: another stop: the watch had been reading the forge all that time.
_ANOTHER_STOP = timedelta(hours=1)
#: How long past the hour a usage limit names it is asked again, and how far ahead such an hour is
#: believed (a week's limit is; a year's is a broken clock).
_PAST_THE_HOUR, _AN_HOUR_IS_BELIEVED_WITHIN = timedelta(minutes=1), timedelta(days=8)
#: THE FACTORY'S OWN PASSES ARE COUNTED APART from the ones a person may ask for, decided at the
#: first pass a job makes (`_a_pass_is_counted`): a job that began before keeps the old count
_THE_FACTORYS_PASSES_ARE_APART = "the-factorys-own-passes-are-counted-apart"
#: A job that was already waiting at its merge when the platform's own rule for what goes back to a
#: builder arrived keeps the rule it waited under (the reviewing model's word), for its whole life.
_THE_PLATFORMS_RULE_FOR_PASSES = "the-platforms-rule-decides-what-goes-back-to-a-builder"
#: THE MARKER OF THE ONE PASS THE TECH LEAD SENDS BEFORE A PERSON IS ASKED, suffixed with the look
#: that asked for it: a job already at its gate replays the looks it recorded, and takes it at the
#: next.
_ONE_PASS_BEFORE_A_PERSON = "the-tech-lead-sends-one-pass-before-a-person-is-asked"
#: THE MARKER OF A SECOND PASS when the first left something unmet, suffixed with the look that sent
#: the first: a job whose first pass was sent before it leaves what remains to the person.
_A_SECOND_PASS_BEFORE_A_PERSON = "the-tech-lead-sends-a-second-pass-before-a-person-is-asked"
_PASSES_BEFORE_A_PERSON = 2
#: THE MARKER OF A FAILURE ANSWERED ONCE: a pass that changed nothing was paid for again, with the
#: same answer, when its check came back red as it was. Asked only when that happens, so a history
#: that paid the second pass replays it.
_A_FAILURE_IS_ANSWERED_ONCE = "a-failure-a-pass-changed-nothing-for-is-answered-once"
#: Who merges when a re-review's verdict lets the project's policy merge (K8).
_BY_THE_POLICY = "the merge policy, on a fresh review"
#: THE MARKER OF A NEW HEAD AT A PERSON'S GATE BEING READ (the stop of 2026-12-12), suffixed with
#: the read it is (`-1`, `-2`, …): a job whose pass pushed before it replays as it recorded.
A_NEW_HEAD_IS_READ = "a-new-head-at-the-gate-is-read"
#: A merge a person holds on what the factory computed is decided again when what it was decided
#: with changes, keyed by the time it is (`_a_held_merge_is_decided_again`).
A_HELD_MERGE_IS_DECIDED_AGAIN = "a-held-merge-is-decided-again"
#: THE MARKER OF A PASS AFTER WHICH THE MERGE IS A PERSON'S (`_a_pass_may_push`), suffixed with the
#: pass it is, or with `on-the-walk` for one the walk itself reports. A family of its own, so the
#: numbering of the reads above does not move in a history already recorded: a job whose pass
#: began before it replays as it ran.
A_PASS_ARMS_NOTHING = "a-pass-arms-nothing"
#: THE MARKER OF A CORRECTION OF THE FACTORY'S OWN WHOSE NEW HEAD A NEW REVIEW DECIDES
#: (`_a_new_review_decides`), suffixed with the pass and asked only where the project takes the
#: commit that was read. A job with a pass that began before it keeps the older rule to its end: its
#: people were told that the merge is theirs.
A_NEW_REVIEW_DECIDES = "a-new-review-decides-a-corrected-change"
#: THE MARKER OF A CHANGE ASKED FOR AT THE MERGE WHOSE NEW HEAD A NEW REVIEW DECIDES (ADR-0003,
#: amended 2026-12-28), suffixed with the change asked for it is. The factory makes that change, so
#: what it leaves is read as whole as a correction of its own. One asked for before the rule keeps
#: the merge a person's to the job's end: its people were told that it is theirs.
AN_ASKED_CHANGE_IS_READ_WHOLE = "a-change-asked-for-at-the-merge-is-read-whole"
#: THE ANSWER OF THE MERGE GATE THAT ASKS THE FACTORY FOR A CHANGE IN WORDS. Only that one: its
#: words are the asker's own, sealed with the answer, and they are handed to the review that
#: decides (`_people_asked`). The answer that takes its words from the comments on the pull
#: request (`address`) is not: those comments are whoever's wrote them, a bot's included, and the
#: review is not told them, so what that pass leaves is a person's to merge, as it was. The same
#: holds for a pass asked for in words that was also handed such comments
#: (`_an_asked_pass_came_back`).
_ASKS_IN_WORDS = ("adjust",)
#: A PROJECT THAT TAKES THE COMMIT THAT WAS READ (read-commit): how long a request the forge took
#: is given to land before the pull request is read (1.2 to 1.4 s, measured), and how many requests
#: that merged nothing make the card a person's.
_A_MERGE_LANDS_WITHIN = timedelta(seconds=15)
_REFUSALS_BEFORE_A_PERSON = 3
#: THE MARKER OF WHAT PEOPLE GAVE TO A HEAD A PASS MAY HAVE REPLACED, taken back and said
#: (`_what_was_given_before`), suffixed with the pass: a job that met one before this replays it as
#: it ran.
WHAT_WAS_GIVEN_IS_TAKEN_BACK = "what-was-given-before-a-pass-is-taken-back"
#: HOW LONG THE PUSH OF THE TECH LEAD'S OWN HAND IS WAITED FOR (`_the_leads_hand_is_on_it`), past
#: the longest one git command of it may run (`techlead_tools.GIT_SECONDS`); then the forge says.
_A_HAND_IS_OFF_WITHIN = timedelta(minutes=15)
#: THE MARKER OF A HAND THAT SAID IT TRIED TO PUSH, and the forge still shows the commit it took:
#: one answer is not "nothing was pushed" (`_the_leads_hand_is_on_it`).
A_LATE_PUSH_IS_LOOKED_FOR = "a-push-the-forge-shows-late-is-looked-for"
#: THE MARKER OF A MERGE THE TECH LEAD ASKED FOR BY ITSELF, held to the project's policy and to the
#: commit that was read (`_the_lead_asks_to_merge`), suffixed with the ask: a job that took one
#: before this for a person's replays it as it ran.
THE_LEADS_MERGE_IS_ITS_OWN = "the-tech-leads-merge-is-not-a-persons-answer"
#: THE MARKER OF A RE-REVIEW READ WITH NO VERDICT IN HAND (`_re_review_refusal`), suffixed with the
#: ask: a job that refused one before this replays the refusal, and reads the next.
A_HEAD_WITH_NO_VERDICT_IS_READ = "a-head-with-no-verdict-in-hand-is-read"
#: Why a re-review is refused on a pull request this job holds no reading of (`_re_review_refusal`).
_NOTHING_REVIEWED_IT = "nothing has reviewed this pull request yet, so there is nothing to re-read"
#: Where the platform's own head reads number their attempts, apart from a person's re-reviews
#: (`ReviewPassInput.attempt`, the launcher's idempotency scope).
_HEAD_READS_FROM = 1000
#: …and the one more reading of a corrected change whose first one broke, or judged nothing
_READ_ONCE_MORE_FROM = 2000
#: …and the decisions made again on the review that stands
_DECIDED_AGAIN_FROM = 3000
#: what holds a merge that no new computation lifts: the project's rules for its people, and what a
#: review judged or could not judge
_NEVER_DECIDED_AGAIN = holds.THE_PEOPLES | {"rejected", "review-unread", holds.AFTER_A_PASS}
#: THE MARKERS OF WHAT A JOB OF a read-commit merge DID NOT DO: a person's "merge it now" on
#: a branch that keeps falling behind names the commit they ordered; checks nobody can read are
#: counted, and become a person's; a merge that could not be read back is still a merge; and a
#: merge that was decided is ended by a later reading that does not decide it again (suffixed with
#: the reading somebody asked for).
_A_FORCED_MERGE_NAMES_ITS_COMMIT = "a-forced-merge-names-its-commit"
_CHECKS_NOBODY_CAN_READ = "checks-nobody-can-read-become-a-persons"
_A_MERGE_NOT_READ_BACK = "a-merge-that-could-not-be-read-back-is-still-a-merge"
_A_READING_ENDS_THE_MERGE_BEFORE = "a-reading-that-does-not-merge-ends-the-merge-before"
#: What a reading says of the head it read, carried by the job once the policy merges on it.
_WHAT_A_HEAD_IS = ("touched_components", "undeclared_paths", "undeclared_count", "protected_hits",
                   "protected_count", "floor_unreadable", "added_suppressions", "checks_loosened",
                   "diff_unreadable", "document", "prose_only", "reading_criteria",
                   "tests_changed", "named_tests", "read_at", "deferred")
#: THE MARKER OF A WATCH THAT LOOKS INSIDE ITS GREEN RUN for what the card's criteria name (proof
#: at the source) — asked only where a card names something, so any other watch records none.
_LOOKS_INSIDE_THE_RUN = "the-watch-looks-inside-its-green-run"
#: A read of the deploy that failed does not end the watch; a watch that fails leaves its row.
_SURVIVES_A_FAILED_READ = "the-watch-survives-a-failed-read"
_LEAVES_ITS_ROW = "the-watch-says-why-it-never-got-an-answer"


def _why_unread(exc: BaseException) -> str:
    """The first sentence of what ended a watch, for the card: the error at the bottom of the
    chain, short."""
    cause = exc
    while getattr(cause, "cause", None) is not None:
        cause = cause.cause
    return " ".join(str(cause).split())[:200] or type(cause).__name__


#: THE MARKER OF A JOB WHOSE BUILDER NAMES THE TEST THAT PROVES EACH CRITERION (proof at the
#: source), asked where its first run starts: a job whose first run is in its history without it
#: began before the rule, and every later attempt of it is read per card, as it began.
_NAMES_ITS_TESTS = "each-criterion-names-its-test"
#: THE MARKER OF A JOB THAT BUILDS ITS CARD AGAIN FROM THE CURRENT BASE, once, when the merge step's
#: passes do not settle a conflict (#1303): asked where a run starts, as the one above.
_A_CONFLICT_STARTS_OVER = "a-conflict-nothing-settles-starts-the-card-over"
#: The patch of a job that waits for its repository's turn to merge (#1324): one that began before
#: it merges in its run, as it did.
_MERGES_IN_ITS_TURN = "a-change-merges-in-its-repositorys-turn"
#: How often a job that waits for the turn asks for it again: the line may have been stopped, and
#: an ask starts it again with the job's place in it.
_TURN_ASKED_AGAIN = timedelta(minutes=15)
#: The ask's retries: about six minutes, then the job parks and says what stopped it.
_TURN_RETRY = RetryPolicy(maximum_attempts=6, initial_interval=timedelta(seconds=10))
#: THE MARKER OF A JOB THAT FILES THE DOCUMENTS ITS CARD DELIVERS into the product's context
#: repository (T7, `JobWorkflow._file_the_documents`). Asked only when a run handed some back, so a
#: job of any other card records no marker.
_DOCUMENTS_ARE_FILED = "documents-are-filed-into-the-context-repository"
#: THE MARKER OF A JOB WHOSE RECORD IS FILED ON EVERY ROAD ITS PULL REQUEST MERGES BY: the merge a
#: person cleared and resumed (`resume_into_merge`), the merge a person made by hand
#: (`_the_pr_ended_outside`), and the documents each attempt hands back REPLACING the last
#: attempt's. Asked only where a job holds documents, so a job of any other card records none.
_THE_RECORD_IS_FILED_WHICHEVER_ROAD_MERGES = "the-record-is-filed-whichever-road-merges"


#: The marker under which a job asks, on its own, whether its pull request ended — with the look
#: that began it. A job already waiting replays the looks it recorded without it and begins at its
#: next one, so the number is part of the name: one marker asked once would be answered for ever by
#: the first look such a job replays.
_THE_ENDING_IS_WATCHED = "the-ending-is-watched"
#: The marker under which a merge a waiting job did not make goes down the path every merge does.
_A_MERGE_MADE_OUTSIDE_LANDS_LIKE_ANY = "a-merge-made-outside-lands-like-any"
#: THE MARKER OF A MERGE SEEN WHILE THE JOB WAITED FOR A PERSON, said as made by hand and by whom
#: (`_a_person_merged_it`): the forge is asked who, from whichever look saw the merge first.
_THE_PERSON_WHO_MERGED_IS_NAMED = "the-person-who-merged-it-is-named"
#: THE MARKER OF A HAND MERGE SAID WITH ITS COMMITS (`_the_commits_that_went_in`): which commit went
#: in, which the review read and which the checks ran on. The read-back adds a command at the merge.
_THE_MERGE_NAMES_ITS_COMMITS = "the-merge-names-its-commits"
#: THE MARKER OF THE TECH LEAD'S OWN MERGE SAID AS THE JOB'S (`_a_person_merged_it`): once the
#: forge took the commit the job asked for, the merge is its own on its own word, never on the
#: name the forge gives (an account that is not the factory's reads as a hand's).
_THE_LEADS_OWN_MERGE_IS_SAID = "the-leads-own-merge-is-said-as-its-own"
#: Who the record names when the forge cannot say who merged a pull request by hand.
_UNNAMED = "somebody the forge did not name"
#: THE MARKER OF A PULL REQUEST'S DESCRIPTION BROUGHT BACK TO WHAT IS TRUE (`_the_description_is_
#: current`): a command at every look that reads a new head and before a merge the policy makes, so
#: a job whose history predates it replays without it (TMPRL1100).
_THE_DESCRIPTION_SAYS_WHAT_IS_TRUE_NOW = "the-description-says-what-is-true-now"
#: THE MARKER OF A REFRESH THAT NAMES NO REVIEW AND NAMES THE LATEST ONE (`_the_description_is_
#: current`), suffixed with the time it was asked for: it named the first review of the run, which
#: a later reading had replaced. One id a time, asked only where the two differ, so a job that made
#: such a call before this replays it as it was and names the latest at the ones still to come.
_THE_DESCRIPTION_NAMES_THE_LATEST = "the-description-names-the-latest-review"

#: `the_pr_ending` fails while nothing changed, and this asks it again each minute, for as long as
#: the job waits. No backoff: the wait it exists to end is a person's, and it may end any minute.
_UNTIL_THE_ANSWER_CHANGES = RetryPolicy(
    initial_interval=timedelta(minutes=1), backoff_coefficient=1.0,
    maximum_interval=timedelta(minutes=1), non_retryable_error_types=["NotFoundError"])
#: How many times one job says its forge stopped answering, or answers again, before it only says
#: the ending: each is a few events of a history that has a ceiling.
_TURNS_SAID = 40
#: THE MARKER OF A PLACE ASKED FOR AGAIN once a person answered a job that had given its place up
#: (ADR-0065), suffixed with the ask: a job that went back to work before this replays without it.
_A_PLACE_IS_ASKED_FOR = "a-place-is-asked-for-again"
#: THE MARKER OF A STOP NOBODY ANSWERED (ADR-0065), suffixed with the stop: said a day before its
#: job ends, and again when it has. A job whose deadline passed before this replays it in silence.
_A_STOP_ENDS_WITH_WORDS = "a-stop-ends-with-words"
#: THE MARKER OF WORDS AT A STOP THE RUN ITSELF LEFT ON AN OPEN PULL REQUEST (#1279), where no
#: watch holds a result to go back to: a job parked there before this keeps `resume` alone.
_A_STOP_OF_THE_RUN_HEARS_ADJUST = "a-stop-the-run-left-on-a-pull-request-hears-adjust"
#: THE MARKER OF WORDS CHECKED WHEN THEY ARE GIVEN: a seal is good for minutes, and a place in the
#: lane or a whole run comes between a stop and the watch that makes the pass.
_WORDS_ARE_CHECKED_AT_THE_PARK = "words-at-a-stop-are-checked-at-the-park"
#: …and of those given while the stop is still the Tech Lead's session's, which never reach the park
_THE_SESSIONS_WORDS_ARE_CHECKED = "words-at-a-stop-of-the-tech-leads-are-checked-when-given"
#: …of a job that reads, as it watches its pull request, that its own time is nearly over.
_ITS_TIME_IS_READ = "a-watch-reads-the-jobs-own-time"
#: …and of a release that goes on waiting past its window, told once.
_A_RELEASE_GOES_ON_WAITING = "a-release-goes-on-waiting"
#: THE MARKER OF A STAGE LOOKED AT AGAIN BECAUSE ITS DEPLOY STILL RUNS, and how far apart the looks
#: are: each is a box that reads once.
_A_DEPLOY_IS_WAITED_FOR = "a-deploy-of-the-chain-is-waited-for"
_A_DEPLOY_IS_LOOKED_AT = timedelta(minutes=10)
#: How long before a stop's job ends the people are told, and how long before the engine ends a job
#: whatever it does (`start_jobs`) the job ends by itself, with time to say so.
_TOLD_BEFORE, _ITS_OWN_END = timedelta(days=1), timedelta(hours=6)
_A_MOMENT = timedelta(minutes=1)
#: A wait with no end of its own.
_UNTIL_ANSWERED = timedelta(days=3650)
#: The outcomes that hold a job rather than end it.
_A_PARK = (JobState.NEEDS_REFINEMENT, JobState.ON_HOLD, JobState.FAILED, JobState.BLOCKED,
           JobState.NEEDS_WORKFLOW_CHANGE, JobState.PAUSED)
#: When the question itself could not be put (a worker that does not know it yet), it is put again
#: at the first look after this.
_ASK_AGAIN_AFTER = timedelta(hours=1)


class _ItEnded(BaseException):
    """The pull request the job is waiting on was merged or closed. A `BaseException`, as
    `JobStopped` is and for its reason: the reads it cuts short are wrapped in `except Exception`
    that take a failed read for "still pending"."""


#: The marker under which a job ends at its merge and the code map is refreshed by a flight of its
#: own. A job whose history holds the refresh inside it keeps that sequence (TMPRL1100).
_THE_MAP_HAS_ITS_OWN_FLIGHT = "the-map-has-its-own-flight"
#: The marker under which a refresh that failed is tried again and said to the operators.
_A_FAILED_REFRESH_IS_TRIED_AGAIN = "a-failed-refresh-is-tried-again"
#: THE WATCH OF A CARD THAT WAITS FOR A PERSON LOOKS FOR A COMMIT THAT IS NOT THE FACTORY'S
#: (`_a_person_pushed`): an activity in a loop that has jobs sitting in it for days
_A_PERSONS_PUSH_IS_SEEN = "a-persons-push-onto-a-waiting-card-is-seen"
#: HOW LONG A JOB'S HISTORY IS WHEN IT IS LOOKED FOR ONCE AN HOUR AND NOT AT EVERY ROUND. A round of
#: the watch is about 24 events without the look and 30 with it (measured 2027-01-01), so 14 days at
#: a person's gate would be 42,000 of the 51,200 the engine allows: too little left for the passes
#: and the fast windows a card may also have. Reached after some eight days of waiting.
_A_LONG_HISTORY, _LOOKED_FOR_EVERY = 25_000, timedelta(hours=1)
#: How many rounds of that watch try to write its line on the card. NOT FOR EVER: a tracker that
#: takes the comment and answers too late reads as one that failed, and would be told each round.
_TELLS_OF_A_PUSH = 5

#: The marker under which the role's memory is read again while it is behind.
_THE_MEMORY_CATCHES_UP = "the-memory-catches-up"
#: The marker under which the operators are told, once, that the memory is a day behind.
_THE_OPERATORS_HEAR_THE_MEMORY = "the-operators-hear-the-memory-is-behind"
#: How many further passes of the memory one tick runs, and how long they may take together (the
#: schedule's ceiling holds both beside the map and the documents). A pass reads at most
#: `remember.PER_PASS` spans of 40,000 characters; eight more are 1.8 million characters a tick.
MEMORY_EXTRA_PASSES = 8
MEMORY_CATCH_UP_WITHIN = timedelta(minutes=45)
#: One pass is bounded at five minutes of model calls (`DISTIL_PASS_SECONDS`) with a call's room.
MEMORY_PASS_CEILING = timedelta(minutes=9)
#: Several cheap-model calls of up to a minute each between two beats of `_turning` (every 5 s).
MEMORY_PASS_HEARTBEAT = timedelta(minutes=2)

#: A refresh that failed is tried twice more, minutes apart: a forge or a context repository that
#: did not answer is usually back by then. No more than that: each try may pay for agent passes.
_REFRESH_RETRY = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(minutes=2),
                             backoff_coefficient=5.0)


def knowledge_after_merge_id(project: str) -> str:
    """THE ONE FLIGHT that refreshes a project's code map after its merges. Keyed by the project,
    so a second merge joins the flight the first one started (`KnowledgeRefreshWorkflow`)."""
    return f"beeverforge-knowledge-after-merge-{project}"


#: The marker under which each try of a refresh is the workflow's own, under `_REFRESH_RETRY`'s
#: count and intervals, so the cause of every try is kept (the live check of 2026-12-15): under the
#: engine's retries only the LAST try's failure reached the workflow, and a worker restarted during
#: it was said as the cause of all three.
_EACH_TRY_KEEPS_ITS_CAUSE = "each-refresh-try-keeps-its-cause"


def _a_tries_end(exc: BaseException) -> tuple[str, str | None]:
    """`(its cause in words, None)` for a try that failed for a reason of its own — or `("", the
    step it was on)` for one INTERRUPTED: its worker stopped answering (its heartbeat stopped, as
    when the worker is killed) or was told to stop under it, which is no cause of the refresh's."""
    cause = exc.__cause__
    if isinstance(cause, TimedOut) and cause.type == TimeoutType.HEARTBEAT:
        return "", next((str(d) for d in (cause.last_heartbeat_details or ()) if d), "")
    if isinstance(cause, ApplicationError) and cause.type == _WORKER_SHUTDOWN:
        return "", ""   # the engine carries no step with this one
    return _why_the_refresh_failed(exc), None


def _the_cause_kept(ends: list[tuple[str, str | None]]) -> tuple[str, bool, str]:
    """`(the last real cause seen across the tries — "" when every try was interrupted, whether
    the last try was interrupted, the step it was on)`."""
    why = next((said for said, step in reversed(ends) if step is None), "")
    step = ends[-1][1] if ends else None
    return why, step is not None, step or ""


def _why_the_refresh_failed(exc: BaseException) -> str:
    """The cause of a refresh that failed every try, in words: its own, or — for one the engine
    stopped — the limit it reached and the step it was on, which its heartbeat carried."""
    cause = exc.__cause__
    if isinstance(cause, TimedOut):
        where = next((str(d) for d in (cause.last_heartbeat_details or ()) if d), "")
        what = ("the worker that ran it stopped answering"
                if cause.type == TimeoutType.HEARTBEAT else
                f"it was stopped at its limit of {KNOWLEDGE_ROUND_CEILING}")
        return what + (f", while {where}" if where else "")
    return describe(exc, limit=400)


def _the_jobs_run() -> str:
    """The run a job's claim names (#749/#750): the FIRST run of its chain, so a run that continued
    as new still names the claim its job took, and a card started again (a fresh chain) names
    another — which is what tells an old job's claim from this one's."""
    info = workflow.info()
    return info.first_execution_run_id or info.run_id
# Post-merge deploy watch (ADR-0005): a project's own CI deploys on push to main; we observe
# that run on the merge commit and notify its outcome. THE PERSON WHO ASKED IS TOLD WHEN THE WATCH
# NEXT LOOKS (#1292): at one look a minute, a delivery was told up to a minute after its deploy had
# ended, and then the session still had to say it (one of six came after 64 seconds). Three looks
# a minute for each deploy being watched, each a request with the credential every job shares.
_DEPLOY_POLL = timedelta(seconds=20)


#: A split that hit the forge's rate limit waits for the reset and tries again this many times
#: before it parks (#700); each wait is capped, so the whole is bounded.
_MAX_SPLIT_RATE_WAITS = 3
_MAX_SPLIT_RATE_WAIT_S = 2 * 3600.0


def _rate_limit_reset(exc: BaseException) -> float | None:
    """When the forge's rate limit resets (epoch seconds), if `exc` is the split activity's
    `RateLimited` as it arrives here — an `ApplicationError` typed `RateLimited` under the
    `ActivityError`, its first detail the reset. None when the failure is anything else."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ApplicationError) and cur.type == "RateLimited":
            for d in cur.details:
                if isinstance(d, (int, float)) and not isinstance(d, bool):
                    return float(d)
            return workflow.now().timestamp() + 60.0  # names no reset: the platform's default
        cur = cur.__cause__
    return None


def _split_refusal(exc: BaseException) -> str:
    """The sentence a split was refused with (#1148), if `exc` is the split activity's
    `SplitRefused` as it arrives here — an `ApplicationError` typed `SplitRefused` under the
    `ActivityError`. "" when the failure is anything else."""
    seen: set[int] = set()
    cur: BaseException | None = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        if isinstance(cur, ApplicationError) and cur.type == "SplitRefused":
            return str(cur.message)[:900]  # four children, each named with all it lacks, fit
        cur = cur.__cause__
    return ""


#: THE ENGINE'S WORD FOR AN ACTIVITY ITS WORKER SHUT DOWN UNDER: the worker, asked to stop, ends
#: what it runs and reports it failed with this type (measured on the test server, SDK 1.34).
_WORKER_SHUTDOWN = "WorkerShutdown"
#: THE MARKER OF A BREAKDOWN ROUND RUN AGAIN BECAUSE ITS WORKER WENT AWAY: asked only after such a
#: failure, so a breakdown whose history ended the old way at that failure replays as it did, and
#: one in flight takes the new way at its next.
_A_ROUND_IS_RUN_AGAIN = "a-breakdown-round-whose-worker-went-away-is-run-again"
#: …AND OF A ROUND THAT GOES ON WITH THE CARDS THE ONE BEFORE HAD NO TIME FOR, asked only then.
_A_BREAKDOWN_GOES_ON = "a-breakdown-goes-on-with-the-cards-it-had-no-time-for"
#: What bounds one round of the breakdown: the ceiling of its work, and how long the engine waits
#: for a sign of life before it takes the worker for gone. Named so a test can shorten them.
_ROUND_CEILING = timedelta(minutes=60)
_ROUND_HEARTBEAT = timedelta(minutes=2)


def _the_worker_went_away(exc: ActivityError) -> bool:
    """Whether an activity ended because its WORKER was gone, and not for anything it did.

    DECIDED BY THE FAILURE'S CAUSE, never by its message: a heartbeat that stopped
    (`TimeoutType.HEARTBEAT`), or a worker that was shut down under it (`WorkerShutdown`), or an
    activity cancelled while the workflow itself was not (a workflow cancelled by an operator
    reaches here as a cancelled activity too, and `cancelling()` tells the two apart). What is NOT
    this: an error the activity raised, and the ceiling of the round (`START_TO_CLOSE`) — a
    breakdown that ran an hour and did not end is not one a second hour will mend."""
    cause = exc.cause
    if isinstance(cause, TimedOut):
        return cause.type == TimeoutType.HEARTBEAT
    if isinstance(cause, ApplicationError):
        return cause.type == _WORKER_SHUTDOWN
    if is_cancelled_exception(cause):
        task = asyncio.current_task()
        return task is None or task.cancelling() == 0
    return False


#: THE MARKER OF A JOB THAT GOES ON WHEN ITS WORKER GOES (#1125): asked only after such an end, so a
#: job whose history parked there replays as it did.
_A_JOB_GOES_ON = "a-job-whose-worker-went-away-goes-on"
#: How long a watch of a pull request lasted to say its worker had stayed up.
_A_WATCH_THAT_HELD = timedelta(hours=1)


def _the_job_lost_its_worker(exc: BaseException) -> bool:
    """Whether a step of a job ended because the worker running it was shut down, or because its
    activity was cancelled while the job was not (`_the_worker_went_away`).

    A HEARTBEAT THAT STOPPED IS NOT ONE OF THESE: that worker may still be there, with the agent
    still writing, so it has the wait it always had before the job is run again
    (`classify`'s `engine-interrupted`). One that was shut down ended its own work first."""
    return (isinstance(exc, ActivityError) and not isinstance(exc.cause, TimedOut)
            and _the_worker_went_away(exc))


def _the_park_of_a_job_that_keeps_losing_its_worker(exc: BaseException,
                                                    params: JobParams) -> RunResult:
    """The second such end in a row. Declared ENVIRONMENT, not left to its words: nothing about
    the card is wrong, and a third run on the same worker would be ended the same way."""
    return RunResult(
        ticket_id=params.issue, state=JobState.ON_HOLD, hold_cause=CAUSE_ENVIRONMENT,
        note=f"the worker running this job went away twice in a row, so it was not run a third "
             f"time: {_quoted(exc, params, 150)}. Resume it when the worker stays up",
        stop=_a_stop(params, stops.WORKER_LOST),
        failure=describe_whole(exc, limit=FAILURE_MAX))


def _utc(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, tz=UTC).strftime("%Y-%m-%d %H:%M:%SZ")


@workflow.defn
class GateKeyProbeWorkflow:
    """Whether the WORKER accepts a seal made where the probe was started (`gate_seal`).

    TWO HALVES WITH DIFFERENT KEYS REFUSE EVERY ANSWER, and from either side alone that looks like
    nothing at all: the panel delivered, the gate waits on. Checking agreement means sealing on
    one side and verifying on the other — so the verdict comes from the same activity a real
    answer passes through, on whichever worker picks up the queue. Returns the refusal; "" is
    agreement."""

    @workflow.run
    async def run(self, seal: str) -> str:
        return await workflow.execute_activity(
            verify_gate_seal,
            GateSealInput(kind="gate_key_probe", fields=["probe"], seal=seal),
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=AGAIN,
        )


@workflow.defn
class DeploymentProbeWorkflow:
    """The id the WORKER claims cards as (#749), answered by whichever worker picks up the queue.

    `doctor` judges a shared board by the id the claims name, and the claim reads it on the worker.
    Run in the panel, doctor's own environment may name another; a record on disk may be one the
    worker could not overwrite (a file of another uid, a read-only volume). So it asks the live
    worker, as `GateKeyProbeWorkflow` asks it about the gate key; no answer leaves the id unknown,
    and doctor fails closed on that. `asked_by` names who asked, in the engine's history."""

    @workflow.run
    async def run(self, asked_by: str) -> ClaimId:
        return await workflow.execute_activity(
            the_claim_id,
            start_to_close_timeout=timedelta(seconds=30),
            retry_policy=AGAIN,
        )


@workflow.defn
class ClaimReleaseWorkflow:
    """Release a card's claim AS THE WORKER'S DEPLOYMENT (#750), for a job that runs no code of its
    own any more: a stopped job, whose workflow was terminated, and a card a person closed. Started
    by the panel or the CLI, answered by the worker that picks up the queue, which names itself —
    so a process with another environment never releases a claim under a name the worker does not
    answer to, and the worker releases only its own (`release_claim`). Answers `""` when released
    or absent, else the holder that has it."""

    @workflow.run
    async def run(self, inp: ClaimInput) -> str:
        return await workflow.execute_activity(
            release_claim, inp,
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_THREE,
        )


@workflow.defn
class AskWorkflow:
    """One question for the tech-lead, answered ON THE WORKER (where agents authenticate).

    Exists because `ask` used to run in whichever process served the HTTP request. The panel's
    process holds no harness credential — deliberately; it is the outward-facing surface — so the
    tech-lead's "answer" there was the CLI's own "Not logged in · Please run /login", returned
    with a straight face. Found by the product owner asking why the tech-lead chat had never
    appeared.

    A WORKFLOW rather than a bare RPC so the answer survives the asker: the panel can time out,
    the browser can close, and the question still completes, costed and visible in the engine
    like every other agent invocation."""

    @workflow.run
    async def run(self, inp: AskInput) -> dict:
        if workflow.patched(_A_COMMENT_IS_QUOTED_WHOLE):
            # the comments of a parked card are handed what the prompt has room for
            inp = inp.model_copy(update={"whole": True})
        return await workflow.execute_activity(
            techlead_ask, inp,
            # clone + read-only agent pass; generous, and far under the merge-watch scale
            start_to_close_timeout=timedelta(minutes=6),
            retry_policy=once(techlead_ask),  # a question is not idempotent spend
        )


@workflow.defn
class ProductAskWorkflow:
    """One request for the product role to draft, answered ON THE WORKER.

    A COMPATIBILITY SHIM SINCE #266 SLICE 2 — remove after one release. `product_ask` no longer
    starts this: the panel's box and the conversation are one row, `product_say`, on the one turn
    engine. The TYPE stays registered, and its command sequence stays exactly as it was (one
    activity, `product_role_ask`, the same timeout and retry), because a workflow started before
    the deploy replays against this definition: an unregistered type would leave it retrying its
    task for ever, and a changed command sequence would fail its replay as non-deterministic. Its
    activity now answers "ask again" and runs no model — see `activities.product_role_ask`.

    THE SIBLING OF `AskWorkflow`, and here for the same reason measured a second time: the row
    used to draft in whichever process served the request, behind a check that the harness binary
    was on that process's PATH. The panel is built from the worker's own Dockerfile and therefore
    HAS the binary — what it has not got is the credential — so the check passed on precisely the
    process it existed to stop. See `ProductAskInput`.

    LONGER THAN THE TECH-LEAD'S SIX MINUTES, because this reads more: `ProductModule.draft` builds
    a worktree of the documentation repository AND the product's code — the role's own prompt
    promises it opens the source rather than inferring from documents — before the pass begins.

    TRIED AGAIN when its worker goes away: the activity runs no model now and records nothing, so a
    second run gives the same answer (`attempts.AGAIN`)."""

    @workflow.run
    async def run(self, inp: ProductAskInput) -> dict:
        return await workflow.execute_activity(
            product_role_ask, inp,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=AGAIN,
        )


def _filed_some_and_ran_out(rows) -> bool:
    """Whether a round of the breakdown filed a card and had no time for another."""
    return any(r.get("unreached") for r in rows) and any(
        r.get("ok") and r.get("ref") and not r.get("existed") for r in rows)


@workflow.defn
class ProductBreakdownWorkflow:
    """An accepted requirement becoming units of work on the board (#98).

    A SECOND ACT ON A FINISHED ONE, and the timeouts say so. The agreement is written and pushed
    before this starts, so nothing here can cost it — the caller reports the acceptance whatever
    comes back, and this failing means cards are missing, never that a promise was lost.

    ONE ATTEMPT PER RUN, AND A RUN AGAIN ONLY WHEN THE WORKER WENT AWAY. The first version said one
    attempt because a retry "would file the same work twice", and a worker restarted by an install
    then ended the breakdown and told the person it did not finish. A round run again files
    nothing twice: the cards its first run filed are on the board, read as the requirement's own
    (`_executing`), a front of the same title is found rather than written (`title_exists`), and
    the next round below already relies on exactly that. So a round whose heartbeat stopped, or
    whose worker was shut down, is run again by the workflow, the same round, at most
    `BREAKDOWN_RE_RUNS` more times and telling nobody. Decided by the failure's CAUSE
    (`_the_worker_went_away`): an error the breakdown raised, the ceiling of the round and an
    operator's cancel are not run again, and a person is told it did not finish only when the
    runs are used up. History recorded before this ended at that failure; it replays as it did.

    AND A NEXT ROUND, BOUNDED, for a card only its writer can mend. A round whose results ask for a
    card again (`retry`) is followed by another — the requirement decomposed again, the cards the
    last round filed verified and reused — at most `BREAKDOWN_ROUNDS` in all. Each round is told
    how many follow it (`rounds_left`), so the one that has none left tells the operators instead
    of promising a round that will not run, and each round's telling says what it did. The cards a
    round HAD NO TIME FOR are gone on with beside those rounds (`BREAKDOWN_GOES_ON`), for as long as
    each round files one. The caller
    waiting on the workflow reads the last round's results. A history recorded before this replays
    unchanged: its one round answered no `retry`, and no command follows it."""

    @workflow.run
    async def run(self, inp: ProductBreakdownInput) -> list[dict]:
        # SIZED FOR THE JUDGED BREAKDOWN (review of #390): every card is checked before it is
        # filed, so the ceiling sits above the breakdown's own budget
        # (`cards.BREAKDOWN_BUDGET_SECONDS`, past which it starts no new card and says so) and the
        # heartbeat notices a dead worker in two minutes instead of at the ceiling
        rounds_left = BREAKDOWN_ROUNDS - 1
        re_runs_left = BREAKDOWN_RE_RUNS
        gone_on = 0
        try:
            while True:
                try:
                    rows = await workflow.execute_activity(
                        product_role_break_down,
                        inp.model_copy(update={"rounds_left": rounds_left, "gone_on": gone_on}),
                        start_to_close_timeout=_ROUND_CEILING,
                        heartbeat_timeout=_ROUND_HEARTBEAT,
                        retry_policy=once(product_role_break_down),
                    )
                except ActivityError as lost:
                    # A WORKER THAT WENT AWAY ENDS THE ROUND, NOT THE BREAKDOWN: the same round is
                    # run again, nobody told, a few times at most. `patched` is asked only here,
                    # so a history that ended the old way at this failure replays as it did.
                    if (re_runs_left <= 0 or not _the_worker_went_away(lost)
                            or not workflow.patched(_A_ROUND_IS_RUN_AGAIN)):
                        raise
                    re_runs_left -= 1
                    continue
                if rounds_left <= 0 or not any(isinstance(r, dict) and r.get("retry")
                                               for r in rows or []):
                    return rows
                # WHAT THE ROUND HAD NO TIME FOR is gone on with, and is no round of its writer's.
                # Read off the rows, which a history recorded before this carries without the key
                if (gone_on < BREAKDOWN_GOES_ON and _filed_some_and_ran_out(rows)
                        and workflow.patched(_A_BREAKDOWN_GOES_ON)):
                    gone_on += 1
                    continue
                rounds_left -= 1
        except ActivityError:
            # A CONVERSATION THAT STARTED IT IS TOLD IT DID NOT FINISH, whatever ended it — an
            # error, a worker that died, a heartbeat that stopped (review of #616). The failure
            # still fails the workflow: a door waiting on the result reads it as before. A
            # telling that cannot be made is not a second failure of the breakdown.
            if inp.conversation:
                with contextlib.suppress(ActivityError):
                    await workflow.execute_activity(
                        product_breakdown_did_not_finish, inp,
                        start_to_close_timeout=timedelta(minutes=2),
                        retry_policy=_THREE,
                    )
            raise


@workflow.defn
class TechLeadCardsWorkflow:
    """What the product role handed to the Tech Lead (a fault, a small change, a card to correct)
    becoming cards, in the background (`roles/handed_cards.py`).

    ONE ATTEMPT PER RUN, AND A RUN AGAIN ONLY WHEN THE WORKER WENT AWAY, as a requirement's
    breakdown is: the round run again finds the session and what it wrote, so it writes nothing
    twice. One that ends otherwise, or after the runs are used up, is told to the conversation that
    handed it over, with who has it. The id is the hand-over's own, so the same one asked again is
    the one that runs."""

    @workflow.run
    async def run(self, inp: TechLeadCardsInput) -> list[dict]:
        re_runs_left = BREAKDOWN_RE_RUNS
        try:
            while True:
                try:
                    return await workflow.execute_activity(
                        techlead_writes_cards, inp,
                        start_to_close_timeout=_ROUND_CEILING,
                        heartbeat_timeout=_ROUND_HEARTBEAT,
                        retry_policy=once(techlead_writes_cards),
                    )
                except ActivityError as lost:
                    if re_runs_left <= 0 or not _the_worker_went_away(lost):
                        raise
                    re_runs_left -= 1
        except ActivityError:
            with contextlib.suppress(ActivityError):
                await workflow.execute_activity(
                    techlead_cards_did_not_finish, inp,
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=_THREE,
                )
            raise


@workflow.defn
class ProductAnswerWorkflow:
    """A staged proposal answered by token, ON THE WORKER (#105).

    ONE ATTEMPT, and this is the one place where that is not a cost decision. The act is a
    COMPARE-AND-SWAP pop: attempt 1 may perform the write and then die before reporting, and
    attempt 2 would find the proposal gone and answer "somebody already handled this" — which is
    the honest sentence for a race but a lie about a retry of our own. Worse, the two kinds that
    write to a client's board (`accept` chains into the breakdown, `align` rewrites criteria) are
    exactly the ones a second run would duplicate.

    TWELVE MINUTES, the breakdown's number, kept for what a yes still runs through an agent pass
    (`align` rewrites a card's criteria). A confirmed acceptance no longer files its cards here: it
    starts `ProductBreakdownWorkflow` and returns (#563 slice 18b)."""

    @workflow.run
    async def run(self, inp: ProductAnswerInput) -> dict:
        return await workflow.execute_activity(
            product_role_answer, inp,
            start_to_close_timeout=timedelta(minutes=12),
            retry_policy=once(product_role_answer),
        )


@workflow.defn
class ProductBaselineWorkflow:
    """The brownfield first pass, ON THE WORKER (#105).

    ONE ATTEMPT, AND THE FIRST VERSION SAID TWO ON AN ARGUMENT THAT DOES NOT HOLD. It read: a
    blind retry is safe because `propose_baseline` asks the forge whether the branch already
    carries an open proposal and reports `existed`. An adversarial pass measured the window that
    argument skips — attempt 1 pushes `product/baseline` and then FAILS to open the pull request
    (a rate limit, an expired token, the worker dying in between). Attempt 2 asks the forge, finds
    no PR, and pushes again; both attempts also overlap if the first is merely slow rather than
    dead. "Idempotent" was true of the happy path and asserted of all of them.

    So it does not retry. A first pass that fails is a first pass somebody runs again, knowing
    they are doing it — which is the correct amount of ceremony for a verb that spends tens of
    minutes and writes into a client's repository.

    FORTY MINUTES. It reads an ENTIRE repository through an agent before it writes anything; the
    needs-action pass next door is bounded by a ticket count, and this one by the size of the
    client's codebase."""

    @workflow.run
    async def run(self, inp: ProductBaselineInput) -> dict:
        return await workflow.execute_activity(
            product_role_baseline, inp,
            start_to_close_timeout=timedelta(minutes=40),
            retry_policy=once(product_role_baseline),
        )


@workflow.defn
class ProductNeedsActionWorkflow:
    """What is parked and whose problem it is, classified ON THE WORKER (#105).

    READ-ONLY, so a retry is safe in the way `ProductAskWorkflow`'s is not — `review_needs_action`
    hardcodes `may_act=False` and every decision it produces is an observation. Bounded at two
    attempts all the same: it spends one model call per parked ticket, and an unbounded retry
    against a board that keeps timing out is money with no answer at the end.

    TWENTY MINUTES, not ten. `limit` defaults to 10 tickets and each one is its own agent call on
    top of composing a worktree of two repositories; the queue proposal next door makes ONE pass
    over a board it has already read."""

    @workflow.run
    async def run(self, inp: ProductNeedsActionInput) -> dict:
        return await workflow.execute_activity(
            product_role_needs_action, inp,
            start_to_close_timeout=timedelta(minutes=20),
            retry_policy=_TWICE,
        )


@workflow.defn
class ProductQueueWorkflow:
    """The queue proposal, produced ON THE WORKER (#98 / #105).

    READ-ONLY, so unlike its two siblings a retry is safe: nothing is written, and a second
    attempt after a transport blip costs one pass rather than a duplicated act. Still bounded —
    it reads a board and runs an agent over it, and an unbounded retry against a board that keeps
    timing out is spend with no answer at the end."""

    @workflow.run
    async def run(self, inp: ProductQueueInput) -> dict:
        return await workflow.execute_activity(
            product_role_queue, inp,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_TWICE,
        )


@workflow.defn
class ProductCardWorkflow:
    """One card rewritten by the product role, on the worker (#105).

    ONE ATTEMPT. Both verbs end in a tracker write over a client's ticket body, and a retry after
    a partial success rewrites text a person may already have read. The module's own
    `WriteResult` distinguishes a card it changed from one that already said enough."""

    @workflow.run
    async def run(self, inp: ProductCardInput) -> dict:
        return await workflow.execute_activity(
            product_role_card, inp,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=once(product_role_card),
        )


@workflow.defn
class ProductSayWorkflow:
    """One message to the product role, as the row sent it until #266 slice 3.

    A COMPATIBILITY SHIM SINCE #266 SLICE 3 — remove after one release. Nothing starts this any
    more: every message goes through the door (`product/door.py`) onto its conversation's
    workflow (`runtime/temporal/conversation.py::ConversationWorkflow`), one turn at a time per
    conversation. The TYPE stays registered and its command sequence stays exactly as it was — one
    activity, `product_role_say`, the same timeout, one attempt — because a workflow started before
    the deploy replays against this definition: an unregistered type would leave it retrying its
    task for ever, and a changed sequence would fail its replay as non-deterministic. Its activity
    answers "ask again" and runs no turn, as `ProductAskWorkflow`'s did one slice earlier."""

    @workflow.run
    async def run(self, inp: ProductSayInput) -> dict:
        return await workflow.execute_activity(
            product_role_say, inp,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=AGAIN,
        )


@workflow.defn
class DeployWatchWorkflow:
    """Post-merge deploy WATCH (ADR-0005). Started as an ABANDONED child the instant a job
    merges, so the parent JobWorkflow completes and frees the floor for the next ticket
    immediately. This durably polls the project's OWN deploy (its `deploy` CI on the merge
    commit) and NOTIFIES the outcome — it can never gate a ticket or hold the floor. Worst
    case is a late or missed notification, never a stuck pipeline (the user's rule: watch +
    notify, don't block). When the deploy is the card's LAST stage it also settles the card,
    after the floor is long free (#448 slice 5, `_the_last_stage`)."""

    @workflow.run
    async def run(self, inp: DeployWatchInput) -> str:
        deadline = workflow.now() + timedelta(minutes=inp.timeout_minutes)
        last_url: str | None = None
        unread = ""   # why the last read failed, while the reads since have not answered
        while workflow.now() < deadline:
            try:
                probe = await workflow.execute_activity(
                    check_deploy_status,
                    DeployStatusInput(project=inp.project, issue=inp.issue, pr_url=inp.pr_url,
                                      workflow=inp.workflow),
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=_RETRY,  # read-only, safe to retry
                )
            except ActivityError as exc:
                # A READ THAT FAILED IS NOT A VERDICT. The forge was unreachable for the activity's
                # few quick tries (a connection reset), and the watch ended there, with no row: the
                # card sat merged for a day. It reads again after the poll interval, for as long
                # as its own time lasts; if the forge never answers, the end below says so.
                if not workflow.patched(_SURVIVES_A_FAILED_READ):
                    raise
                unread = _why_unread(exc)
                workflow.logger.warning("the deploy of %s#%s could not be read, reading again: %s",
                                        inp.project, inp.issue, unread)
                await workflow.sleep(_DEPLOY_POLL)
                continue
            unread = ""
            status = probe.get("status")
            last_url = probe.get("run_url") or last_url
            if status in ("success", "failure"):
                # …AND WHAT THE GREEN RUN PUBLISHED, before anybody is told it is there
                seen = await self._what_the_run_published(inp, last_url) if (
                    status == "success" and inp.expects
                    and workflow.patched(_LOOKS_INSIDE_THE_RUN)) else None
                if not (self._the_lead_is_told(inp, status, seen)):
                    await self._notify(inp, status, last_url, seen)
                await self._the_last_stage(inp, status, seen)
                return status
            # "none" (run not dispatched yet) / "pending" (still deploying) → keep watching
            await workflow.sleep(_DEPLOY_POLL)
        if not self._the_lead_is_told(inp, "timeout"):
            await self._notify(inp, "timeout", last_url)  # a stuck deploy notifies, never hangs
        # A WATCH THAT NEVER GOT AN ANSWER SAYS WHY on the card's row (patched: the row's words)
        await self._the_last_stage(inp, "timeout",
                                   why=unread if workflow.patched(_LEAVES_ITS_ROW) else "")
        return "timeout"

    @staticmethod
    def _the_lead_is_told(inp: DeployWatchInput, status: str, seen: dict | None = None) -> bool:
        """Whether what the watch saw goes to the Tech Lead's session before any person: the deploy
        is the card's last stage, and it did not deliver it. NOBODY'S CHANNEL HEARS OF IT then."""
        return inp.lead_first and inp.delivers and not (
            status == "success" and (seen is None or bool(seen.get("ok"))))

    async def _what_the_run_published(self, inp: DeployWatchInput,
                                      run_url: str | None) -> dict:
        """Whether the green run has what the card's criteria name (`run_contents`): `{ok, note,
        told, …}`. An activity that never answered is the "unknown" of a forge that could not be
        asked: the card is not delivered on it, and says so."""
        try:
            return await workflow.execute_activity(
                run_contents,
                RunContentsInput(project=inp.project, issue=inp.issue, run_url=run_url,
                                 env=inp.env, expected=inp.expects),
                start_to_close_timeout=timedelta(minutes=3), retry_policy=_RETRY)
        except Exception:  # noqa: BLE001 — unknown, said on the card and to the operators
            workflow.logger.warning("what %s#%s's green %s run published could not be read",
                                    inp.project, inp.issue, inp.env)
            unread = after_merge.run_unread(inp.env, run_url or "")
            return {"ok": False, "note": unread, "run_url": run_url or "", "run": "",
                    "told": f"{inp.project}#{inp.issue}: {unread}",
                    "stage": "what its run published could not be read"}

    async def _the_last_stage(self, inp: DeployWatchInput, status: str,
                              seen: dict | None = None, why: str = "") -> None:
        """THE DEPLOY WAS THE CARD'S LAST STAGE, and its outcome settles the card (#448 slice 5).

        DELIVERED MEANS DELIVERED. A project that declares this watch and no chain had its card
        settled Done at the merge, and the delivery — "what you asked for is ready, did it work?"
        — was announced from that Done while the one stage the project declares had not happened
        and could still fail. The job now leaves the card In review (`deploy_is_last`), and this is
        where it ends:

          green     Done, through the job's own settle — the card's door's `delivered`, whose
                    `Loops("deliver")` announces what the card completes to whoever asked (#414),
                    the same path a merge with nothing after it takes; then the job's one record
                    of an ending (`record_outcome`), which writes the journal and announces nothing;
          failed    held for a person (`on_hold`, Needs Action: the door's `parked`) with what
          or never  happened on the card, like a red stage of a promotion chain: nothing is
          seen      delivered and nobody is told it is ready. `_notify` above has already said it
                    where the watch speaks. The note names the act that delivers it once the
                    change is live after all — a person's move into Done (#979), which reads this
                    park in the card's record (`reading.held_by_its_deploy`).

        SETTLED, THEN RECORDED: the journal says what the card became, so the card is moved first.

        Only for a watch the job said `delivers` — a watch that merely informs settles nothing —
        and PATCHED, because these are new commands on a path watches are already sitting in
        (TMPRL1100). Best-effort like everything here: the deploy happened or did not whatever
        the tracker says, and a watch must never fail over its side effects (M3)."""
        if not inp.delivers or not workflow.patched("the-watch-settles-the-last-stage"):
            return
        # A GREEN RUN THAT DOES NOT HAVE WHAT THE CARD NAMES DELIVERS NOTHING (`run_contents`): it
        # is held where a failed deploy holds it, and delivered by a later run that has it
        unconfirmed = seen is not None and not seen.get("ok")
        green = status == "success" and not unconfirmed
        state = JobState.DONE if green else JobState.ON_HOLD
        # NOT SEEN GREEN NAMES THE ACT THAT DELIVERS THE CARD, with its project and number (#979).
        # Only the activity's input changes, which replay records rather than compares
        note = (after_merge.deployed(inp.env, inp.url) if green
                else after_merge.not_confirmed(inp.env, why, project=inp.project, issue=inp.issue)
                if why
                else after_merge.not_deployed(inp.env, status, inp.timeout_minutes,
                                              project=inp.project, issue=inp.issue))
        # WHY IT FAILED, ON THE CARD'S RECORD AND TO THE OPERATORS ONCE (T3): the failing run, its
        # stage and its link for the record, where the roles read it; the end of its log to the
        # operators alone. PATCHED: a new command on the watch's failing path (TMPRL1100)
        deploy = None
        if seen is not None:
            said = str(seen.get("note") or "")
            note = said if unconfirmed else f"{note} {said}".strip()
        if unconfirmed:
            deploy = {"status": "success", **{k: str(seen.get(k) or "")
                                              for k in ("run", "run_url", "stage")}}
        elif not green and not why and workflow.patched("the-watch-says-why-its-deploy-failed"):
            try:
                deploy = await workflow.execute_activity(
                    deploy_failure_detail,
                    DeployFailureInput(project=inp.project, issue=inp.issue, pr_url=inp.pr_url,
                                       workflow=inp.workflow, env=inp.env, watched=status),
                    start_to_close_timeout=timedelta(minutes=3), retry_policy=AGAIN)
            except Exception:  # noqa: BLE001 — the park stands without its reason
                workflow.logger.warning("could not read why %s#%s's %s deploy did not go green",
                                        inp.project, inp.issue, inp.env)
        try:
            await workflow.execute_activity(
                settle_ticket,
                HoldSyncInput(project=inp.project, issue=inp.issue, state=state.value, note=note,
                              deploy=deploy, lead=inp.lead_first and not green),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=AGAIN)
        except Exception:  # noqa: BLE001 — the deploy's outcome stands whatever the board says
            workflow.logger.warning("could not settle %s#%s as %s after its %s deploy",
                                    inp.project, inp.issue, state.value, inp.env)
        try:
            await workflow.execute_activity(
                record_outcome,
                HoldSyncInput(project=inp.project, issue=inp.issue, state=state.value,
                              note=line_of(note, 400, "this note"),
                              correlation_id=inp.correlation_id),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except Exception:  # noqa: BLE001 — never fail a watch over its record
            workflow.logger.warning("%s#%s reached %s and its journal does not say so",
                                    inp.project, inp.issue, state.value)
        if inp.lead_first and not green:
            try:        # …and the session looks at it now; the round looks again by itself
                await workflow.execute_activity(
                    wake_tech_lead, inp.project, start_to_close_timeout=_A_LOOK_ENDS_WITHIN,
                    retry_policy=once(wake_tech_lead))
            except ActivityError as exc:
                workflow.logger.warning("the Tech Lead of %s was not woken at once about #%s (%s)",
                                        inp.project, inp.issue, describe(exc))

    async def _notify(self, inp: DeployWatchInput, status: str, run_url: str | None,
                      seen: dict | None = None) -> None:
        # Best-effort: the notification is the watch's ONLY output, but a broken channel
        # (Telegram down) must not fail the DeployWatch — a failed child reads as
        # "deploy_failed" on the panel even when the deploy itself SUCCEEDED. Swallow so the
        # watch reports its true status to Temporal and only the side-channel is lost (M3).
        try:
            await workflow.execute_activity(
                notify_deploy,
                DeployNotifyInput(
                    project=inp.project, issue=inp.issue,
                    status=status, env=inp.env, run_url=run_url, url=inp.url,
                    delivers=inp.delivers, told=str((seen or {}).get("told") or ""),
                    note=("" if inp.delivers or (seen or {}).get("ok", True) else
                          str((seen or {}).get("note") or "")),
                ),
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_RETRY,
            )
        except Exception:
            workflow.logger.warning("deploy notify failed for %s#%s", inp.project, inp.issue)
        # the tech-lead narrates the deploy outcome too (panel toast / Slack later).
        # Same versioning guard: an in-flight DeployWatch replaying old history skips this.
        if not workflow.patched("coordinator-narration"):
            return
        icon = {"success": "✓", "failure": "✗"}.get(status, "·")
        try:
            await workflow.execute_activity(
                notify_coordinator_say,
                CoordinatorSayInput(project=inp.project,
                                    text=f"{icon} #{inp.issue} {inp.env} deploy {status}",
                                    kind="deploy"),
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=once(notify_coordinator_say))
        except Exception:  # noqa: BLE001 — narration is additive; never fail a deploy over it
            workflow.logger.warning("deploy narration failed for #%s (%s)", inp.issue, inp.env)


# How many decisions one CoordinatorWorkflow run processes before continue-as-new — keeps the
# always-alive workflow's history bounded (a long-lived signal loop would grow forever).
_COORDINATOR_BATCH = 400


@workflow.defn
class CoordinatorWorkflow:
    """The project's ALWAYS-ALIVE tech lead (v0). One per project
    (id beeverforge-coordinator-<project>),
    started on first need via signal-with-start and kept running (continue-as-new to bound
    history). JobWorkflows signal it (`on_decision`) whenever they park on a decision; it reasons
    as a senior engineer (LLM, coordinator role, project-aware) and signals a HUMANIZED briefing +
    recommendation back to that job (advise_decision). v0 is ADVISORY — it never takes the action;
    a human still decides. v1 grows project-wide awareness + a safe, recorded action set."""

    def __init__(self) -> None:
        self._queue: list[CoordinatorItem] = []  # decisions awaiting a humanized briefing
        self._log: list[dict] = []  # recent narrated updates (the panel toasts these)
        self._seq = 0  # monotonic message id, carried across continue-as-new
        self._signals = 0  # total signals this run (bounds history → continue-as-new)

    @workflow.signal
    async def on_decision(self, item: CoordinatorItem) -> None:
        self._queue.append(item)
        self._signals += 1

    @workflow.signal
    async def say(self, text: str, kind: str = "") -> None:
        """The coordinator narrates a relevant lifecycle moment (pickup / merge / deploy). Kept
        in a small ring buffer the panel polls + toasts — and the SAME feed a Slack/PO bot reads
        later (API-first). Best-effort: purely additive, no side effects here."""
        self._seq += 1
        self._log.append({"id": self._seq, "text": text[:280], "kind": kind[:24]})
        self._log = self._log[-50:]
        self._signals += 1

    @workflow.query
    def recent(self) -> list[dict]:
        """The recent narrated updates (id-ordered) — the panel/bot fetch this and show what's
        new since the id they last saw."""
        return self._log

    @workflow.run
    async def run(self, inp: CoordinatorInput) -> None:
        self._seq = inp.seq0  # keep ids monotonic across continue-as-new
        self._log = list(inp.recent)
        while True:
            await workflow.wait_condition(
                lambda: bool(self._queue) or self._signals >= _COORDINATOR_BATCH)
            while self._queue:  # advise on every parked decision (LLM tech-lead)
                item = self._queue.pop(0)
                try:
                    advice = await workflow.execute_activity(
                        coordinator_advise, item,
                        start_to_close_timeout=timedelta(minutes=10),
                        heartbeat_timeout=timedelta(seconds=120),
                        retry_policy=once(coordinator_advise),
                    )
                except Exception:  # noqa: BLE001 — a flaky briefing must not kill the coordinator
                    # The human gets the raw decision with no humanised take, which is the whole
                    # point of the coordinator having been asked.
                    workflow.logger.warning("coordinator briefing failed for %s", item.issue)
                    advice = {}
                if advice:  # relay the tech-lead's take to the parked job (best-effort)
                    try:
                        await workflow.get_external_workflow_handle(item.job_id).signal(
                            "advise_decision", advice)
                    except Exception:
                        workflow.logger.warning("advise relay failed for %s", item.job_id)
            if self._signals >= _COORDINATOR_BATCH:
                break  # bound history — a fresh run below, carrying the log + seq
        workflow.continue_as_new(
            CoordinatorInput(project=inp.project, seq0=self._seq, recent=self._log))


@workflow.defn
class TechLeadWatchWorkflow:
    """The tech-lead's rounds (ADR-0020 §3).

    Its own workflow, and hourly rather than weekly: a park holding the floor costs capacity every
    hour it sits, while a rotting backlog costs over weeks. The two watchers have different
    cadences because they watch things that decay at different speeds."""

    @workflow.run
    async def run(self, project_name: str) -> str:
        return await workflow.execute_activity(
            techlead_watch,
            project_name,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=once(techlead_watch),
        )


@workflow.defn
class CardQuestionSweepWorkflow:
    """The answers to the questions the factory asked on cards (ADR-0048 §6), hourly.

    ITS OWN WORKFLOW, and the two neighbours it could have joined say why not. The product sweep
    is weekly and documented read-only — a card it moved at 6am is a card somebody has to
    un-move; the tech-lead's watch reads the LIVE workflows, and a card with a question has none.
    A second command inside either would also need a patched history for their runs in flight
    (refutation 21). Hourly, because a person who answered should not wait a week for the factory
    to notice; one activity, single attempt, silent when nothing is open."""

    @workflow.run
    async def run(self, project_name: str) -> str:
        return await workflow.execute_activity(
            card_question_sweep,
            project_name,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=once(card_question_sweep),
        )


@workflow.defn
class ProductSweepWorkflow:
    """The product role's scheduled look at the board (ADR-0019).

    A workflow of its own rather than a step inside the poller: the poller's job is to START WORK,
    and hanging a reporting pass off it would mean a slow board read delaying a ticket. They also
    fail differently — a sweep that cannot read the board should be quiet, while a poller that
    cannot read it must not silently stop picking things up.

    One activity, no retries beyond the default: a sweep is a courtesy, and a missed one costs a
    day of not being told something that will still be true tomorrow."""

    @workflow.run
    async def run(self, project_name: str) -> str:
        return await workflow.execute_activity(
            product_sweep,
            project_name,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=once(product_sweep),
        )


@workflow.defn
class KnowledgeRefreshWorkflow:
    """The knowledge bundle, brought current against the BASE BRANCH on a schedule.

    THE BUNDLE DESCRIBES A BRANCH, NOT A TICKET, and `KnowledgeRefreshInput`'s own docstring
    already says so — *"the refresh is about the BASE BRANCH's new state, not about one ticket"*.
    Until this workflow existed, the only thing that acted on that sentence was
    `JobWorkflow._refresh_knowledge`, reached from exactly one place: `result.state ==
    JobState.MERGED`. So on `merge_policy: human` — the default, and what a pilot actually runs —
    a job ending at `PR_OPEN` refreshed nothing, and the published bundle could age for as long as
    nobody merged. The map a client's next ticket reads was a hostage of the previous ticket's
    outcome.

    THE MERGE TRIGGER STAYS, and this does not replace it: after a merge the map is already known
    to be behind. It simply stops being the ONLY moment.

    AND THE MERGE'S REFRESH IS THIS WORKFLOW TOO, NEVER A STEP OF THE JOB. It was one: it ran
    between the merge and the job's end, a job holds its project's lane until it ends, and twice in
    one morning a refresh ran to its ten-minute limit while the next card waited behind it. The job
    now starts this workflow with the merged card as `after` and ends. ONE FLIGHT PER PROJECT
    (`knowledge_after_merge_id`): a merge that lands while one runs signals it (`merged_again`),
    and it refreshes once more when it is done, so no merge is left out and two never run at once.

    A REFRESH THAT FAILS IS TRIED AGAIN, AND SAID. Every try spent, the operators hear it once,
    with its cause, and the rest of the tick goes on: a map that stayed behind is no reason to
    leave the product's documents unread.

    CHEAP BY CONSTRUCTION, which is what makes a schedule the right shape rather than an
    extravagance: `write_bundle` compares `derived_key(existing)` against the new bundle's and
    writes nothing when the sources have not moved (`knowledge/bundle.py`), and `publish_bundle`
    commits nothing when the tree is unchanged. A tick over a quiet repository costs a clone and a
    walk, and publishes no commit at all.

    AND THE PRODUCT'S DOCUMENTS ON THE SAME TICK (#269 slice 1). The context repository the map is
    published into is also where people drop PDFs, diagrams and e-mails; the second activity reads
    what changed there since the last pass (`product/documents/ingest.py`). A second activity, not
    a second schedule: the knowledge pipeline's cadence is the one the issue names, and one tick
    that refreshes what the platform knows about the product is one thing to reason about. Behind
    `patched`, so a tick started on the previous worker replays the one activity it recorded.

    AND ITS QUIET CONVERSATIONS, DISTILLED, BETWEEN THE TWO (#269 slice 3). What a conversation
    that went quiet agreed, asked and decided is written into the context repository
    (`product/distil.py`) BEFORE the documents are read, so the same tick ingests it and the next
    turn can find it. Behind a `patched` of its own, for the same reason."""

    def __init__(self) -> None:
        #: the card whose merge landed after the refresh in flight began, "" for none
        self._merged_since = ""

    @workflow.signal
    def merged_again(self, issue: str) -> None:
        """A card merged while this flight was refreshing: its code is read by one more round."""
        self._merged_since = issue

    @workflow.run
    async def run(self, project_name: str, after: str = "") -> str:
        if workflow.patched(_A_FAILED_REFRESH_IS_TRIED_AGAIN):
            refreshed = await self._refresh(project_name, after)
            while self._merged_since:
                after, self._merged_since = self._merged_since, ""
                refreshed = await self._refresh(project_name, after)
        else:
            refreshed = await workflow.execute_activity(
                refresh_knowledge,
                KnowledgeRefreshInput(project=project_name),
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=once(refresh_knowledge),
            )
        # A PROJECT NOBODY HOLDS HAS NO MORE TO DO (#695). Not behind a `patched`: the refresh never
        # answered this word before, so no recorded history takes another road here
        if after or refreshed == "no-project":
            return refreshed    # a merge refreshes the map; the rest of the tick is the schedule's
        distilled = ""
        if workflow.patched("conversations-distilled"):
            distilled = await workflow.execute_activity(
                distil_conversations,
                KnowledgeRefreshInput(project=project_name),
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=once(distil_conversations),
            )
        if not workflow.patched("documents-ingested"):
            return refreshed
        documents = await workflow.execute_activity(
            ingest_documents,
            KnowledgeRefreshInput(project=project_name),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=once(ingest_documents),
        )
        if workflow.patched(_THE_MEMORY_CATCHES_UP):
            workflow.logger.info("memory of %s: %s", project_name,
                                 await self._the_memory_catches_up(project_name))
        if workflow.patched(_THE_OPERATORS_HEAR_THE_MEMORY):
            try:
                await workflow.execute_activity(
                    tell_the_operators_the_memory_is_behind,
                    KnowledgeRefreshInput(project=project_name),
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=once(tell_the_operators_the_memory_is_behind),
                )
            except ActivityError as exc:
                if is_cancelled_exception(exc):
                    raise
                workflow.logger.warning("the operators of %s were not told its memory is behind "
                                        "(%s)", project_name, describe(exc))
        return (f"{refreshed}; " + (f"conversations: {distilled}; " if distilled else "")
                + f"documents: {documents}")

    async def _the_memory_catches_up(self, project_name: str) -> str:
        """THE ROLE'S MEMORY, READ AGAIN WHILE IT IS BEHIND. The pass inside the distillation
        reads at most a few spans, and a conversation that grows by more than that between two
        ticks was 1.5 million characters behind - ten days - on a product in use, so what the
        person said in those days was in the role's memory only as the prompt's short rolling
        summary holds it. Each further pass is its
        own activity, bounded by count and by the workflow's clock, and ends when the pass says
        nothing is left, or nothing was read (a model that is paused, a conversation that cannot
        be read): the next tick goes on from the marks. Best-effort: a failed pass is the tick's
        word, never its failure. After the documents, so a backlog never delays them; its own
        project's tick only - every project has its own."""
        began = workflow.now()
        said = ""
        for _ in range(MEMORY_EXTRA_PASSES):
            if workflow.now() - began > MEMORY_CATCH_UP_WITHIN:
                said += " (stopped at its time bound)"
                break
            try:
                got = await workflow.execute_activity(
                    remember_conversations,
                    KnowledgeRefreshInput(project=project_name),
                    start_to_close_timeout=MEMORY_PASS_CEILING,
                    heartbeat_timeout=MEMORY_PASS_HEARTBEAT,
                    retry_policy=once(remember_conversations),
                )
            except ActivityError as exc:
                if is_cancelled_exception(exc):
                    raise
                workflow.logger.warning("the memory pass of %s did not finish (%s)", project_name,
                                        describe(exc))
                return said + " failed"
            said = str((got or {}).get("said") or "")
            if not (got or {}).get("more"):
                break
        return said


    async def _refresh(self, project: str, after: str) -> str:
        """The map refreshed, tried again when it fails — or, every try spent, the operators told
        once, with the last real cause the tries ended with and whether a restart interrupted the
        last one, and the failure answered as the outcome."""
        interrupted, step = False, ""
        if workflow.patched(_EACH_TRY_KEEPS_ITS_CAUSE):
            ends: list[tuple[str, str | None]] = []
            wait = _REFRESH_RETRY.initial_interval or timedelta(minutes=2)
            for n in range(_REFRESH_RETRY.maximum_attempts):
                if n:
                    await workflow.sleep(wait)
                    wait = wait * _REFRESH_RETRY.backoff_coefficient
                try:
                    return await workflow.execute_activity(
                        refresh_knowledge,
                        KnowledgeRefreshInput(project=project, issue=after),
                        start_to_close_timeout=KNOWLEDGE_ROUND_CEILING,
                        heartbeat_timeout=KNOWLEDGE_ROUND_HEARTBEAT,
                        retry_policy=once(refresh_knowledge),
                    )
                except ActivityError as exc:
                    if is_cancelled_exception(exc):
                        raise
                    ends.append(_a_tries_end(exc))
                    workflow.logger.info("a refresh of the code map of %s failed (try %d of %d): "
                                         "%s", project, n + 1, _REFRESH_RETRY.maximum_attempts,
                                         ends[-1][0] or f"interrupted, while {ends[-1][1] or '?'}")
            why, interrupted, step = _the_cause_kept(ends)
        else:
            try:
                return await workflow.execute_activity(
                    refresh_knowledge,
                    KnowledgeRefreshInput(project=project, issue=after),
                    start_to_close_timeout=KNOWLEDGE_ROUND_CEILING,
                    heartbeat_timeout=KNOWLEDGE_ROUND_HEARTBEAT,
                    retry_policy=_REFRESH_RETRY,
                )
            except ActivityError as exc:
                if is_cancelled_exception(exc):
                    raise
                why = _why_the_refresh_failed(exc)
        workflow.logger.warning("the code map of %s stays behind: %s%s", project,
                                why or "no try ended with a cause of its own",
                                f" (the last try was interrupted, while {step or '?'})"
                                if interrupted else "")
        try:
            await workflow.execute_activity(
                tell_the_operators_the_map_is_behind,
                KnowledgeBehindInput(project=project, issue=after, why=why,
                                     tries=_REFRESH_RETRY.maximum_attempts,
                                     interrupted=interrupted, step=step),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=once(tell_the_operators_the_map_is_behind),
            )
        except ActivityError as exc:
            if is_cancelled_exception(exc):
                raise
            workflow.logger.warning("the operators of %s were not told its code map is behind "
                                    "(%s)", project, describe(exc))
        return f"failed: {why or 'every try was interrupted'}"


@workflow.defn
class ProductKnowledgeRefreshWorkflow:
    """A product's knowledge brought up to date NOW, because somebody asked (#1004).

    STARTED, NEVER AWAITED. The `product_refresh` row starts this and answers at once — the pass
    reads documents, and a document's summary is a model's, so it takes minutes a request must not
    be held open for. What it did is read afterwards, through `product_status`'s `knowledge`.

    ONE FLIGHT PER PRODUCT, BY ITS ID. The row starts it under `refresh.workflow_id`, keyed by the
    product, so a second ask while one runs is refused by the engine as already started — the row
    answers that it joined — and never runs a second pass beside it.

    One activity, single attempt, bounded and heartbeating: a pass that fails is said in the record
    and asked again by a person; one whose worker died is noticed within the heartbeat."""

    @workflow.run
    async def run(self, inp: KnowledgeRefreshInput) -> str:
        return await workflow.execute_activity(
            refresh_product_knowledge, inp,
            start_to_close_timeout=KNOWLEDGE_PASS_CEILING,
            heartbeat_timeout=KNOWLEDGE_PASS_HEARTBEAT,
            retry_policy=once(refresh_product_knowledge),
        )


@workflow.defn
class BoxProveWorkflow:
    """One project's box proven on the worker, because somebody asked through the `box_prove` row
    (#237, ADR-0037 D3).

    STARTED, NEVER AWAITED. The row answers at once with this workflow's id as the running proof's
    handle — a proof pulls an image and runs the client's whole suite, which a request must not be
    held open for. What it found is read afterwards from its record, by the doctor's `box_proof`.

    ONE FLIGHT PER KEY AND REF, BY ITS ID (`box_prove.workflow_id`): a second ask while one runs is
    refused by the engine as already started, and the row answers the same handle. One activity,
    single attempt, bounded and heartbeating: a proof that fails is recorded as failed and asked
    again by a person."""

    @workflow.run
    async def run(self, inp: BoxProveInput) -> str:
        return await workflow.execute_activity(
            prove_box, inp,
            start_to_close_timeout=BOX_PROOF_CEILING,
            heartbeat_timeout=BOX_PROOF_HEARTBEAT,
            retry_policy=once(prove_box),
        )


@workflow.defn
class OnboardWorkflow:
    """One project's onboarding on the worker, because somebody asked through the `onboard` row
    (#237).

    STARTED, NEVER AWAITED. The row answers at once with this workflow's id as the run's handle —
    a proof per repository and a backfill are far longer than a request may be held open. Each
    step is journaled as it ends; the run's document is this workflow's result.

    ONE FLIGHT PER PROJECT, BY ITS ID (`onboard.workflow_id`): a second ask while one runs is
    refused by the engine as already started, and the row answers the same handle. One activity,
    single attempt, bounded and heartbeating: an onboarding that fails is asked again by a person,
    and the second run finds what the first left."""

    @workflow.run
    async def run(self, inp: OnboardInput) -> dict:
        return await workflow.execute_activity(
            onboard_product, inp,
            start_to_close_timeout=ONBOARD_CEILING,
            heartbeat_timeout=ONBOARD_HEARTBEAT,
            retry_policy=once(onboard_product),
        )


@workflow.defn
class MetricsPurgeWorkflow:
    """What the metrics store holds past its period, deleted from the file (#201). Its own small
    workflow on its own schedule, like the previews' reaper: the store is the deployment's, not a
    project's, and a purge does not need to be the same minute a row expires."""

    @workflow.run
    async def run(self) -> str:
        return await workflow.execute_activity(
            purge_expired_records,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=AGAIN,
        )


@workflow.defn
class MetricsBackupWorkflow:
    """Today's dated archive of what cannot be rebuilt (`beeverforge/backup.py`), once a day, only
    on a deployment that set `BEEVERFORGE_BACKUP_DIR` (`schedule.ensure_metrics_backup`)."""

    @workflow.run
    async def run(self) -> str:
        return await workflow.execute_activity(
            back_up_product_state,
            start_to_close_timeout=timedelta(minutes=30),
            retry_policy=AGAIN,
        )


#: How many projects' history reads run at once (#934): enough that a few slow trackers do not
#: hold the rest back, few enough that a round is not a burst on the worker's threads.
WORK_HISTORY_AT_ONCE = 4
#: One project's read, at most — a round of pages within the budget, each a request or two.
WORK_HISTORY_PROJECT_LIMIT = timedelta(minutes=4)
#: How long a project's read may go without saying it is alive (it heartbeats every 20 s).
WORK_HISTORY_HEARTBEAT_SECONDS = 60


@workflow.defn
class WorkHistoryWorkflow:
    """Each enabled project's work-item history (#934), and its merged change requests and
    releases (#935), published through the metrics/event sink. Its own small workflow on its own
    schedule, like the purge: the read is not the poller's pickup read and must never slow it, so
    it is not a step in `PollWorkflow`'s tick.

    ONE ACTIVITY PER PROJECT, a few at a time, each under its own limit and heartbeat — and NO
    LIMIT ON THE ROUND. A round limit cannot be right for every registry: run one after another
    under twelve minutes, three trackers that each used their four took the round of every
    project after them, on every tick. Here a project that hangs costs its own activity's limit
    and nothing else; the round ends when its last project has, and the schedule skips a tick
    that would overlap it."""

    @workflow.run
    async def run(self) -> list[str]:
        names = await workflow.execute_activity(
            work_history_projects,
            start_to_close_timeout=timedelta(minutes=1),
            retry_policy=AGAIN,
        )
        gate = asyncio.Semaphore(WORK_HISTORY_AT_ONCE)

        async def _one(name: str) -> str:
            async with gate:
                try:
                    return await workflow.execute_activity(
                        publish_work_history, name,
                        start_to_close_timeout=WORK_HISTORY_PROJECT_LIMIT,
                        heartbeat_timeout=timedelta(seconds=WORK_HISTORY_HEARTBEAT_SECONDS),
                        retry_policy=once(publish_work_history),
                    )
                except ActivityError as exc:
                    cause = getattr(exc, "cause", None) or exc
                    return f"{name}: not published — {cause}"

        return list(await asyncio.gather(*(_one(name) for name in names)))


@workflow.defn
class PreviewReapWorkflow:
    """The card previews, taken down when they should be (ADR-0050 D5): time up, pull request
    merged or closed, `serve:` stopped. Its own small workflow on its own schedule rather than a
    step in `JobWorkflow`'s merge loop or the poller's tick — either would change the command
    sequence of histories already in flight, and a preview's end does not need to be the same
    second as the merge, only soon after it."""

    @workflow.run
    async def run(self) -> list[str]:
        return await workflow.execute_activity(
            reap_previews,
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=once(reap_previews),
        )


#: How many looks one run of a preview's workflow takes before it continues as new. A look is about
#: ten events in the history, and a week of one a minute would be a hundred thousand.
_PREVIEW_ROUNDS = 360
#: How long a preview step may go without saying it is alive (the activities say so every ten
#: seconds) before the engine calls it dead — a worker that restarted mid-build.
_PREVIEW_HEARTBEAT = timedelta(minutes=1)


@workflow.defn
class PreviewWorkflow:
    """One unit's preview, on demand (ADR-0050 D6; the design on #265, §5.5): `materialise → plan →
    up`, a look every minute while it lives, and `logs → down` when its time is up, when somebody
    STOPS it, or — on a REBUILD — before it is brought up again from a fresh checkout under the
    same id (`preview--<project>--<unit>`), so a second start of the same unit is the engine
    refusing a duplicate rather than a second stack.

    A NEW WORKFLOW TYPE, NOT A STEP OF `JobWorkflow`: a preview lives for hours after the job's
    own history has moved on, and must never change the command sequence of jobs already in
    flight. The job's part is the offer, written inside its own activity — and, since #405, the
    start that follows it on its own, made by that activity after the job returned; a person's
    click starts the same workflow under the same id.

    EVERY STEP RUNS ONCE, and each records what it found: a failed start is `failed` on the card
    with every reason and the workflow ends, so the next start is a fresh one. A step that died
    without recording (the worker restarted mid-build) is ended here, logs first, by name. A
    service that stops while the unit is live is `failed` too, and the stack is left for a person
    to read — the reaper takes it down after the operator's `keep_failed_minutes`."""

    def __init__(self) -> None:
        self._stop: str | None = None
        self._rebuild: str | None = None
        self._state = "starting"

    @workflow.signal
    def stop(self, by: str = "") -> None:
        self._stop = by or "somebody"

    @workflow.signal
    def rebuild(self, by: str = "") -> None:
        """Dropped once a stop was asked for: a stop wins, and a rebuild after it would start
        what a person just ended."""
        if self._stop is None:
            self._rebuild = by or "somebody"

    @workflow.query
    def state(self) -> str:
        return self._state

    @workflow.run
    async def run(self, params: PreviewParams) -> str:
        step = PreviewStepInput(project=params.project, unit=params.unit, runtime=params.runtime,
                                started_by=params.started_by,
                                start_timeout_minutes=params.start_timeout_minutes)
        watching = params.watching
        rounds = 0
        while True:
            if watching is None:
                expires = await self._bring_up(step, params.start_timeout_minutes)
                if not expires:
                    return self._state
                watching = PreviewWatching(expires_at=expires)
            self._state = "live"
            while True:
                if self._stop is not None:
                    return await self._end(step, f"stopped by {self._stop}")
                if self._rebuild is not None:
                    by, self._rebuild = self._rebuild, None
                    await self._end(step, f"rebuilt by {by}", record=False)
                    step = step.model_copy(update={"started_by": by})
                    watching = None
                    break
                left = watching.expires_at - workflow.now().timestamp()
                if left <= 0:
                    return await self._end(step, "its time was up")
                if rounds >= _PREVIEW_ROUNDS or workflow.info().is_continue_as_new_suggested():
                    workflow.continue_as_new(params.model_copy(update={
                        "watching": watching, "started_by": step.started_by}))
                with contextlib.suppress(TimeoutError):
                    await workflow.wait_condition(
                        lambda: self._stop is not None or self._rebuild is not None,
                        timeout=timedelta(seconds=max(1.0, min(float(params.watch_seconds),
                                                               left))))
                if (self._stop is not None or self._rebuild is not None
                        or workflow.now().timestamp() >= watching.expires_at):
                    continue
                rounds += 1
                try:
                    seen = await workflow.execute_activity(
                        preview_watch, step, start_to_close_timeout=timedelta(minutes=2),
                        heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=AGAIN)
                except ActivityError:
                    # one look that could not be taken is not a verdict; the next minute's is
                    workflow.logger.warning("preview %s %s: a look failed", params.project,
                                            params.unit)
                    continue
                if seen == "failed":
                    self._state = "failed"
                    return self._state
                if seen == "gone":
                    self._state = "ended"
                    return self._state

    async def _bring_up(self, step: PreviewStepInput, minutes: int) -> int:
        """materialise → plan → up: the unit's expiry once it is live, 0 when it is not (the step
        that stopped it recorded why)."""
        self._state = "starting"
        try:
            got = await workflow.execute_activity(
                preview_materialise, step, start_to_close_timeout=timedelta(minutes=minutes),
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=once(preview_materialise))
            if not got.ok or got.layout is None:
                self._state = "failed"
                return 0
            planned = await workflow.execute_activity(
                preview_plan, PreviewPlanInput(step=step, layout=got.layout),
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=once(preview_plan))
            if not planned.ok or planned.plan is None:
                self._state = "failed"
                return 0
            up = await workflow.execute_activity(
                preview_up, PreviewUpInput(step=step, plan=planned.plan),
                start_to_close_timeout=timedelta(minutes=minutes + 5),
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=once(preview_up))
        except ActivityError as exc:
            said = str(exc.cause or exc)
            cause = said.splitlines()[0][:160] if said else "the step died"
            await self._end(step, f"the start did not finish ({cause}) — the worker may have "
                                  f"restarted during the build")
            return 0
        if not up.ok:
            self._state = "failed"
            return 0
        return up.expires_at

    async def _end(self, step: PreviewStepInput, why: str, *, record: bool = True) -> str:
        """Logs, THEN down — the order is the point: a stack taken down first leaves nobody able
        to say why it failed. Each is attempted even when the other failed."""
        ending = step.model_copy(update={"why": why, "record": record})
        for fn, minutes in ((preview_logs, 5), (preview_down, 10)):
            try:
                await workflow.execute_activity(
                    fn, ending, start_to_close_timeout=timedelta(minutes=minutes),
                    heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=AGAIN)
            except ActivityError:
                workflow.logger.warning("preview %s %s: %s did not finish", step.project,
                                        step.unit, fn.__name__)
        self._state = "ended" if record else "starting"
        return self._state


@workflow.defn
class JobWorkflow:
    #: AFTER A PASS THAT PUSHED, OR MAY HAVE, THE MERGE IS A PERSON'S (`_a_pass_may_push`): how many
    #: passes began (the key of each one's marker), why the job merges nothing by itself any more
    #: (one of `WHY_A_PERSON_MERGES`; "" until then, and cleared by one thing alone, a new review
    #: that decides a correction of the factory's own), whether what is on the pull request has gone
    #: unread since, and whether the people were told. State, not commands, and
    #: DEFAULTS OF THE CLASS: a job built without its constructor reads as one no pass touched.
    _passes: int = 0
    _after_a_pass: str = ""
    _unread: bool = False
    _after_a_pass_said: bool = False
    #: THE RESULT A PASS THAT IS OUT BEGAN FROM (`_a_pass_may_push`): what the first review named —
    #: its tests, its criteria, its proofs, the document it also delivers — for a pass a restart
    #: cuts to be handed back, since the walk that then finds the pull request open knows none of
    #: that itself.
    _as_it_began: RunResult | None = None
    #: EVERY HEAD A PASS OF THIS CARD'S OWN HAS PUSHED AND SAID SO (`_the_pass_is_back`, #1303 F2):
    #: what the factory recorded itself of its own pushes, tier one of `only_the_factorys` — asked
    #: of nobody. Grows across the whole job; a pass that is out and never comes back adds none of
    #: its own, which is exactly the one it cannot answer for itself. MUTABLE, so it is reset in
    #: `__init__` and not declared here — a bare class-level default would be one list per
    #: import, not one per job (#1303 sixth reading).
    _telling_held: bool = False         # the opening telling waits for the pass that is due
    _found_open_tells: bool = False     # a pull request found open is told by its own road
    _waited_reading: bool = False       # the reading in hand is of a card that waited for main
    _pass_goes_back: bool = False       # …and the factory sends its pass: nobody is called yet
    #: WHAT PEOPLE GAVE (`_what_was_given_before`): whether the merge the forge took is a person's
    #: order, whether a pass began while it stood, and whether a pass is out and not back.
    _order_stands: bool = False
    _order_in_doubt: bool = False
    _a_pass_is_out: bool = False
    #: whether this job found its pull request already open, and so may hold no reading of it
    _found_open: bool = False
    #: how many re-reviews were asked for, refused ones too: the key of each one's marker
    _re_review_asks: int = 0
    #: A REQUIRED BUILD WHOSE RESULT EXPIRED WHEN THE BASE MOVED (`CiDecision.expired`): what the
    #: last look read, what each build asked for again was in place of, what the gate says of it,
    #: and the head a person was told about.
    _expired: str = ""
    _asked_again: tuple[str, ...] = ()
    _expired_said: str = ""
    _expired_told: str | None = None
    #: A card held by a red main line (`_it_waits_for_main`): whether this job waits for one at all,
    #: since when it does, when it was last run on that line, how often, how often that broke in a
    #: row, and whether the forge's checks are still of the line as it was, and refused to be asked.
    _main_is_waited_for: bool | None = None
    _main_since: datetime | None = None
    _main_asked: datetime | None = None
    _main_runs = _main_broke = _checks_refused = _old_reds = 0
    #: what the forge said of the pull request's own checks at the last long look (`read_ci_checks`)
    _forge_said: str = ""
    _a_long_wait_was_told: bool = False
    #: the card waited for the main line and may come back to a person's merge it was not told of
    _waited_to_land: bool = False
    #: the card has waited for the main line at least once: its merge is asked the ordinary way
    _it_waited: bool = False
    #: a pass was made since the last wait for the main line began (`_main_comes_in`)
    _a_pass_since_the_wait: bool = False
    #: merges the forge took and did not land, in a row (`_after_the_forges_refusals`)
    _unlanded: int = 0
    #: refusals in a row of the merge the machine asks for, and the forge's last words on it
    _ordinary_refusals: int = 0
    _checks_are_old = _both_changed = False
    #: whether this job asks at a person's gate too, and the looks there that read one expired
    _gate_asks: bool = False
    _gate_looks: int = 0
    #: A PROJECT THAT TAKES THE COMMIT THAT WAS READ (`RunResult.read_commit`): what the reason
    #: above names, and the requests that merged nothing since the merge was decided.
    _why_detail: str = ""
    _refusals: int = 0
    _refused_commit: str = ""
    #: the result whose pull request the job is watching, while it is (`the_change_as_read`)
    _watched: RunResult | None = None
    #: THE TECH LEAD'S HAND ON THE PULL REQUEST (`a_hand_is_on_the_change`): the commit it took,
    #: whether the watch let it push (`open`) and whether it is over (`off`)
    _hand: dict | None = None
    #: how many merges the Tech Lead asked for by itself: the key of each one's marker
    _lead_merges: int = 0
    #: who set the card aside at its merge gate (`set_aside_at_the_gate`), and what the Tech Lead
    #: asks whoever decides there, until somebody answers (`ask_at_the_gate`)
    _aside: str = ""
    _asks_here: str = ""
    #: THE STOP THE TECH LEAD'S SESSION HAS BEFORE ANY PERSON (`_the_lead_hears_first`), and the
    #: merge it has (`_the_lead_has_the_merge`); what it left of the last one, for the person who is
    #: told after it; whether whoever asked for the card is still to hear that its merge is theirs;
    #: and whether this job tells the session first at all (`_the_lead_is_first`)
    _first: dict | None = None
    _at_merge: dict | None = None
    _lead_left: dict = MappingProxyType({})  # type: ignore[assignment]
    _merge_owed: bool = False
    #: what a new review left to a person, and how the gate says it (`_the_gate_says_what_is_left`)
    _left: tuple[list[LeftToAPerson], str] | None = None
    #: whether a person answered at the merge gate, which is theirs from there on
    _it_is_theirs: bool = False
    _lead_first: bool = False
    #: WHERE THE JOB'S PLACE IN ITS PROJECT'S LANE STANDS (ADR-0065), since when, how many times it
    #: was asked for again, and whether the wait for it may be skipped. State, never a command, so a
    #: job already waiting when this was installed answers it as a new one does.
    _place: str = HELD
    _place_since: str = ""
    _places_asked: int = 0
    _place_turn: dict | None = None
    #: WHEN THE JOB LAST WENT BACK TO WORK after a wait ("" while it never waited), and whether an
    #: approved release is running (`working`). State, never a command, as the place above: a job
    #: in flight when this was installed says both on its replay.
    _working_since: str = ""
    _releasing: bool = False
    #: A STOP NOBODY ANSWERED: how many waits ran out (the key of each one's marker), whether the
    #: job ends on one now, whether it reads its own time at the merge, and whether it was told
    _waits_over: int = 0
    _unanswered: bool = False
    _reads_its_time: bool = False
    _time_looks: int = 0
    _told_its_end: bool = False
    #: A CHANGE THE FACTORY CORRECTED (`_a_new_review_decides`): the commit it was first read at,
    #: which every later difference is measured from; whether its merge is a person's whatever a new
    #: review says, for good; and who is still to hear it, if that review leaves it to them.
    _first_read: str = ""
    _no_review_decides: bool = False
    _owed: tuple[str, ...] = ()
    #: WHAT A PERSON DID AT THE GATE THAT KEEPS THE MERGE THEIRS WHATEVER A NEW REVIEW SAYS
    #: (`_what_they_did_at_the_gate`): anything but a change they asked for and the factory made.
    #: How many changes were asked for there (the key of each one's marker), and whether one of
    #: them is read as a correction of the factory's is.
    _a_person_holds_it: bool = False
    #: what the last reading of this job was decided with (`RunResult.decided_with`); None: no
    #: reading since the run, whose result says it
    _read_with: str | None = None
    #: …what a merge was already decided again with: once each, whatever came of it
    _decided_again_with: tuple[str, ...] = ()
    _decided_again_looks: int = 0
    _changes_asked: int = 0
    _an_asked_change_decides: bool = False
    #: A CHANGE ASKED FOR THERE IS NOT MADE: from the asking until its pass comes back having made
    #: it (`_an_asked_pass_came_back`). They still wait for it, so no review decides meanwhile.
    _asked_and_not_made: bool = False
    #: whether such a review already gave the merge back to the factory: from then on a reading
    #: somebody asks for, which looks at less, merges nothing
    _was_corrected: bool = False
    #: how many passes there had been when the pull request was last read (-1: the walk made one)
    _passes_read: int = 0
    #: whether a pass that leaves something unmet is followed by a second one
    _lead_tries_twice: bool = False

    def __init__(self) -> None:
        self._approval: dict | None = None
        self._approval_seal = ""
        #: Why the last answer to a human gate was NOT acted on — "" when it was, or none came. The
        #: panel told the person their answer was delivered; this is how it learns otherwise.
        self._gate_refused = ""
        #: Seals already acted on. A seal travels in the signal, so anybody who can read this
        #: history can copy a fresh one; spent once, it cannot be spent again.
        self._seals_used: set[str] = set()
        #: #1303, F2/sixth reading note: a bare class-level mutable default here is ONE LIST PER
        #: IMPORT, not one per job — harmless under the sandbox (one import per run), real under
        #: an unsandboxed runner or a laptop test session, where every job would mutate the SAME
        #: list in place. Reset here, explicitly, like every other mutable field in this method.
        self._pushed_heads: list[str] = []
        self._awaiting_approval = False
        #: OF THE VERDICT THAT STANDS (`_remember_verdict`): the commit it read, the heads the
        #: factory left on the branch since ("" for one the forge could not name), and what the
        #: card was told, once, of a person's push after it (`_a_person_pushed`)
        self._verdict_of = ""
        #: the last commit the factory's own checks ran on ("": not known), whichever pass ran them
        self._checks_ran_on = ""
        #: the commit the last review THAT JUDGED SOMETHING read ("": it cannot be named), or None
        #: while none has: one that paused or did not complete leaves it as it was
        self._last_judged: str | None = None
        self._left_since: list[str] = []
        self._outside = ""
        #: that push while the card is not told of it (its tracker was down), and the tries left
        self._untold: tuple[str, int] = ("", 0)
        #: when such a push was last looked for (`_LOOKED_FOR_EVERY`)
        self._looked_for_a_push: datetime | None = None
        # Single-line strict (ADR-0010): when the floor is HELD on a non-progressing job — an
        # impediment (spec/cost/validation/review/e2e/merge/CI/auth/crash) or a rate-limit pause —
        # `_paused` carries the reason for the panel, and `_action` is the operator's decision.
        self._paused: dict | None = None
        #: the job waited at least once since its launch (#694). State, never a command.
        self._waited = False
        self._action: str | None = None  # "resume" | "skip"
        self._choice: str | None = None  # the DecisionRequest option key the operator picked
        # Set when the operator SKIPS from a park inside the merge loop — the outer impediment
        # check must then complete directly instead of parking the same give-up a second time.
        self._skipped = False
        #: how many times this job has already been remedied for each cause (ADR-0020). Per JOB,
        #: because a budget that resets on every park is not a budget — it is a loop that pauses.
        self._remedied: dict[str, int] = {}
        #: The commit the forge took when the Tech Lead's own merge was asked (`""`: none was):
        #: plain state read at the merge watch, behind its own marker (`_a_person_merged_it`).
        self._lead_took_merge: str = ""
        # Set while the job is in the durable merge watch — the PR exists and the job is
        # waiting for it to land. The panel reads this so "waiting for YOUR merge" (human
        # path) is never invisible again (#69 sat 7.5h showing "starting…"). Display-only:
        # no signal acts on it, so adding it is replay-safe for in-flight workflows.
        self._merge_wait: dict | None = None
        # G (5158013): WHO GAVE A read-commit MERGE, kept across every later look of the watch —
        # which rebuilds `_merge_wait` whole on each one — so a person's Merge is read as theirs
        # while the checks still run, never read back as the merge policy's own generic wording.
        # Display-only, the same as `_merge_wait` above: replay-safe for jobs already in flight.
        self._merged_by: str = ""
        #: the merge in `_merged_note` was made by hand, outside the job (`_a_person_merged_it`)
        self._merged_by_hand: bool = False
        # THE HUMAN'S ANSWER TO THE MERGE GATE (#68, C-32) — {answer, instruction, by}.
        #
        # Until this existed the gate could not be answered AT ALL. `_paused` is never set during
        # the merge watch, so `awaiting_action` returns None; `view.act_job` queries it before
        # signalling and refuses; the action layer maps that to CONFLICT. The panel, Slack and
        # `beeverforge act` were all structurally unable to reach a human-gated PR — and the human
        # path
        # cannot self-heal out either, because the one branch that merges a clean PR is gated on
        # `result.auto_merge`, which was False exactly when a human is the gate. So a green,
        # reviewed, human-gated PR had precisely two exits: somebody clicking merge on github.com,
        # or fourteen days elapsing. That is the "In review nobody is asked" the card is named for.
        # Since #180 a person's merge the forge ACCEPTED sets `auto_merge` (see the gate's
        # answer below), so that pull request, once the forge reads it clean, has the self-heal
        # as a third exit; one the forge still holds as blocked never reaches it. On a pull
        # request that is ALREADY clean that is the very next poll — the answered gate returns to
        # the loop's head without resting — so for a person's merge the admin override is often
        # the usual path rather than a late fallback, racing the forge's own `--auto`. Nothing is
        # ridden through either way; what differs is the trace: the timeline and the audit log
        # show `force_merge_pr`'s admin merge, not an auto-merge, and that is expected.
        self._gate: dict | None = None
        # THE PULL REQUEST THE FORGE REFUSED TO MERGE — the live result the merge watch was
        # holding when a person's answer was turned down, kept so a resume can re-enter the watch
        # WITH IT rather than with the park (ADR-0049 slice 3d). The park is a hold: no branch, no
        # `auto_merge`, none of the manifest facts the post-merge tail reads. Re-entering with a
        # rebuilt one would land the merge and then lose what to watch, promote and settle.
        #
        # Replay-safe for the reason `_merge_wait` states below: it is workflow state, not a
        # command, so a worker replaying this job's history rebuilds it by running the same code.
        self._refused_merge: RunResult | None = None
        # THE PASS A WORKING TREE HELD, kept so a resume runs it again (#623). A person's adjust or
        # re-review found the card's branch checked out in another working tree, and the job
        # parked; the resume must run the SAME pass, whose `prepare` asks again. It is state and
        # not a re-sent answer because a gate's seal is single-use (`_gate_sealed`): the person's
        # answer put back into `_gate` would be refused as already acted on. Set only under the
        # marker `a-tree-in-the-way-holds-the-pass`, so a history from before it never has one,
        # and consuming it needs no marker of its own.
        self._held_pass: dict | None = None
        # WORDS GIVEN AT A STOP THE RUN LEFT ON AN OPEN PULL REQUEST (#1279), as `(pr_url,
        # judged, unjudged)`: handed to the watch once the run has found that pull request open
        self._words: tuple[str, dict | None, dict | None] | None = None
        # WHAT A STEP DONE AGAIN TAKES UP (#1125, `_take_up_what_was_in_hand`). The answer the watch
        # is acting on, with the passes counted before it: a worker that goes away in the middle of
        # what a person asked for must not take the asking with it. The bounds of the watch (until
        # when, and the repairs, pauses, rebases and conflict passes spent) as its last look found
        # them: with an install a day, a watch that started them again would never reach one. And
        # how many steps were done again, which tells a launcher the second of one pass from the
        # first.
        self._in_hand: tuple[dict, int, int] | None = None
        self._bounds: tuple[datetime, int, int, int, int] | None = None
        self._bounds_kept: tuple[datetime, int, int, int, int] | None = None
        self._done_again = 0
        #: A MERGE SOMEBODY ORDERED AND THE FORGE DID NOT ANSWER: ordered again when the job tries
        #: again by itself, never by a person's later `resume`
        self._ordered: dict | None = None
        #: THE TRIES OF A SERVICE THAT DID NOT ANSWER (`_the_next_try`): since when, how many, the
        #: seconds waited between them and when the last one began; and whether they are over
        self._tries: dict | None = None
        #: why the job stopped, while the last wait was ended by the clock and no person
        self._passed_by_itself = ""
        self._given_up = False
        self._service_stops = 0
        #: since when a run that costs a pass is run again by itself, on its own shorter bound
        self._paid_since: datetime | None = None
        #: WHO ACTS ON WHAT THE REVIEW FOUND UNMET, while the Tech Lead's pass runs and after it
        #: (`_the_tech_leads_pass`): what `awaiting_merge` publishes as `acting`
        self._lead: dict | None = None
        self._lead_passes = self._lead_looks = 0
        #: which rule decides what goes back to a builder: read once, where the gate first opens
        self._passes_by_the_platforms_rule: bool | None = None
        self._a_person_answered = False
        #: the latest reading of the pull request's head, when one was read after the run
        self._as_read: RunResult | None = None
        # How many `adjust` passes this job has already spent. Per JOB, like `_remedied`: every
        # pass is a paid agent run holding the single-slot floor, so an uncapped adjust is a
        # human-driven infinite loop with the 14-day deadline as its only backstop.
        self._adjust_passes = 0
        #: THE SAME PASSES, COUNTED APART (`_a_pass_is_counted`): the ones a person asked for, which
        #: `adjusts_left` and every refusal read, and the factory's own (the Tech Lead's for an
        #: unmet criterion, the conflict's). `_adjust_passes` stays the whole count: the attempt
        #: number of a pass, unique for a change. A job begun before the split counts as it did:
        #: every pass against the person's (`_apart` False)
        self._person_passes = self._factory_passes = 0
        #: passes a product admin granted beyond the project's number (`grant_pass`), and what
        #: became of each grant sent, by its seal: "" granted, else why not (`pass_grant`)
        self._granted = 0
        self._grant_answers: dict[str, str] = {}
        #: grants taken whose record on the card is still being written
        self._grants_unwritten = 0
        self._apart = False
        #: the review threads a pass answered whose reply or resolve is still to be made (#1273)
        self._threads_left: list[ThreadAnswer] = []
        #: THE PASSES ASKED THROUGH THE GATE'S ADJUST ACT (a person's, the Tech Lead's), each with
        #: who asked and what it changed or put back: the description lists them beside the
        #: machine's own (`result.agent_passes`), which never held them
        self._asked_passes: list[PassAccount] = []
        #: what people asked for, in their words, by the passes that changed the pull request: every
        #: reading after them is told (`ReviewPassInput.asked`). Not the Tech Lead's own passes
        self._people_asked: list[str] = []
        # How many times a person has asked for the pull request to be READ again (#181). Bounded
        # for the same reason and not the same one: a re-review writes nothing, so it cannot loop
        # the work — but it is a paid model pass holding the single-slot floor, and a button that
        # can be pressed for ever is a bill with no ceiling.
        self._review_passes = 0
        # WHY THE LAST RE-REVIEW READ NOTHING (K8): said in the gate's note until the next answer,
        # whatever the watch rebuilds on its rounds. State, not a command.
        self._re_review_said = ""
        # HOW MANY NEW HEADS THE PLATFORM HAS READ AT A PERSON'S GATE (`_a_new_head_is_read`): the
        # key of each read's marker. State, not a command.
        self._head_reads = 0
        #: every conflict pass this job launched, past the bound of one watch: its number names the
        #: box's run, and a number used twice would be answered by the run before it
        self._conflict_runs = 0
        #: whether the machine merged the pull request a conflict pass lost its worker on (#1125)
        self._merged_by_the_machine = False
        # THE READ OF A NEW HEAD THAT LOST ITS WORKER (#1125): `(result, pr_url, why, gates, named)`
        # while `review_pr` is out, cleared when it answers or fails for any other reason. Kept so
        # the worker that replaces it reads the same head instead of reporting it unread.
        self._head_read_pending: tuple[RunResult, str, str, tuple, tuple] | None = None
        #: whether the card was built again from the current base already (#1303), and whether the
        #: next run is that build
        self._started_over, self._starts_over = False, False
        #: whether the run in hand is a conflict question's "try again" on an auto project (#1303):
        #: its conflict passes are asked to merge by the machine again, while no first decision
        #: stands to merge on, so only a reading of the head admits it
        self._retrying_the_conflict_auto = False
        #: the job's place in its repository's line to merge, and the line (#1324); how many times
        #: it asked; whether the turn is its own, whether others wait for it, whether the change
        #: was put on the current base and its merge asked for in this turn, and whether that
        #: merge was left armed to land on its own
        self._turn: Turn | None = None
        self._turn_line, self._turn_pr = "", ""
        self._turns = self._turn_pauses = 0
        self._my_turn = self._turn_wanted = self._merged_in_turn = self._armed_in_turn = False
        # The job's params (project/issue), stored so _wait_operator can tell the project's
        # tech-lead coordinator which ticket parked on a decision.
        self._params: JobParams | None = None
        # WHAT THE FACTORY'S OWN REVIEW AND GATES CONCLUDED about the attempt in hand (#121).
        #
        # It lived only in the RunResult, which is readable exactly once the workflow has FINISHED
        # — and the moment somebody most needs it is the one state where it never has: parked at
        # the merge gate, pull request open, a person deciding whether to land it. Asked "pode
        # fazer o merge", the tech-lead answered that the PR was "esperando revisão humana" while
        # this platform's own reviewer had already read the whole diff and scored it.
        #
        # DISPLAY-ONLY AND REPLAY-SAFE, for the reason `_merge_wait` states one field up: no
        # signal acts on it and a query issues no command, so an in-flight job simply repopulates
        # it as the worker replays the code that fills it.
        self._verdict: dict | None = None
        # WHERE A PERSON IS SENT to confirm this change, once the promotion has read the client's
        # manifest in the box (#122). Display-only and replay-safe, like `_merge_wait`.
        self._look: dict | None = None
        # "NOT YET" AT THE LAST GATE (#448 slice 4) — {instruction, by, seal}, the requester's
        # answer that sends a MERGED change back for another pass as a new change of the card.
        # `_hears_not_yet` is whether THIS run's gate can act on one (`workflow.patched` at the
        # gate, so a run parked there before the code existed stays deaf, and says so), and
        # `_release_wait` is what the gate publishes about it (`release_wait`): the budget,
        # and what is left of it. Workflow state, not commands — replay rebuilds them.
        self._not_yet: dict | None = None
        self._hears_not_yet = False
        self._release_wait: dict | None = None
        # THE PULL REQUEST THIS JOB'S WORK IS IN, as the last result that named one said (#766):
        # what the next pass reads before it runs again, so a pull request a person merged or
        # closed while the job waited ends the job instead of being worked on. State, not a
        # command — replay rebuilds it from the results it records.
        self._job_pr = ""
        #: …and the one the watch looks at, for a job that stopped on a fault of the watch itself
        self._watched_pr = ""
        # THE DOCUMENTS THE CARD DELIVERS INTO THE PRODUCT'S CONTEXT REPOSITORY (T7), as the last
        # run handed them back — filed once the review passed (a card of documents only) or once
        # the pull request merged (a card of code and a document). Kept until filed: a filing that
        # failed parks the job with them here, and a resume files them again (`_unfiled`: the
        # result to come back to), never running the builder. State, not commands.
        self._documents: list[DeliveredDocument] = []
        self._delivers = ""
        self._unfiled: RunResult | None = None
        # WHETHER THE PULL REQUEST ENDED, ASKED ON ITS OWN (`_watch_the_ending`): the one read that
        # waits for no other, and that every wait of this job hears — the merge watch's naps and
        # reads, a question inside it, a park. `_ending_of` is the pull request asked about,
        # `_pr_end` its ending once seen (and "" again once acted on, so it has one effect), and
        # `_unverified` why its state could not be read, "" while it can.
        self._ending_of = ""
        self._pr_end = ""
        self._unverified = ""
        self._ending_acted_on = False
        self._watches_endings = False
        self._ending_looks = 0
        self._ending_task: asyncio.Task | None = None
        self._ask_again_at: datetime | None = None
        # THE LAST RUN'S RESULT THAT NAMED THE PULL REQUEST: what follows its merge (the promotion,
        # the watched deploy, the review) when the merge is made while the job holds something else
        self._carried: RunResult | None = None
        # WHAT THE CARD IS TOLD about a merge this job did not make: who made it, and that nothing
        # is run on it again. Beside the normal path's own note, never instead of it.
        self._merged_note = ""
        self._merged_by = ""
        self._merged_by_hand = False
        #: the person who asked at the job's own gate for the merge that is under way
        self._asked_at_the_gate = ""
        #: …and whether it names the commit the last review read (False: another one, or none)
        self._named_as_read = False
        self._described: tuple = ()      # what the pull request's description was last made to say
        # THE REVIEW THAT STANDS, when it is newer than the run's (None: the result's is it), and
        # the tests as a reading last looked for them: what a refresh of the description says.
        # None: a pass replaced the head and nothing has looked since (`_tests_as_last_looked`)
        self._latest_review: ReviewResult | None = None
        self._latest_named = 0          # refreshes that found a review newer than the run's
        self._tests_last_read: dict | None = {}
        # SINCE WHEN THE MERGE WATCH LOOKS OFTEN (`_it_moves_soon`): when it began, or when
        # something last made the pull request move. `_moves` counts those, and `_landing_itself`
        # is whether the machine's own order of this head already counted.
        self._quick_from: datetime | None = None
        self._moves = 0
        self._landing_itself = False
        #: the stop the job is parked on, and the turns the card has spent: what its next job is
        #: handed when this one ends with no answer
        self._stopped: RunResult | None = None
        self._spent_turns = 0
        #: the causes this job already ran again for, once each (`_one_more_run`), and the stops it
        #: asked that of
        self._tried_once: set[str] = set()
        self._once_looks = 0
        #: the passes that brought the moved base in, the looks that asked for one, and what the
        #: last one left, for the person who is asked after it
        self._conflict_passes = self._conflict_looks = 0
        self._conflict_left = ""
        #: the passes on a conflict that were made: one that could not be is tried, and is none
        self._conflict_made = 0
        # THE FACTORY MOVED THE PULL REQUEST'S HEAD ITSELF (update_pr_branch, a CI repair or an
        # adjust push): `result.merge_head` names a commit the branch no longer has, so the head
        # of the next clean read replaces it. State, not a command, and False on every history
        # recorded before it.
        self._the_factory_moved_the_head = False
        # THE NAMED CHECK SAID THIS RESULT IS HELD BY WHAT NO CHECK SETTLES (#1200): the watch
        # stops handing its polls the word that it may settle, for the rest of the job. A person
        # merges it, as they would have; nothing is merged for want of asking again.
        self._no_check_settles = False

    @workflow.signal
    async def advise_decision(self, advice: dict) -> None:
        """The tech-lead coordinator's humanized take on the decision this job is parked on —
        attach it so every channel shows the senior engineer's briefing beside the raw options.
        Ignored if the job isn't currently parked on a decision (a stale/replayed signal)."""
        if self._paused and self._paused.get("decision"):
            self._paused["decision"]["advice"] = advice

    @workflow.signal
    async def act_on_impediment(self, action: str, choice: str = "") -> None:
        """The operator's (or a bot's — same API) action on a job the floor is holding: 'resume'
        (re-run the fixed ticket / retry now) or 'skip' (set the card aside, for its owner).
        `choice` is the DecisionRequest option key picked when the park carried options (a planner
        blocker etc.) — round-tripped into the resumed run so the agent proceeds with that choice
        instead of re-asking. Only honored while actually parked — a premature or replayed signal
        is dropped (M6), so it can never auto-fire the instant a park begins.

        A JOB THAT WAITS FOR ITS TURN HEARS A SKIP ALONE (ADR-0065): it was answered already."""
        if self._paused is None:
            if action == "skip" and self._place_turn and self._place_turn["may_skip"]:
                self._action = action
            return
        if action in ("resume", "skip"):
            self._choice = choice or None
            self._action = action

    @workflow.signal
    async def human_merge_gate(self, answer: str, instruction: str = "", by: str = "",
                               seal: str = "", head: str = "") -> None:
        """The human's answer to a PR waiting on them (#68): 'merge' | 'adjust' | 'discard' |
        'review' (#181) | 'address' (#330, an adjust pass on the pull request's own comments).

        `adjust` carries FREE TEXT — the product owner's decision. It is deliberately NOT a
        `DecisionRequest` option key: a key is matched against a fixed list at both consumption
        sites and anything unmatched is silently dropped, so free text would ARRIVE intact and
        then vanish. That is the answer-shape failure this codebase has a name for; a signal
        parameter can say what an option key cannot.

        DROPPED WHEN THERE IS NO GATE OPEN, exactly as `act_on_impediment` drops a premature or
        replayed signal — so a stale answer replayed from history can never fire the instant a
        gate opens, and an answer to a PR that already merged does nothing rather than something
        surprising.

        `seal` is the panel's proof that it authenticated `by` and sent exactly this answer
        (`gate_seal`). It is checked where the answer is CONSUMED, in an activity, not here: a
        signal handler cannot read a key without making replay depend on it.

        ONE PARK HEARS `adjust` WITHOUT A GATE OPEN (#746): the merge watch's question about a
        pull request that went to people, which says so with `hears_adjust`. Only `adjust` is
        stored there; its `_decide_merge` wakes for it and the loop runs the one pass the gate
        runs. AND ONE HEARS `merge` (#574): the park on a pull request whose last gates were red,
        which says so with `hears_merge` and names them. Every other answer with no gate open is
        still dropped."""
        if self._hears(answer):
            # `head`, when the answerer checked a commit: the merge is of THAT commit (a default,
            # so an answer recorded before it existed replays without one)
            self._gate = {"answer": answer, "instruction": instruction, "by": by, "seal": seal,
                          **({"head": head} if head else {})}

    @workflow.signal
    async def a_hand_is_on_the_change(self, was: str) -> None:
        """THE TECH LEAD'S SESSION IS ABOUT TO PUSH TO THE PULL REQUEST with its own hands, from the
        commit `was`. SAID BEFORE IT PUSHES, as a pass is: the job that holds the card stops merging
        first, and then answers `the_hand_may_push`.

        NOT SEALED, because it approves nothing: it only takes the machine's merge away, and what
        came of it is read from the forge (`_the_leads_hand_is_on_it`), never from a signal."""
        self._hand = {"was": was}

    @workflow.signal
    async def the_hand_is_off(self, was: str, tried: bool = True) -> None:
        """…and it is over. With nothing `tried` and the watch not yet stopped for it, it is as if
        it had never been said."""
        hand = self._hand
        if hand is None or hand["was"] != was:
            return
        if tried or hand.get("open"):
            hand["off"], hand["tried"] = True, tried
        else:
            self._hand = None

    @workflow.query
    def the_hand_may_push(self, was: str) -> bool:
        """Whether the hand that took `was` may push now: the watch stopped for it, or the job is
        parked, where nothing merges and the watch meets the hand before anything else."""
        hand = self._hand or {}
        return hand.get("was") == was and (bool(hand.get("open")) or self._paused is not None)

    @workflow.signal
    async def set_aside_at_the_gate(self, by: str) -> None:
        """THE TECH LEAD SETS THE CARD ASIDE while its merge waits for a person, so that the lane is
        free: `skip`, for a job that is at a gate and not parked. IT IS NO ANSWER TO THE GATE: the
        pull request stays open as it is, and the next job on the card goes back to its merge.
        Dropped where no person is waited for."""
        if self._merge_wait is not None and not self._merge_wait.get("auto"):
            self._aside = by

    @workflow.signal
    async def ask_at_the_gate(self, question: str) -> None:
        """What the Tech Lead asks whoever decides this merge, and what it found, shown beside the
        gate until somebody answers. Words alone, as `advise_decision`: it moves nothing. The person
        it asked was told by it, and is not told a second time that the merge waits for them."""
        self._asks_here = question
        if self._at_merge is not None and not self._at_merge["told"]:
            self._at_merge["told"] = LEAD_ASKED

    @workflow.signal
    async def the_lead_says(self, word: str, about: str = "", said: str = "") -> None:
        """A word of the Tech Lead's session on the stop `about` (the moment it began): it looks at
        it, it answered, its turn ended with no answer, or it gives it up, `said` being what it
        found and tried. NOT SEALED: it decides nothing and moves nothing, it only says when a
        person is to be told."""
        for stop in (self._first, self._at_merge):
            if stop is None or stop["since"] != about:
                continue
            stop["moved"] += 1
            if word == LOOKING:
                stop["looking"], stop["times"] = workflow.now(), stop["times"] + 1
            elif word == LOOKED:
                stop["looking"], stop["heard"] = None, workflow.now()
            elif word == SILENT:
                stop["looking"] = None
            elif word == GIVES_UP:
                stop["over"] = said or "-"

    def _the_lead_waits(self) -> bool:
        """Whether the Tech Lead's session waits for the next step of the watch, which every nap of
        it ends for."""
        stop = self._at_merge
        return (self._hand is not None or bool(self._aside) or (
            stop is not None and stop["over"] is not None
            and stop["told"] in ("", LEAD_ASKED)))

    @workflow.signal
    async def grant_pass(self, reason: str, by: str = "", seal: str = "") -> None:
        """ONE MORE PASS FOR THIS CARD, past the project's number, from a person who administers
        the product (`view.grant_pass`). Without it, a card whose passes are spent could only be
        merged as it is or discarded, and the number its job was started with could not be changed.

        THE JOB THAT TAKES IT RECORDS IT (`card_pass_granted`), so a grant is on the card whatever
        the person who asked got to hear.

        ONLY AT THE MERGE GATE WITH NONE LEFT, and never past the ceiling of `adjust_passes`: the
        seam asks the same before it sends, and this is what holds when two were sent at once.
        `seal` is checked as every answer of a gate is (`_gate_sealed`).

        PATCHED although only a grant reaches here: a signal the engine already holds must not
        make a history recorded without this handler issue a command it never recorded."""
        if self._merge_wait is None or self._params is None:
            self._grant_answers[seal] = NOT_AT_THE_GATE
            return
        if not workflow.patched(_A_PASS_IS_GRANTED_AT_THE_GATE):
            return
        if not await self._gate_sealed(GRANT_PASS, [reason, by], seal):
            self._grant_answers[seal] = SEAL_REFUSED
            return
        params = self._params
        why = why_no_grant(self.awaiting_merge(), turn=bool(self._place_turn))
        self._grant_answers[seal] = why
        if why:
            return
        spent = adjusts_spent_note(self._passes_allowed(params), self._factory_passes,
                                   granted=self._granted)
        self._granted += 1
        # SAID AT ONCE: the next look at the checks rebuilds this, up to a quarter of an hour on
        note = str(self._merge_wait.get("note") or "").replace(spent, "").strip(" —")
        self._merge_wait = {**self._merge_wait, **self._what_the_gate_says_of_passes(params),
                            "note": " — ".join(filter(None, [
                                note, f"{by} granted one more pass"]))}
        await self._record_the_grant(params, by=by, reason=reason)

    async def _record_the_grant(self, params: JobParams, *, by: str, reason: str) -> None:
        """`pass_granted` on the card. Counted until it is written, so that nothing that takes the
        card off its gate runs first (`_the_grants_are_written`). One that cannot be written is
        logged, and never breaks the job: the pass was given."""
        self._grants_unwritten += 1
        try:
            why = await workflow.execute_activity(
                card_pass_granted,
                PassGrantedInput(project=params.project, issue=params.issue, by=by, reason=reason),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except ActivityError as exc:
            why = describe(exc)
        finally:
            self._grants_unwritten -= 1
        if why:
            workflow.logger.error("BEEVERFORGE_PASS_GRANTED_UNRECORDED project=%s card=#%s by=%s "
                                  "(%s)", params.project, params.issue, by, why)

    async def _the_grants_are_written(self) -> None:
        """Wait for every grant taken to be on the card, before the card leaves its merge gate or
        the job ends. No command of its own: a job that took none does not wait."""
        if self._grants_unwritten:
            await workflow.wait_condition(lambda: not self._grants_unwritten)

    async def _the_grants_are_written_as_it_ends(self) -> None:
        """The same wait for a job ending cancelled or failed, made AFTER its clean-up, its journal
        line and its claim: none of them depends on the record. Shielded, and a cancellation that
        reaches it is dropped, so that the job still ends with what ended it."""
        if self._grants_unwritten:
            with contextlib.suppress(asyncio.CancelledError):
                await asyncio.shield(self._the_grants_are_written())

    @workflow.query
    def pass_grant(self, seal: str) -> str | None:
        """What became of the grant sealed `seal`: "" granted, why not otherwise, None while the
        job has not said. Asked by the seam, so nothing is recorded for a grant not taken."""
        return self._grant_answers.get(seal)

    def _hears(self, answer: str) -> bool:
        """Whether `human_merge_gate` stores this answer: any of the gate's while the gate is
        open, and only `adjust` (#746) or `merge` (#574) at a park that says it hears it."""
        if self._merge_wait is not None:
            return answer in ("merge", "adjust", "address", "discard", "review")
        return (answer in ("adjust", "merge")
                and (self._paused or {}).get(f"hears_{answer}") is True)

    @workflow.query
    def awaiting_action(self) -> dict | None:
        """What the floor is currently held on — {kind: 'impediment'|'rate_limit', state, note}
        — or None if the job is progressing normally. The panel reads this to show the ⏸ reason
        and the Resume/Skip controls where the 'Scan TO-DO' button lives.

        FROM THE SECOND CHANGE OF A CARD ON, `change` says which one this park is on (#448 slice 4),
        because the branch a reader must look at is `job_branch(issue, change=change)` and the
        first change's name is the wrong code. The first change publishes what it always did.
        `branch_prefix` is said beside it by a job whose branch is not the product's own (#742)."""
        return self._with_change(self._as_verified(
            {**self._paused, **self._as_the_leads(self._first)} if self._paused and self._first
            else self._paused or self._place_turn))

    @workflow.query
    def place(self) -> dict:
        """Whether this job holds a place in its project's lane (ADR-0065): `{place, since}`, the
        place `held` while it works, `waiting` while it waits for a person and holds none, `asked`
        once the person answered and it waits for one. What every door counts a lane by
        (`runtime/lane_places.py`). Asked by name."""
        return {"place": self._place, "since": self._place_since}

    @workflow.query
    def working(self) -> dict:
        """`{since, releasing}`: when the job last went back to work after a wait - for a person, a
        pause or its merge - and whether an approved release is running. `since` is "" while it
        never waited. WHAT THE STUCK HOURS ARE COUNTED FROM: counted from the run's start, a job
        answered the next morning was called stuck the moment it went on. Asked by name."""
        return {"since": self._working_since, "releasing": self._releasing}

    def _goes_back_to_work(self) -> None:
        """A WAIT IS OVER, so the stuck hours start again. A field, not a command."""
        self._working_since = workflow.now().isoformat()

    # ── the Tech Lead's session hears of a stop before any person ────────────────────────────────

    def _the_lead_is_first(self) -> bool:
        """Whether this job tells the Tech Lead's session of its stops before any person."""
        if self._params is not None and self._params.lead_is_a_session and not self._lead_first:
            self._lead_first = workflow.patched(_THE_LEAD_HEARS_FIRST)
        return self._lead_first

    @staticmethod
    def _a_stop_of_the_leads(**more) -> dict:
        """One stop as the job keeps it while the session has it: since when, when it was last
        answered about, whether a turn is on it now, and what it gave up with."""
        now = workflow.now()
        return {"since": now.isoformat(), "heard": now, "looking": None, "times": 0, "over": None,
                "moved": 0, **more}

    @staticmethod
    def _its_time_left(stop: dict) -> timedelta:
        """How long the session has left to say a word of `stop`: an hour from its last answer, or
        from when the turn that is on it began."""
        return (stop["looking"] or stop["heard"]) + NO_ANSWER - workflow.now()

    def _as_the_leads(self, stop: dict) -> dict:
        """What a wait publishes while the session has it. A QUERY READS THIS: no command."""
        until = (stop["looking"] or stop["heard"]) + NO_ANSWER
        return {"lead": LEAD_HAS_IT, "lead_since": stop["since"], "acting": {
            "who": "tech_lead", "doing": "looking", "since": stop["since"], "next_at": "",
            "until": until.isoformat(), "tries": stop["times"]}}

    async def _the_lead_is_woken(self, said: str, why: str) -> None:
        """THE SESSION LOOKS AT IT NOW, not at the next round, and the card says who has it.
        Best-effort both: the round looks every few minutes, and the hour runs whatever is said."""
        try:
            await workflow.execute_activity(
                wake_tech_lead, self._params.project, start_to_close_timeout=_A_LOOK_ENDS_WITHIN,
                retry_policy=once(wake_tech_lead))
        except ActivityError as exc:
            workflow.logger.warning("#%s: the Tech Lead was not woken at once (%s)",
                                    self._params.issue, describe(exc))
        await self._say_who_acts(said, why=why)

    async def _the_lead_settles(self, they_did: Callable[[], bool]) -> bool:
        """WAIT FOR THE SESSION, or for anybody who answers before it: whether the park was
        answered. False when it gives the stop up, and when an hour passed without a word of it."""
        stop = self._first
        while stop["over"] is None:
            left, moved = self._its_time_left(stop), stop["moved"]
            if left <= timedelta(0):
                return False
            with contextlib.suppress(TimeoutError):
                await workflow.wait_condition(
                    lambda moved=moved: they_did() or stop["moved"] != moved, timeout=left)
            if they_did():
                return True
        return False

    async def _the_lead_hears_first(self, parked: RunResult,
                                    hears: Mapping[str, object] = _HEARS_NOTHING
                                    ) -> tuple[str, str | None, bool] | None:
        """A STOP IS THE SESSION'S BEFORE IT IS ANY PERSON'S: nobody is told, no diagnosis is
        asked, and the session is woken at once. What the park came to, as `_wait_operator` says
        it; None when a person is to be told now (`_lead_left`: whether it gave the stop up, with
        what it tried, or never answered), and on every other project."""
        self._lead_left = {}
        if not self._the_lead_is_first():
            return None
        came = await self._wait_operator("impediment", parked, _UNTIL_ANSWERED, "skip",
                                         hears=hears, first=True)
        stop, self._first = self._first, None
        if came[0] != _A_PERSONS:
            return came
        self._lead_left = ({"lead": LEAD_GAVE_UP, "lead_tried": stop["over"]}
                           if stop["over"] is not None else {"lead": LEAD_UNHEARD})
        return None

    def _with_what_it_tried(self, note: str) -> str:
        """`note` with what the session found and tried, for the person who hears after it; as it is
        when no session had the stop."""
        tried = self._lead_left.get("lead_tried")
        if not self._lead_left:
            return note
        return f"{note}\n\n" + tl_voice.say(
            tl_voice.NARRATION, "lead.tried" if tried else "lead.silent", self._params.language,
            tried=tried or "")

    def _the_merge_is_the_peoples(self) -> bool:
        """Whether what holds the merge is the project's own rule for its people, which no Tech Lead
        lifts, or a person answered at this gate already and it is theirs since: they are told at
        once, as they always were."""
        return self._it_is_theirs or holds.a_persons(
            (self.verdict() or {}).get("held_by"), (self._verdict or {}).get("held_by"),
            self._watched.held_by if self._watched else None)

    def _what_is_decided(self) -> tuple[int, int]:
        """Which merge is being decided: another pass, or another reading, makes it another."""
        return self._passes, self._review_passes

    def _who_has_the_merge(self) -> str:
        """Who has a merge that is not made by itself (`vocabulary.LEAD_HAS_IT` and the others).
        Until its checks have ended it is nobody's to decide, and nobody is asked. A QUERY READS
        THIS."""
        stop = self._at_merge
        if stop is not None and stop["of"] == self._what_is_decided():
            return stop["told"] or (LEAD_THEIRS if self._it_is_theirs else LEAD_HAS_IT)
        return LEAD_THEIRS if self._the_merge_is_the_peoples() else LEAD_HAS_IT

    def _the_merge_as_the_leads(self) -> dict:
        """`_who_has_the_merge` as the wait publishes it, with since when and what was tried."""
        stop, who = self._at_merge, self._who_has_the_merge()
        if stop is None or stop["of"] != self._what_is_decided():
            return {"lead": who}
        if who == LEAD_HAS_IT:
            return self._as_the_leads(stop)
        return {"lead": who, "lead_since": stop["since"],
                **({"lead_tried": stop["over"]} if stop["over"] is not None else {})}

    async def _the_lead_has_the_merge(self, params: JobParams, result: RunResult, pr_url: str,
                                      ci: str, nap: timedelta) -> timedelta:
        """A MERGE THAT IS NOT MADE BY ITSELF IS THE SESSION'S FIRST, unless what holds it is the
        people's own rule: one look of the watch. The session is woken once its checks have ended,
        once for each head and each reading of it; the person is told when it gives the merge up,
        or when an hour passed without a word of it. Answers how long the watch may rest."""
        if not self._the_lead_is_first():
            return nap
        stop = self._at_merge
        if self._it_is_theirs:
            await self._they_hear_of_the_merge(params, result)
            return nap
        if stop is None or stop["of"] != self._what_is_decided():
            if self._the_merge_is_the_peoples():
                await self._they_hear_of_the_merge(params, result)
                return nap
            if self._its_checks_still_run(ci):
                return nap
            self._at_merge = stop = self._a_stop_of_the_leads(
                of=self._what_is_decided(), told="")
            held = holds.said((self.verdict() or {}).get("held_by"), params.language)
            await self._the_lead_is_woken(
                "lead.has-the-merge" if held else "lead.has-the-merge.unnamed", held)
        if stop["told"] not in ("", LEAD_ASKED) or (stop["told"] and stop["over"] is None):
            return nap
        left = self._its_time_left(stop)
        if stop["over"] is None and left > timedelta(0):
            return min(nap, left)
        stop["told"] = LEAD_GAVE_UP if stop["over"] is not None else LEAD_UNHEARD
        self._merge_owed = True
        said = "lead.leaves-the-merge" if stop["over"] is not None else "lead.silent-at-the-merge"
        await self._say_who_acts(said, why=stop["over"] or pr_url)
        await self._coord_say(tl_voice.say(
            tl_voice.NARRATION, "lead.the-merge-is-yours", params.language, issue=params.issue,
            pr=pr_url), "needs_action")
        if self._left and self._re_review_said == self._left[1]:    # …and the gate says it too
            self._the_gate_says_what_is_left(params, self._left[0])
        await self._they_hear_of_the_merge(params, result)
        return nap

    async def _they_hear_of_the_merge(self, params: JobParams, result: RunResult) -> None:
        """Whoever asked for the card is told that its merge is theirs, when that was held back for
        the session to look first."""
        owed, self._merge_owed = self._merge_owed, False
        if owed:
            await self._tell_the_requester(params, result, ask_reviewers=True)

    def _gives_its_place_up(self) -> None:
        """THE JOB WAITS FOR A PERSON, SO THE NEXT CARD MAY START. A field, not a command."""
        if self._place == HELD:
            self._place, self._place_since = WAITING, workflow.now().isoformat()

    async def _takes_its_place(self, params: JobParams, *, may_skip: bool = True) -> str:
        """BEFORE THE JOB WORKS AGAIN it takes a place in the lane, the next one free when none is:
        "" when it has one, else what came first while it waited — `ended` (its pull request was
        merged or closed), `skip` (a person set the card aside), or `over` (the job's own time).

        THE WAIT IS THE ENGINE'S: the ask fails while there is no place and is made again each
        minute, so hours of waiting are three events of the history (`_UNTIL_THE_ANSWER_CHANGES`).
        PATCHED by the ask: a job that went back to work before this replays it without one."""
        if self._place == HELD:
            return ""
        self._places_asked += 1
        if not workflow.patched(f"{_A_PLACE_IS_ASKED_FOR}-{self._places_asked}"):
            self._place, self._place_since = HELD, ""
            self._goes_back_to_work()
            return ""
        now = workflow.now()
        self._place, self._place_since = ASKED, now.isoformat()
        note = tl_voice.say(tl_voice.NARRATION, "turn.waits", params.language)
        self._place_turn = {"kind": ITS_TURN, "state": ITS_TURN, "note": note, "wakes_at": None,
                      "at_deadline": None, "parked_at": now.isoformat(), "decision": None,
                      "may_skip": may_skip, "working": True,
                      "acting": {"who": "factory", "doing": ITS_TURN, "since": now.isoformat(),
                                 "next_at": "", "until": "", "tries": 0}}
        self._action = None
        ask = workflow.start_activity(
            take_a_place,
            PlaceInput(project=params.project, issue=params.issue, since=self._place_since),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_UNTIL_THE_ANSWER_CHANGES)
        own, over = self._its_own_end(), False
        try:
            await workflow.wait_condition(
                lambda: ask.done() or bool(self._pr_end) or self._action is not None,
                timeout=None if own is None else max(own - workflow.now(), _A_MOMENT))
        except TimeoutError:
            over = True
        finally:
            self._place_turn = None
        if ask.done():
            self._place, self._place_since = HELD, ""
            self._goes_back_to_work()
            try:
                ask.result()
            except ActivityError as exc:      # it could not be asked: the job is not left standing
                workflow.logger.warning("#%s goes back to work with no place counted for it (%s)",
                                        params.issue, describe(exc))
            return ""
        ask.cancel()
        with contextlib.suppress(ActivityError, asyncio.CancelledError):
            await ask
        self._place, self._place_since = WAITING, workflow.now().isoformat()
        return "over" if over else "ended" if self._pr_end else "skip"

    async def _its_turn(self, params: JobParams,
                        result: RunResult) -> tuple[bool, RunResult | None]:
        """`_takes_its_place` for a pass on an open pull request: whether the pass may begin, and
        the job's ending when a person set the card aside meanwhile. `(False, None)` is a pull
        request that ended while the job waited, which the watch's next look acts on."""
        came = await self._takes_its_place(params)
        if came == "over":
            self._unanswered, self._stopped = True, RunResult(
                ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
                note="the next pass on its pull request found no place in the time a job may live",
                stop=_a_stop(params, stops.NO_PLACE_IN_TIME, pull_request=result.pr_url))
            return False, self._stopped
        if came != "skip":
            return not came, None
        self._skipped = True
        return False, await self._skip(
            params, result, "set aside while it waited for a place in the lane", by_a_person=True)

    def _as_verified(self, wait: dict | None) -> dict | None:
        """A wait on a pull request, saying so while its forge cannot be read: the last state this
        job knew is then not a state it may claim."""
        if not wait or not self._unverified:
            return wait
        said = pr_unverified_note(self._unverified)
        return {**wait, "unverified": self._unverified,
                "note": f"{wait.get('note') or ''} — {said}".removeprefix(" — ")}

    def _with_change(self, payload: dict | None) -> dict | None:
        change = self._params.change if self._params else 0
        if payload and self._params and self._params.branch_prefix:
            payload = {**payload, "branch_prefix": self._params.branch_prefix}
        return {**payload, "change": change} if payload and change else payload

    @workflow.query
    def awaiting_merge(self) -> dict | None:
        """While the job is parked in the merge watch: {pr_url, auto}. auto=False means the
        merge is a HUMAN's call (review requested / suppression handed over) — the panel must
        show 'PR ready — waiting for YOUR merge' with the link, never a silent 'starting…'."""
        if self._merge_wait and self._place_turn:
            # ANSWERED, and what was asked for waits for a place: no other answer is taken meanwhile
            return self._with_change({**self._merge_wait, "working": True,
                                      "note": self._place_turn["note"],
                                      "cannot_hear": TURN_IS_WAITED})
        # A REFUSED ANSWER IS SAID ON THE GATE ITSELF: the panel draws `note` beside the buttons,
        # so the person who pressed Merge reads why nothing happened, where they pressed it.
        if self._merge_wait and self._gate_refused:
            return self._with_change(
                {**self._merge_wait, "refused": self._gate_refused,
                 "note": f"your last answer was not acted on — {self._gate_refused}"})
        wait = ({**self._merge_wait, "acting": dict(self._lead)}
                if self._merge_wait and self._lead else self._merge_wait)
        if wait and self._lead_first and not wait.get("auto") and not wait.get("working"):
            its_own = self._who_has_the_merge() == LEAD_HAS_IT
            wait = {**((self._merge_wait or {}) if its_own else wait),
                    **self._the_merge_as_the_leads()}
        if wait and self._asks_here:
            wait = {**wait, "asked": self._asks_here,
                    "note": f"{wait.get('note') or ''} — {self._asks_here}".removeprefix(" — ")}
        return self._with_change(self._as_verified(wait))

    @workflow.query
    def gate_refused(self) -> str:
        """Why the last answer to this job's human gate was not acted on, or "" (`gate_seal`)."""
        return self._gate_refused

    @workflow.query
    def where_to_look(self) -> dict | None:
        """The stage a person is asked to confirm and the address they open — or None (#122).

        `{"stage": "qa", "url": "https://qa.example.com", "verified": True}`, with `url` EMPTY
        when the project declares a stage worth confirming and no address for it, and `verified`
        `None` when the promotion's result did not say.

        WHY A QUERY, AND WHY THE WORKER CANNOT JUST LOOK IT UP: the address is declared in the
        client's `.beeverforge/project.yaml`, which exists in the BOX that ran the promotion and
        nowhere near the worker. It travels back on the RunResult; this exposes it while the job
        is still parked at the production gate, which is exactly when somebody is being asked.

        Replay-safe for the reason `verdict` states one field down: a query issues no command."""
        return self._look

    @workflow.query
    def verdict(self) -> dict | None:
        """What THIS platform's own review and gates concluded about the attempt in hand — or
        None before there is an attempt to report on (#121).

        `{decision, score, summary, findings: [{severity, description, file, line?}], gates: [{name,
        passed, advisory}], suppressions: [kinds]}`.

        WHY A QUERY AND NOT THE RESULT. The RunResult carries all of this and is readable only
        after the workflow closes. A job sitting at the merge gate has not closed — that is what
        the gate IS — so on the one screen where somebody is deciding whether to land a pull
        request, the factory's own reading of that pull request was structurally unavailable. The
        tech-lead then told the pilot it was "waiting for human review", which was a guess.

        ADDING THIS IS REPLAY-SAFE, and the distinction is worth stating because this file gets it
        wrong in the expensive direction elsewhere: a query handler issues no command, so it never
        enters history and cannot diverge one. `workflow.patched` guards a new COMMAND — an
        activity, a timer, a signal out — and three of them in this file carry that gate for good
        reason. A query is the other kind of change entirely.

        `held_by` is what holds the merge, as the policy named it on this reading; with nothing
        named, or nothing read since, a pass is what holds it (`_a_pass_may_push`).
        """
        if self._verdict and self._hand is not None and not self._unread:
            # A HAND THE WATCH HAS NOT MET YET (the job is parked): what it read is going already
            return {**self._verdict, "stale": self._because(self._params, MENDED_BY_HAND)}
        if not (self._verdict and self._after_a_pass) or (
                self._verdict.get("held_by") and not self._unread):
            return self._verdict
        return {**self._verdict, "held_by": MergeHold(
            kind=AFTER_A_PASS, what=[self._after_a_pass, self._why_detail]).model_dump()}

    @workflow.query
    def the_change_as_read(self) -> dict | None:
        """WHAT THIS JOB KNOWS OF THE CHANGE IT WATCHES, as its last reading left it, for a Tech
        Lead's session that asks the merge policy before it merges (`runtime/merge_asked.py`):
        what the policy reads, the commit that was read, whether something was pushed since, and
        whether a pass ever was. None when no pull request is watched."""
        if self._watched is None:
            return None
        stands = self._as_it_was_last_read(self._watched)
        return {"result": stands.what_the_policy_reads(), "read_at": stands.read_at,
                "unread": self._unread, "after_a_pass": bool(self._after_a_pass)}

    def _the_checks_ran(self, result: RunResult) -> None:
        """Keep the commit `result`'s own checks ran on. One that ran none keeps what was known; a
        pass that pushed and ran them on a commit it could not name leaves it not known, because
        the commit before it is then the wrong answer."""
        if result.validated_head or (result.code_changed is True and result.validations):
            self._checks_ran_on = result.validated_head

    def _reviewed_again(self, result: RunResult) -> bool:
        """A repair pass came back with its own reading of what it pushed — publish it (#155).

        THE STALE MARKER IS THE FALLBACK, NOT THE ANSWER. #153 taught the verdict to declare itself
        out of date, which stopped the platform asserting something it could not support and left
        the person at the merge gate with no reading at all — and no way to ask for one, since
        nothing re-runs the reviewer on demand. A pass that rewrites a reviewed diff now reviews
        what it wrote, because it has the checkout in hand and nobody else does.

        Returns whether a verdict was published, so the caller knows whether to mark the old one
        stale instead. A pass that could not review (`review_mode: off`, a deployment with no
        reviewer) falls back to the honest marker rather than to silence.
        """
        # …the gates it ran, whether or not it read anything: every pass comes back through here
        self._the_checks_ran(result)
        if getattr(result, "review", None) is None:
            return False
        self._latest_review = result.review
        self._remember_verdict(result)
        # THE GATES DID NOT COME WITH IT, AND SILENCE WOULD BE THE OLD MISTAKE. A repair pass runs
        # one agent and pushes; it does not re-run the sandbox gates, so the fresh verdict carries
        # `gates: []` — which renders as nothing, and "nothing" is how a reader concludes there
        # were none. The previous run's gates are not carried forward either: they judged the diff
        # this pass has just rewritten, which is the whole reason this method exists. A person's
        # adjust pass runs the gates since #448, and brings its own: those are the live check.
        if self._verdict is not None and not getattr(result, "validations", None):
            # NO SCORE WHERE NONE WAS GIVEN: a reading that judged nothing — paused, did not
            # complete, or could not be read — is not a score the gates would have changed (#818),
            # as `_scored_without_gates` says on the pull request and in the journal.
            said = "the forge's own CI is the live check"
            if not not_a_verdict(result.review):
                said += (", and this score was given without them: do not compare it "
                         "with one given with them")
            self._verdict = {**self._verdict, "gates_note": said}
        return True

    def _the_reviewed_code_is_gone(self, why: str) -> None:
        """The diff the reviewer read has been rewritten since (#153).

        MEASURED ON THE PILOT. The review rejected #101 at 16:45 for one high finding: the ticket's
        deliverable was not reachable from stored data. Two repair passes then rewrote the pull
        request — the second adding exactly the migration that finding asked for — and at 18:09 the
        tech-lead, asked whether to merge, quoted the 16:45 verdict back and recommended DISCARDING
        the work that had fixed it. Every word it said was in the store; none of it was still true.

        A verdict belongs to the code it read. This platform's rule everywhere else is that an
        answer it can no longer support becomes UNREAD rather than stays confident, and a review is
        not exempt: nothing here re-runs the reviewer, so the honest move is to stop asserting.

        A FIELD, not a command — replay-safe for the reason `verdict` states two methods up.
        """
        if self._verdict:
            self._verdict = {**self._verdict, "stale": why}

    def _a_pass_may_push(self, result: RunResult, why: str) -> tuple | None:
        """BEFORE A PASS ON AN OPEN PULL REQUEST: FROM HERE THE JOB ARMS, COMPLETES AND MERGES
        NOTHING BY ITSELF ON THIS CARD, until a new review decides what the pass left
        (`_a_new_review_decides`). Returns what stood before, for `_the_pass_is_back`.

        An agent is about to write after the last review. `result.auto_merge` was set when the
        first decision armed the merge and nothing ever cleared it: a repair pushed a new head, the
        flag still said "the forge is landing it", and the watch's self-heal merged whatever the
        branch held once it read clean, with nobody having read it. The pass withdraws the forge's
        own arming before it pushes (`JobRunner._publish`); this is the same fact in the job.

        SET BEFORE THE PASS, NOT AFTER IT: a pass that dies, or whose worker restarts, may have
        pushed and never comes back to say so. PATCHED, keyed by the pass: a job whose pass began
        before this replays with its flag as it was (None).

        AND WHETHER A NEW REVIEW MAY DECIDE WHAT IT LEAVES (`_a_new_review_decides`) is settled here
        for good: never in a job one of whose passes began before that rule, nor where no commit is
        known to measure the correction from."""
        self._passes += 1
        if not workflow.patched(f"{A_PASS_ARMS_NOTHING}-{self._passes}"):
            self._no_review_decides = True
            return None
        self._first_read = self._first_read or result.read_commit or ""
        self._no_review_decides = self._no_review_decides or not (
            self._first_read and workflow.patched(f"{A_NEW_REVIEW_DECIDES}-{self._passes}"))
        before = (self._after_a_pass, self._unread, result.auto_merge)
        self._a_pass_is_out, self._as_it_began = True, result
        self._asks_here = ""        # it was asked of what a pass may now replace
        self._order_in_doubt = self._order_stands and bool(result.auto_merge)
        self._after_a_pass, self._unread, result.auto_merge = self._after_a_pass or why, True, False
        return before

    def _a_new_review_decides(self) -> bool:
        """WHETHER THE NEXT READING OF THIS CHANGE DECIDES ITS MERGE: the factory itself wrote to a
        change that had been reviewed (`_the_factory_wrote_it`: a push by somebody else is not) on
        a project that takes the commit that was read, and nothing a person did at its gate keeps
        the merge theirs (`_what_they_did_at_the_gate`).

        WHY ONLY THERE. The job completes the commit that reading names, and the forge refuses any
        other. A merge armed on the forge takes the branch, whatever is pushed to it afterwards, so
        where the merge takes the branch the merge after a pass stays a person's."""
        return (self._the_factory_wrote_it() and not self._no_review_decides
                and not self._a_person_holds_it and not self._asked_and_not_made)

    def _the_factory_wrote_it(self) -> bool:
        """Whether what wrote to the change after its review is the factory's own work: one of its
        corrections (`THE_FACTORYS_CORRECTIONS`), or a change somebody asked it for at the merge
        under the rule that such a change is read whole (`_an_asked_change_decides`)."""
        return self._after_a_pass in THE_FACTORYS_CORRECTIONS or (
            self._after_a_pass == A_CHANGE_ASKED_FOR and self._an_asked_change_decides)

    def _what_they_did_at_the_gate(self, gate: dict) -> None:
        """WHETHER AN ANSWER OF THE GATE KEEPS THE MERGE A PERSON'S WHATEVER A NEW REVIEW SAYS
        (`_a_person_holds_it`). A Merge, a review they asked for, a discard, a pass on the comments
        of the pull request: they are deciding it, and it is theirs for good. A CHANGE THEY ASK FOR
        IN WORDS IS NOT: the factory makes it, so the new review of what it leaves is told those
        words, reads all of it again and decides, as after a correction of the factory's own
        (ADR-0003, amended 2026-12-28). The Tech Lead's session asking is the same.

        It waited for a person whenever anybody had asked for anything: a change whose checks
        passed and whose new review approved it stood at its merge for days, with the cards behind
        it, for a click that added nothing to what the review had read.

        PATCHED by the change asked for: one asked before the rule keeps the merge theirs, as its
        people were told, and so does every later one of that job."""
        if gate.get("answer") in _ASKS_IN_WORDS:
            self._changes_asked += 1
            self._asked_and_not_made = True     # until its pass comes back having made it
            if workflow.patched(f"{AN_ASKED_CHANGE_IS_READ_WHOLE}-{self._changes_asked}"):
                self._an_asked_change_decides = True
                return
        self._a_person_holds_it = True

    def _an_asked_pass_came_back(self, made: bool, *, with_comments: bool) -> None:
        """WHETHER THE CHANGE SOMEBODY ASKED FOR AT THE MERGE WAS MADE. It is not from the moment
        it is asked (`_what_they_did_at_the_gate`), so a pass that never came back, one a working
        tree held, and one that found the project's passes spent leave it so without a word here.
        One that changed nothing, pushed nothing or cannot say leaves them waiting too: the review
        of a correction the factory makes afterwards reads a change that still lacks what they
        asked, and decides nothing. The next change they ask for, once made, is what the factory
        acts on, and its review decides again.

        A PASS THAT WAS ALSO HANDED COMMENTS LEFT ON THE PULL REQUEST KEEPS THE MERGE A PERSON'S,
        for good, as the answer that takes its words from them does (`address`). A pass asked for
        in words carries the threads still open on the pull request beside those words
        (`review/threads.beside`). They are whoever's wrote them, a bot's included, and the review
        that would decide is told the words alone: it cannot say whether a comment was answered or
        was where an edit came from. What came back says whether it was handed any: one answer for
        each thread it was given (`RunResult.threads`), and none where nothing was pushed.

        SAID BEFORE `_the_pass_is_back`, which asks whether a new review decides in order to know
        whether anybody is told before that review has read."""
        self._asked_and_not_made = not made
        if with_comments:
            self._a_person_holds_it = True

    async def _what_was_given_before(self) -> list[str]:
        """WHAT PEOPLE GAVE TO THE HEAD A PASS MAY HAVE REPLACED, taken back: `order`, a Merge the
        forge had taken and not landed; `answer`, one that reached the job while the pass ran (the
        panel asks the gate and then signals, so a click can pass the one and arrive after the
        other, and it used to be acted on once the pass had pushed). A yes is to what was there
        when it was given. THE TELLING IS ONCE FOR EACH OF THESE, not once a card: a Merge given
        after the card was told, and taken back by the next repair, was said to nobody.

        ITS SEAL IS CHECKED ALL THE SAME, before it is set aside: a copied or unsealed answer is
        refused, and says so, as at the gate (`_gate_sealed`), and one that was good is spent, or a
        copy of it would still be acted on at the head the pass left.

        A pass that measured "nothing changed" never comes here: what was given stands. PATCHED by
        the pass, and asked only when there is something to take back."""
        given = ["order"] if self._order_in_doubt else []
        if given:
            self._asked_at_the_gate = ""   # a later merge is not the one they asked for
        self._order_in_doubt = False
        if not (given or self._gate is not None) or not workflow.patched(
                f"{WHAT_WAS_GIVEN_IS_TAKEN_BACK}-{self._passes}"):
            return []
        while self._gate is not None:
            gate, self._gate = self._gate, None
            if await self._the_answer_is_sealed(gate) and "answer" not in given:
                given.append("answer")
        if given:
            self._after_a_pass_said = False
        return given

    async def _the_answer_is_sealed(self, gate: dict) -> bool:
        """Whether an answer of the merge gate carries the panel's seal over exactly its fields."""
        return await self._gate_sealed(
            "human_merge_gate", [gate.get("answer") or "", gate.get("instruction") or "",
                                 gate.get("by") or ""], gate.get("seal") or "")

    def _main_comes_in(self) -> bool:
        """THE FIRST PASS AFTER A WAIT FOR A RED MAIN LINE begins by taking today's main into the
        branch, so that its gates, the new reading and the forge's build judge the same thing: a
        pull request that is reopened is measured from where it left the base, which is the red
        line it waited for. Every other pass stays as it was."""
        return (self._it_waited and not self._a_pass_since_the_wait
                and workflow.patched(_A_PASS_AFTER_A_WAIT_TAKES_MAIN_IN))

    async def _the_pass_is_back(self, params: JobParams, result: RunResult, pr_url: str,
                                passed: RunResult, before: tuple | None, why: str) -> None:
        """ONLY A MEASURED "NOTHING CHANGED" PUTS BACK WHAT STOOD BEFORE THE PASS. Anything else
        (it pushed, it was stopped half way, it could not say, it was a second attempt) is a pass
        that may have pushed: the merge is a person's, and they are told, once a card and once for
        each order it took back (`_what_was_given_before`)."""
        self._a_pass_since_the_wait = True
        if passed.code_changed is not False:
            self._tests_last_read = None    # what was found of them was found at another head
        if (passed.pass_began_at and result.read_commit
                and passed.pass_began_at != result.read_commit
                and workflow.patched(_A_PASS_SAYS_WHERE_IT_BEGAN)):
            # SOMEBODY PUSHED between the last reading and a pass of the factory's: the pass
            # repaired their commit, and no review of the factory's decides it
            self._no_review_decides = True
        if before is None:
            return
        self._a_pass_is_out = False
        if passed.code_changed is False:
            self._after_a_pass, self._unread, result.auto_merge = before
            self._order_in_doubt = False
            self._passes_read += 1      # it wrote nothing
            return
        self._both_changed = self._checks_are_old = False       # a new head has checks of its own
        if passed.code_changed and workflow.patched(_A_PUSHED_HEAD_IS_RECORDED):
            # #1303, F2, TIER ONE: EVERY HEAD THIS PASS ITSELF SAYS IT PUSHED (`PassAccount.head`,
            # one entry a commit the box made, nested mends included) — measured, not guessed:
            # `code_changed` is True only once a diff was taken against what the pass had in
            # hand, never on a bare word.
            self._pushed_heads.extend(p.head for p in passed.agent_passes if p.head)
        # A CARD THAT WAITED FOR THE MAIN LINE WAS TOLD THE FACTORY WOULD GO ON BY ITSELF: it is
        # told as one that was landing is, once, that the merge is a person's from here
        was_landing, self._waited_to_land = bool(before[2]) or self._waited_to_land, False
        given = await self._what_was_given_before()
        self._no_review_decides = self._no_review_decides or bool(given)
        # A CARD THAT WAS ALREADY A PERSON'S, AND WHOSE NEW HEAD IS READ NEXT, hears it in that
        # reading's own comment (`_the_reading_is_in`): one comment, as before
        read_next = (bool(params.review) and passed.code_changed is True
                     and passed.state == JobState.PR_OPEN)
        if read_next and self._a_new_review_decides():
            # A NEW REVIEW READS IT AND DECIDES, so nobody is asked anything before it has
            # AND WHO ASKED FOR THE CARD hears it then, once, whether or not the factory was landing
            # it: they were told "ready for you" at the opening, and the change moved under them
            hears = was_landing or workflow.patched("a-corrected-change-at-a-persons-merge-is-told")
            self._owed = self._owed or (("notice", "requester") if hears else ())
            return
        if was_landing or given or not read_next:
            was_landing = was_landing or "requester" in self._owed      # …before an earlier one
            await self._the_merge_is_a_persons(params, result, pr_url, requester=was_landing,
                                               why=why, taken_back=given)

    async def _the_leads_hand_is_on_it(self, params: JobParams, result: RunResult,
                                       pr_url: str) -> RunResult | None:
        """A PASS LIKE ANY OTHER, MADE BY THE TECH LEAD'S OWN HANDS (`techlead_tools.hand_in`): the
        job was told before the push, so from here it merges nothing by itself, the verdict in hand
        is of code that is going, the people are told once, and the new head is read.

        WHAT CAME OF IT IS MEASURED ON THE FORGE: at the commit it took, nothing was pushed and what
        stood stands again; at any other, it was read by nobody; with no answer, it may have been.
        A hand whose process died is waited for no longer than a push may take."""
        hand = self._hand or {}
        before = self._a_pass_may_push(result, MENDED_BY_HAND)
        why = self._because(params, MENDED_BY_HAND)
        self._the_reviewed_code_is_gone(why)
        self._merge_wait = {"pr_url": pr_url, "auto": False, "working": True,
                            "note": "the Tech Lead is mending this pull request by hand"}
        hand["open"] = True
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(
                lambda: self._hand is not hand or bool(hand.get("off")),
                timeout=_A_HAND_IS_OFF_WITHIN)
        now = await workflow.execute_activity(
            the_commit_it_is_at, MergeCheckInput(project=params.project, pr_url=pr_url),
            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        if self._hand is hand:
            self._hand = None
        came = RunResult(ticket_id=result.ticket_id, state=JobState.PR_OPEN, pr_url=pr_url,
                         code_changed=now != hand["was"] if now else None)
        if (came.code_changed is False and hand.get("tried") is not False
                and workflow.patched(A_LATE_PUSH_IS_LOOKED_FOR)):
            # THE SAME COMMIT, AFTER A HAND THAT TRIED, is "may have pushed", never "nothing was
            # pushed": a forge may show a push late. Only the hand's own "I pushed nothing" is.
            came.code_changed = None
        if came.code_changed is not False and (self._held_pass or {}).get("answer") == "merge":
            # A MERGE SOMEBODY ORDERED, kept because the forge did not answer: it was given to what
            # was there before, and is taken back as one the forge had taken is
            self._held_pass, self._order_in_doubt = None, True
        # NO CORRECTION OF THE FACTORY'S, though one was made before it (`_a_new_review_decides`)
        self._no_review_decides = self._no_review_decides or came.code_changed is not False
        await self._the_pass_is_back(params, result, pr_url, came, before, MENDED_BY_HAND)
        self._the_reviewed_code_is_still_here(came)
        if came.code_changed is not False:
            self._it_moves_soon()
            answered = await self._a_new_head_is_read(params, result, pr_url, why=why)
            if answered is not None:
                return answered
        self._the_gate_is_open_again(params, result, pr_url, "the pass is over")
        return None

    async def _the_lead_asks_to_merge(self, params: JobParams, result: RunResult, pr_url: str,
                                      head: str) -> RunResult | None:
        """THE TECH LEAD'S OWN MERGE IS NO PERSON'S ANSWER. A person's is an order, and lands what
        they were shown; this one lands only what the factory could have landed by itself: the
        commit an independent review read, with nothing pushed since, and which the project's policy
        leaves to nobody (`what_holds_the_merge`, the function its tool asked too: what the tool
        saw may have changed before this arrived). The forge is asked for THAT COMMIT
        (`complete_the_commit`): nothing is armed, and nothing is said to be landing.

        When it is not made the gate is the person's as it was, and the card says why."""
        stands = self._as_it_was_last_read(result)
        why = ""
        if not head or self._unread or stands.read_at != head:
            why = tl_voice.say(tl_voice.NARRATION, "merge.not-read", params.language,
                               commit=head[:10] or "?")
        elif (held := await workflow.execute_activity(
                what_holds_the_merge,
                MergeAskedInput(project=params.project,
                                result=RunResult.model_validate(stands.what_the_policy_reads()),
                                after_a_pass=bool(self._after_a_pass)),
                start_to_close_timeout=timedelta(minutes=5), retry_policy=_RETRY)) is not None:
            why = holds.said(held, params.language)
        else:
            await self._the_description_is_current(params, result, pr_url, review=stands.review)
            why = await workflow.execute_activity(
                complete_the_commit,
                MergeCheckInput(project=params.project, pr_url=pr_url, head=head),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            if not why:
                self._lead_took_merge = head
                self._merge_wait = {"pr_url": pr_url, "auto": False, "note": tl_voice.say(
                    tl_voice.NARRATION, "merge.taken", params.language, commit=head[:10])}
                self._it_moves_soon()
                await self._rest(_A_MERGE_LANDS_WITHIN, True)
                return None                 # the watch's next look says what it became
            if why == THE_HEAD_MOVED:
                why = tl_voice.say(tl_voice.NARRATION, "merge.moved", params.language,
                                   commit=head[:10])
        self._re_review_said = tl_voice.say(tl_voice.NARRATION, "job.tech-lead-did-not-merge",
                                            params.language, pr=pr_url, why=why)
        self._merge_wait = {**(self._merge_wait or {}), "auto": False,
                            "note": self._re_review_said}
        await self._say_the_re_review(params, pr_url, not_merged=why)
        return None

    async def _the_merge_is_a_persons(self, params: JobParams, result: RunResult, pr_url: str, *,
                                      on_the_card: bool = True, requester: bool = True,
                                      why: str = "", taken_back: list[str] | None = None) -> None:
        """THE PEOPLE ARE TOLD, ONCE A CARD AND ONCE FOR EACH ORDER TAKEN BACK
        (`_what_was_given_before`), by the roads a person's merge already has: the card (what
        pushed, that the factory will not merge it, what to do), the operators' notice and
        whoever asked for the card; the panel and the inbox read `auto` False as "this merge is
        yours". Never a silent wait: without this a card the machine was landing became a
        person's with nothing said anywhere. Each best-effort; the gate is a person's whatever
        they manage. Reached only past a pass's own marker."""
        if self._after_a_pass_said:
            return
        if not taken_back and self._the_lead_is_first() and not self._the_merge_is_the_peoples():
            self._merge_owed = True         # the session looks first (`_the_lead_has_the_merge`)
            return
        self._after_a_pass_said = True
        why, taken_back = why or self._after_a_pass, taken_back or []
        if on_the_card or taken_back:
            await self._say_the_re_review(params, pr_url, after_a_pass=why, taken_back=taken_back)
        await self._coord_say(self._the_operators_line(params, pr_url, why, bool(taken_back)),
                              "needs_action")
        if requester and workflow.patched("the-requester-hears-it-is-theirs"):
            held, self._telling_held = self._telling_held, False
            await self._tell_the_requester(params, result, ask_reviewers=held)

    @staticmethod
    def _the_operators_line(params: JobParams, pr_url: str, why: str, taken_back: bool) -> str:
        """That the merge of a card is a person's, for the operators' line on the panel, which is
        cut short: what to do, what no longer stands, and why, in that order."""
        said = [tl_voice.say(tl_voice.NARRATION, "job.after-a-pass.notice", params.language,
                             issue=params.issue, pr=pr_url)]
        if taken_back:
            said.append(tl_voice.say(tl_voice.NARRATION, "job.after-a-pass.notice.taken-back",
                                     params.language))
        said.append(tl_voice.say(tl_voice.NARRATION, f"job.after-a-pass.notice.because.{why}",
                                 params.language))
        return " ".join(said)

    @staticmethod
    def _because(params: JobParams, why: str, detail: str = "") -> str:
        """The words of one of `WHY_A_PERSON_MERGES` or `WHY_IT_WAS_NOT_MERGED`."""
        return tl_voice.say(tl_voice.NARRATION, f"job.after-a-pass.because.{why}", params.language,
                            detail=detail)

    def _the_reviewed_code_is_still_here(self, result: RunResult) -> None:
        """The pass ended and the pull request is byte-identical to the one the reviewer read
        (#179) — so the marker raised on the way in comes back down.

        MEASURED ON THE PILOT. An adjust pass on podbeam #107 came back having changed nothing
        (`compare` reported 0 files, behind by 0) and the gate answered `Review out of date`. The
        REJECTED verdict — whose one finding named the exact stale migration the person was
        standing there to decide about — was replaced by "the diff was rewritten after the
        reviewer read it", about a rewrite that rewrote nothing. `Review out of date` is the right
        answer to the diff moving under the reviewer; the test behind it asked whether a pass had
        RUN, which is a different question with the same shape.

        The marker still goes up BEFORE the pass and that stays deliberate (#155): a worker dying
        mid-pass must not leave a confident reading of code that may already be gone. This is the
        other half — the pass came back, and it can say what it did.

        ONLY A MEASURED `False` CLEARS IT. `None` is "git could not be asked", and an unknown
        keeps the marker, because the expensive direction is presenting a rejected verdict as
        current about code it never saw.

        A FIELD, not a command — replay-safe for the reason `verdict` states four methods up.
        """
        if self._unread:
            return  # an earlier pass's push is still unread: only a reading of it lowers the marker
        if self._verdict and result.code_changed is False:
            self._verdict = {k: v for k, v in self._verdict.items() if k != "stale"}
            if self._outside:   # …as a person left it, which is not as the review read it
                self._the_reviewed_code_is_gone(self._outside)

    def _remember_verdict(self, result: RunResult) -> None:
        """Keep the reviewer's reading and the gate results where a query can reach them.

        TRIMMED HERE, not by the reader. A query response crosses the wire on every panel refresh
        that asks for it, and a reviewer's `summary` plus a dozen findings is prose measured in
        kilobytes; the caller that wants all of it reads the closed job's result, which has always
        carried the whole thing.

        THE PROJECTION IS `verdict.of_result` since #414: the worker that applies the pull request
        the box handed back tells its requester the review's word from the same result, and two
        hand-listed copies of it would come to disagree. Pure — no command, replay-safe."""
        self._the_checks_ran(result)
        projected = of_result(result)
        if projected is None:
            return  # nothing was measured — say nothing rather than an empty verdict
        self._verdict = projected
        self._verdict_of, self._outside = _the_commit_it_read(result), ""
        if result.review is not None and not not_a_verdict(result.review):
            self._last_judged = self._verdict_of
        self._untold = ("", 0)
        left = result.validated_head or _the_head_a_pass_pushed(result)
        self._left_since = [left] if left else []
        if result.review is not None and result.pr_url and not self._verdict_of:
            workflow.logger.warning("which commit this review read is not known, so a push onto %s "
                                    "after it will not be noticed", result.pr_url)

    async def _flag_review_findings(self, params: JobParams, result: RunResult) -> None:
        """Something just merged. If the independent review REJECTED it or raised anything
        critical, say so to a person — and open a loop so it is followed up (ADR-0021).

        THE CASE THIS EXISTS FOR. #478 merged on 2026-07-27 with a review that rejected it: score
        38, a critical finding stating the entire deliverable rested on a decision nobody had made.
        Advisory review is deliberate (ADR-0014) and merging anyway is the design. Telling NOBODY
        is not — that finding reached no channel, no comment and no person, and the only reason it
        was ever seen is that somebody happened to read a workflow result by hand.

        The merge is never blocked here. Review stays advisory; what changes is that its worst
        output stops evaporating."""
        # VERSIONING: a new command on a path in-flight jobs already replay (see the note in
        # _coord_say). Without the gate, a replaying workflow would emit a say/activity its history
        # does not contain and diverge — TMPRL1100, which this codebase has hit before.
        if not workflow.patched("flag-review-findings"):
            return
        review = getattr(result, "review", None)
        if review is None:
            return
        critical = [f for f in (review.findings or [])
                    if str(getattr(f, "severity", "")).lower() == "critical"]
        if review.decision != "rejected" and not critical:
            return

        detail = critical[0].description if critical else (review.summary or "")
        what = tl_voice.say(
            tl_voice.NARRATION,
            "review.rejected" if review.decision == "rejected" else "review.critical",
            params.language)
        await self._coord_say(
            tl_voice.say(tl_voice.NARRATION, "review.flag", params.language,
                         issue=params.issue, what=what, score=review.score,
                         detail=detail[:400]),
            "review_finding")
        try:
            await workflow.execute_activity(
                open_review_loop,
                ReviewLoopInput(project=params.project, issue=params.issue,
                                decision=review.decision, score=review.score,
                                detail=detail[:400], pr_url=result.pr_url or ""),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_RETRY,
            )
        except Exception as exc:  # noqa: BLE001 — the person was already told; the loop is extra
            workflow.logger.warning(
                "#%s: could not record the review finding for follow-up (%s) — it was announced "
                "once and will not be chased", params.issue, exc)

    async def _coord_say(self, text: str, kind: str) -> None:
        """Have the project's coordinator NARRATE a relevant lifecycle moment (pickup / merge) —
        a panel toast now, a Slack/PO message later (same API). Best-effort, never blocks."""
        # VERSIONING: this narration was added while jobs were already in flight. An in-flight
        # workflow replaying its OLD history (no say command) must NOT emit one now, or it
        # diverges (nondeterminism). patched() returns False during that replay → skip; new
        # executions (and the live tail of an in-flight job, e.g. its own merge) get True → narrate.
        if not workflow.patched("coordinator-narration"):
            return
        if not self._params:
            return
        try:
            await workflow.execute_activity(
                notify_coordinator_say,
                CoordinatorSayInput(project=self._params.project, text=text, kind=kind),
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=once(notify_coordinator_say))
        except Exception:  # noqa: BLE001 — a job must not fail because a channel did
            # Logged rather than swallowed: this is how a park, a pickup or a merge goes unsaid,
            # and silence here is indistinguishable from nothing having happened.
            workflow.logger.warning("could not narrate %r for #%s", kind, self._params.issue)

    async def _gate_sealed(self, kind: str, fields: list[str], seal: str, *,
                           keep_on_a_lost_worker: bool = False) -> bool:
        """Whether a human gate's answer carries the panel's seal over exactly `fields`. Checked
        in an activity so the verdict is recorded; anything but an empty refusal — including the
        check itself failing — is NO, the direction an authorization check must fail in.

        A REFUSAL IS RECORDED where the panel reads it (`gate_refused`, and the merge gate's
        `note`): the likeliest cause is a panel and a worker holding different keys, and then
        every answer vanishes — which nobody must learn from a worker log.

        `keep_on_a_lost_worker` lets a worker that went away during the check carry the answer on
        to the one that replaces it (#1125): the check itself did not fail, and a job that goes on
        must not drop the person's words with it. Gated on `_A_JOB_GOES_ON`, so a history recorded
        before it replays the old drop."""
        if seal and seal in self._seals_used:
            refused = "this answer was already acted on once — answer the gate again from the panel"
        else:
            try:
                refused = await workflow.execute_activity(
                    verify_gate_seal, GateSealInput(kind=kind, fields=fields, seal=seal),
                    start_to_close_timeout=timedelta(minutes=1), retry_policy=AGAIN)
            except ActivityError as exc:
                if (keep_on_a_lost_worker and _the_job_lost_its_worker(exc)
                        and workflow.patched(_A_JOB_GOES_ON)):
                    raise
                refused = "the seal could not be checked"
        if refused:
            workflow.logger.warning("dropped an answer to %s: %s", kind, refused)
            self._gate_refused = refused
            return False
        self._seals_used.add(seal)
        self._gate_refused = ""
        return True

    @workflow.signal
    async def approve_prod(self, version: str, approver: str, comment: str = "",
                           seal: str = "") -> None:
        """The panel's authenticated prod approval (D-12), delivered as a signal. Only
        honored while the workflow is actually parked at the approval gate — a premature
        or replayed signal is dropped, so it can never bypass the human-in-the-loop or
        auto-fire the instant the gate is reached (M6).

        THE SIGNAL ALONE PROVES NOTHING: anybody who reaches the engine can send it. `seal` is
        the panel's proof that it checked `approver`'s password (`gate_seal`), verified before
        the release runs; an approval without a valid one is dropped and the gate stays open."""
        if not self._awaiting_approval:
            return
        self._approval = {"version": version, "approver": approver, "comment": comment}
        self._approval_seal = seal

    @workflow.query
    def awaiting_approval(self) -> bool:
        """Whether the workflow is parked at the prod-approval gate — the panel checks
        this before sending an approval, so a signal is never silently dropped (M6)."""
        return self._awaiting_approval

    @workflow.signal
    async def not_yet(self, instruction: str, by: str = "", seal: str = "") -> None:
        """THE OTHER ANSWER THE LAST GATE TAKES (#448 slice 4): the person who asked for the card
        tried the merged change before it reached anybody else and said what is still wrong. With
        a pass of the project's budget left, the job leaves the gate for a NEW change of the card
        (`_another_change`) instead of waiting out the window and holding.

        DROPPED WHEN THE GATE IS NOT OPEN, or cannot hear it, exactly as `approve_prod` drops a
        premature or replayed approval (M6). `seal` is the product role's proof that it checked who
        may send the card back (`gate_seal.NOT_YET`), verified where the answer is consumed, in an
        activity — a signal handler cannot read a key without making replay depend on it."""
        if not (self._awaiting_approval and self._hears_not_yet):
            return
        self._not_yet = {"instruction": instruction, "by": by, "seal": seal}

    @workflow.query
    def release_wait(self) -> dict | None:
        """While the job waits at the last gate: `{adjust_passes, adjusts_left, hears}` and, when
        the passes are spent or the last "not yet" was refused, a `note` saying what happens next
        (#448 slice 4). None anywhere else. `hears` False is a run that parked here before it
        could act on a "not yet" — the seam refuses one by name (`view.another_change`).

        NOT AN `awaiting_*` QUERY, because it is no gate of its own: `awaiting_approval` is the
        gate every reader asks (`view.HUMAN_GATES`), and this is what it publishes about a "not
        yet" while it waits."""
        if not self._awaiting_approval:
            return None
        wait = dict(self._release_wait or {"hears": False})
        if self._gate_refused and wait.get("hears"):
            wait["refused"] = self._gate_refused
        return wait

    async def _cleanup(self, params: JobParams, *, shield: bool) -> None:
        """Best-effort: stop any lingering Fargate task when the job ends abnormally,
        so nothing is left orphaned. Shielded from cancellation when the workflow itself
        is being cancelled, so the stop still runs."""
        # Asks whether the box is REMOTE, not whether it is one particular provider. A local box
        # dies with the process that owns it; a remote one keeps costing money until told to stop.
        if not params.traits().remote:
            return
        call = workflow.execute_activity(
            stop_job,
            RunJobInput(project=params.project, issue=params.issue, sandbox=params.sandbox),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_RETRY,
        )
        try:
            await (asyncio.shield(call) if shield else call)
        except Exception:  # noqa: BLE001 — never mask the original outcome
            # This one COSTS MONEY when it fails: a cleanup that did not run leaves a Fargate task
            # alive, billing, with nothing watching it. Best-effort is right; silent is not.
            workflow.logger.warning(
                "CLEANUP FAILED for #%s — a sandbox task may still be running and billing",
                params.issue)

    @workflow.signal
    def merge_turn(self, number: int) -> None:
        """The repository's turn to merge is this job's (`MergeTurnWorkflow`). One given to a place
        it has left since is not taken."""
        self._my_turn = self._my_turn or (self._turn is not None and self._turn.number == number)

    @workflow.signal
    def merge_turn_wanted(self, number: int) -> None:
        """This job had the turn for long and others wait for it."""
        self._turn_wanted = self._turn is not None and self._turn.number == number

    def _not_merged(self, result: RunResult, pr_url: str | None, note: str, *,
                    stop: stops.Stop | None = None, failure: str = "") -> RunResult:
        """The park of a merge that was not made, and what its resume goes back to: the watch on
        the open pull request, never the builder (slice 3d).

        THE MARK, AND NOT THE SENTENCE BESIDE IT. `merge_refused` is what the resume path reads,
        and this is its one writer here; the note is prose, in the forge's words or ours, and
        either may be rewritten by a card about wording without anybody thinking about this."""
        self._refused_merge = result
        return RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=pr_url,
                         merge_refused=True, note=note, stop=stop, failure=failure)

    async def _waits_for_its_turn(self, params: JobParams, result: RunResult) -> RunResult | None:
        """Ask for the turn and wait for it, or for an ending or an answer: None, and the watch
        looks again. A JOB THAT CANNOT ASK DOES NOT MERGE: the park that says why, and what to
        do."""
        if self._turn is None:
            self._turns += 1
            info = workflow.info()
            self._turn = Turn(workflow_id=info.workflow_id, run_id=info.run_id, card=params.issue,
                              number=self._turns)
            self._turn_pr = result.pr_url or ""
        self._merge_wait = {"pr_url": result.pr_url, "auto": bool(result.auto_merge),
                            "note": "ready — waiting for its turn: the changes of this repository "
                                    "merge one at a time"}
        try:
            self._turn_line = await workflow.execute_activity(
                ask_for_the_merge_turn,
                TurnInput(project=params.project, issue=params.issue, turn=self._turn),
                start_to_close_timeout=timedelta(minutes=1), retry_policy=_TURN_RETRY)
        except ActivityError as exc:
            if is_cancelled_exception(exc):
                raise
            # A RE-ASK THAT FAILS GIVES ITS PLACE BACK: the line still holds the turn against
            # this job from an earlier ask, and a parked job would keep every other one waiting.
            await self._gives_up_its_turn(params)
            self._turn = None
            return self._not_merged(
                result, result.pr_url,
                note="the change was not merged, because the factory could not put it in its "
                     f"repository's line to merge ({_quoted(exc, params, 160)}): check that the "
                     "engine answers and the project is still registered, then resume",
                stop=_a_stop(params, stops.JOB_FAILED, note=_read_as(exc, 160)),
                failure=describe_whole(exc, limit=FAILURE_MAX))
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(
                lambda: self._my_turn or bool(self._pr_end) or self._gate is not None,
                timeout=_TURN_ASKED_AGAIN)
        return None

    async def _merges_in_its_turn(self, params: JobParams, result: RunResult,
                                  pr_url: str) -> RunResult | None:
        """The rebase, the gates and the merge of a change whose repository merges one at a time
        (#1324, ADR-0064), in one pass and only with the turn. None when the watch goes on."""
        if not self._my_turn:
            return await self._waits_for_its_turn(params, result)
        rep = await self._a_conflict_pass(params, result, pr_url, 1, in_turn=True)
        if rep.state == JobState.PAUSED:
            self._turn_pauses += 1
            return await self._a_pass_waits_out_its_limit(
                params, result, rep, self._turn_pauses - 1, "the pass before the merge")
        if rep.state == JobState.ON_HOLD:
            self._refused_merge = result if rep.merge_refused else None
            return rep
        self._merged_in_turn = True
        self._armed_in_turn = rep.state is JobState.PR_OPEN and bool(rep.auto_merge)
        return None

    async def _gives_up_its_turn(self, params: JobParams, *, merged: bool = False) -> None:
        """Leave the line: the change merged, or the job is about to wait for something that is not
        its merge. An automatic merge it left armed is withdrawn first. One that could not be may
        still land, so the job keeps the turn and nobody merges beside it."""
        if self._turn is None:
            return
        if self._armed_in_turn and not merged:
            try:
                await workflow.execute_activity(
                    withdraw_the_merge,
                    MergeCheckInput(project=params.project, pr_url=self._turn_pr),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            except ActivityError as exc:
                if is_cancelled_exception(exc):
                    raise
                workflow.logger.warning(
                    "#%s keeps its turn to merge: the automatic merge of %s could not be withdrawn "
                    "(%s)", params.issue, self._turn_pr, describe(exc, limit=160))
                return
        turn, line = self._turn, self._turn_line
        self._turn, self._turn_line = None, ""
        self._my_turn = self._turn_wanted = self._merged_in_turn = self._armed_in_turn = False
        if line:
            try:
                await workflow.get_external_workflow_handle(line).signal("leave", turn)
            except FailureError:
                workflow.logger.info("#%s leaves a line to merge that is over", params.issue)

    async def _run_job_once(
        self, params: JobParams, resume_handle: str | None = None, attempt: int = 0,
        spent_turns: int = 0, decision: str = "", finished: FinishedChange | None = None,
    ) -> RunResult:
        result = await workflow.execute_activity(
            run_job,
            RunJobInput(
                project=params.project,
                issue=params.issue,
                sandbox=params.sandbox,
                image=params.image,
                review=params.review,
                resume_handle=resume_handle,  # C2: set only on a resume after a rate-limit pause
                attempt=attempt,  # discriminates loop iterations for launcher idempotency
                spent_turns=spent_turns,  # the ticket-wide effort budget's running total (D4)
                decision=decision,  # a resolved human choice injected into the resumed agent
                # #448 slice 4: a NEW change of a card whose last one merged — what is still
                # wrong with it, on every attempt of this run, and which change it is (the branch)
                another_pass=params.another_pass,
                change=params.change,
                branch_prefix=params.branch_prefix,  # #742: …and what that branch starts with
                # T7: what an earlier attempt wrote in its outbox, written back before the
                # builder runs (an input, which replay records rather than compares)
                outbox=list(self._documents),
                names_tests=workflow.patched(_NAMES_ITS_TESTS),
                # a pass a restart cut: the walk that finds its pull request open calls nobody
                a_pass_is_out=self._a_pass_is_out,
                # the job tries a service again by itself: the box puts such a stop to nobody
                tried_again=self._tries["made"] if self._tries else 0,
                tried_once=sorted(self._tried_once),
                # the image was stamped at the launch, and this pass is not the launch's (#694): the
                # activity asks for the current one. An input, which replay does not compare
                resumed=self._waited or params.change > 0,
                # #952: the finished change whose pull request was not opened (an input too)
                finished=finished,
                starts_over=self._starts_over,
                may_start_over=(workflow.patched(_A_CONFLICT_STARTS_OVER)
                                and not self._started_over),
                merges_in_turn=workflow.patched(_MERGES_IN_ITS_TURN),
                # the action that started this job put its audit record's id here (#43)
                correlation_id=params.correlation_id,
            ),
            # strictly MORE than the agent's own wall, so the wall fires first and the
            # stop arrives as a diagnosis rather than a silent cancel — see timeouts.py
            start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
            # the activity heartbeats every ~30s; if a worker dies mid-job, Temporal
            # reschedules after this window instead of waiting out the ceiling.
            heartbeat_timeout=timedelta(seconds=120),
            # Retry only a box that RE-ATTACHES to work already in flight. For one that does
            # not, a retry costs a second agent pass and duplicates every comment the first wrote —
            # which is a property of the box, not of one provider's name (C-10).
            retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(run_job)),
        )
        # COST TELEMETRY (observability.metrics → the panel's cost dashboard): persist this
        # attempt's per-invocation spend (by model/harness/role) + a summary. Every run_job
        # attempt flows through here, so resumes/retries each record their real spend. New
        # command → patched() so an in-flight job replaying pre-fix history stays deterministic;
        # best-effort, never blocks the job (the activity also swallows its own write errors).
        if workflow.patched("record-job-metrics") and (
                result.agent_runs or result.total_cost_usd is not None):
            try:
                wall = (workflow.now() - workflow.info().start_time).total_seconds()
                await workflow.execute_activity(
                    record_job_metrics,
                    JobMetricsInput(
                        project=params.project, issue=params.issue,
                        ts=workflow.now().isoformat(),
                        state=getattr(result.state, "value", str(result.state)),
                        title=getattr(self, "_title", ""),
                        wall_s=round(wall, 1),
                        total_cost_usd=result.total_cost_usd,
                        pr_url=result.pr_url or "",
                        knowledge=result.knowledge,
                        agent_runs=[m.model_dump() for m in result.agent_runs],
                        spent_turns=getattr(result, "spent_turns", None),
                        effort_budget_turns=getattr(result, "effort_budget_turns", None),
                        queue_position=params.queue_position,
                    ),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=once(record_job_metrics),
                )
            except Exception:  # noqa: BLE001 — telemetry is additive; never fail the job
                workflow.logger.info("metrics record skipped for %s#%s",
                                     params.project, params.issue)
        return result

    async def _wait_operator(
        self, kind: str, result: RunResult, timeout: timedelta, default: str,
        hears: Mapping[str, object] = _HEARS_NOTHING, acting: dict | None = None,
        first: bool = False,
        declared: Sequence[str] = (),
    ) -> tuple[str, str | None, bool]:
        """Park the job, burning no compute, expose the reason (and, when the stage asked a
        question, its OPTIONS) to every channel via `awaiting_action`, and return
        (decision, choice). A park for a PERSON (`impediment`) gives the job's place in the lane up
        (ADR-0065); one the factory ends by itself keeps it.

        On timeout return `default`: a rate-limit pause's timeout is the backoff
        (default='resume', auto-retry once the limit clears); an impediment's is when its job ends
        with no answer, told before and after (`_answered_in_time`). A resume/skip signal wakes it
        immediately — the operator/bot can act without waiting out the timer.
        NOTE: a park carrying a DecisionRequest passes a very long timeout from the caller, so it
        HOLDS until answered (owner: decisions are always human, never a timeout-default).

        `hears` (#746) is what a park in the merge watch adds to its payload when it hears the
        merge gate's `adjust` too. Such a park also wakes on a stored answer (`_gate`), and returns
        the act `adjust` — never `default`, which on a question is `skip` and would discard the
        job. Its caller's loop consumes the answer. The park on red gates hears `merge` the same
        way (#574). Empty is every other park, as before.

        `acting` is who acts on it by itself, since when and what is next (`_the_next_try`), or
        who it passed to and what was tried: published as it is, and absent when a person is
        simply asked.

        THE ACT IS `ended` when the job's pull request was merged or closed on the forge meanwhile:
        nobody has to say `resume` about it, and its caller goes on from the ending.

        `first`: the stop is the Tech Lead's session's and no person was told
        (`_the_lead_hears_first`, the one caller). The act is `_A_PERSONS` when it was not settled.
        """
        # WHEN IT ACTUALLY WAKES, from the timer that actually runs it (#140). Every reader was
        # left guessing from `retry_at` — a vendor string that `_pause_backoff` a few lines below
        # DELIBERATELY REFUSES to obey, because formats vary and clocks skew. So the panel could
        # say "paused" and never "until when", and no surface could tell a 30-minute backoff from
        # a job nobody will ever resume. Any screen promoting a park to "needs a human" off
        # `retry_at` would fire up to 100 minutes before this workflow intended to resume by
        # itself — the panel and the engine disagreeing about the same fact.
        #
        # `workflow.now()` is replay-deterministic and neither line issues a command, so an
        # in-flight job replays unchanged and this needs no `workflow.patched()`.
        if self._params is not None:
            await self._gives_up_its_turn(self._params)     # nobody merges behind a person's answer
        parked_at = workflow.now()
        self._waited = True
        ends = self._no_later_than_its_own_end(parked_at + timeout)
        about = list(declared or getattr(result, "declared_checks", None) or [])
        if kind == "impediment":
            self._gives_its_place_up()
        self._paused = {"kind": kind, "state": result.state.value, "note": result.note or "",
                        "retry_at": getattr(result, "retry_at", None),
                        "parked_at": parked_at.isoformat(),
                        # A DECISION PARK PASSES TEN YEARS (see the caller) because a decision is
                        # always human and must never time out. Rendering that as a date would be
                        # a screen inventing a deadline nobody set, so a horizon this far out is
                        # reported as no deadline at all and the reader says "until answered".
                        "wakes_at": ((parked_at + timeout).isoformat()
                                     if timeout <= _HELD_UNTIL_ANSWERED else None),
                        # WHAT `wakes_at` DOES (#660): `ends` ends the job and leaves the card with
                        # the people, `resume` carries on. A bare date was read as "it wakes up by
                        # itself" about an impediment. State, no command, like the two lines above.
                        "at_deadline": (("ends" if kind == "impediment" else default)
                                        if timeout <= _HELD_UNTIL_ANSWERED else None),
                        # WHEN ITS JOB ENDS WITH NO ANSWER (ADR-0065), for every stop a person holds
                        "ends_at": (ends.isoformat() if kind == "impediment" and not first
                                    and ends - parked_at <= _HELD_UNTIL_ANSWERED else None),
                        # …and what a skip of it leaves behind, for the row that settles the card
                        # as the person decides (#938)
                        "if_skipped": {"pr_url": self._pr_left_open(result),
                                       "event_id": self._skip_event()},
                        # Carried so the tech-lead's ROUNDS see the same number the workflow has:
                        # they read this payload and nothing else, so without it the count exists
                        # on one side of the query and only as prose on the other (#124).
                        "attempts_spent": int(getattr(result, "attempts_spent", 0) or 0),
                        # WHAT THIS HOLD IS, when the code that parked knew it — carried for the
                        # same reason as the number above: the tech-lead's rounds read this
                        # payload and nothing else, so a cause that lived only on the result
                        # would be re-derived from the note's prose at the other end, which is
                        # the defect (`RunResult.hold_cause`). "" means "it did not say".
                        "cause": str(getattr(result, "hold_cause", "") or ""),
                        # …AND THE STOP WHOLE, as whoever acts on it is handed it: its code, its
                        # cause as data, what was tried and how the job goes on
                        # (`contracts/stop.py`). None for one made before stops had a code.
                        "stop": self._as_told(result, kind),
                        # the options (if any) so panel/Slack/Telegram/curl can all present them
                        "decision": result.decision.model_dump() if result.decision else None,
                        # WHAT THE BUILDER SAID IT LACKED (builder-has-the-product, rule 3): its
                        # missing-material block as data, never re-read out of the note's prose.
                        # An end the product owner owns does not park (`_ends_for_refinement`
                        # hands this to the card's record and to the question); what parks with
                        # one is a park about the RUN — the product's documents could not be read
                        # — and whoever repairs the deployment reads it here. State, no command,
                        # like every line above.
                        "refinement_finding": (
                            finding.model_dump()
                            if (finding := getattr(result, "refinement_finding", None)) else None),
                        # …and WHY the run delivered nothing, as it declared it
                        # (`refinement.CAUSES`): whose the stop is. "" for a park that is no end
                        # of that kind, or one that did not say.
                        "refinement_cause": str(getattr(result, "refinement_cause", "") or ""),
                        # …AND THE WHOLE CAUSE of a job that failed past its retries, which the
                        # note is the short sentence of: the Tech Lead's rounds read this payload
                        # and nothing else, and the reason is at the END of the text
                        # (`RunResult.failure`). "" for every park that has none.
                        "failure": result.failure or "",
                        # …and THE DECLARED REVIEW CHECKS it is about, for the on-demand diagnosis
                        # to read their findings: as the ask named them, or as the result of a
                        # spent repair budget does. A query payload, so no command is added
                        **({"declared_checks": about} if about else {}),
                        **({} if first or kind != "impediment" else self._lead_left),
                        **({"acting": dict(acting)} if acting else {}),
                        # NO BUILDER RUNS WHEN THIS GOES ON: whoever answers with words is told
                        **({"builds_nothing": True} if _goes_on_with_no_builder(result) else {}),
                        **hears}
        self._action = None
        self._choice = None
        if first:
            self._first = self._a_stop_of_the_leads(since=parked_at.isoformat())
            await self._the_lead_is_woken("lead.has-it", ci_park.short(result.note or "—"))
        # A real decision → hand it to the project's ALWAYS-ALIVE tech-lead coordinator for a
        # humanized take (v0: advisory; it signals its briefing back via advise_decision).
        if result.decision and self._params and not first:
            try:
                await workflow.execute_activity(
                    notify_coordinator,
                    CoordinatorItem(
                        project=self._params.project, issue=self._params.issue,
                        job_id=workflow.info().workflow_id, kind=result.decision.stage,
                        question=result.decision.question, context=result.decision.context,
                        options=[o.model_dump() for o in result.decision.options],
                        note=result.note or "",
                        declared_checks=list(declared)),
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=once(notify_coordinator))
            except Exception:  # noqa: BLE001 — advice is additive; never block the park
                workflow.logger.warning(
                    "coordinator advice failed for #%s — the park holds without it",
                    self._params.issue if self._params else "?")
        answered = False
        try:
            # OR THE PULL REQUEST ENDED (`_watch_the_ending`): whoever merged or closed it has
            # answered what this park asks, and waiting for `resume` about it held the lane
            def they_did() -> bool:
                return self._answered(hears) or bool(self._pr_end)

            if first:
                if not await self._the_lead_settles(they_did):
                    self._paused = None
                    return _A_PERSONS, None, False
            elif kind == "impediment":
                if not await self._answered_in_time(they_did, ends, result):
                    raise TimeoutError
            else:
                await workflow.wait_condition(they_did, timeout=timeout)
            act = self._action or ("ended" if self._pr_end else self._unasked(hears, default))
            answered = True
        except TimeoutError:
            # Not a failure: the timeout IS the mechanism — a rate-limit backoff elapsing means
            # "resume", an impediment's means nobody answered (`_unanswered`; "skip" for a job
            # whose deadline passed before ADR-0065).
            #
            # AND IT IS RETURNED, NOT ONLY LOGGED. This branch already claimed the distinction was
            # "recorded so a job that took a default can be told apart from one somebody
            # answered" — in a log line, while the RETURN VALUE said the identical thing either
            # way. So the first version of the skip record reported an elapsed deadline as a
            # person's decision, in a comment on the client's ticket, under a test of mine
            # asserting it did not (2026-08-16). Can the answer shape say it? It could not.
            workflow.logger.info("#%s took the default %r after waiting on %s",
                                 self._params.issue if self._params else "?", default, kind)
            act = default
        choice = self._choice
        self._paused = None
        self._goes_back_to_work()
        # NO PERSON RELEASED IT: the clock did, and the card hears once it went through
        self._passed_by_itself = (ci_park.short(result.note or "-")
                                  if not answered and kind != "impediment" else "")
        return act, choice, answered

    def _as_told(self, result: RunResult, kind: str = "impediment") -> dict | None:
        """The stop of `result` as whoever acts on it is handed it, the job's own tries included."""
        stop = getattr(result, "stop", None)
        return None if stop is None else stops.told(stop, tried=self._what_it_tried(kind))

    def _what_it_tried(self, kind: str) -> dict[str, int]:
        """What the job did by itself about what stopped it, before it stands at this wait: the runs
        it made again, and the passes the tech lead sent back."""
        if kind != "impediment":
            return {"run_again": self._tries["made"] if self._tries else 0}
        return {"run_again": (self._tries["made"] if self._tries else 0)
                + len(self._tried_once) + sum(self._remedied.values()),
                "pass": self._lead_passes}

    def _its_own_end(self) -> datetime | None:
        """When this job ends by itself, hours before the engine would end it whatever it does
        (`start_jobs`) — None for a job the engine never ends."""
        life = workflow.info().execution_timeout
        if not life:
            return None
        began = self._params.began if self._params else ""
        return (datetime.fromisoformat(began) if began else workflow.info().start_time
                ) + life - _ITS_OWN_END

    def _no_later_than_its_own_end(self, moment: datetime) -> datetime:
        own = self._its_own_end()
        return moment if own is None else max(min(moment, own), workflow.now() + _A_MOMENT)

    async def _answered_in_time(self, they_did: Callable[[], bool], ends: datetime,
                                stop: RunResult) -> bool:
        """WAIT FOR THE PEOPLE UNTIL `ends`, telling them a day before that the job ends then
        (ADR-0065): whether they answered. One that was not answered leaves `_unanswered`, and the
        job ends with words (`_ends_unanswered`).

        THE FIRST WAIT IS ONE TIMER, as it always was, so a job already parked is told at the hour
        its own timer runs out, and has the day after it. PATCHED by the wait, asked only once it
        ran out: a history whose deadline passed before this ends as it did."""
        before = min(_TOLD_BEFORE, (ends - workflow.now()) / 2)
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(
                they_did, timeout=max(ends - workflow.now() - before, _A_MOMENT))
            return True
        self._waits_over += 1
        if not workflow.patched(f"{_A_STOP_ENDS_WITH_WORDS}-{self._waits_over}"):
            return False
        until = workflow.now() + before
        if self._paused is not None:
            self._paused["ends_at"] = until.isoformat()
            if self._paused["wakes_at"]:
                self._paused["wakes_at"] = until.isoformat()
        await self._say_it_ends(stop, until)
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(they_did, timeout=before)
            return True
        self._unanswered = True
        return False

    async def _say_it_ends(self, stop: RunResult, until: datetime | None, *,
                           released: bool | None = None) -> None:
        """Say on the card, to whoever asked for it and to the operators that the job ends at
        `until`, or with None that it has, keeping what it did (`runtime/unanswered.py`).
        Best-effort: the stop stands whatever was said."""
        params, ended = self._params, until is None
        said = StopEndsInput(
            project=params.project, issue=params.issue, run=_the_jobs_run(),
            stop=self._waits_over, ended=ended, until=(until or workflow.now()).isoformat(),
            note=stop.note or "", state=stop.state.value, operators_only=stop.operators_only,
            pr_url=self._job_pr or stop.pr_url or self._watched_pr, released=released,
            work=self._what_it_did(stop) if ended else None)
        try:
            line = await workflow.execute_activity(
                tell_a_stop_ends, said, start_to_close_timeout=timedelta(minutes=10),
                retry_policy=once(tell_a_stop_ends))
        except ActivityError as exc:
            workflow.logger.warning("#%s: that its job %s with no answer was not said (%s)",
                                    params.issue, "ended" if ended else "ends", describe(exc))
            return
        if line:
            await self._coord_say(line, "needs_action")

    def _what_it_did(self, stop: RunResult) -> KeptWork:
        """What the card's next job goes on from."""
        params = self._params
        return KeptWork(
            at=workflow.now().isoformat(), stopped_on=(stop.note or "")[:_STOPPED_ON_CHARS],
            branch=job_branch(params.issue, change=params.change, prefix=params.branch_prefix),
            resume_handle=stop.resume_handle or FROM_THE_FORGE,
            documents=list(stop.documents or self._documents),
            delivers=stop.delivers or self._delivers, spent_turns=self._spent_turns,
            decision=stop.decision, change=params.change, another_pass=params.another_pass,
            passes_spent=self._adjust_passes,
            passes_asked=self._person_passes if self._apart else None,
            passes_granted=self._granted)

    @workflow.query
    def what_it_did(self) -> dict:
        """What a job that cannot end by itself had done, for whoever says it ends (the hourly
        round): its work as the next job takes it up, and what it stopped on. Asked by name."""
        stop = (self._stopped if self._paused else None) or RunResult(
            ticket_id="", state=JobState.ON_HOLD,
            note="its pull request waits for a person" if self._merge_wait else "",
            stop=_a_stop(self._params, stops.MERGE_UNANSWERED) if self._merge_wait else None)
        return {"work": self._what_it_did(stop).model_dump(mode="json"),
                "note": stop.note or "", "state": stop.state.value,
                "operators_only": stop.operators_only,
                "pr_url": self._job_pr or self._watched_pr,
                "told": self._waits_over > 0 or self._told_its_end}

    async def _ends_unanswered(self, stop: RunResult) -> RunResult:
        """THE JOB ENDS, AND THE CARD STAYS WITH THE PEOPLE (ADR-0065): said on the card, to whoever
        asked for it and to the operators, with its work kept for the job their answer starts. The
        result is the stop itself, so the record says what it is and never that somebody skipped."""
        await self._say_it_ends(stop, None)
        return stop

    async def _its_time_is_over(self, result: RunResult) -> bool:
        """WHETHER THE JOB'S OWN TIME IS OVER while it watches its pull request: the people are told
        the day before, once. PATCHED by the look that first finds the day near: a job that looked
        on past it before this replays its looks."""
        own = self._its_own_end()
        if own is None or workflow.now() < own - _TOLD_BEFORE:
            return False
        stop = RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
                         note="its pull request waits for a person, and was not merged in the time "
                              "a job may live",
                         stop=_a_stop(self._params, stops.MERGE_UNANSWERED,
                                      pull_request=result.pr_url))
        if not self._reads_its_time:
            self._time_looks += 1
            self._reads_its_time = workflow.patched(f"{_ITS_TIME_IS_READ}-{self._time_looks}")
            if not self._reads_its_time:
                return False
        if workflow.now() >= own:
            self._unanswered, self._stopped = True, stop
            return True
        if not self._told_its_end:
            self._told_its_end = True
            await self._say_it_ends(stop, own)
        return False

    def _answered(self, hears: Mapping[str, object]) -> bool:
        """Whether a park has its answer: a resume or a skip, or — at a park that hears one of the
        merge gate's (#746, #574) — a stored answer, which its caller's loop consumes."""
        return self._action is not None or (bool(hears) and self._gate is not None)

    @staticmethod
    def _unasked(hears: Mapping[str, object], default: str) -> str:
        """The act a park returns when no resume or skip came: `adjust` at a park woken by one
        (#746), `merge` at one that hears it (#574) — never `default`, which on a question is
        `skip` and would discard the job — and `default` at every other, whose wait only ends that
        way on its timeout."""
        return "merge" if hears.get("hears_merge") else "adjust" if hears else default

    async def _wait_at_the_park(
        self, parked: RunResult, timeout: timedelta, default: str,
        hears: Mapping[str, object], acting: dict | None,
    ) -> tuple[str, str | None, bool]:
        """`_wait_operator` for the impediment park, which lets a `merge` (#574), or words for the
        builder (#1279), through only when they carry the panel's seal.

        THE SEAL IS CHECKED AT THE PARK, NOT IN THE WATCH THE ANSWER GOES TO. There an answer that
        fails its seal is dropped and the watch goes on: the job would have left its park, with
        the gates that failed behind it, for an ordinary merge gate, because of a signal the panel
        never made. Here it is dropped and the job stays parked, for what is left of its deadline,
        and is published again, with the time it was waited at again as `parked_at`. A sealed one is
        handed to the watch as an answer already judged (`_held_pass`), which is
        acted on at once, and without asking the seal a second time: a seal is single-use."""
        began = workflow.now()
        while True:
            act, choice, by_a_person = await self._wait_operator(
                "impediment", parked, timeout - (workflow.now() - began), default,
                hears=hears, acting=acting)
            words = (act == "adjust" and bool(hears.get("hears_adjust"))
                     and workflow.patched(_WORDS_ARE_CHECKED_AT_THE_PARK))
            if not words and (act != "merge" or not hears.get("hears_merge")):
                return act, choice, by_a_person
            try:
                sealed = await self._judged_at_the_park(words)
            except ActivityError:
                continue
            if sealed:
                return act, choice, by_a_person
            if workflow.now() - began >= timeout:
                return default, None, False

    async def _judged_at_the_park(self, words: bool) -> bool:
        """Check the stored answer's seal as it is received, and keep a good one as `_held_pass`.
        Raises when the worker went away during the check of `words`, the answer still stored."""
        gate, self._gate = self._gate, None
        try:
            sealed = bool(gate) and await self._gate_sealed(
                "human_merge_gate",
                [gate.get("answer") or "", gate.get("instruction") or "",
                 gate.get("by") or "", *([gate["head"]] if gate.get("head") else [])],
                gate.get("seal") or "", keep_on_a_lost_worker=words)
        except ActivityError:
            self._gate = self._gate or gate     # the next worker checks the same words (#1125)
            raise
        if sealed:
            # A PERSON ANSWERED: what follows is theirs, not the Tech Lead's to precede
            self._a_person_answered, self._lead, self._re_review_said = True, None, ""
            self._what_they_did_at_the_gate(gate)
            if words:
                self._asks_here = ""
                self._it_is_theirs = self._it_is_theirs or not answers_for_itself(
                    str(gate.get("by") or ""))
            self._held_pass = dict(gate)
        return sealed

    def _a_service_stop_is_tried_soon(self) -> bool:
        """The marker of one stop on a service that did not answer, asked once per such stop."""
        self._service_stops += 1
        return workflow.patched(f"{_A_SERVICE_IS_TRIED_AGAIN}-{self._service_stops}")

    def _the_next_try(self, expires: str | None = None) -> tuple[timedelta, dict] | None:
        """How long until a service that did not answer is tried again, and who says so (`acting`)
        — or None: the tries are over, and it is the operators' (`_given_up`).

        2, 5, 10 and 20 minutes, then every 30, for six hours of waiting in all
        (`techlead.next_try`). COUNTED OVER THE JOB, not from each stop: a forge that answers the
        first question and never the second would otherwise be tried for ever. It starts again
        after a person's `resume`, and at a stop long after the last try in a job that was
        watching its pull request.

        `expires` IS THE HOUR A USAGE LIMIT NAMES. Believed only with its date, and only to wait
        LONGER: it is then asked again just past it, and the six hours begin there."""
        now = workflow.now()
        if (self._tries and self._job_pr
                and now - self._tries["last"] > _ANOTHER_STOP):
            self._tries = None
        tries = self._tries or {"since": now, "made": 0, "waited": 0.0, "last": now}
        self._tries = tries
        step = next_try(tries["made"], tries["waited"])
        if step is None:
            self._given_up = True
            return None
        nap = timedelta(seconds=step)
        named = _the_hour(expires, now)
        if named is not None and named + _PAST_THE_HOUR > now + nap:
            nap = named + _PAST_THE_HOUR - now
        else:
            tries["waited"] += step
        tries["last"] = now + nap
        left = timedelta(seconds=TRY_FOR_SECONDS - tries["waited"])
        return nap, {"who": "factory", "doing": "trying_again",
                     "since": tries["since"].isoformat(), "next_at": (now + nap).isoformat(),
                     "until": (now + nap + left).isoformat(), "tries": tries["made"]}

    def _one_more_try(self) -> None:
        """The wait is over, by the clock or by somebody who would not wait: one more was made."""
        if self._tries:
            self._tries["made"] += 1

    def _one_more_run(self, parked: RunResult, verdict, ran: timedelta) -> int:
        """Seconds until the factory runs this stop once more by itself, before anybody is asked
        (`techlead.one_try`), or 0: it asks a question, it was run again for that cause already, or
        no second run would settle it. NOT A MERGE A PERSON ORDERED AND THE FORGE REFUSED, which is
        answered to them at once; nor a run that took the whole time a pass has, which nobody pays
        for twice unattended."""
        if (parked.decision is not None or ran >= timedelta(seconds=ACTIVITY_CEILING)
                or (parked.merge_refused and parked.code_changed is not False)):
            return 0
        wait = one_try(verdict, state=parked.state.value, tried=self._tried_once,
                       carries_on=bool(parked.resume_handle) and not parked.pr_url)
        if not wait:
            return 0
        self._once_looks += 1
        if not workflow.patched(f"{_A_STOP_IS_RUN_ONCE_MORE}-{self._once_looks}"):
            return 0
        task = asyncio.current_task()
        if task is not None and task.cancelling() and workflow.patched(
                _A_CANCELLED_JOB_IS_NOT_RUN_AGAIN):
            return 0
        return wait

    def _a_try_is_free(self, parked: RunResult, costly: bool, ran: timedelta) -> bool:
        """Whether trying this stop again pays for no agent's pass a second time: the pull request
        is open, so the run goes back to its merge; the agent itself was stopped and what it wrote
        is kept to go on from; or the run stopped too soon to have paid for anything. Or the change
        is finished and only its pull request is missing (#952)."""
        if self._job_pr or parked.merge_refused or parked.finished is not None:
            return True
        return bool(parked.resume_handle) if costly else ran <= _A_RUN_THAT_COST_NOTHING

    def _it_passed_to_the_operators(self) -> dict:
        """`acting`, once the tries of a service are over: whose it is now, and what was tried."""
        tries = self._tries or {"since": workflow.now(), "made": 0}
        return {"who": "operators", "doing": "tried", "since": tries["since"].isoformat(),
                "next_at": "", "until": "", "tries": tries["made"]}

    async def _say_who_acts(self, said: str, *, detail: str = "", why: str = "",
                            minutes: int = TRY_AGAIN_SECONDS[0] // 60) -> bool:
        """`say_who_acts`, best-effort: what is said to happen happens whatever it manages.
        Returns whether the card was told."""
        try:
            return await workflow.execute_activity(
                say_who_acts,
                WhoActsInput(project=self._params.project, issue=self._params.issue, said=said,
                             detail=detail, minutes=minutes, why=why,
                             hours=TRY_FOR_SECONDS // 3600,
                             tries=self._tries["made"] if self._tries else 0),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=once(say_who_acts))
        except ActivityError:
            workflow.logger.warning("#%s: who acts now (%s) was not said on the card",
                                    self._params.issue, said)
            return False

    async def _say_it_passed(self, result: RunResult) -> None:
        """One line on the card when a job the factory released got past what stopped it."""
        if not self._passed_by_itself or result.state in (*_A_PARK, JobState.SKIPPED):
            return
        why, self._passed_by_itself = self._passed_by_itself, ""
        if workflow.patched(_A_STOP_THAT_PASSED_IS_SAID):
            await self._say_who_acts(
                "park.passed.pr" if result.state == JobState.PR_OPEN else "park.passed", why=why)

    @staticmethod
    def _pause_backoff(resumes: int, retry_at: str | None = None) -> timedelta:
        """How long to park before the NEXT resume of a rate-limited job. It GROWS with the
        number of consecutive auto-resumes (30→60→90→120…, capped at _PAUSE_BACKOFF_MAX) so a
        pool-wide usage exhaustion isn't hammered every 30 min — each blind resume re-launches
        the agent and re-burns the very tokens it's waiting on (partner-reported re-burn). We
        deliberately DON'T parse retry_at into a precise sleep: the string is adapter/vendor
        telemetry (formats vary, clocks skew) and over-trusting it risks resuming too early into
        a still-closed window. It's surfaced on the panel; the growing backoff paces the retry."""
        return min(_PAUSE_BACKOFF * (resumes + 1), _PAUSE_BACKOFF_MAX)

    @workflow.run
    async def run(self, params: JobParams) -> RunResult:
        # The cleanup compensation wraps the WHOLE lifecycle (job AND promotion tasks) —
        # a cancel during a staging/release Fargate task must stop that task too; a
        # cancelled release left running could tag prod uncontrolled (R1).
        try:
            result = await self._lifecycle(params)
            await self._gives_up_its_turn(params, merged=True)  # an ending that left on its own
        except asyncio.CancelledError:
            await self._cleanup(params, shield=True)  # workflow cancelled → stop tasks
            await self._journal_outcome(params, JobState.ON_HOLD.value, A_CANCELLED_JOB,
                                        shield=True)
            await self._release_claim(params, shield=True)  # stopped: the card is free (#750)
            await self._the_grants_are_written_as_it_ends()
            raise
        except Exception as exc:
            await self._cleanup(params, shield=False)  # failed after retries → stop tasks
            await self._journal_outcome(params, JobState.FAILED.value, describe(exc, limit=200))
            await self._release_claim(params)  # failed: the card is free (#750)
            await self._the_grants_are_written_as_it_ends()
            raise
        # A JOB THAT ENDED FOR REFINEMENT holds nothing: it is journalled as what it is — the card
        # awaits refinement with the product owner, not an operator's park to dismiss — and its
        # claim is released like any ending's. Only the activity's input and a release on a new
        # path change, which replay records (`_ends_for_refinement` is patched)
        refined = getattr(result, "hold_cause", "") == REFINEMENT_ENDED
        await self._the_grants_are_written()
        await self._journal_outcome(params, AWAITING_REFINEMENT if refined else result.state.value,
                                    result.note or "", pr_url=result.pr_url or "")
        if refined or result.state not in _PARKS_KEEP_THE_CLAIM:
            await self._release_claim(params)
        return result

    async def _release_claim(self, params: JobParams, *, shield: bool = False) -> None:
        """Release this job's claim on its card, at its one exit (#750) — for a board that is
        shared, and only the claim THIS JOB took (`release_claim` names its run): a claim another
        deployment took meanwhile is left as it is.

        THE ONE EXIT, for `_journal_outcome`'s reason: a claim released in each terminal branch is
        the rule spread over a dozen sites, and the branch that forgot it holds the card against
        every other deployment for ever. A park a person answers is not released
        (`_PARKS_KEEP_THE_CLAIM`).

        VERSIONED, a new command on a path in-flight jobs replay; SHIELDED on cancellation, as the
        journal is; BEST-EFFORT, as the journal is: the job has ended, and a release that failed
        is logged and found again by the worker's boot and by doctor, never a changed outcome."""
        if not params.shared_board or not workflow.patched(_RELEASE_THE_CLAIM_AT_THE_END):
            return
        call = workflow.execute_activity(
            release_claim,
            ClaimInput(project=params.project, issue=params.issue, run=_the_jobs_run()),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_RETRY,
        )
        try:
            await (asyncio.shield(call) if shield else call)
        except Exception:  # noqa: BLE001 — never mask the ending this follows
            workflow.logger.warning(
                "#%s ended and its claim could not be released — the worker releases it when it "
                "next starts, doctor lists it, and `claim_release` frees it now", params.issue)

    async def _journal_outcome(self, params: JobParams, state: str, note: str, *,
                               shield: bool = False, pr_url: str = "") -> None:
        """Record how this job ENDED in the journal on disk — the record that outlives the engine.

        THE ONE EXIT, AND THAT IS THE WHOLE POINT (pilot, 2026-08-17). The journal is written by
        the in-box orchestrator; the terminal state is decided out here, after the box is gone. So
        `#89`'s durable record read … reviewing → `review: rejected` and then STOPPED: its
        `open_pr` had raised (a branch with zero commits, which GitHub refuses), this workflow
        caught it and parked the job, and the file that outlives Temporal's 24-hour retention
        never learned what became of it. A day later the panel called a parked job `reviewing` and
        told the operator *nothing shipped yet*.

        Writing it in each terminal branch instead would be the same rule spread over a dozen
        sites — a crash, the rate-limit ladder giving up, an operator's skip, an answered merge
        gate, a chain finishing at its last stage. This platform has shipped "one branch forgot"
        seventeen times; the fix is a seam.

        VERSIONED, because it is a new COMMAND on a path in-flight jobs already replay: without
        the gate every running workflow would emit an activity its history does not contain and
        diverge (TMPRL1100), which this codebase has hit before.

        SHIELDED ON CANCELLATION, like `_cleanup` above and for the same reason: a job an operator
        stopped is exactly the one whose record somebody will go looking for.

        BEST-EFFORT. The job has already ended and its outcome already reached the board and the
        engine; failing here must not change what happened, but it is logged rather than swallowed
        — a journal that quietly stops recording outcomes looks exactly like a quiet floor."""
        if not workflow.patched("journal-the-outcome"):
            return
        call = workflow.execute_activity(
            record_outcome,
            HoldSyncInput(project=params.project, issue=params.issue, state=state,
                          note=line_of(note or "", 400, "this note"), pr_url=pr_url,
                          correlation_id=params.correlation_id),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_RETRY,
        )
        try:
            await (asyncio.shield(call) if shield else call)
        except Exception:  # noqa: BLE001 — never mask the outcome this exists to record
            workflow.logger.warning(
                "#%s ended as %s and its journal does not say so — after the engine's retention "
                "window, nothing will", params.issue, state)

    async def _the_description_is_current(self, params: JobParams, result: RunResult, pr_url: str,
                                          *, review: ReviewResult | None = None,
                                          read: RunResult | None = None) -> None:
        """THE PULL REQUEST'S DESCRIPTION SAYS WHAT IS TRUE NOW. It is composed once, when the
        pull request opens, and a pass that undid what the builder's repair loosened, or a re-read
        that approved what a review rejected, left it saying the opposite at the merge. Asked at
        every look that reads a new head and before a merge the policy makes, from the forge's own
        state (`orchestrator/description.py`): the latest verdict, whether the change still
        loosens anything (re-read from its diff), whether the repair was undone, the passes.

        NO `review` NAMED IS THE LATEST ONE (`_latest_review`), never the run's first. `read` is the
        reading of the head that was just made: the criteria are composed from the tests as a
        reading last looked for them, since a pass hands over names nobody has looked for.

        ONCE PER STATE: asked again with nothing changed, it is not asked. BEST-EFFORT: a merge
        never waits on a description, and a failed refresh is said in the log. PATCHED, as one
        marker for every place that asks (memoised per id for the run), because it is a new
        command on paths jobs are already sitting in (TMPRL1100)."""
        if not pr_url or not workflow.patched(_THE_DESCRIPTION_SAYS_WHAT_IS_TRUE_NOW):
            return
        if review is None and self._latest_review not in (None, result.review):
            self._latest_named += 1
            if workflow.patched(f"{_THE_DESCRIPTION_NAMES_THE_LATEST}-{self._latest_named}"):
                review = self._latest_review
        review = review or result.review
        if read is not None:
            self._tests_last_read = {f: getattr(read, f) for f in ("tests_changed", "named_tests")
                                     if getattr(read, f) is not None}
        state = (pr_url, review.model_dump_json() if review is not None else "",
                 self._head_reads, self._adjust_passes, self._lead_passes,
                len(self._asked_passes))
        if state == self._described:
            return
        self._described = state
        try:
            await workflow.execute_activity(
                refresh_pr_description,
                PrDescriptionInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                   review=review, setup_repair=result.setup_repair,
                                   passes=[*result.agent_passes, *self._asked_passes],
                                   proof_of=result.model_copy(update={
                                       **self._tests_as_last_looked(result),
                                       "agent_account": "", "agent_passes": []})),
                start_to_close_timeout=timedelta(minutes=3), retry_policy=AGAIN)
        except ActivityError as exc:
            workflow.logger.warning("#%s: the description of %s was not brought up to date (%s)",
                                    params.issue, pr_url, str(exc.cause or exc)[:160])

    def _tests_as_last_looked(self, result: RunResult) -> dict:
        """The tests `result` is described with: as the last reading found them, or, after a pass
        that replaced the head, as not looked at."""
        if self._tests_last_read is not None:
            return self._tests_last_read
        named = result.named_tests
        return {"tests_changed": None, "named_tests": None if named is None else [
            n.model_copy(update={"found": None}) for n in named]}

    async def _a_merge_the_forge_cannot_pin_holds(
            self, params: JobParams, result: RunResult, pr_url: str) -> RunResult | None:
        """The hold for a pinned merge this forge cannot make at all (`pinned_merge` absent):
        `pinned_merge`'s declared `instead` is that the merge the watch would make is not made and
        the card waits for a person, so the watch holds naming what is missing instead of asking a
        forge that refuses every time and polling to the merge deadline in silence (#1303)."""
        said = await workflow.execute_activity(
            merge_cannot_be_pinned,
            MergeCheckInput(project=params.project, pr_url=pr_url),
            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        if not said:
            return None
        note = (f"PR {pr_url} is mergeable but not landing — {said}, so nothing was merged. "
                f"Merge the pull request on the forge, and continue the card.")
        held = result.model_copy(update={
            "state": JobState.ON_HOLD, "note": note,
            "stop": _a_stop(params, stops.MERGE_REFUSED, note=said, pull_request=pr_url)})
        held.merge_refused = True
        self._refused_merge = result
        return held

    async def _who_ended_it(self, params: JobParams, pr_url: str) -> tuple[str, bool | None]:
        """The forge's word on who ended `pr_url` (`pr_ended_by`) and whether that is the factory's
        own account: `("", None)` when it cannot say. THE ONE QUESTION every reader of an ending
        asks, so which of them saw it first no longer decides whether the record names a person."""
        said: dict = {}
        try:
            said = await workflow.execute_activity(
                pr_ended_by, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=AGAIN) or {}
        except Exception:  # noqa: BLE001 — a name is a courtesy; the ending does not wait on it
            workflow.logger.info("#%s: who ended %s could not be read", params.issue, pr_url)
        return str(said.get("who") or ""), said.get("by_the_factory")

    async def _a_person_merged_it(self, params: JobParams, result: RunResult) -> None:
        """A MERGE SEEN WHILE THE JOB WAITED FOR A PERSON is said as the person's, whichever look
        saw it first (the merge watch's own poll, or the ending watch). Both used to settle it as
        the job's own, and the record said "the workflow" and "the policy allowed it" of a pull
        request the policy had held and somebody merged by hand on the forge.

        ONLY WHEN THE JOB WAS NOT LANDING IT (`auto_merge` is what an armed auto-merge, or a merge a
        person asked the job for, sets): that merge is the job's, and keeps being said so. The
        forge's own word decides the rest: the factory's own account is the job's too, a name is
        the person's, and a forge that cannot say leaves it said as made by hand by somebody it
        could not name, never as the workflow's and never as a guess.

        THE TECH LEAD'S OWN MERGE (`_lead_took_merge`) IS THE JOB'S, on the job's own word and never
        the forge's name: the commit the forge took is read back as for any merge the job made, and
        the record says so (PATCHED: a merge then adds a command, TMPRL1100).

        PATCHED, because it adds a command at a merge every such job reaches (TMPRL1100)."""
        if self._lead_took_merge and workflow.patched(_THE_LEADS_OWN_MERGE_IS_SAID):
            before = self._merged_note
            await self._what_went_in_is_what_was_named(
                params, result.model_copy(update={"read_commit": self._lead_took_merge}))
            if self._merged_note == before:      # another commit went in: that is what is said
                note = tl_voice.say(tl_voice.NARRATION, "merge.by-the-lead", params.language,
                                    pr=result.pr_url or self._job_pr or "",
                                    commit=self._lead_took_merge[:10])
                self._merged_note, self._merged_by = note, "the Tech Lead"
                result.note, result.merged_by = note, "the Tech Lead"
            return
        before = self._merged_note
        if result.auto_merge and result.read_commit:
            await self._what_went_in_is_what_was_named(params, result)
        if (result.auto_merge and self._asked_at_the_gate
                and workflow.patched(_THE_MERGE_NAMES_ITS_COMMITS)):
            # SOMEBODY ELSE MAY HAVE MADE IT MEANWHILE, whichever commit was asked for or went in:
            # only the forge's word that it was not the factory's own account says so, and what it
            # cannot say stays the merge that was asked
            who, mine = await self._who_ended_it(params, result.pr_url or self._job_pr or "")
            if mine is False:
                await self._it_was_made_by_hand(params, result, who)
            elif self._merged_note == before and not self._named_as_read:
                await self._a_merge_asked_as_it_stands(params, result)
        if result.auto_merge or not workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):
            return
        pr_url = result.pr_url or self._job_pr or ""
        who, mine = await self._who_ended_it(params, pr_url)
        if mine is not True:
            await self._it_was_made_by_hand(params, result, who)

    async def _it_was_made_by_hand(self, params: JobParams, result: RunResult, who: str) -> None:
        """The merge said as made by hand on the forge by `who`, with the commits that went in."""
        pr_url = result.pr_url or self._job_pr or ""
        note = tl_voice.say(tl_voice.NARRATION, "merge.by-hand.note", params.language,
                            pr=pr_url, who=who or tl_voice.say(
                                tl_voice.NARRATION, "merge.by-hand.nobody-named", params.language))
        note = await self._with_the_commits_that_went_in(params, result, pr_url, note)
        self._merged_note, self._merged_by = note, who or _UNNAMED
        self._merged_by_hand = True
        result.note, result.merged_by, result.merged_by_hand = note, who, True

    async def _a_merge_asked_as_it_stands(self, params: JobParams, result: RunResult) -> None:
        """A PERSON'S Merge AT THE JOB'S OWN GATE OF WHAT NO REVIEW IS KNOWN TO HAVE READ: where the
        project's policy leaves every merge to a person, the forge is asked for the branch as it
        stands, and a commit pushed after the review goes in with it; where a commit is named, it
        may be one the last review did not read. The record says so, as it does of a merge made by
        hand. A commit that cannot be read back leaves today's
        wording, and who asked is said all the same."""
        note = tl_voice.say(tl_voice.NARRATION, "merge.asked-at-the-gate", params.language,
                            pr=result.pr_url or self._job_pr or "", who=self._asked_at_the_gate)
        named = await self._with_the_commits_that_went_in(params, result, result.pr_url or "", note)
        self._merged_by = result.merged_by = self._asked_at_the_gate   # known whatever was read
        if named != note:
            self._merged_note = result.note = named

    async def _with_the_commits_that_went_in(self, params: JobParams, result: RunResult,
                                             pr_url: str, note: str) -> str:
        """`note` followed, for a merge made by hand, by its commits: the one that went in, the
        one the review read and the one the checks ran on, and in plain words whether they are the
        same. The commit that went in is read back from the forge; a read that fails leaves the
        note as it was, without the commit, and never fails the job. PATCHED: it adds a command."""
        if not workflow.patched(_THE_MERGE_NAMES_ITS_COMMITS):
            return note
        went = ""
        try:
            went = await workflow.execute_activity(
                the_commit_it_is_at, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_TWICE) or ""
        except ActivityError as exc:
            workflow.logger.warning("#%s: which commit of %s went in could not be read back (%s)",
                                    params.issue, pr_url, describe(exc))
        if not went:
            return note
        # THE REVIEW THAT JUDGED LAST NAMES WHAT IT READ, never the run's result: a newer review is
        # kept apart from it, and a run with its review off still names the commit to merge. One
        # that paused or did not complete read nothing, and takes nothing from the one before it
        reviewed, read = self._last_judged is not None, self._last_judged or ""
        ran = self._checks_ran_on
        if not read:
            key = "merge.by-hand.read-unknown" if reviewed else "merge.by-hand.unread"
        elif went != read:
            key = "merge.by-hand.not-as-read"
        elif not ran:
            key = "merge.by-hand.as-read-checks-unknown"
        elif ran != went:
            key = "merge.by-hand.as-read-checks-elsewhere"
        else:
            key = "merge.by-hand.as-read"
        unknown = tl_voice.say(tl_voice.NARRATION, "merge.by-hand.not-known", params.language)
        return f"{note} " + tl_voice.say(
            tl_voice.NARRATION, key, params.language, went=went[:10], read=read[:10] or unknown,
            ran=ran[:10] or unknown)

    async def _what_went_in_is_what_was_named(self, params: JobParams, result: RunResult) -> None:
        """THE COMMIT THAT MERGED IS READ BACK and compared with the one this job named. The forge
        refuses any other, so a difference is a merge somebody else made or a forge that did not
        keep to it: said at once to the operators and on the card, never left to be found."""
        pr_url, named = result.pr_url or "", result.read_commit or ""
        try:
            went = await workflow.execute_activity(
                the_commit_it_is_at, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except ActivityError as exc:
            if not workflow.patched(_A_MERGE_NOT_READ_BACK):
                raise
            workflow.logger.warning("#%s: which commit of %s went in could not be read back (%s); "
                                    "the forge was asked for %s", params.issue, pr_url,
                                    describe(exc), named)
            return
        if went and went != named:
            self._merged_note = tl_voice.say(
                tl_voice.NARRATION, "merge.another-commit", params.language, issue=params.issue,
                pr=pr_url, went=went[:10], named=named[:10])
            await self._coord_say(self._merged_note, "needs_action")

    async def _the_pr_ended_outside(self, params: JobParams, pr_url: str, *,
                                    status: str = "") -> RunResult | None:
        """The job's ending when its pull request was merged or closed OUTSIDE it (#766) — or None
        while it is open, or when the forge cannot be read (`_pr_status` reads that as open), and
        the job goes on as it would have.

        A MERGE GOES ON LIKE ANY OTHER (`_A_MERGE_MADE_OUTSIDE_LANDS_LIKE_ANY`): `MERGED` comes back
        with what follows it — the watched deploy, the promotion — and the caller takes it down the
        path after every merge, so the card is delivered when its project's last stage says so. It
        used to be settled as delivered here, with the deploy still to run and nobody watching.

        IT ENDS THE JOB, AND DOES NOTHING TO THE PULL REQUEST: no rebase, no repair, no review of
        a change a person already merged or set aside. The card is settled with a note naming the
        pull request and who ended it — a merge as delivered, a close as a person's discard, back
        to the backlog — and the workflow returns, which frees the lane. Who is the forge's word
        (`pr_ended_by`); a forge that cannot say leaves the name out, never the ending."""
        status = status or await self._pr_status(params, pr_url)
        if status not in ("merged", "closed"):
            return None
        await self._the_grants_are_written()
        self._the_ending_is_acted_on()
        # THE TECH LEAD'S OWN MERGE, SEEN FIRST BY THIS LOOK, is the job's on its own word, as
        # `_a_person_merged_it` holds it: the forge's name is not asked
        leads = (status == "merged" and bool(self._lead_took_merge)
                 and workflow.patched(_THE_LEADS_OWN_MERGE_IS_SAID))
        who, mine = ("", None) if leads else await self._who_ended_it(params, pr_url)
        by = f" by {who}" if who else " by an account the forge does not name"
        # OUTSIDE THE JOB ONLY WHEN IT WAS (review of #834): the factory's own account lands an
        # auto-merge armed earlier, and an account nobody can place is said as neither
        if mine is True:
            by += ", the factory's own account (an auto-merge armed earlier),"
        when = ", outside this job," if mine is False else " while the job waited,"
        if status == "merged":
            note = (f"{pr_url} was merged{by}{when} so the job ended here: nothing is rebased, "
                    f"repaired or reviewed again on a pull request already merged, and its lane "
                    f"is free.")
            if mine is not True:    # the same, in the project's language
                note = tl_voice.say(
                    tl_voice.NARRATION, "merge.ended-the-job.outside" if mine is False
                    else "merge.ended-the-job.while-it-waited", params.language, pr=pr_url,
                    who=who or tl_voice.say(tl_voice.NARRATION, "merge.ended-the-job.nobody-named",
                                            params.language))
            if leads:
                before = self._merged_note
                await self._what_went_in_is_what_was_named(
                    params, RunResult(ticket_id=params.issue, state=JobState.MERGED, pr_url=pr_url,
                                      read_commit=self._lead_took_merge))
                if self._merged_note == before:  # another commit went in: that is what is said
                    note = tl_voice.say(tl_voice.NARRATION, "merge.by-the-lead", params.language,
                                        pr=pr_url, commit=self._lead_took_merge[:10])
                else:
                    note = self._merged_note
            landed = RunResult(ticket_id=params.issue, state=JobState.MERGED, pr_url=pr_url,
                               note=note, **({"merged_by": "the Tech Lead"} if leads else {}))
            like_any = workflow.patched(_A_MERGE_MADE_OUTSIDE_LANDS_LIKE_ANY)
            if like_any:
                self._merged_note = note
                if leads:
                    self._merged_by = "the Tech Lead"
                elif mine is not True and workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):
                    self._merged_by = who or _UNNAMED
                    self._merged_by_hand = True
                    named = await self._with_the_commits_that_went_in(
                        params, self._carried or landed, pr_url, note)
                    self._merged_note = landed.note = named
                    landed = landed.model_copy(update={"merged_by": who, "merged_by_hand": True})
                if self._carried is not None:
                    # what the run that opened it knew of the project and the change, and none of
                    # what it was held on
                    landed = landed.model_copy(update={
                        field: getattr(self._carried, field) for field in (
                            "branch", "review", "validations", "environments",
                            "post_merge_deploy", "expected_artefacts", "after_merge",
                            "total_cost_usd", "agent_runs", "spent_turns")})
            # THE RECORD THE CARD ALSO DELIVERS IS FILED BEFORE THE CARD IS SETTLED: merged code
            # with no record is not a delivery. A filing that fails parks the job with it kept.
            if self._documents and workflow.patched(_THE_RECORD_IS_FILED_WHICHEVER_ROAD_MERGES):
                filed = await self._file_the_documents(params, landed)
                if filed.documents_unfiled:
                    return filed
            if not like_any:
                await self._settle(params, JobState.DONE, note)
            return landed
        note = (f"{pr_url} was closed without merging{by}{when} so the job ended here and its "
                f"lane is free. Nothing was delivered: the card goes back to the backlog, and the "
                f"branch and its commits are untouched.")
        await self._settle(params, JobState.SKIPPED, note)
        return RunResult(ticket_id=params.issue, state=JobState.SKIPPED, pr_url=pr_url, note=note,
                         stop=_a_stop(params, stops.CLOSED_OUTSIDE, pull_request=pr_url))

    def _watch_the_ending(self, params: JobParams, pr_url: str) -> None:
        """Begin to ask, on its own, whether `pr_url` ended — once per pull request, and from then
        until it did (`_see_it_end`). Every look of the merge watch comes through here, which is
        how a job that was already waiting when this was installed begins at its next one."""
        if not pr_url or pr_url == self._ending_of:
            return
        if self._ask_again_at is not None and workflow.now() < self._ask_again_at:
            return
        if not self._watches_endings:
            self._ending_looks += 1
            self._watches_endings = workflow.patched(
                f"{_THE_ENDING_IS_WATCHED}-{self._ending_looks}")
            if not self._watches_endings:
                return
        if self._ending_task is not None:
            self._ending_task.cancel()      # another pull request of the same job
        self._ending_of, self._pr_end, self._unverified = pr_url, "", ""
        self._ending_acted_on = False
        self._ending_task = asyncio.create_task(self._see_it_end(params, pr_url))

    async def _see_it_end(self, params: JobParams, pr_url: str) -> None:
        """Ask the forge each minute whether `pr_url` was merged or closed, and write the answer
        where every wait of this job reads it. It does nothing else: acting on an ending is the
        waiter's, so it happens once however many looks saw it.

        ONLY THE FORGE'S OWN WORD IS AN ENDING. An approval leaves the pull request open, and a
        forge that cannot be read leaves it UNVERIFIED: said on the wait, and asked again."""
        known, turns = "open", 0
        try:
            while True:
                seen = await workflow.execute_activity(
                    the_pr_ending,
                    PrEndingInput(project=params.project, pr_url=pr_url, known=known,
                                  only_the_end=turns >= _TURNS_SAID),
                    start_to_close_timeout=timedelta(minutes=3),
                    retry_policy=_UNTIL_THE_ANSWER_CHANGES)
                if self._ending_acted_on:
                    return
                if seen.status in ("merged", "closed"):
                    self._pr_end, self._unverified = seen.status, ""
                    return
                known, turns = seen.status, turns + 1
                self._unverified = (seen.why or "it did not say why") if (
                    known == "unreadable" and turns < _TURNS_SAID) else ""
                workflow.logger.warning("#%s: %s is %s%s", params.issue, pr_url, known,
                                        f" ({seen.why}) — asked again every minute"
                                        if seen.why else " again")
        except ActivityError as exc:
            if is_cancelled_exception(exc):
                return
            # THE QUESTION COULD NOT BE PUT. The watch's own looks still read the pull request
            self._ending_of, self._unverified = "", ""
            self._ask_again_at = workflow.now() + _ASK_AGAIN_AFTER
            workflow.logger.warning("#%s: whether %s ended cannot be asked on its own (%s) — the "
                                    "merge watch's own looks still read it", params.issue, pr_url,
                                    describe(exc))

    def _its_checks_still_run(self, ci: str) -> bool:
        """Whether the checks of a pull request a person holds have still to say, so that the next
        move may be the factory's: a red one is mended at once, in the place the job has. For the
        watch's quick window and no longer: a check that waits for a person says the same."""
        return ci == "pending" and workflow.now() - self._quick_from < _CI_FAST_WINDOW

    def _the_ending_is_acted_on(self) -> None:
        """ONE ENDING, ONE EFFECT: what saw it is acting on it, so no other wait wakes for it. The
        pull request stays named, so nothing begins to ask about it again, and the question still
        out is left to answer itself: it ends at its next look, and its answer is heard by nobody.
        Cancelled, it raced its own answer."""
        self._pr_end = self._unverified = ""
        self._ending_acted_on = True

    async def _or_it_ended[T](self, read: Coroutine[Any, Any, T]) -> T:
        """`read`'s answer — or `_ItEnded` the moment the pull request is seen to have ended, with
        the read left behind. The merge watch makes three reads a look, and on a slow day each took
        minutes: none of them has anything to say about a pull request that is over.

        Nothing is raced in a job that does not ask for the ending, so one whose history predates
        it issues exactly the commands it recorded."""
        if self._pr_end:
            read.close()
            raise _ItEnded
        if not self._ending_of:
            return await read
        work = asyncio.ensure_future(read)
        over = asyncio.ensure_future(workflow.wait_condition(lambda: bool(self._pr_end)))
        try:
            await workflow.wait([work, over], return_when=asyncio.FIRST_COMPLETED)
        finally:
            over.cancel()
        if not self._pr_end:
            return work.result()
        # LEFT, NOT CANCELLED: it reads and nothing else, and a cancellation that crosses its
        # answer on the way is an error the engine makes the whole step pay for. Its failure, if
        # it fails, is looked at so nobody is told of an exception nobody read
        work.add_done_callback(lambda done: done.cancelled() or done.exception())
        raise _ItEnded

    async def _pr_status(self, params: JobParams, pr_url: str) -> str:
        """Poll the PR's lifecycle state ("merged" | "closed" | "open"), DEGRADING a
        transient GitHub failure to "open" (keep waiting) rather than crashing the durable
        wait. A brief GitHub outage during a days-long merge watch must never fail an
        otherwise-healthy job — mirror check_ci_status's degrade-don't-crash posture (H1)."""
        try:
            return await workflow.execute_activity(
                check_pr_status,
                MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_RETRY,  # read-only, safe to retry
            )
        except Exception as exc:  # noqa: BLE001 — degrade, never crash an otherwise-healthy job
            # "open" keeps the job waiting, which is safe; but a PR that MERGED and cannot be read
            # waits until the timeout, so this must be visible rather than inferred from a slow job.
            workflow.logger.warning("#%s: PR status unreadable (%s) — assuming still open",
                                    params.issue, exc)
            return "open"

    async def _wait_for_merge(self, params: JobParams, pr_url: str) -> str:
        """Durably wait until the PR resolves — returns "merged", "closed" (a human closed it
        without merging), or "timeout" (merge_deadline_days elapsed). Auto-merge may be armed
        but pending CI; a human may merge days later. The poll widens after the first hour so a
        long wait stays under Temporal's history-event ceiling (C1)."""
        deadline = workflow.now() + timedelta(days=params.merge_deadline_days)
        start = workflow.now()
        while workflow.now() < deadline:
            status = await self._pr_status(params, pr_url)
            if status in ("merged", "closed"):
                return status
            elapsed = workflow.now() - start
            await workflow.sleep(_CI_POLL if elapsed < _CI_FAST_WINDOW else _CI_SLOW_POLL)
        return "timeout"

    async def _run_the_review_again(self, params: JobParams, pr_url: str,
                                    asked: CiDecision) -> str:
        """Run again the declared checks the table found without a verdict (#1206): `""` when the
        forge took every order, else the sentence saying why not, for the person who is asked.
        One attempt: a failure is the answer, said, not retried into a second dispatch."""
        said: list[str] = []
        for name in asked.declared or asked.checks:
            try:
                why = await workflow.execute_activity(
                    rerun_declared_check,
                    RerunCheckInput(project=params.project, pr_url=pr_url, name=name),
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=once(rerun_declared_check))
            except Exception as exc:  # said: the person asked is told why it was not re-run
                if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):
                    raise  # the worker went, not the forge: the next one runs this step again
                why = f"'{name}' could not be re-run ({str(exc)[:120]})"
            if why:
                said.append(why)
        return "; ".join(said)

    async def _decide_merge(
        self, params: JobParams, result: RunResult, kind: str, *,
        asked: CiDecision | None = None, heard: bool = False,
        met: ConflictRecord | None = None,
    ) -> tuple[str, str | None, bool]:
        """Park a stuck merge on a DecisionRequest with EXECUTABLE options and return
        (act, choice, answered-by-a-person) — held until a human/bot answers (no silent
        forever-wait; the factory acts on the choice). kind='behind' (busy-main starvation →
        wait / merge-now / skip), 'dirty' (conflict → resolve-then-recheck / skip) or 'check'
        (a blocking check no repair can settle → settle-then-recheck / skip, #184). A `dirty`
        with `met` is a conflict the passes settled and met again: the conflict's own question,
        whose answers need no git (#1303).

        `heard` is the loop's marker (`_ci_merge_loop`): only a loop that consumes a stored answer
        at its top may publish that this park hears `adjust` (#746), or the answer would sit
        unread and wake the park again at once. The act it returns then is `adjust`, which every
        call site reads as "go round the loop", where the pass runs."""
        n = (result.pr_url or "").rstrip("/").rsplit("/", 1)[-1]
        if kind == "check":
            # THE CHECK'S NAME AND ITS REMEDY ARE THE WHOLE MESSAGE, and both come from the
            # forge's row through the table (`asked.note`) — this method names no vendor and no
            # policy. Which of the two reasons it is picks only the question's first words.
            held = ", ".join(f"'{name}'" for name in (asked.checks if asked else [])) or "a check"
            why = (asked.why if asked else "") or PROCESS
            dr = DecisionRequest(
                stage="merge",
                question=(f"PR #{n} is held by {held}, which only a person can settle — what now?"
                          if why == PROCESS else
                          f"PR #{n} is held by {held}, failing with nothing a repair could act "
                          f"on — what now?"),
                context=(asked.note if asked else "") or
                        "A check that blocks this merge is failing and no repair can settle it.",
                options=[
                    DecisionOption(key="resume", label="I settled it — re-check",
                                   consequence="read the checks again and continue",
                                   recommended=True),
                    DecisionOption(key="skip", label="Skip this ticket",
                                   consequence="set the card aside; leave the PR for a human")],
                default="resume")
            note = ((asked.note if asked else "")
                    or "a check that blocks this merge needs a person")[:400]
        elif kind == "behind":
            dr = DecisionRequest(
                stage="merge",
                question=f"PR #{n} keeps falling behind a busy base — how should it land?",
                context="Other developers keep advancing the base, so auto-merge can't catch up.",
                options=[
                    DecisionOption(key="wait", label="Keep auto-updating & waiting",
                                   consequence="keep rebasing until it lands", recommended=True),
                    DecisionOption(key="merge", label="Merge it now",
                                   consequence="force the merge, bypassing the up-to-date gate"),
                    DecisionOption(key="skip", label="Skip this ticket",
                                   consequence="set the card aside; leave the PR for a human")],
                default="wait")
            note = "PR can't auto-merge — it keeps falling behind a busy base"
        elif met is not None:
            note = "the pull request conflicts with its base again, after its passes were used"
            dr = conflict_question.asked(result.ticket_id, met, params.language, context=note)
        else:  # dirty
            # THE CAUSE IS NOT ASSERTED, because the platform did not measure it (ADR-0049 D4).
            # `dirty` is the forge's word for *not mergeable right now*, and this said "a textual
            # merge conflict" about all of them. On a forge that is a directory on this machine it
            # is at least as often an edit in the person's own tree, a merge they left half done,
            # or a branch that is gone — and the forge writes its own sentence onto the pull
            # request for each. Naming a cause nobody read sends the reader to look for a conflict
            # that is not there.
            #
            # A NOTE IS NOT A COMMAND, so this needs no `workflow.patched`: activity inputs are
            # recorded rather than compared, and no command is added or removed.
            dr = DecisionRequest(
                stage="merge",
                question=f"PR #{n} cannot be merged as it stands — how should it proceed?",
                context="The forge reports it will not merge. It says why on the pull request; "
                        "the usual causes are a conflict with the base, or something in the way "
                        "in the working copy."
                        + (f" What the factory tried: {self._conflict_left}"
                           if self._conflict_left else ""),
                options=[
                    DecisionOption(key="resume", label="I cleared it — re-check",
                                   consequence="re-check mergeability and continue",
                                   recommended=True),
                    DecisionOption(key="skip", label="Skip this ticket",
                                   consequence="set the card aside; leave the PR for a human")],
                default="resume")
            note = "the forge will not merge this pull request as it stands"
        parked = RunResult(ticket_id=result.ticket_id, state=JobState.BLOCKED,
                           pr_url=result.pr_url, decision=dr, note=note,
                           stop=_a_stop(params, _HOLDS_THE_MERGE[kind],
                                        pull_request=result.pr_url,
                                        check=asked.checks if asked else "",
                                        tried={"update": _REBASE_MAX if kind == "behind" else 0,
                                               "pass": self._conflict_made
                                               if kind == "dirty" else 0}))
        self._merge_wait = None  # it's a DECISION now, not a passive wait
        self._at_merge = None       # …and the merge is looked at afresh once it is answered
        self._stopped = parked
        # THE TECH LEAD'S SESSION FIRST, but for a rule that only a person settles on the forge
        heard_here = self._hears_adjust(params, result, heard) if self._the_lead_is_first() else {}
        if not (kind == "check" and asked is not None and asked.why == PROCESS):
            came = await self._the_lead_hears_first(parked, heard_here)
            if came is not None:
                return came
            note = self._with_what_it_tried(note)
        else:
            self._lead_left = {}
        # THE SECOND SILENT DECISION (#71, found by the C-34 research and confirmed against
        # ADR-0038's own gap list, which names the merge GATE but not this path). This park
        # bypasses the lifecycle's park block, so it got neither the board move nor the channel
        # alert: a decision visible only to whoever happened to open the inbox, held for up to
        # ten years. The board move and the alert are mirrored here — the diagnosis is NOT,
        # deliberately: this is a question about how a PR should land, and there is nothing for
        # a tech-lead to investigate. New commands → their own patch guard (TMPRL1100).
        if workflow.patched("merge-decision-announces"):
            try:
                await workflow.execute_activity(
                    mark_needs_action,
                    HoldSyncInput(project=params.project, issue=params.issue,
                                  state=parked.state.value, note=note,
                                  stop=stops.told(parked.stop)),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=AGAIN)
            except Exception:  # noqa: BLE001 — the board move is additive; never block the park
                workflow.logger.warning(
                    "board not moved for the merge decision on #%s", params.issue)
            keys = " / ".join(f"*{o.key}*" for o in dr.options)
            await self._coord_say(
                tl_voice.say(tl_voice.NARRATION, "park.decision", params.language,
                             issue=params.issue, question=dr.question, note=note, keys=keys),
                "needs_action")
        return await self._wait_operator(
            "impediment", parked, _UNTIL_ANSWERED, "skip",
            hears=self._hears_adjust(params, result, heard),
            declared=tuple(asked.declared) if kind == "check" and asked else ())

    def _hears_adjust(self, params: JobParams, result: RunResult,
                      heard: bool) -> Mapping[str, object]:
        """What a merge-watch park publishes when it hears the merge gate's `adjust` (#746), or
        empty. A PULL REQUEST THAT WENT TO PEOPLE could not be sent back for a pass while its
        checks held it on a person's question: the gate was shut, and the park offered only
        `resume` and `skip`. Published here, the seam (`view.answer_merge_gate`) delivers the same
        sealed answer, and the loop spends the same budget the gate does.

        PATCHED although it adds no command of its own: what a woken park does next — the pass —
        is commands where a job parked before this recorded none, so the marker sits at the park
        and a job already waiting there replays without it and keeps refusing (TMPRL1100). Asked
        only where the loop can consume the answer (`heard`)."""
        if not (heard and workflow.patched("a-pull-request-that-went-to-people-hears-adjust")):
            return _HEARS_NOTHING
        return {"hears_adjust": True, "pr_url": result.pr_url,
                **self._what_the_gate_says_of_passes(params)}

    def _hears_adjust_at_a_stop(self, params: JobParams, parked: RunResult,
                                open_at: RunResult | None) -> Mapping[str, object]:
        """What any other stop with its pull request open publishes: that words given here go to
        the builder, one pass on that pull request. `open_at` is the result the watch goes back to
        with them; None, or of another pull request, and there is nothing to hand them to. Before
        this the only answer was `resume`, which ran again what had failed with nothing changed.

        WITH NO SUCH RESULT, the run itself stopped on the pull request of its branch (a rebase,
        a refused merge, a push): the words wait while the run finds it open again, and are the
        watch's then. A stop with no `branch` names no pull request (the end-to-end run's url).

        PATCHED, at the park, for `_hears_adjust`'s reason, and asked only where the watch can
        read the answer (`the-gate-is-heard-on-every-path`)."""
        if open_at is None:
            of_the_change = bool(parked.branch)
            marker = _A_STOP_OF_THE_RUN_HEARS_ADJUST
        else:
            of_the_change = open_at.pr_url == parked.pr_url
            marker = "a-stop-on-an-open-pull-request-hears-adjust"
        if not (parked.pr_url and of_the_change and not parked.documents_unfiled
                and workflow.patched(marker)
                and workflow.patched("the-gate-is-heard-on-every-path")):
            return _HEARS_NOTHING
        return {"hears_adjust": True, "pr_url": parked.pr_url,
                **self._what_the_gate_says_of_passes(params)}

    def _hand_over_the_words(self, pr_url: str) -> None:
        """Words given at a stop of the run (#1279) are the watch's to act on once the run has
        found their pull request open: it makes the one pass. Their seal was checked when they were
        given (`_wait_at_the_park`), so they are handed over as an answer already judged."""
        if self._words and self._words[0] == pr_url:
            _, self._held_pass, unchecked = self._words
            # (words a job took before they were checked at the park: the watch checks them)
            self._gate, self._words = unchecked or self._gate, None

    def _hears_merge(self, parked: RunResult) -> Mapping[str, object]:
        """What the park on a pull request whose last gates were red publishes (#574), or empty:
        that it hears `merge`, and the gates. IT IS AN OVERRIDE THERE, and the seam
        (`view.answer_merge_gate`) refuses one that does not say so, naming them. Before this the
        park refused every merge as "not waiting on a merge", so a person who had read the failure
        and judged it could only merge outside the factory.

        PATCHED, at the park, for `_hears_adjust`'s reason: what a woken park does next is commands
        a job parked before this never recorded. Asked only of a park it changes."""
        red = [v.name for v in parked.validations if not v.passed and not v.advisory]
        if not (red and parked.pr_url and parked.finished is not None
                and workflow.patched(_RED_GATES_HEAR_A_MERGE)):
            return _HEARS_NOTHING
        return {"hears_merge": True, "pr_url": parked.pr_url, "red_gates": red}

    def _it_moves_soon(self) -> bool:
        """SOMETHING JUST HAPPENED THAT MAKES THE PULL REQUEST MOVE SOON — a pass pushed a new
        head, a merge was ordered, its branch was updated — so the watch looks often again, for
        one `_CI_FAST_WINDOW` from now. Answers whether it does.

        THE WINDOW WAS COUNTED FROM WHEN THE GATE OPENED. A pull request that had waited hours for
        a person was past it for good, so the merge ordered after their pass was read a quarter of
        an hour later, with the project's only lane held by a card already merged.

        BOUNDED AS EVER: each opening is one window, and what opens one is a push, an update or an
        order, all of them counted or a person's. Nothing here happens to a pull request nobody
        touches, which goes back to the slow looks. PATCHED by the move (`_IT_MOVES_SOON`): the
        looks a running job recorded after an earlier move replay as they were."""
        self._moves += 1
        self._landing_itself = False            # another head, or another order about this one
        if not workflow.patched(f"{_IT_MOVES_SOON}-{self._moves}"):
            return False
        self._quick_from = workflow.now()
        return True

    async def _rest(self, nap: timedelta, heard: bool) -> None:
        """One nap inside the merge watch — cut short by a person's answer when this job can
        hear one (#184).

        `wait_condition`, NOT `sleep`, for the reason the gate's own wait states: a click followed
        by minutes of nothing reads as a broken button. The answer is not acted on here — the
        loop's next iteration re-reads the pull request and consumes it in ONE place, so a merge
        that landed meanwhile still wins over an answer about it.

        `heard` is the loop's marker, never evaluated here. A job that was in the loop before it
        keeps the plain `sleep`: the two are the same timer until somebody answers, and then this
        one cancels it — a command that job's history does not have."""
        if not heard and not self._ending_of:
            await workflow.sleep(nap)
            return
        # …or by the pull request ending on the forge (`_watch_the_ending`), in a job that asks
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(
                lambda: bool(self._pr_end) or self._the_lead_waits()
                or (heard and self._gate is not None), timeout=nap)

    async def _an_expired_build_is_run_again(self, params: JobParams, result: RunResult,
                                             pr_url: str, asked: CiDecision | None) -> str:
        """THE BASE MOVED UNDER A MERGE THAT WAITS ON ITS REQUIRED BUILD, and nothing runs that
        build again: the forge reads it as waiting its turn, for ever. Seen on a deployment: a
        person pressed Merge, another change landed while this one's build was starting, and the
        card said "waiting for CI / the merge" with nothing running and nobody told. What the gate
        says of it, or "".

        FOR A MERGE THAT IS LANDING, whoever ordered it, AND WHILE A PERSON DECIDES: they were
        waited for beside a build that would never be green, until they pressed Merge. Nothing is
        armed nor merged by it: the build runs, and they read what it says.

        WHILE A PERSON DECIDES, ON THE FIRST BASE THAT MOVED AND ON NO OTHER: a gate stands for
        days, every change that lands makes the result old again, and the builds nobody was about
        to merge on took the machines the other cards were waiting for. When the base moves once
        more the gate says that the order asks for it, and the order does (`_another_order`).

        AT THE SECOND LOOK THAT READS THE SAME, because a build the forge is about to start reads
        like one it will never start; where a merge is landing the first look opens the quick
        window, so the second is two minutes away. A person's gate keeps its own pace: it stands
        for days, and a base that moves all day would keep it quick past the history the engine
        keeps. BOUNDED by what the build ran on and by the head, then a person is told, once for
        the head, what they can do; a merge that was ordered stands, and goes in if that build
        passes.

        ASKED ONLY ON A READING OF `expired`, a field no older history carries, so a job in flight
        replays as it recorded, and a card whose build stands is asked nothing more. The gate's part
        is PATCHED by its look (`_A_PERSONS_GATE_ASKS_TOO`) until one is under it."""
        if asked is None:
            return self._expired_said
        seen, self._expired = self._expired, asked.expired
        if not result.auto_merge:
            if self._expired and not self._gate_asks:
                self._gate_looks += 1
                self._gate_asks = workflow.patched(f"{_A_PERSONS_GATE_ASKS_TOO}-{self._gate_looks}")
            if not (self._expired and self._gate_asks):
                self._expired_said = ""     # it runs, or its result is there for them to read
                return ""
        if not self._expired:
            return self._expired_said       # it runs again, or passed: what was asked stands
        head = self._expired.partition("..")[0]
        said, why = "build.expired", ""
        elsewhere = any(a.startswith(f"{head}..") and a != self._expired for a in self._asked_again)
        if (elsewhere and not result.auto_merge
                and workflow.patched(f"{_A_PERSONS_GATE_ASKS_ONCE}-{len(self._asked_again)}")):
            said = "build.expired.at_the_order"
        elif self._expired != seen:
            if result.auto_merge:
                self._it_moves_soon()
        elif (self._asked_again.count(self._expired) >= _AN_EXPIRED_BUILD_IS_ASKED_FOR
              or sum(a.startswith(f"{head}..") for a in self._asked_again)
              >= _ONE_HEADS_BUILDS_ARE_ASKED_FOR):
            said = "build.expired.yours"
            if self._expired_told != head:
                self._expired_told = head
                await self._say_who_acts("build.expired.card")
                await self._coord_say(tl_voice.say(
                    tl_voice.NARRATION, "build.expired.notice", params.language,
                    issue=params.issue, pr=pr_url), "needs_action")
        else:
            self._asked_again += (self._expired,)
            try:
                why = await workflow.execute_activity(
                    run_the_expired_build_again,
                    MergeCheckInput(project=params.project, pr_url=pr_url),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            except ActivityError as exc:
                if not workflow.patched(_A_SILENT_FORGE_KEEPS_THE_WATCH):
                    raise
                why = describe(exc, limit=200) or "no answer"
            said = "build.expired.refused" if why else "build.expired.asked"
        self._expired_said = tl_voice.say(tl_voice.NARRATION, said, params.language, why=why,
                                          at=f"{workflow.now():%H:%M}")
        return self._expired_said

    def _another_order(self) -> None:
        """A MERGE WAS ORDERED: an expired build is asked for afresh, and told of afresh.

        AND A LOOK MADE BEFORE THE ORDER IS NOT THE FIRST OF THE TWO: an order can make the forge
        start that build by itself, and it was asked for within seconds, beside the one that was
        starting. PATCHED by the order, and asked only where such a reading stands."""
        self._asked_again, self._expired_said, self._expired_told = (), "", None
        if self._expired and workflow.patched(f"{_AN_ORDER_FORGETS_THE_READING}-{self._moves}"):
            self._expired = ""

    async def _answer_the_threads(self, params: JobParams, pr_url: str,
                                  answers: Sequence[ThreadAnswer] = ()) -> None:
        """The review threads a pass answered get their reply, and are resolved where they may be
        (#1273). What the forge refused is kept for the next poll; nothing here stops the watch.

        A LATER PASS'S ANSWER TO A THREAD REPLACES THE EARLIER ONE, an `open` one too: it carries no
        reply, and a pass that was given the thread again and left it open takes back a "fixed" the
        forge has not yet accepted.

        UNDER A MARKER, asked only where there is an answer to make: a history whose passes carry
        `threads` and which has no step for them was recorded by a worker that did not have this
        one, and replays without it (the result alone would not tell the two apart)."""
        latest = {a.id: a for a in (*self._threads_left, *answers)}
        self._threads_left = [a for a in latest.values() if a.reply]
        if not self._threads_left or not workflow.patched(_ANSWER_THE_THREADS):
            return
        try:
            self._threads_left = await workflow.execute_activity(
                answer_review_threads,
                AnswerThreadsInput(project=params.project, pr_url=pr_url,
                                   answers=self._threads_left),
                start_to_close_timeout=timedelta(minutes=5), retry_policy=_RETRY)
        except ActivityError as exc:
            workflow.logger.warning("#%s: %d review thread(s) could not be answered (%s) — tried "
                                    "again at the next poll", params.issue,
                                    len(self._threads_left), exc)

    async def _the_mergeable_state(self, params: JobParams, result: RunResult, pr_url: str) -> str:
        """`pr_mergeable_state`, and the named check that rides on it (#1200).

        THE RESULT RIDES ON ONE ASK, NOT ON EVERY POLL. A pull request that waits on a person is
        read every few minutes for up to the merge deadline, and the history keeps every poll's
        input; the job's result is ~2 KB of it (measured 2026-12-17, 2154 bytes against under 300
        for a poll without it). So a poll carries only the word that NOT VERIFIED alone holds the
        job (`a_check_may_settle`, of the result alone), and the result goes only on the ask made
        after the poll answered that the project's check passed on the head. A result held by
        something no check settles is said once (`held`) and not asked again in this job.

        Commands follow recorded answers alone, so a history replays as it ran; the input is not
        compared on replay. A conflict with the main line that the card's own run on it met is
        answered without asking the forge, until a pass pushed or a person says they cleared it."""
        if self._both_changed:
            return "dirty"
        may = (not result.auto_merge and not self._no_check_settles
               and a_check_may_settle(result))
        may = may and not self._after_a_pass  # after a pass no check settles the merge either
        said = await self._or_it_ended(workflow.execute_activity(
            pr_mergeable_state,
            MergeCheckInput(project=params.project, pr_url=pr_url, may_settle=may, with_head=True),
            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY,
        ))
        if said == THE_NAMED_CHECK_PASSED:
            said = await self._or_it_ended(workflow.execute_activity(
                pr_mergeable_state,
                MergeCheckInput(project=params.project, pr_url=pr_url, may_settle=True,
                                result=result),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY,
            ))
        if said == HELD_WHATEVER_A_CHECK_SAYS:
            self._no_check_settles = True
        # `held` and `passed` reach the arms below as they are: only a job a person merges is
        # asked them, and every arm but `behind`, `dirty` and the named check's own waits for it
        return said

    async def _ci_merge_loop(self, params: JobParams, result: RunResult) -> RunResult:
        """Watch an open PR until it merges, reacting to CI (ADR-0004) — for BOTH paths:
        - auto-merge: `--auto` (armed by the machine) merges once CI is green; we confirm it.
        - human-review: the merge is a human's call; we just wait for it — but keep the PR
          healthy by repairing a red CI meanwhile.
        Either way a red CI triggers a bounded repair (react, don't block). The workflow stays
        RUNNING until the merge. It holds its place in the lane while the factory has something to
        do or the merge is armed (ADR-0007: the next ticket builds on a base that includes this
        one), and none while a person has to merge it (ADR-0065). Only an unfixable CI (after
        the cap) or the merge deadline holds for a human. Durable: a minutes-to-days wait never
        burns a worker or gets lost on a restart."""
        deadline = workflow.now() + timedelta(days=params.merge_deadline_days)
        self._quick_from, self._landing_itself = workflow.now(), False
        pr_url = self._watched_pr = result.pr_url or ""
        attempts = 0
        pause_resumes = 0
        rebases = 0  # times we've auto-updated a BEHIND PR (bounded by _REBASE_MAX)
        # the failure the last repair pass changed nothing for, and what it said about it
        unmoved: tuple[CiDecision | None, str] = (None, "")
        conflicts = 0  # passes given to a pull request in conflict (bounded, _CONFLICT_PASS_MAX)
        met: ConflictRecord | None = None       # and what the last of them settled
        quiet_since = None  # since when no check has reported on the PR (#184), or None
        # A DECLARED REVIEW CHECK WAITED ON (#1206): the head whose review is awaited and since
        # when; when a re-run was ordered and what the forge said of it. State, not commands.
        waiting_head, waiting_since = "", None
        rerun_at, rerun_said = None, ""
        if self._bounds_kept is not None:  # the same watch, on another worker (#1125)
            deadline, attempts, pause_resumes, rebases, conflicts = self._bounds_kept
            self._bounds_kept = None
        settling = False    # its turn is for a merge a named check settles (#1324)
        while workflow.now() < deadline:
            self._in_hand = None  # whatever was asked for was acted on
            self._bounds = (deadline, attempts, pause_resumes, rebases, conflicts)
            if await self._its_time_is_over(result):
                return self._stopped
            self._watch_the_ending(params, pr_url)
            status = await self._or_it_ended(self._pr_status(params, pr_url))
            if status == "merged":
                result.state = JobState.MERGED
                await self._a_person_merged_it(params, result)
                return result
            if status == "closed":
                # A human CLOSED the PR without merging (ADR-0007: "until it merges OR is
                # closed"). Stop watching NOW — polling to the merge deadline would freeze the
                # single-slot floor for up to 14 days on a PR that will never land.
                #
                # AND END THE JOB, NOT PARK IT (#766): the close IS a person's decision, and the
                # park that followed held the lane for a person to answer it again. PATCHED,
                # because the ending settles where the park marked and waited (TMPRL1100).
                if workflow.patched(_A_CLOSE_ENDS_THE_WATCH):
                    return await self._the_pr_ended_outside(params, pr_url, status=status)
                return RunResult(
                    ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
                    note="PR was closed without merging — needs a human",
                    stop=_a_stop(params, stops.CLOSED_OUTSIDE, pull_request=pr_url),
                )
            await self._answer_the_threads(params, pr_url)  # what an earlier try left undone
            await self._a_person_pushed(params, result, pr_url)
            if self._turn_wanted or (
                    self._turn is not None and not result.auto_merge and not settling):
                # others waited long, or the merge is a person's now: nobody waits behind either
                await self._gives_up_its_turn(params)
            if (result.merges_in_turn and result.auto_merge and not self._merged_in_turn
                    and self._gate is None and self._held_pass is None):
                over = await self._merges_in_its_turn(params, result, pr_url)
                if over is not None:
                    return over
                continue
            # WHAT THE CHECKS ARE, NOT ONLY THAT ONE IS RED (#184). `check_ci_status` answers one
            # word, and `failure` went straight to a repair below — so on a live Azure DevOps
            # deployment a rejected OPTIONAL policy (work-item linking, on a team that links none)
            # sent two paid agent passes at a reviewed pull request with no build and no log, and
            # parked every card `CI still failing`. `read_ci_checks` brings back the one table's
            # decision (`contracts/checks.py`): repair only a blocking check about the code that
            # has a failing log; ask a person about a blocking check only a person settles, or
            # one with nothing to act on; and let a non-blocking check change nothing.
            #
            # PATCHED because it is a different ACTIVITY on a loop that has jobs sitting in it for
            # up to fourteen days: a history recorded before this replays `check_ci_status`, and
            # must keep finding it (TMPRL1100). Those jobs are not left on the old reading — the
            # old activity answers from the same table now, and `repair_ci` asks it again before
            # it launches anything.
            asked: CiDecision | None = None
            holds_it = self._main_holds(result)
            try:
                if holds_it or self._both_changed:
                    ci = "unread"   # they are of the main line as it was, and nobody reads that
                elif workflow.patched("checks-are-read-for-what-they-are"):
                    asked = await self._or_it_ended(workflow.execute_activity(
                        read_ci_checks,
                        MergeCheckInput(project=params.project, pr_url=pr_url),
                        start_to_close_timeout=timedelta(minutes=2),
                        retry_policy=_RETRY,  # read-only
                    ))
                    # `failure` below means REPAIR, and only the table says that.
                    ci = "failure" if asked.action == REPAIR else (
                        "asked" if asked.action == ASK else asked.verdict)
                else:
                    ci = await self._or_it_ended(workflow.execute_activity(
                        check_ci_status,
                        MergeCheckInput(project=params.project, pr_url=pr_url),
                        start_to_close_timeout=timedelta(minutes=2),
                        retry_policy=_RETRY,  # read-only
                    ))
            except Exception as exc:  # noqa: BLE001
                workflow.logger.warning(
                    "#%s: CI status unreadable (%s) — treating as pending. The red-CI REPAIR "
                    "trigger is dormant while this is true; if the App is missing Checks:read, a "
                    "failing build will never be repaired, it will just never be noticed.",
                    params.issue, exc)
                # Can't read CI status (e.g. the bot App lacks Checks:read) — DEGRADE, never
                # crash: treat as pending and lean on the merge check above. The happy path
                # (--auto merges on green → the status check catches it) still completes; only
                # the red-CI *repair* trigger is dormant until CI is readable. (ADR-0004:
                # react/degrade, don't crash — a failed status read must not fail the job.)
                ci = "unknown"
            # NOTHING RAN IS NOT GREEN (#184). `none` meant both "nothing looked at this pull
            # request" and "what looked at it gates nothing", and the self-heal below merged on
            # both — on a pull request a second old, "mergeable NOW, every required check passed"
            # of a forge that had checked nothing. The table now answers `none` for the first case
            # alone (`advisory` is the second), and the watch waits on it: the machine does not
            # merge it by itself, the card says no check has reported, and past
            # `_NOTHING_RAN_GRACE` it says nothing ran and hands the merge to a person.
            #
            # PATCHED, because withholding the self-merge runs a wait where a job already in this
            # loop recorded a `force_merge_pr` (TMPRL1100). Asked only on a reading of nothing, so
            # a job that never meets one records no marker. What it withholds is a field, read
            # below: `quiet_since` and the note are state, not commands.
            #
            # A FORGE WITH NO CI IS NOT WAITED ON (review of #320): its `none` is its whole answer
            # (`nothing_expected`, the local forge), so a local job still merges itself. The field
            # is False in every history recorded before it, which replays exactly as it ran.
            unverified = (asked is not None and asked.verdict == NOTHING_RAN
                          and not asked.nothing_expected
                          and workflow.patched("nothing-ran-is-not-green"))
            quiet_since = (quiet_since or workflow.now()) if unverified else None
            # A PERSON'S ANSWER IS HEARD ON EVERY PATH, BEFORE ANYTHING IS DONE ABOUT THE CHECKS
            # (#184). The gate is published as soon as the watch begins and `human_merge_gate`
            # stores the answer — but the only place that READ it sat at the bottom of the branch
            # the loop takes when the checks are NOT red. While they were red the loop went
            # repair → sleep → re-check → repair and after `_CI_REPAIR_MAX` returned `CI still
            # failing … needs a human` without ever reading what the human had already said: a
            # Discard that closed nothing and a Merge that merged nothing, both accepted and
            # confirmed. The same held, for shorter, behind a branch update and a refused
            # self-merge. So a stored answer is consumed HERE, after the reads and before the act:
            # it pre-empts a pending repair, and every nap below wakes for it.
            #
            # AFTER THE READ, NOT BEFORE IT: an answer that arrives while the checks are being
            # read must still stop the repair that read would have launched.
            #
            # PATCHED, because consuming an answer here runs commands (a merge, a close, a pass)
            # where a job already in this loop recorded a repair, and a nap an answer cuts short
            # cancels a timer its history let run (TMPRL1100). MEASURED, because it decides what a
            # replay test can prove: with nobody answering the two arms write the SAME history —
            # a `wait_condition` with a timeout is one timer, like the `sleep` it replaces — and
            # they diverge only where an answer was recorded. Such a job replays `False`, keeps
            # the old sequence, and SAYS SO on the path where it cannot hear (`cannot_hear`).
            heard = (workflow.patched("the-gate-is-heard-on-every-path")
                     and (self._merge_wait or {}).get("gate_live") is not False)
            if self._hand is not None and (self._held_pass is not None
                                           or not (heard and self._gate is not None)):
                # THE TECH LEAD'S OWN HAND: after an answer somebody is giving now, before one the
                # job kept from earlier, and before anything is done about the checks
                answered = await self._the_leads_hand_is_on_it(params, result, pr_url)
                if answered is not None:
                    return answered
                continue
            if self._held_pass is not None:
                # THE PASS A WORKING TREE HELD, RUN AGAIN ON RESUME (#623), at the place a stored
                # answer is, and before it: after the checks are read and before anything is done
                # about them. No seal is asked for: it was checked when the person answered.
                held, self._held_pass = self._held_pass, None
                answered = await self._answer_merge_gate(params, result, pr_url, held=held)
                if answered is not None:
                    return answered
                continue
            if heard and self._gate is not None:
                answered = await self._answer_merge_gate(params, result, pr_url)
                if answered is not None:
                    return answered
                continue
            if self._aside:
                # …SET ASIDE BY THE TECH LEAD, when no person answered first
                aside, self._aside = self._aside, ""
                if not result.auto_merge:
                    self._skipped = True    # the job ends here: no park outside for the same thing
                    return await self._skip(
                        params, result,
                        f"{aside} set it aside while its merge waited for a person. {pr_url} stays "
                        f"open as it is, and the next job on the card goes back to it",
                        by_a_person=True)
            if holds_it:
                answered = await self._it_waits_for_main(params, result, pr_url)
                if answered is not None:
                    return answered
                continue
            if asked is not None and ci == "asked":
                # A BLOCKING CHECK NO REPAIR CAN SETTLE: a rule a person settles on the forge (a
                # linked work item, a required reviewer, a CLA), or a red check with no failure
                # log to act on. ADR-0004's own rule — "whatever needs a human, ask" — so it is
                # ASKED, with the check's name and its remedy, the way a pull request that will
                # not merge is: inside the watch, so the answer goes back to reading the checks
                # and not through an agent pass. No agent runs and no repair attempt is spent.
                if asked.why in (STALE, INCONCLUSIVE) and (
                        asked.why == INCONCLUSIVE or attempts > 0) and workflow.patched(
                            "a-review-check-is-waited-for-and-re-run"):
                    if asked.why == STALE:
                        # THE REVIEW OF THE HEAD A REPAIR PUSHED IS STILL TO COME (#1206): its
                        # status is red and its comment still names the old head, whose verdict
                        # is no evidence. Waited for, bounded, and restarted by a head that moves.
                        if waiting_since is None or asked.head != waiting_head:
                            waiting_head, waiting_since = asked.head, workflow.now()
                        waited = workflow.now() - waiting_since < _FINDINGS_WAIT
                        said_now = "waiting for the review of the head the repair pass pushed"
                    else:
                        # A VERDICT WITH NO FINDINGS IS RUN AGAIN ONCE, NEVER REPAIRED (#1206)
                        if rerun_at is None:
                            rerun_said = await self._run_the_review_again(params, pr_url, asked)
                            rerun_at = workflow.now()
                        waited = (not rerun_said
                                  and workflow.now() - rerun_at < _FINDINGS_WAIT)
                        said_now = "the review was run again — waiting for its verdict"
                        asked = asked.model_copy(update={"note": (
                            f"{asked.note} " + (
                                f"The factory ran it again and could not: {rerun_said}."
                                if rerun_said else
                                "The factory ran it again once and it still has no verdict."))})
                    if waited:
                        self._merge_wait = {"pr_url": pr_url, "auto": bool(result.auto_merge),
                                            "note": f"{said_now} ({', '.join(asked.checks)})"}
                        await self._rest(_CI_POLL, heard)
                        continue
                act, choice, by_a_person = await self._decide_merge(
                    params, result, "check", asked=asked, heard=heard)
                if act == "skip" or choice == "skip":
                    return await self._skip(
                        params, result,
                        "a check only a person can settle is holding the PR — skipped by operator",
                        by_a_person=by_a_person)
                # A PERSON'S ANSWER STARTS THE WAIT OVER (#1206, review of #1334). The wait and the
                # re-run were cleared only by a repair or a head that moved, so a `resume` after the
                # 45 minutes met the same stale or inconclusive read and asked again at the next
                # look, with nothing waited for and nothing re-run. Now, as on a new head: a stale
                # review is waited for again, and an inconclusive one is run again once more — the
                # person's answer is the go-ahead for one more try, and each try is theirs. State,
                # not commands: it is read only inside the patched branch above.
                waiting_head, waiting_since, rerun_at, rerun_said = "", None, None, ""
                continue  # 'resume' → read the checks again (the person settled it)
            if ci == "failure":
                # THE SAME FAILURE IS ANSWERED ONCE: a pass read it, changed nothing and said why,
                # the check ran again and is red with the same log. Another pass was paid for the
                # same answer; it goes where the spent passes send it, now, with that answer.
                if attempts >= _CI_REPAIR_MAX or (
                        ci_park.same_failure(unmoved[0], asked)
                        and workflow.patched(_A_FAILURE_IS_ANSWERED_ONCE)):
                    return RunResult(
                        ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
                        # THE FAILING CHECKS, WITH THEIR STEP, LINK AND LOG LINES (#1022): the
                        # typed `asked` was in hand and the note dropped it, so nobody could say
                        # what failed. The first line is the old sentence, unchanged.
                        note=ci_park.note(attempts, asked, answer=unmoved[1]),
                        # THE PARK SAYS WHAT IT IS (see `RunResult.hold_cause`). The repair passes
                        # are spent and the checks are still red: that is the change's problem and
                        # an engineer's, and no rule in the classifier matched this sentence — it
                        # escalated as `unknown`, saying "I could not identify the cause" about a
                        # hold whose cause the watch knew exactly. A FIELD on the result, which an
                        # in-flight job simply carries as "" (ADR-0001 D-16).
                        hold_cause=CAUSE_CODE,
                        stop=_a_stop(params, stops.CHECKS_RED, pull_request=pr_url,
                                     check=asked.checks if asked else "",
                                     tried={"repair": attempts}),
                        # …AND WHICH DECLARED REVIEW CHECKS THE BUDGET WAS SPENT ON (#1206): the
                        # one park whose findings exist, so the tech lead's diagnosis is told they
                        # are in the declared comment and never suggests `skip`. A field, like
                        # `hold_cause`: the diagnosis's INPUT changes, and no command.
                        declared_checks=list(asked.declared) if asked is not None else [],
                    )
                go, answered = await self._its_turn(params, result)
                if answered is not None:
                    return answered
                if not go:
                    continue
                attempts += 1
                rerun_at, rerun_said = None, ""  # a new head's review is run again on its own
                # THE REVIEWER READ THE OLD DIFF (#153) — a repair pass rewrites the pull request,
                # so the verdict stops describing it the moment this activity pushes.
                self._the_reviewed_code_is_gone(
                    f"a CI-repair pass rewrote the pull request (attempt {attempts})")
                # THE MACHINE HOLDS IT WHILE IT REWRITES (#151, and now here — #184). The gate
                # stayed published as answerable through the whole repair pass, so a Merge would
                # have landed whatever the agent had pushed so far. `working` is what every
                # surface and `gate_cannot_hear` already read for an `adjust` pass. A FIELD, not a
                # command, so it is true for a job already in this loop as well.
                self._merge_wait = {"pr_url": pr_url, "auto": bool(result.auto_merge),
                                    "working": True,
                                    "note": f"a check that blocks the merge is failing — "
                                            f"repair pass {attempts} of {_CI_REPAIR_MAX}"}
                before = self._a_pass_may_push(result, A_REPAIR_PASS)
                rep = await workflow.execute_activity(
                    repair_ci,
                    CiRepairInput(
                        project=params.project, issue=params.issue,
                        pr_url=pr_url, sandbox=params.sandbox, attempt=attempts,
                        done_again=self._done_again,
                        change=params.change,  # #448 slice 4: the branch of this change
                        correlation_id=params.correlation_id,
                        may_be_old=self._old_reds < _OLD_REDS_ARE_RUN_AGAIN,
                        main_in=self._main_comes_in(),
                        branch_prefix=params.branch_prefix,
                    ),
                    start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                    heartbeat_timeout=timedelta(seconds=120),
                    retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(repair_ci)),
                )
                await self._the_pass_is_back(params, result, pr_url, rep, before, A_REPAIR_PASS)
                # THE PASS IS OVER, so the gate is a question again — for a job that can hear the
                # answer. One that cannot (it was in this loop before the marker above) says so
                # instead: `cannot_hear` is read at the one seam every surface answers through
                # (`view.gate_cannot_hear`), so no button is offered over a path that reads none.
                # …AND NO PASS IS SAID TO BE OVER WHERE NONE WAS MADE: the failed jobs were only
                # asked to run again, or nothing was red any more, and no agent answered.
                no_pass = (rep.state == JobState.PR_OPEN and rep.code_changed is False
                           and not rep.repair_answer)
                self._merge_wait = {
                    "pr_url": pr_url, "auto": bool(result.auto_merge),
                    "note": tl_voice.say(
                        tl_voice.NARRATION, "wait.no-pass" if no_pass else "wait.pass-over",
                        params.language, attempt=attempts),
                    **({} if heard else {"cannot_hear": _DEAF_WHILE_RED}),
                }
                self._reviewed_again(rep)  # the pass's own reading of what it pushed (#155)
                self._the_reviewed_code_is_still_here(rep)  # …or nothing was pushed at all (#179)
                if rep.waits_for_main is not None:
                    # THE MAIN LINE IS WHAT IS RED: no agent ran, and no attempt is counted
                    attempts -= 1
                    if rep.waits_for_main.then:     # it was, and is green since: run again on it
                        self._checks_are_old, self._old_reds = True, self._old_reds + 1
                        continue
                    result.waits_for_main = rep.waits_for_main
                    result.base_red = list(rep.base_red)
                    continue
                # only a pass that ran and measured "nothing changed" has answered the failure
                unmoved = ((asked, rep.repair_answer)
                           if rep.code_changed is False and rep.repair_answer else (None, ""))
                await self._answer_the_threads(params, pr_url, rep.threads)
                if rep.state == JobState.PAUSED:
                    # The agent hit a usage limit DURING the CI repair. SAME single-line
                    # semantics as the main path (ADR-0010): a VISIBLE park (awaiting_action)
                    # that auto-retries on the backoff, with the operator able to Retry-now or
                    # Skip — never a blind sleep the panel can't see or act on. A pause does
                    # NOT consume a repair attempt.
                    ended = await self._a_pass_waits_out_its_limit(
                        params, result, rep, pause_resumes, "CI repair")
                    if ended is not None:
                        return ended
                    pause_resumes += 1
                    attempts -= 1
                    continue
                # the repair couldn't proceed (agent auth stopped / needs refinement) → hand back
                if rep.state in (JobState.ON_HOLD, JobState.NEEDS_REFINEMENT):
                    if rep.merge_refused:
                        # THE REPAIR ASKED THE TABLE AND LAUNCHED NOTHING (#184): what is red is a
                        # person's to settle. The pull request is as it was, so a resume goes back
                        # to THIS watch rather than through a whole agent pass — the same mark and
                        # the same state the refused merge uses. State, not a command: a history
                        # from before this carries `False` here and replays as it recorded.
                        self._refused_merge = result
                    return rep
                # A NEW HEAD ON A PULL REQUEST A PERSON HOLDS IS READ AND DECIDED ON (the stop of
                # 2026-12-12) — the same path an adjust takes
                if rep.code_changed:
                    pushed = _the_head_a_pass_pushed(rep)
                    if pushed:
                        result.merge_head = pushed
                        self._the_factory_moved_the_head = False
                    else:
                        self._the_factory_moved_the_head = True
                    self._it_moves_soon()
                    answered = await self._a_new_head_is_read(
                        params, result, pr_url,
                        why=f"a repair pass pushed to the pull request (attempt {attempts})",
                        named=rep.named_tests or ())
                    if answered is not None:
                        return answered
                await self._rest(_CI_POLL, heard)  # let the re-pushed CI start before re-checking
            else:  # CI isn't failing — but the PR may still be unable to MERGE; keep it FRESH
                # THE NAMED CHECK RIDES ON THIS READ (#1200): it answers `settled` when the check
                # the project names passed on the head and nothing else holds the merge
                # (`_the_mergeable_state`). NOT a `patched()` gate and NOT an activity of its own:
                # a gate memoises the answer a replay gave and never fires for a job already
                # parked, and a second activity would grow the history of every project at every
                # poll.
                mstate = await self._the_mergeable_state(params, result, pr_url)
                # THE HEAD THE NAMED CHECK PASSED ON, which the merge below is pinned to (#1200)
                settled_head = settled_at(mstate)
                # ...AND THE HEAD A CLEAN/UNSTABLE READ WAS ACTUALLY MADE ON: the self-heal below
                # merges that commit and no other, so a push after the read is refused, not merged
                mstate, state_head = mergeable_state_at(mstate)
                settled = bool(settled_head)
                if settled:
                    mstate = "clean"  # it is the forge's `clean` first: every arm below reads that
                if settled and result.read_commit is not None:
                    # THE CHECK'S WORD IS FOR THE COMMIT IT PASSED ON: it decides a merge of the
                    # commit that was read, made by the one arm below, and of no other
                    result.auto_merge, settled = settled_head == result.read_commit, False
                if mstate == "behind":
                    # Busy-main starvation: other developers advanced the base, so auto-merge
                    # stalls. Bring the PR up to date so it can land — SELF-HEAL, bounded. Past
                    # _REBASE_MAX we stop the silent loop and ASK a human with EXECUTABLE options
                    # (owner: no forever-wait; the factory acts on the choice), then keep going.
                    if rebases >= _REBASE_MAX:
                        act, choice, by_a_person = await self._decide_merge(
                            params, result, "behind", heard=heard)
                        if act == "skip" or choice == "skip":
                            return await self._skip(
                                params, result,
                                "PR kept falling behind — skipped by operator",
                                by_a_person=by_a_person)
                        if choice == "merge":  # human chose: force it in now
                            if await self._it_is_forced_in(params, result, pr_url):
                                self._it_moves_soon()
                        rebases = 0  # 'wait' (or after a force-merge attempt) → reset + keep going
                        continue
                    rebases += 1
                    self._merge_wait = {"pr_url": pr_url, "auto": bool(result.auto_merge),
                                        "note": f"behind the base — updating branch ({rebases})"}
                    updated = await workflow.execute_activity(
                        update_pr_branch,
                        MergeCheckInput(project=params.project, pr_url=pr_url),
                        start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY,
                    )
                    if updated:
                        # THE HEAD THE UPDATE LEFT IS PINNED NOW when the activity could name it;
                        # an old history's `True`, or an unreadable head, falls back to the next
                        # clean read's head as before (#1303)
                        moved = (updated if isinstance(updated, str) and updated != "updated"
                                 else "")
                        if moved:
                            result.merge_head = moved
                            self._the_factory_moved_the_head = False
                        else:
                            self._the_factory_moved_the_head = True
                        self._left_since.append(moved)
                        self._it_moves_soon()
                    await self._rest(_CI_POLL, heard)  # let the update re-trigger CI
                elif mstate == "dirty":
                    # A CONFLICT WITH THE BASE GETS ONE BUILDER PASS, as it does where the card is
                    # built (ADR-0065: other cards land while this one waits); what it leaves is a
                    # person's to settle (resolve-then-recheck / skip), never a silent hold.
                    sent, answered = await self._the_base_is_brought_in(params, result, pr_url)
                    if answered is not None:
                        return answered
                    if sent:
                        continue
                    # A CONFLICT IS THE FACTORY'S TO SETTLE BEFORE IT IS A PERSON'S (#1303): the
                    # merge step's own pass, on the pull request as it stands. A pass that pushed
                    # goes back to the checks; one that found nothing to settle (the forge says
                    # `dirty` of more than conflicts) leaves the question below as it was. PATCHED:
                    # a job already parked on that question replays it, and answers as before. ONLY
                    # WHERE THE PASS ABOVE IS NOT MADE: a job that made these goes on making them.
                    if (not self._conflict_passes and conflicts < _CONFLICT_PASS_MAX
                            and workflow.patched(_A_CONFLICT_IS_SETTLED_BY_A_PASS)):
                        conflicts += 1
                        rep = await self._a_conflict_pass(params, result, pr_url, conflicts)
                        met = rep.conflicts[-1] if rep.conflicts else None
                        if rep.state == JobState.PAUSED:
                            ended = await self._a_pass_waits_out_its_limit(
                                params, result, rep, pause_resumes, "a conflict pass")
                            if ended is not None:
                                return ended
                            pause_resumes += 1
                            if not rep.code_changed:
                                conflicts -= 1
                                continue
                        if rep.state == JobState.ON_HOLD:
                            # a resume of a hold from the pass comes back to this watch
                            self._refused_merge = result if rep.merge_refused else None
                            return rep
                        if rep.code_changed and rep.review is None:
                            # nothing was written but the base's, or the review paused: where a
                            # person holds the merge, a new head is read (a no-op elsewhere)
                            answered = await self._a_new_head_is_read(
                                params, result, pr_url,
                                why="a conflict pass pushed to the pull request",
                                gates=rep.validations, named=rep.named_tests or ())
                            if answered is not None:
                                return answered
                        if rep.code_changed is not False:  # pushed, or broke and may have
                            self._it_moves_soon()
                            await self._rest(_CI_POLL, heard)  # let the checks of the push start
                            continue
                    # What the pass could not settle, or a cause that is no conflict: ASK a human
                    # (resolve-then-recheck / skip) rather than silently hold.
                    act, choice, by_a_person = await self._decide_merge(
                        params, result, "dirty", heard=heard, met=met)
                    if act == "skip" or choice == "skip":
                        return await self._skip(
                            params, result,
                            "PR conflicts with the base — skipped by operator",
                            by_a_person=by_a_person)
                    if act == "resume":
                        self._it_moves_soon()   # they say they cleared it: the branch was updated
                        conflicts, met = 0, None    # or asked for it to be tried again
                        self._conflict_passes = 0
                    self._both_changed = False
                    continue  # 'resume' → re-check mergeability (human resolved the conflict)
                elif (result.read_commit is not None and result.auto_merge
                      and mstate in ("clean", "unstable")
                      and (asked is not None or workflow.patched(_CHECKS_NOBODY_CAN_READ))
                      and (not unverified or workflow.now() - quiet_since >= _NOTHING_RAN_GRACE)):
                    answered = await self._the_commit_that_was_read_is_merged(
                        params, result, pr_url, asked, heard)
                    if answered is not None:
                        return answered
                elif settled and not result.auto_merge and not unverified:
                    # A CHANGE THE FACTORY'S OWN REVIEW COULD NOT VERIFY, AND THE CHECK THE
                    # PROJECT NAMES AS ITS VERIFIER PASSED ON THE HEAD (#1200). It went to a person
                    # for that one reason and every other hold is clear; the check is the
                    # verification the reviewer could not give. This is the person's merge made by
                    # the machine, so it is read back like the self-heal's below.
                    if result.merges_in_turn and not self._merged_in_turn:
                        # IN ITS TURN, like every merge the machine makes (#1324): the pass puts it
                        # on the latest base, and the named check passes on that head first
                        settling = True
                        over = await self._merges_in_its_turn(params, result, pr_url)
                        if over is not None:
                            return over
                        continue
                    self._merge_wait = {"pr_url": pr_url, "auto": True,
                                        "note": "the named verifying check passed on the head — "
                                                "merging it now"}
                    # before a merge the policy makes, the description says what is true now
                    await self._the_description_is_current(params, result, pr_url)
                    # PINNED TO THE HEAD THE CHECK PASSED ON: a push since is refused, not merged
                    if self._it_waited and workflow.patched(_THE_ORDINARY_ROAD_MERGES):
                        merged_ok = await self._the_ordinary_merge(params, pr_url, settled_head)
                    else:
                        merged_ok = await workflow.execute_activity(
                            force_merge_pr,
                            MergeCheckInput(project=params.project, pr_url=pr_url,
                                            head=settled_head),
                            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
                    if merged_ok and await self._pr_status(params, pr_url) == "merged":
                        result.state = JobState.MERGED
                        return result
                    if not merged_ok and workflow.patched(_A_MERGE_NAMES_THE_COMMIT):
                        held = await self._a_merge_the_forge_cannot_pin_holds(params, result,
                                                                               pr_url)
                        if held is not None:
                            return held
                    await self._rest(self._after_the_forges_refusals(), heard)  # re-poll (named)
                elif (mstate in ("clean", "unstable") and result.auto_merge
                      and result.read_commit is None
                      and workflow.patched("merge-self-heal-clean")
                      and (not unverified or (workflow.patched(_A_MERGE_NAMES_THE_COMMIT)
                                              and bool(result.merge_head)))):
                    # SELF-HEAL — never leave a green, mergeable PR blocked. The PR is mergeable
                    # NOW (every required check passed) and this job is on the machine-merge path,
                    # yet it hasn't landed: `--auto` was never armed or got cleared (e.g. a worker
                    # restart dropped the arming). A tech-lead merges it rather than waiting out the
                    # 14-day merge deadline. A direct admin merge == a plain merge on a clean PR —
                    # nothing to bypass (required checks/up-to-date/reviews are already satisfied,
                    # else the state would be `blocked`/`behind`/`dirty`, not clean/unstable). A
                    # refusal (a race that just merged it, or a rule we genuinely can't bypass)
                    # falls through to the next poll, which sees the merge or reacts to the new
                    # state — bounded either way, never a silent forever-wait.
                    self._merge_wait = {"pr_url": pr_url, "auto": True,
                                        "note": "mergeable but not landing — merging it now"}
                    await self._the_description_is_current(params, result, pr_url)
                    self_heal_head = ""
                    if self._it_waited and workflow.patched(_THE_ORDINARY_ROAD_MERGES):
                        merged_ok = await self._the_ordinary_merge(params, pr_url, "")
                    else:
                        # A HEAD THE FACTORY MOVED ITSELF replaces the one the job checked: the
                        # clean read is on the commit the factory pushed, and the old head is gone
                        if self._the_factory_moved_the_head and state_head:
                            result.merge_head = state_head
                            self._the_factory_moved_the_head = False
                        # A HISTORY BEFORE THIS MARKER KEEPS THE OLD UNPINNED SELF-HEAL: a pass's
                        # `PassAccount.head` sits in its recorded result, but old code never turned
                        # it into `merge_head`, so an in-flight job must merge as it always did.
                        self_heal_head = (result.merge_head or state_head
                                          if workflow.patched(_A_MERGE_NAMES_THE_COMMIT) else "")
                        merged_ok = await workflow.execute_activity(
                            force_merge_pr,
                            MergeCheckInput(project=params.project, pr_url=pr_url,
                                            **({"head": self_heal_head} if self_heal_head else {})),
                            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
                    # A REFUSED PINNED MERGE HOLDS ONLY WHEN THE BRANCH MOVED (ADR-0003): a
                    # passing forge error (a 502, a rate limit) is polled again within the
                    # deadline, as the self-heal always did. A refusal because the pull request
                    # already merged or closed in between is the forge's own word winning: the top
                    # of the loop settles the job instead of holding it.
                    if not merged_ok and self_heal_head:
                        held = await self._a_merge_the_forge_cannot_pin_holds(params, result,
                                                                               pr_url)
                        if held is not None:
                            return held
                        if await self._pr_status(params, pr_url) != "open":
                            continue  # it landed or ended meanwhile: top of the loop says so
                        now_head = await workflow.execute_activity(
                            pr_head_sha,
                            MergeCheckInput(project=params.project, pr_url=pr_url),
                            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
                        if now_head and now_head != self_heal_head:
                            note = (f"PR {pr_url} is mergeable but not landing — the forge "
                                    f"refused the merge of the commit that was checked "
                                    f"({self_heal_head[:12]}), so nothing was merged: the branch "
                                    f"moved after the check. Check the pull request and continue "
                                    f"the card.")
                            held = result.model_copy(update={
                                "state": JobState.ON_HOLD, "note": note,
                                "stop": _a_stop(params, stops.MERGE_REFUSED, pull_request=pr_url,
                                                commit=self_heal_head)})
                            held.merge_refused = True
                            self._refused_merge = result
                            return held
                    # ACCEPTED IS NOT MERGED EITHER (#180): Done closes the card, so it follows
                    # the forge's READ of the pull request, never the request to merge it. On
                    # Azure DevOps this is a completion request, the one its `merge_pr` falls back
                    # to and calls asynchronous. PATCHED, for the reason the gate's is.
                    if merged_ok and (not workflow.patched("a-self-merge-is-read-back")
                                      or await self._pr_status(params, pr_url) == "merged"):
                        result.state = JobState.MERGED
                        if self._asked_at_the_gate and not self._named_as_read:
                            # …the merge somebody asked for, landed here
                            await self._a_merge_asked_as_it_stands(params, result)
                        return result
                    if merged_ok and not self._landing_itself:
                        # ONCE A HEAD: this runs at every look that finds the pull request clean,
                        # and a forge that takes each order and lands none would keep the watch
                        # quick to its deadline, past the history the engine keeps
                        self._landing_itself = self._it_moves_soon()
                    if merged_ok and self._it_waited:
                        self._unlanded += 1         # taken and not landed: asked slowly too
                    await self._rest(self._after_the_forges_refusals(), heard)  # re-poll
                else:  # blocked (required check pending) / unknown → give CI + --auto time
                    # WHO IS HOLDING IT PICKS THE SENTENCE (#148) — `auto` is right here in the
                    # same dict, and the note now reads it instead of describing only the
                    # machine's path. The phrasing lives in `merge_wait_note` so the panel, the
                    # inbox card and the tech-lead cannot be given three versions of it.
                    #
                    # AND WHAT THE CHECKS SAY THAT NOBODY WILL ACT ON IS SAID HERE (#184): a check
                    # that is red and cannot stop the merge, and a pull request no check has
                    # reported on. Past the bound the second is handed to a person — `auto`
                    # False is what every surface reads as "this merge is yours".
                    quiet = workflow.now() - quiet_since if quiet_since else timedelta(0)
                    auto = bool(result.auto_merge) and not (
                        unverified and quiet >= _NOTHING_RAN_GRACE)
                    said = [merge_wait_note(auto) if result.read_commit is None or not auto else
                            self._the_merge_note(
                                params, result,
                                "merge.waits.approved" if self._merged_by else "merge.waits",
                                who=self._merged_by)]
                    # A PERSON WHOSE MERGE IT IS READS WHAT HOLDS IT, as the card and the Tech Lead
                    # do: the note named a failing advisory check and nothing else
                    if not auto and (held := holds.said(
                            (self.verdict() or {}).get("held_by"), params.language)):
                        said.append(held)
                    if expired := await self._an_expired_build_is_run_again(
                            params, result, pr_url, asked):
                        said.append(expired)
                    if unverified:
                        said.append(nothing_ran_note(quiet, _NOTHING_RAN_GRACE))
                    if asked is not None and asked.advisory:
                        said.append(asked.advisory_said or advisory_note(asked.advisory))
                    # PAST THE PROJECT'S PASSES, THE STANDING WAIT SAYS WHO DECIDES (#448) — on
                    # every look, not only in the one answer refused: this dict is rebuilt each
                    # round, and a note set by a refusal lasted until the next read of the checks
                    if not auto and self._person_passes >= self._passes_allowed(params):
                        said.append(adjusts_spent_note(self._passes_allowed(params),
                                                       self._factory_passes,
                                                       granted=self._granted))
                    if self._re_review_said:
                        # WHY THE LAST RE-REVIEW READ NOTHING, until the next answer (K8)
                        said.append(self._re_review_said)
                    self._merge_wait = {"pr_url": pr_url, "auto": auto, "note": " — ".join(said),
                                       **({"by": self._merged_by} if self._merged_by else {})}
                    # SINCE SOMETHING LAST MADE IT MOVE, not since the gate opened: a merge ordered
                    # hours into a person's wait was read a quarter of an hour after it landed
                    elapsed = workflow.now() - self._quick_from
                    nap = _CI_POLL if elapsed < _CI_FAST_WINDOW else _CI_SLOW_POLL
                    # THE HUMAN CAN NOW ANSWER (#68), and this is the only place they can be
                    # heard — the gate lives inside this loop.
                    #
                    # PATCHED because it is a workflow-BODY change on a loop that has jobs
                    # sitting in it for up to fourteen days: `wait_condition` is a new command,
                    # and a job replaying its pre-fix history must not expect it (TMPRL1100).
                    # Local tests never catch this; the guard is the only thing that does.
                    #
                    # WAIT_CONDITION, NOT SLEEP: the human's answer must be acted on within
                    # seconds, and the poll widens to fifteen minutes after the first hour. A
                    # click followed by a quarter of an hour of "waiting for YOUR merge" reads as
                    # a broken button, which is the same product failure as a gate nobody can
                    # answer. The timeout keeps the CI poll exactly as it was when nobody speaks.
                    #
                    # THE CALL SITE MUST NOT MOVE: for jobs already in this loop, the patch
                    # marker's position in history is part of their replay, and evaluating it
                    # earlier (say, at loop entry) would emit the marker in a different workflow
                    # task than their history recorded (TMPRL1100). The RESULT, though, is state —
                    # published into `_merge_wait` so `answer_merge_gate` can refuse a doomed
                    # answer instead of delivering it. FOUND LIVE (fx-mono#1, 2026-08-04): a
                    # deploy replaced a gate-holding job; its successor replayed pre-patch
                    # history, `patched()` memoized False, and the panel kept offering a gate
                    # whose every answer was accepted, confirmed to the operator — "sent back
                    # for one pass" — and then read by no code, forever. A silent forever-wait
                    # wearing a working button.
                    gate_live = workflow.patched("human-merge-gate")
                    self._merge_wait["gate_live"] = gate_live
                    if (self._passes_by_the_platforms_rule is None
                            and settles.found_not_met(self._as_it_was_last_read(result))):
                        # ONCE, AT THE FIRST LOOK that has something not met, where it can matter
                        # (a card with nothing unmet records nothing); a history written before
                        # this rule replays False
                        self._passes_by_the_platforms_rule = workflow.patched(
                            _THE_PLATFORMS_RULE_FOR_PASSES)
                    # AND WHETHER THE FOURTH ANSWER IS REAL (#181). No surface may offer a
                    # re-review where nothing can review — "never send somebody to ask for
                    # something this platform cannot do" is the platform's own rule about its
                    # tech-lead and it binds the buttons too. Only the workflow holds all three
                    # halves: this job ran with review on, a reviewer demonstrably spoke, and the
                    # cap is not spent.
                    self._merge_wait["can_review"] = bool(
                        gate_live and not self._re_review_refusal(params))
                    # AND HOW MANY MORE PASSES THE PERSON MAY ASK FOR (#448), so a surface offers
                    # "send it back" only while one is left and says what happens next when none
                    # is — the requester's conversation, the card, the floor — and the seam every
                    # answer crosses refuses a pass the job would refuse (`view.answer_merge_gate`).
                    # State, not a command: a job replaying older history publishes the same
                    # numbers its own branch below enforces.
                    self._merge_wait.update(self._what_the_gate_says_of_passes(params))
                    # AND WHETHER THE LOOK IS ALL THAT HOLDS IT (#448 slice 3): the machine's
                    # judgement when the pull request opened (`RunResult.auto_but_for_the_look`),
                    # while the reading standing now still admits it — a pass the requester asked
                    # for since may have rewritten what was judged. Then the requester's recorded
                    # acceptance of the head they tried answers this gate with `merge`
                    # (`product/accept.py`). A FIELD, not a command: a result written before it
                    # carries False, and a person merges that one, shown the acceptance.
                    self._merge_wait["auto_but_for_the_look"] = bool(
                        result.auto_but_for_the_look and still_admits_the_merge(
                            self._verdict, judged=getattr(result.review, "decision", "") or ""))
                    if gate_live and not auto and self._gate is None:
                        # A HOLD THE FACTORY COMPUTED IS COMPUTED AGAIN FIRST, where what it was
                        # computed with changed: it costs no model pass
                        ordered, answered = await self._a_held_merge_is_decided_again(
                            params, result, pr_url, asked)
                        if answered is not None:
                            return answered
                        if ordered:
                            continue
                        # THE TECH LEAD FIRST: what the review found unmet and a pass can settle
                        # is sent back once, before anybody is asked to merge it or not
                        sent, answered = await self._the_tech_leads_pass(params, result, pr_url)
                        if answered is not None:
                            return answered
                        if sent:
                            continue
                    if not auto and not self._its_checks_still_run(ci):
                        self._gives_its_place_up()
                    if gate_live and not auto:
                        nap = await self._the_lead_has_the_merge(params, result, pr_url, ci, nap)
                    if gate_live:
                        with contextlib.suppress(TimeoutError):
                            await workflow.wait_condition(
                                lambda: (self._gate is not None or bool(self._pr_end)
                                         or self._the_lead_waits()),
                                timeout=nap)
                        if self._pr_end:
                            continue        # an ending wins over an answer about the merge
                        answered = await self._answer_merge_gate(params, result, pr_url)
                        if answered is not None:
                            return answered
                        continue
                    await self._rest(nap, False)
        return RunResult(
            ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
            note=f"PR not merged within {params.merge_deadline_days}d (CI watch)",
            stop=_a_stop(params, stops.NOT_MERGED_IN_TIME, pull_request=pr_url,
                         limit=params.merge_deadline_days),
        )

    # ── a card held by a red main line ──────────────────────────────────────────────────────────

    def _main_holds(self, result: RunResult) -> bool:
        """Whether the main line is what this card waits for, or its checks are still of that line
        as it was. PATCHED where the first result says so."""
        if result.waits_for_main is None and not self._checks_are_old:
            return False
        if self._main_is_waited_for is None:
            self._main_is_waited_for = workflow.patched(_THE_MAIN_LINE_IS_WAITED_FOR)
        return self._main_is_waited_for

    def _as_it_waits_for_main(self, params: JobParams, result: RunResult,
                              said: str = "main.red.waits") -> dict:
        """What the panel, the board and the gate show of it. `auto` is True because nobody is
        asked for anything, and whoever wants to answer the gate still can."""
        waits = result.waits_for_main or MainLine()
        return {"pr_url": result.pr_url or "", "auto": True, "gate_live": True,
                "waits_for_main": True, "can_review": False,
                **self._what_the_gate_says_of_passes(params),
                "note": tl_voice.say(
                    tl_voice.NARRATION, said, params.language,
                    since=when_said(waits.since, params.language),
                    tests=gate_on_base.several(waits.tests, params.language))}

    async def _it_waits_for_main(self, params: JobParams, result: RunResult,
                                 pr_url: str) -> RunResult | None:
        """THE MAIN LINE IS RED AND THIS CARD IS NOT WHY. Its checks are not read, no pass is paid,
        and its place in the lane is the next card's. Once that line moves, the card's work is run
        on it (`orchestrator/after_main.py`), and it goes on by itself or waits on. Returns the
        job's ending, or None: the watch looks again, and hears whoever answered meanwhile."""
        if self._checks_are_old or result.waits_for_main is None:
            return await self._its_checks_run_again(params, pr_url)
        now, waits = workflow.now(), result.waits_for_main
        self._it_waited, self._a_pass_since_the_wait = True, False
        if self._main_since is None and workflow.patched(_THE_WAIT_MARKS_THE_CARD):
            # FROM A WAIT'S FIRST LOOK THE JOB'S OWN STATE SAYS THE MERGE IS A PERSON'S, however
            # the wait began (the walk, a repair, a watch a day on): nothing arms, and nothing
            # merges on a review from before. With a read-commit merge only the new
            # review's yes, of the commit it read, with nothing of the card's own red, arms it.
            # A PERSON'S ORDER THAT CAME BEFORE THIS LOOK STANDS, as one that comes after it does:
            # the order of the two must not decide what the card and its people are told
            result.auto_merge = bool(
                self._order_stands and result.auto_merge
                and workflow.patched(_AN_ORDER_BEFORE_THE_FIRST_LOOK_STANDS))
            if not self._after_a_pass and (result.read_commit is None or self._was_corrected):
                self._after_a_pass = (AFTER_THE_WAIT if result.read_commit is None
                                      else A_REPAIR_PASS)
        self._main_since = self._main_since or now
        self._merge_wait = self._as_it_waits_for_main(params, result)
        try:
            look = await self._or_it_ended(workflow.execute_activity(
                look_at_the_main_line,
                MainLookInput(project=params.project, issue=params.issue, waits=waits),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY))
        except ActivityError as exc:
            workflow.logger.warning("#%s: the main line could not be looked at (%s)",
                                    params.issue, exc)
            look = MainLook()
        if now - self._main_since >= _MAIN_IS_RED_TOO_LONG:
            self._forge_said = ""
            if await self._only_the_box_is_red(params, pr_url):
                await self._main_is_waited_for_no_more(params, result, pr_url)
                return None
            if not self._a_long_wait_was_told and workflow.patched(_A_LONG_WAIT_IS_TOLD):
                # A PERSON IS TOLD WHATEVER THE FORGE SAYS, once: the cause and what they can do
                self._a_long_wait_was_told = True
                await self._coord_say(tl_voice.say(
                    tl_voice.NARRATION, "main.red.day", params.language, issue=params.issue,
                    since=when_said(waits.since, params.language), pr=pr_url,
                    tests=gate_on_base.several(waits.tests, params.language),
                    cause=tl_voice.say(tl_voice.NARRATION, "main.red.day.cause." + (
                        self._forge_said if self._forge_said in ("failure", "pending") else
                        "unread"), params.language)), "needs_action")
            if self._forge_said == "failure" and workflow.patched(
                    _A_RED_CHECK_OF_ITS_OWN_ENDS_THE_WAIT):
                # THE FORGE'S OWN CHECK OF THIS PULL REQUEST IS RED, so what waits is no longer
                # only the line's: the card goes back to the watch, whose road reads that red and
                # corrects the card's own, and waits for the line again where it is the line's
                result.waits_for_main = self._main_since = self._main_asked = None
                return None
        asked_again = _MAIN_IS_ASKED_AGAIN
        if workflow.patched(_THE_MAIN_LINE_IS_ASKED_LESS_OFTEN):
            asked_again = min(_MAIN_IS_ASKED_AGAIN * 2 ** min(self._main_runs, 6),
                              _MAIN_IS_ASKED_AT_MOST)
        if look.commit and (look.go or now - (self._main_asked or now) >= asked_again):
            go, ended = await self._its_turn(params, result)
            return await self._it_is_run_on_main(params, result, pr_url) if go else ended
        self._main_asked = self._main_asked or now
        if look.commit:
            waits.commit = look.commit      # red there too, as another card of the project found
        self._gives_its_place_up()
        await self._rest(_CI_POLL if now - self._main_since < _CI_FAST_WINDOW else _CI_SLOW_POLL,
                         True)
        return None

    async def _it_is_run_on_main(self, params: JobParams, result: RunResult,
                                 pr_url: str) -> RunResult | None:
        """The card's work on today's main line, and what it comes to."""
        looks = self._as_it_waits_for_main(params, result, "main.red.looks")
        looks["working"] = True
        self._merge_wait = looks
        # NO REVIEW FROM BEFORE THE WAIT DECIDES ANYTHING: asked only where the new situation is
        read_after = workflow.patched(_A_NEW_REVIEW_FOLLOWS_A_WAIT)
        self._main_runs, self._main_asked = self._main_runs + 1, workflow.now()
        try:
            got = await workflow.execute_activity(
                go_on_after_main,
                AfterMainInput(project=params.project, issue=params.issue, pr_url=pr_url,
                               sandbox=params.sandbox, attempt=self._main_runs,
                               change=params.change, branch_prefix=params.branch_prefix,
                               decided={
                                   **self._as_it_was_last_read(result).what_the_policy_reads(),
                                   "waits_for_main": result.waits_for_main.model_dump(),
                                   "auto_merge": bool(result.auto_merge),
                                   "pushed_after_review": self._after_a_pass or "",
                                   **({"read_after": True} if read_after else {})}),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(go_on_after_main)))
        except ActivityError as exc:
            # IT BROKE, WHICH SAYS NOTHING OF THE LINE NOR OF THE CARD: tried again, slower once the
            # operators were told, and the build from before is read for neither
            self._main_broke += 1
            if self._main_broke == _MAIN_RUNS_MAY_BREAK:
                await self._coord_say(tl_voice.say(
                    tl_voice.NARRATION, "main.red.broke", params.language, issue=params.issue,
                    n=self._main_broke, why=describe(exc, limit=200)), "needs_action")
            await self._rest(_CI_POLL if self._main_broke < _MAIN_RUNS_MAY_BREAK
                             else _CI_SLOW_POLL, True)
            return None
        self._main_broke, was, now = 0, result.waits_for_main, got.waits_for_main
        if now is None or not now.then:
            result.waits_for_main = (now or was).model_copy(update={
                "since": was.since, "base": was.base})
            result.base_red = list(got.base_red) or result.base_red
            return None
        result.waits_for_main, result.base_red = None, list(got.base_red)
        self._main_since = self._main_asked = None
        if now.then != GOES_ON and workflow.patched(_A_WAITED_CARD_IS_TOLD_ITS_MERGE_IS_THEIRS):
            self._waited_to_land = True
        if now.then == IN_CONFLICT:
            self._both_changed = True       # the watch's next look settles it, as any conflict
            return None
        self._checks_are_old, result.validations = True, list(got.validations)
        if now.then == GOES_ON and read_after:
            # WHATEVER THE FORGE HOLDS NOW IS READ BY A NEW REVIEW, and its verdict with the
            # project's policy decides by the ordinary road. There is no head to carry from one
            # wait to the next, and a push made meanwhile needs no case of its own. With no review
            # to be had the merge is a person's
            ordered = self._order_stands
            result.auto_merge, self._unread = False, True
            self._after_a_pass_said = False     # each wait that ends at a person tells them, once
            # THE TESTS ARE COUNTED AGAIN against the line as it is now (`go_on`), and what the
            # decision reads is that count and no older one
            for field in ("test_census_before", "test_census_after", "test_census_gone",
                          "test_census_gone_count"):
                setattr(result, field, getattr(got, field))
            # WITH NO READ-COMMIT MERGE NOTHING IS ARMED BY THE FACTORY: the merge is a person's
            # whatever the review says, and they are told once, with what it said. Where
            # it can, it is armed at the commit the review read, and no other
            self._owed = ("notice", "requester")
            self._it_moves_soon()
            self._waited_reading, self._pass_goes_back = True, False
            try:
                answered = await self._a_new_head_is_read(
                    params, result, pr_url, why="the main line is green again")
            finally:
                self._waited_reading = False
            goes_back, self._pass_goes_back = self._pass_goes_back, False
            if ordered and not result.auto_merge and self._order_stands:
                # A PERSON'S "MERGE" GIVEN DURING THE WAIT does not stand: it is withdrawn on the
                # forge and read back, said, and asked again of them
                await self._the_order_is_dropped(params, result, pr_url)
            if answered is not None:
                return answered
            if not result.auto_merge and not goes_back:
                # …NOT WHILE THE FACTORY IS ABOUT TO SEND ITS OWN PASS: nobody is told "read and
                # merge" of a change that may end by itself
                await self._the_merge_is_a_persons(params, result, pr_url, why=AFTER_THE_WAIT,
                                                   on_the_card=not params.review)
        elif now.then == GOES_ON:
            # …DECIDED AS IT WOULD HAVE BEEN ON A GREEN LINE; an order somebody gave meanwhile
            # stands, and after a pass the merge is whose it was
            result.auto_merge = bool(result.auto_merge
                                     or (got.auto_merge and not self._after_a_pass))
            result.held_by, result.review = got.held_by, got.review or result.review
            if got.review is not None:
                self._latest_review = None
            self._remember_verdict(result)
            if not result.auto_merge:
                await self._it_is_theirs_now(params, result)
        elif now.commit != was.commit:
            # ITS OWN FAILURE, WHICH THE LINE'S HID: the pass a moved base gets brings that line in
            # and mends it. Where none is left, the forge's new build says it, as of any card
            passes_before = self._passes
            _sent, answered = await self._the_base_is_brought_in(
                params, result, pr_url, tl_voice.say(
                    tl_voice.NARRATION, "main.green.asked", params.language,
                    tests=gate_on_base.several(now.tests, params.language)))
            if (answered is None and self._passes == passes_before and self._waited_to_land
                    and not self._after_a_pass_said):
                # NO PASS WAS MADE (none left): the merge is a person's and nobody has said so
                self._waited_to_land = False
                await self._the_merge_is_a_persons(params, result, pr_url, why=THE_CARD_WAITED)
                if self._order_stands:
                    await self._the_order_is_dropped(params, result, pr_url)    # as after green
            return answered
        return None

    async def _the_order_is_dropped(self, params: JobParams, result: RunResult,
                                    pr_url: str) -> None:
        """A PERSON'S "MERGE" GIVEN DURING THE WAIT does not stand: it is withdrawn on the forge
        and read back, said, and asked again of them."""
        result.auto_merge = self._order_stands = False
        self._asked_at_the_gate = ""       # a later merge is not the one they asked for
        loose = await self._the_arming_is_withdrawn(params, pr_url)
        await self._say_who_acts("main.order.dropped")
        if loose:
            await self._coord_say(tl_voice.say(
                tl_voice.NARRATION, "main.arming.stands", params.language, pr=pr_url,
                why=loose), "needs_action")

    async def _its_checks_run_again(self, params: JobParams, pr_url: str) -> RunResult | None:
        """THE FORGE'S CHECKS, ON TODAY'S MAIN LINE. Until the forge took it, the result that stands
        there is of the line as it was and is not read: it is asked for again at each look, and
        whoever can run it by hand is told, once."""
        try:
            why = await workflow.execute_activity(
                run_its_checks_on_todays_main,
                MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except ActivityError as exc:
            # A FORGE OR A REGISTRY THAT DOES NOT ANSWER KEEPS THE WATCH: the card is not run again
            if not workflow.patched(_A_SILENT_FORGE_KEEPS_THE_WATCH):
                raise
            why = describe(exc, limit=200) or "no answer"
        if why:
            self._checks_refused += 1
            self._merge_wait = {"pr_url": pr_url, "auto": True, "note": tl_voice.say(
                tl_voice.NARRATION, "build.expired.refused", params.language, why=why,
                at=f"{workflow.now():%H:%M}")}
            if self._checks_refused == _REFUSALS_BEFORE_A_PERSON:
                await self._say_who_acts("build.expired.card")
                await self._coord_say(tl_voice.say(
                    tl_voice.NARRATION, "build.expired.notice", params.language,
                    issue=params.issue, pr=pr_url), "needs_action")
            await self._rest(_CI_POLL if self._checks_refused <= _REFUSALS_BEFORE_A_PERSON
                             else _CI_SLOW_POLL, True)
            return None
        self._checks_are_old, self._checks_refused = False, 0
        self._it_moves_soon()
        self._another_order()
        await self._rest(_CI_POLL, True)        # the new run is there to be read, not the old one
        return None

    async def _the_arming_is_withdrawn(self, params: JobParams, pr_url: str) -> str:
        """`withdraw_the_arming`: "" when no merge stands on the forge any more (read back), else
        the words that say why one does."""
        try:
            return await workflow.execute_activity(
                withdraw_the_arming, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except ActivityError as exc:
            return describe(exc)[:300] or "no answer"

    def _after_the_forges_refusals(self) -> timedelta:
        """THE POLL AFTER A MERGE THE FORGE REFUSED: the usual one until it has been told, then a
        growing interval up to an hour, never every two minutes for days (63,174 events in three
        days, past the engine's limit)."""
        tries = max(self._ordinary_refusals, self._unlanded)
        if tries < _REFUSALS_BEFORE_THE_FORGE_IS_TOLD:
            return _CI_POLL
        return min(timedelta(minutes=5) * 2 ** (tries - _REFUSALS_BEFORE_THE_FORGE_IS_TOLD),
                   timedelta(hours=1))

    async def _the_ordinary_merge(self, params: JobParams, pr_url: str, head: str) -> bool:
        """THE MERGE THE MACHINE MAKES, ASKED AS ANY MERGE IS: `merge_pr`, which arms the forge's
        completion and waits for its required checks and policies, and never the override that rides
        past them (that is a person's explicit act, `force_merge_pr`'s only road). Refused three
        times in a row, the forge's own words go to a person, once."""
        refusal = await workflow.execute_activity(
            merge_pr_saying_why, MergeCheckInput(project=params.project, pr_url=pr_url, head=head),
            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        if not refusal:
            self._ordinary_refusals = 0
            return True
        self._ordinary_refusals += 1
        if self._ordinary_refusals == _REFUSALS_BEFORE_THE_FORGE_IS_TOLD:
            await self._coord_say(tl_voice.say(
                tl_voice.NARRATION, "merge.refused.told", params.language, issue=params.issue,
                pr=pr_url, why=refusal[:400]), "needs_action")
        return False

    async def _only_the_box_is_red(self, params: JobParams, pr_url: str) -> bool:
        """Whether the forge's own checks let this pull request in, so that what is red is red in
        the factory's box alone and may never turn green by itself."""
        try:
            asked = await self._or_it_ended(workflow.execute_activity(
                read_ci_checks, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY))
        except ActivityError:
            return False
        self._forge_said = asked.verdict
        return asked.verdict not in ("failure", "pending")

    async def _main_is_waited_for_no_more(self, params: JobParams, result: RunResult,
                                          pr_url: str) -> None:
        """THE CARD GOES TO A PERSON, as it did before a main line was waited for: told to whoever
        asked for it and to the operators, with what is red and since when."""
        none_ran = (self._forge_said == NOTHING_RAN
                    and workflow.patched("the-checks-that-did-not-run-are-not-said-to-pass"))
        said = self._as_it_waits_for_main(
            params, result, "main.red.long.nothing" if none_ran else "main.red.long")["note"]
        result.waits_for_main = self._main_since = self._main_asked = None
        self._merge_wait = {"pr_url": pr_url, "auto": bool(result.auto_merge), "note": said}
        if result.auto_merge:
            return
        await self._coord_say(f"#{params.issue}: {said} {pr_url}", "needs_action")
        await self._it_is_theirs_now(params, result)

    async def _it_is_theirs_now(self, params: JobParams, result: RunResult) -> None:
        """Whoever asked for a card that waited for the main line hears that its merge is theirs."""
        if workflow.patched("the-requester-hears-it-is-theirs"):
            await self._tell_the_requester(params, result)

    @staticmethod
    def _the_merge_note(params: JobParams, result: RunResult, key: str, why: str = "",
                        who: str = "") -> str:
        """What the gate says of a read-commit merge (read-commit)."""
        return tl_voice.say(tl_voice.NARRATION, key, params.language,
                            commit=(result.read_commit or "?")[:10], why=why, who=who)

    async def _the_commit_that_was_read_is_merged(
            self, params: JobParams, result: RunResult, pr_url: str, asked: CiDecision | None,
            heard: bool) -> RunResult | None:
        """THE ONE PLACE A JOB OF a read-commit merge MERGES: it asks the forge for the
        commit the decision is about, and for no other. Nothing is armed, so whatever was pushed
        since, by whoever, the job told of it or not, the forge says that the head moved.

        EVERY WAY IT DOES NOT MERGE ENDS IN WORDS. The head moved: the card is a person's from here,
        told (`_the_merge_is_a_persons`), the Merge they had given with it, and the new head is read
        for them. Any other refusal, and
        a request the forge took that never landed, is counted: asked again at the next look, and
        at the third time a person's, with the forge's own last sentence. A base that requires no
        build any more is counted the same way, unless a person asked for this merge: theirs is the
        forge's to answer. So are checks that could not be read (`asked` None): nothing says that
        they passed, and a job that only waited for them told nobody for days.

        Returns what the reading of a new head returned, or None: the watch goes on."""
        commit, why, moved = result.read_commit or "", THE_FORGE_REFUSED, False
        if commit != self._refused_commit:      # refusals are counted of one commit
            self._refusals, self._refused_commit = 0, commit
        if not commit:
            said = self._the_merge_note(params, result, "merge.no-commit")
        elif asked is None and not self._order_stands:
            why = ITS_CHECKS_ARE_UNREAD
            said = self._because(params, why)
        elif not (self._order_stands or asked.verified_on_the_forge):
            why = NOTHING_VERIFIES_IT
            said = self._because(params, why)
        else:
            said = await workflow.execute_activity(
                complete_the_commit,
                MergeCheckInput(project=params.project, pr_url=pr_url, head=commit),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            moved = said == THE_HEAD_MOVED
            if not said:
                self._merge_wait = {"pr_url": pr_url, "auto": True, "note": self._the_merge_note(
                    params, result, "merge.taken")}
                await workflow.sleep(_A_MERGE_LANDS_WITHIN)
                if await self._pr_status(params, pr_url) != "open":
                    return None             # the watch's next look says what it became
                said = self._the_merge_note(params, result, "merge.not-landed")
        self._refusals += 1
        if not moved and self._refusals < _REFUSALS_BEFORE_A_PERSON:
            self._merge_wait = {"pr_url": pr_url, "auto": True, "note": self._the_merge_note(
                params, result, "merge.asks-again", why=said)}
            await self._rest(_CI_POLL, heard)
            return None
        if moved:
            why, said = PUSHED_SINCE_IT_WAS_READ, commit[:10]
        # A NEW FACT ABOUT A MERGE THAT WAS DECIDED, so it is told even where an earlier pass was
        result.auto_merge, self._after_a_pass, self._after_a_pass_said = False, why, False
        self._why_detail = said
        self._re_review_said = self._because(params, why, said)  # …and at the gate (`note`)
        if moved:
            self._unread = True
            self._the_reviewed_code_is_gone(self._re_review_said)
        self._merge_wait = {"pr_url": pr_url, "auto": False, "note": self._re_review_said}
        await self._the_merge_is_a_persons(
            params, result, pr_url, taken_back=["order"] if moved and self._order_stands else [])
        return await self._a_new_head_is_read(params, result, pr_url,
                                              why=self._re_review_said) if moved else None

    async def _it_is_forced_in(self, params: JobParams, result: RunResult, pr_url: str) -> bool:
        """A PERSON SAID "MERGE IT NOW" of a branch that keeps falling behind. On a project that
        takes the commit that was read, their word is for the commit the forge shows as they say it:
        a push after it does not go in, and a commit nobody can name is not forced. Elsewhere it is
        for the branch as it stands, as it always was."""
        head = ""
        if result.read_commit is not None and workflow.patched(_A_FORCED_MERGE_NAMES_ITS_COMMIT):
            head = await workflow.execute_activity(
                the_commit_it_is_at, MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            if not head:
                return False
        return bool(await workflow.execute_activity(
            force_merge_pr, MergeCheckInput(project=params.project, pr_url=pr_url, head=head),
            start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY))

    async def _a_pass_waits_out_its_limit(self, params: JobParams, result: RunResult,
                                          rep: RunResult, resumes: int,
                                          what: str) -> RunResult | None:
        """A pass of the watch hit a usage limit: a VISIBLE park that tries again by itself on the
        backoff, with Retry now and Skip for the operator. None when the watch goes on."""
        if resumes >= _MAX_PAUSE_RESUMES:
            return RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD,
                             pr_url=result.pr_url,
                             note=f"still rate-limited during {what} after {resumes} resumes",
                             stop=_a_stop(params, stops.LIMIT_OUTLASTED, step=what,
                                          tried={"auto_resume": resumes}))
        act, _, by_a_person = await self._wait_operator(
            "rate_limit", rep, (nap := self._pause_backoff(resumes, rep.retry_at)), "resume",
            # at the pace it always had: the pass speaks on the card at each try
            acting={"who": "factory", "doing": "trying_again",
                    "since": workflow.now().isoformat(), "until": "",
                    "next_at": (workflow.now() + nap).isoformat(), "tries": resumes})
        if act != "skip":
            return None
        self._skipped = True  # completes directly — no second park outside
        return await self._skip(params, result, f"rate-limited during {what} — skipped by operator",
                                by_a_person=by_a_person)

    async def _a_conflict_pass(self, params: JobParams, result: RunResult, pr_url: str,
                               attempt: int, *, in_turn: bool = False) -> RunResult:
        """The merge step's pass on a pull request in conflict (`settle_conflict`), and what it
        read put where the gate's surfaces look for it, as after a repair of a red check."""
        self._conflict_runs += 1
        self._the_reviewed_code_is_gone(
            f"a conflict pass rewrote the pull request (attempt {attempt})")
        merges = bool(result.auto_merge) or self._merged_by_the_machine
        auto = merges or self._retrying_the_conflict_auto
        self._merge_wait = {"pr_url": pr_url, "auto": auto, "working": True,
                            "note": "its turn to merge — on the latest base, through the gates"
                            if in_turn else "the pull request conflicts with its base — pass "
                                    f"{attempt} of {_CONFLICT_PASS_MAX}"}
        try:
            rep = await workflow.execute_activity(
                settle_conflict,
                ConflictPassInput(
                    project=params.project, issue=params.issue, pr_url=pr_url,
                    sandbox=params.sandbox, attempt=self._conflict_runs, change=params.change,
                    branch_prefix=params.branch_prefix, review=params.review, auto=auto,
                    correlation_id=params.correlation_id,
                    decided_from=result.decision_inputs(),
                    may_start_over=(workflow.patched(_A_CONFLICT_STARTS_OVER)
                                    and not self._started_over),
                    in_turn=in_turn, unread=self._merged_by_the_machine),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(settle_conflict)),
            )
        except ActivityError as exc:
            if is_cancelled_exception(exc) or _the_job_lost_its_worker(exc):
                # IT MAY HAVE PUSHED (#1125): the watch that goes on merges nothing by itself until
                # a pass made again, asked what this one was, comes back having read the head. In
                # its turn only the pass merges, so the job stays in the line
                self._merged_by_the_machine, result.auto_merge = merges, auto and in_turn
                raise
            # A PASS THAT BROKE MAY HAVE PUSHED, and says nothing of what it pushed
            workflow.logger.warning("#%s: the conflict pass did not run to its end (%s)",
                                    params.issue, str(exc.cause or exc)[:160])
            rep = RunResult(ticket_id=result.ticket_id, state=JobState.PR_OPEN, pr_url=pr_url)
        if rep.code_changed is not False or rep.review is not None:
            # THE MACHINE MERGES ONLY A HEAD THE PASS CAME BACK HAVING READ: this watch merges
            # whatever it finds clean, and the verdict it carries is of the code before
            result.auto_merge, self._merged_by_the_machine = merges and rep.auto_merge, False
        self._merge_wait = {"pr_url": pr_url, "auto": bool(result.auto_merge),
                            "note": "the conflict pass is over — reading the pull request again"}
        self._the_reviewed_code_is_still_here(rep)
        if self._reviewed_again(rep):
            # WHAT WAS READ IS WHAT THE JOB CARRIES FROM HERE, as `_the_reading_is_in` has it: the
            # description refreshed before the merge, and a re-review, are made from these
            result.review, result.validations = rep.review, list(rep.validations)
            result.agent_passes = [*result.agent_passes, *rep.agent_passes]
            for field in _WHAT_A_HEAD_IS:
                setattr(result, field, getattr(rep, field))
            self._tests_last_read = {}
        return rep

    #: How many `adjust` passes one job may spend WHEN ITS PROJECT SAYS NOTHING. Mirrors
    #: `_CI_REPAIR_MAX` and for the same reason: each pass is a paid agent run holding the
    #: single-slot floor, so an uncapped one is a human-driven infinite loop with only the 14-day
    #: deadline underneath it. THE BUDGET A JOB SPENDS IS `params.adjust_passes` (#448): the
    #: project's, stamped at launch, defaulting to this — so a job whose history predates the field
    #: replays against the same 2 it always had, and the answer it gave is the answer it gives.
    _ADJUST_MAX = ADJUST_PASSES

    #: How many times one job may be READ again on demand (#181). Higher than `_ADJUST_MAX`
    #: because a re-review writes nothing and cannot loop the work — and bounded all the same,
    #: because it is a paid model pass and an unbounded button is a bill with no ceiling.
    _REVIEW_MAX = 3

    def _re_review_refusal(self, params: JobParams) -> str:
        """Why this pull request cannot be read again — and `""` when it can (#181).

        ONE DEFINITION, IN TWO REGISTERS. The gate publishes the answer as a flag, so no surface
        offers a button that would be refused; the handler says it in words when somebody asked
        anyway — through the API, from a page that was open while the cap ran out, or by typing
        the gesture into a channel. Two copies of this test is exactly how a surface and its
        engine come to disagree about one job.

        NEVER SEND SOMEBODY TO ASK FOR SOMETHING THIS PLATFORM CANNOT DO is the rule this serves,
        and it is the platform's own rule about its tech-lead. It binds the buttons too.

        NO VERDICT IN HAND IS NOT "NOTHING REVIEWED IT" ON A PULL REQUEST THIS JOB FOUND OPEN
        (`_found_open`): it may have been reviewed by the run that opened it, and the card has just
        sent somebody to read what is there. They may have it read. A deployment with nobody to
        read it answers that, in the reading's own words (`review_pr`).
        """
        if not params.review:
            return "this job ran with review turned off — there is no reviewer to ask"
        if not (self._verdict or {}).get("decision") and not self._found_open:
            return _NOTHING_REVIEWED_IT
        if self._review_passes >= self._REVIEW_MAX:
            return f"{self._REVIEW_MAX} re-reviews already spent on this pull request"
        return ""

    async def _answer_merge_gate(self, params: JobParams, result: RunResult,
                                 pr_url: str, held: dict | None = None) -> RunResult | None:
        """Act on the human's answer. `None` means carry on watching the PR (#68).

        THE ANSWER IS CONSUMED FIRST, whatever happens next. A gate left set would re-fire on the
        next iteration and merge twice, or spend a second adjust pass nobody asked for.

        `held` is an answer already consumed and sealed, whose pass a working tree held (#623):
        it is acted on again WITHOUT the seal check, because a seal is single-use and this one was
        spent when the person answered. The stored `_gate` is left for the next look."""
        await self._the_grants_are_written()    # a merge or a discard takes the card off the gate
        if held is not None:
            gate = held
        else:
            gate, self._gate = self._gate, None
            if not gate:
                return None
            # THE NEXT ANSWER SAYS WHAT HAPPENS NOW (K8): the last re-review's reason has been read
            self._re_review_said = ""
            # ONLY THE PANEL'S ANSWER IS ACTED ON (`gate_seal`). One sent straight to the engine
            # is consumed and dropped, and the watch carries on as if nobody had answered.
            if workflow.patched("signed-gates"):
                try:
                    sealed = await self._gate_sealed(
                        "human_merge_gate",
                        [gate.get("answer") or "", gate.get("instruction") or "",
                         gate.get("by") or "", *([gate["head"]] if gate.get("head") else [])],
                        gate.get("seal") or "", keep_on_a_lost_worker=True)
                except ActivityError:
                    if self._gate is None:
                        self._gate = gate  # the next worker checks the same answer (#1125)
                    raise
                if not sealed:
                    return None
            self._asks_here = ""        # …and what the Tech Lead asked there is answered
            if gate.get("answer") == "merge" and answers_for_itself(str(gate.get("by") or "")):
                self._lead_merges += 1
                if workflow.patched(f"{THE_LEADS_MERGE_IS_ITS_OWN}-{self._lead_merges}"):
                    return await self._the_lead_asks_to_merge(params, result, pr_url,
                                                              str(gate.get("head") or ""))
            # A PERSON ANSWERED: what is done from here is theirs, not the Tech Lead's to precede
            self._a_person_answered, self._lead = True, None
            self._what_they_did_at_the_gate(gate)
            # …AND FROM HERE THE MERGE IS THEIRS, unless it was the Tech Lead's session that asked
            self._it_is_theirs = self._it_is_theirs or not answers_for_itself(
                str(gate.get("by") or ""))
        self._in_hand = (dict(gate), self._review_passes, self._adjust_passes)
        answer, who = gate.get("answer"), gate.get("by") or "somebody"

        if answer == "merge":
            await self._the_description_is_current(params, result, pr_url)
            # `merge_pr`, NOT `force_merge_pr`. The self-heal branch above uses the admin override
            # deliberately — it fires only on a PR that is ALREADY clean, so there is nothing to
            # bypass. Here a human is answering a gate that may still be blocked, and
            # `--admin` would ride straight through the client's own branch protection: their
            # required reviews, their required checks. The platform must not be the way somebody
            # gets around rules their own organisation set.
            over = f" ({said})" if (said := gate.get("instruction")) else ""   # red gates (#574)
            self._merge_wait = {"pr_url": pr_url, "auto": False,
                                "note": f"{who} approved the merge{over} — landing it"}
            # THE FORGE'S OWN SENTENCE, WHERE THERE IS ONE (ADR-0049 D4). A SECOND activity rather
            # than a wider return on `merge_pr_now`: activity results are recorded in history, so
            # a job parked at this gate today holds a `false` that a `str`-shaped reader cannot
            # deserialise. `workflow.patched` keeps those replaying against the old command while
            # new runs take the one that can say why.
            refusal = ""
            if result.read_commit is not None:
                # THEIR YES IS FOR A COMMIT (read-commit): the one their answer
                # carries, else the one the standing reading is of, else the one the forge shows
                # now. Nothing is asked here: the watch's one arm asks for it once it is green
                result.read_commit = (
                    str(gate.get("head") or "") or ("" if self._unread else result.read_commit)
                    or await workflow.execute_activity(
                        the_commit_it_is_at, MergeCheckInput(project=params.project, pr_url=pr_url),
                        start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY))
                self._order_stands = who != _BY_THE_POLICY
                self._refusals = 0
                self._another_order()
                self._it_moves_soon()
                result.auto_merge = True
                # G: A PERSON'S Merge IS RECORDED AS THEIRS (ADR-0003), kept across every later
                # look of the watch (which rebuilds `_merge_wait` whole each time) — else the
                # generic "the factory merges" note, meant for the policy's own fresh review,
                # overwrites who had just approved it, and the Tech Lead reads no person on a
                # card a protected file had moved on, and reports a false "merged without a
                # person" fault
                self._merged_by = who if who != _BY_THE_POLICY else ""
                self._asked_at_the_gate = who if (
                    self._order_stands and not answers_for_itself(who)) else ""
                self._named_as_read = result.read_commit == self._last_judged
                self._merge_wait = {"pr_url": pr_url, "auto": True, "note": self._the_merge_note(
                    params, result, "merge.waits")}
                return None
            if workflow.patched("merge-refusal-says-what-the-forge-said"):
                refusal = await workflow.execute_activity(
                    merge_pr_saying_why,
                    MergeCheckInput(project=params.project, pr_url=pr_url,
                                    head=str(gate.get("head") or "")),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
                merged_ok = not refusal
            else:
                merged_ok = await workflow.execute_activity(
                    merge_pr_now,
                    MergeCheckInput(project=params.project, pr_url=pr_url,
                                    head=str(gate.get("head") or "")),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            if merged_ok:
                # ASKED IS NOT MERGED (#180). `merge_pr` triggers the merge, and the port says so:
                # GitHub arms `--auto`, which merges once the required checks pass, and Azure
                # DevOps arms auto-complete, which completes asynchronously. Taking the call for
                # the merge ended the job MERGED and settled the card as Done — and Done CLOSES the
                # card (#195) — while the pull request was still open on checks that could fail.
                # So the watch goes on, and its own first read of the pull request is what says
                # merged, or closed. The person has answered; what is left is the forge's to do,
                # which is the auto path's wait, and every surface now says that instead of asking
                # them again for a merge they already gave.
                #
                # PATCHED: a job in flight recorded its ending right here (TMPRL1100).
                #
                # `auto_merge` HERE MEANS "THE FORGE IS LANDING IT", not "no person gated it". It
                # makes this pull request eligible for the self-heal above, which merges with the
                # admin override, and that is intended: the self-heal fires only on a pull request
                # the forge reads as clean or unstable, where every rule the client's organisation
                # set is already satisfied, so the override has nothing left to ride through. The
                # `merge_pr` above still never takes `--admin` for a person; a pull request the
                # forge holds as blocked, behind or dirty stays waiting on the forge.
                if workflow.patched("a-merge-asked-for-is-not-a-merge"):
                    self._order_stands = who != _BY_THE_POLICY
                    self._asked_at_the_gate = who if (
                        self._order_stands and not answers_for_itself(who)) else ""
                    self._named_as_read = False
                    self._another_order()
                    self._it_moves_soon()
                    result.auto_merge = True
                    if gate.get("head"):
                        result.merge_head = str(gate["head"])
                    self._merge_wait = {"pr_url": pr_url, "auto": True,
                                        "note": f"{who} approved the merge — waiting for the "
                                                f"forge to land it"}
                    return None
                result.state = JobState.MERGED
                return result
            # REFUSED IS NOT SILENCE. `merge_pr` reports failure by returning False, so without
            # this the human clicks Merge, nothing lands, and the panel goes back to saying
            # "waiting for YOUR merge" — a button that does nothing quietly, which is the exact
            # failure this card exists to end. Park it as a question instead.
            #
            # AND THE PARK NAMED A CAUSE NOBODY HAD MEASURED. "most likely branch protection this
            # App cannot satisfy" is a fair guess on GitHub and simply false on a forge that is a
            # directory on this machine, where there is no protection to satisfy and git's own
            # sentence names the file in the way. Today's wording is the FALLBACK, so a hosted
            # deployment whose forge said nothing keeps its hint word for word.
            # THE ORDER STANDS WHERE NOBODY REFUSED IT: the forge did not answer
            self._ordered = dict(gate) if unanswered(refusal) is not None else None
            return self._not_merged(
                result, pr_url,
                note=(f"{who} approved the merge and the forge refused it:\n{refusal}\n"
                      f"Clear what is in the way and answer again."
                      if refusal else
                      f"{who} approved the merge but the forge refused it — most likely branch "
                      f"protection this App cannot satisfy (a required review, a required check). "
                      f"Merge it on the forge, or fix the rule and answer again."),
                stop=_a_stop(params, stops.MERGE_REFUSED, note=refusal, pull_request=pr_url,
                             commit=gate.get("head")),
            )

        if answer == "discard":
            self._merge_wait = None
            # `_skipped` is the existing field for "the operator gave up inside the merge loop",
            # so the outer impediment check completes directly instead of parking the same
            # give-up a second time.
            self._skipped = True
            await workflow.execute_activity(
                close_pr,
                MergeCheckInput(project=params.project, pr_url=pr_url),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
            said = f"PR closed without merging by {who} — the branch is untouched"
            # THE SIXTH PLACE A PERSON STOPS THE FACTORY, AND THE ONE `_skip` MISSED (#409). Its
            # docstring names five and settles each: the column moves back to the backlog and one
            # comment says who decided. A discard ended the job, closed the pull request, and
            # left the card in *Needs Action* with nothing on it — measured live: the workflow
            # COMPLETED with this very note while the board went on showing a decision still
            # waiting. Patched: a job already past this point replays its old ending (TMPRL1100).
            if workflow.patched("a-discard-goes-back-to-the-backlog"):
                return await self._skip(params, RunResult(ticket_id=result.ticket_id,
                                                          state=JobState.ON_HOLD, pr_url=pr_url,
                                                          total_cost_usd=result.total_cost_usd,
                                                          stop=_a_stop(params, stops.SET_ASIDE,
                                                                       pull_request=pr_url)),
                                        said, by_a_person=True, pr_closed=True)
            return RunResult(
                ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=pr_url, note=said,
                stop=_a_stop(params, stops.SET_ASIDE, pull_request=pr_url),
            )

        if answer == "review":
            # THE CLOSING HALF OF THE LOOP (#181). `review rejects → adjust fixes it → ??? →
            # merge`: until now the third step did not exist, so the operator could either merge
            # on their own reading of the diff — the work an independent review exists to remove —
            # or merge a change whose last recorded verdict rejected code that is gone.
            #
            # AND IT ENDS IN A WRITTEN OUTCOME, WITH THE MERGE DECIDED AGAIN (K8): asked first, at
            # the one place every re-review passes, under a marker of this pass's own
            decides = workflow.patched(f"{RE_REVIEW_DECIDES}-{self._review_passes + 1}")
            refusal = self._re_review_refusal(params)
            self._re_review_asks += 1
            if not refusal and not (self._verdict or {}).get("decision") and not workflow.patched(
                    f"{A_HEAD_WITH_NO_VERDICT_IS_READ}-{self._re_review_asks}"):
                refusal = _NOTHING_REVIEWED_IT      # as it ran, in a job that asked before this
            if refusal:
                # THE SAME TEST THE BUTTON WAS PUBLISHED FROM, said in words. A person can arrive
                # here without a button — the API, a sentence in a channel, a page that was open
                # while the cap ran out — and a refusal computed a second time is how a surface
                # and its engine come to disagree about one job (#164).
                self._merge_wait = {"pr_url": pr_url, "auto": False, "can_review": False,
                                    "note": refusal}
                if decides:
                    self._re_review_said = refusal
                    await self._say_the_re_review(params, pr_url, reason=refusal)
                return None
            go, ended = await self._its_turn(params, result)
            if not go:
                return ended
            self._review_passes += 1
            # THE MACHINE HOLDS IT WHILE IT READS (#151). Nothing is being rewritten, but the
            # answer the person is waiting for is not in yet, and a gate that still offers Merge
            # invites them to decide on the verdict they just asked to replace.
            self._merge_wait = {"pr_url": pr_url, "auto": False, "working": True,
                                "can_review": False,
                                "note": f"{who} asked for a fresh review of this pull request"}
            read = await workflow.execute_activity(
                review_pr,
                ReviewPassInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                sandbox=params.sandbox, attempt=self._review_passes,
                                change=params.change,
                                done_again=self._done_again,
                                branch_prefix=params.branch_prefix,
                                correlation_id=params.correlation_id,
                                # what the first decision read, so the merge is asked again (K8)
                                decided_from=self._what_a_reading_decides_from(result)
                                if decides else None,
                                asked=list(self._people_asked)),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(review_pr)),
            )
            self._in_hand = None
            if self._a_tree_holds_the_pass(read, result, gate):
                self._review_passes -= 1  # nothing was read: the pass is not spent
                return read
            # nothing was rewritten; the gate re-opens with the reading in hand — or merges by the
            # project's policy on it (K8)
            return await self._the_reading_is_in(params, result, pr_url, read, decides=decides)

        # adjust — on a person's own words, or (`address`, #330) on what people wrote on the pull
        # request, which the worker reads when the pass starts. One budget for both: the same
        # pass, on the same branch, with its words from somewhere else, counted against the
        # project's number (#448).
        threads = answer == "address"
        by_the_factory = (held or {}).get("factory") is True and self._apart
        if self._person_passes >= self._passes_allowed(params) and not by_the_factory:
            # NEVER A BARE REFUSAL (#448). "2 adjust passes already spent" told the person what
            # they could not do and nothing about what happens instead; the wall is the project's
            # number, and past it the change is a person's to decide. Reached only by an answer
            # that raced the seam's own refusal (`view.answer_merge_gate`), which says the same.
            self._merge_wait = {"pr_url": pr_url, "auto": False,
                                **self._what_the_gate_says_of_passes(params),
                                "note": adjusts_spent_note(self._passes_allowed(params),
                                                           self._factory_passes,
                                                           granted=self._granted)}
            return None
        go, ended = await self._its_turn(params, result)
        if not go:
            return ended
        against_a_person = self._a_pass_is_counted(
            by_the_factory=(held or {}).get("factory") is True)
        # THE MACHINE HOLDS IT NOW (#151). `_merge_wait` is what every surface reads to decide a
        # job is at a gate, and it stayed set through the whole repair pass — so for the two
        # minutes an agent was rewriting the PR, the floor said "Needs you", the inbox offered
        # Merge and Discard, and a click would have landed or closed a PR mid-rewrite. A wait
        # nobody is being asked about is not a question (ADR-0038 D2). `working` is a FIELD, not a
        # command, so an in-flight job replaying pre-fix history stays deterministic.
        asked = ("asked for the review comments to be addressed" if threads else
                 "asked for a change")
        self._merge_wait = {"pr_url": pr_url, "auto": False, "working": True,
                            "note": f"{who} {asked} — one more pass on the same PR"}
        self._the_reviewed_code_is_gone(f"{who} {asked} and a pass rewrote the pull request")
        why = A_CRITERION_SETTLED if (held is not None and who == THE_TECH_LEAD
                                      ) else A_CHANGE_ASKED_FOR
        if gate.get("source") == THE_BASE_MOVED:
            why = A_PASS_AT_THE_MERGE       # its review found nothing: the base was brought in
        before = self._a_pass_may_push(result, why)
        # A PERSON'S WORDS GO AS LONG AS THE DOORS TAKE THEM; the factory's own keep their cut
        most = (_FACTORY_PASS_CHARS if (held or {}).get("factory") is True
                else ADJUST_INSTRUCTION_CHARS)
        passed = await workflow.execute_activity(
            adjust_pr,
            AdjustInput(project=params.project, issue=params.issue, pr_url=pr_url,
                        sandbox=params.sandbox, attempt=self._adjust_passes,
                        done_again=self._done_again,
                        instruction=("" if threads else
                                     str(gate.get("instruction") or "")[:most]),
                        source=gate.get("source") or (REVIEW_THREAD if threads else ""), by=who,
                        change=params.change, branch_prefix=params.branch_prefix,
                        correlation_id=params.correlation_id,
                        main_in=gate.get("source") != THE_BASE_MOVED and self._main_comes_in()),
            start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
            heartbeat_timeout=timedelta(seconds=120),
            retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(adjust_pr)),
        )
        self._in_hand = None
        if why == A_CHANGE_ASKED_FOR:
            self._an_asked_pass_came_back(passed.code_changed is True and not passed.not_pushed,
                                          with_comments=bool(passed.threads))
        await self._the_pass_is_back(params, result, pr_url, passed, before, why)
        self._conflict_made += gate.get("source") == THE_BASE_MOVED
        if gate.get("source") == THE_BASE_MOVED and passed.code_changed is not True:
            self._conflict_left = ci_park.short(passed.note or "")
        # AND THE VERDICT CATCHES UP WITH THE CODE (#155). The stale marker above went up before
        # the push, so a worker dying mid-pass leaves no confident reading; this replaces it with
        # the pass's own, when the pass had one to give.
        self._reviewed_again(passed)
        self._an_asked_pass_is_listed(passed, who, asked)
        wanted = str(gate.get("said") or gate.get("instruction") or "")[:most]
        if (passed.code_changed is True and not passed.not_pushed and wanted.strip() and not threads
                and who != THE_TECH_LEAD and (held or {}).get("factory") is not True):
            self._people_asked.append(wanted)
        # …AND IF IT PUSHED NOTHING, THE MARKER COMES BACK DOWN (#179). An adjust that could not
        # act on the instruction (#178) is the commonest way to get here having changed nothing,
        # and it must not cost the person the verdict they came to the gate to read.
        self._the_reviewed_code_is_still_here(passed)
        await self._answer_the_threads(params, pr_url, passed.threads)
        if self._a_tree_holds_the_pass(passed, result, gate):
            self._a_pass_is_not_spent(against_a_person=against_a_person)  # no agent ran
            return passed
        if passed.not_pushed:
            # THE PUSH DOOR PUSHED NOTHING (a merge somebody armed is in the way, or the forge
            # did not say): the card says why, and it is not one of the passes
            self._a_pass_is_not_spent(against_a_person=against_a_person)
            await self._say_the_re_review(params, pr_url, not_pushed=passed.not_pushed)
            self._the_gate_is_open_again(params, result, pr_url, "the pass is over")
            return None
        # …AND A PASS THAT REWROTE THE PULL REQUEST ENDS THE WAY THE FIRST ONE DID (#413, #448):
        # the card's door records `adjusted`, the live preview is rebuilt from the new head, and
        # the requester hears that this pass is theirs to try. PATCHED: a new command on a path
        # jobs are already sitting in (TMPRL1100); a job whose history predates it carries on as
        # it recorded, and its requester hears nothing new — as before.
        if passed.code_changed is True and workflow.patched("an-adjust-pass-ends-like-the-first"):
            await self._the_pass_is_ready(params, pr_url, who, str(
                gate.get("said") or gate.get("instruction") or "")[:most], passed)
        # …AND ONE THAT CHANGED NOTHING SAYS SO, WITH WHAT THE BUILDER ANSWERED. It ended in
        # silence: a builder that asked which of two things holds was heard by nobody, and the
        # card went on saying that it was being adjusted. Not a pass of the factory's own, whose
        # ending the Tech Lead says; nor one that held, whose hold is on the card. PATCHED, as
        # above.
        elif (passed.code_changed is False and passed.state == JobState.PR_OPEN
              and (held or {}).get("factory") is not True and who != THE_TECH_LEAD
              and workflow.patched("a-pass-that-changed-nothing-is-said")):
            await self._the_pass_is_ready(params, pr_url, who, str(
                gate.get("said") or gate.get("instruction") or "")[:most], passed, unchanged=True)
        # …AND THE NEW HEAD IS READ AND DECIDED ON (the stop of 2026-12-12)
        if passed.code_changed is True:
            pushed = _the_head_a_pass_pushed(passed)
            if pushed:
                result.merge_head = pushed
                self._the_factory_moved_the_head = False
            else:
                self._the_factory_moved_the_head = True
            self._it_moves_soon()
            answered = await self._a_new_head_is_read(params, result, pr_url,
                                                      why=f"{who} {asked}",
                                                      gates=passed.validations,
                                                      gates_at=passed.validated_head,
                                                      named=passed.named_tests or ())
            if answered is not None:
                return answered
        self._the_gate_is_open_again(params, result, pr_url, "the pass is over")
        return None  # the pass pushed to the same PR; keep watching, the gate re-opens

    async def _the_base_is_brought_in(self, params: JobParams, result: RunResult, pr_url: str,
                                      asked: str = "") -> tuple[bool, RunResult | None]:
        """ONE PASS FOR A CONFLICT WITH THE BASE before a person is asked: the latest base merged
        into the branch, its conflicts resolved by the builder keeping both sides, the gates run and
        the new head read (`JobRunner.repair_ci(conflict=True)`). Answers whether one was sent, and
        what the gate's arm returned. Once for a pull request. PATCHED by the look that finds it.

        THE GATE'S OWN `adjust` IN THE TECH LEAD'S NAME, as `_the_tech_leads_pass` is, on the same
        budget (with none left the gate makes none, and the next look asks); the merge after it is a
        person's, as after any pass."""
        if self._conflict_passes:
            return False, None
        self._conflict_looks += 1
        if not workflow.patched(f"{_A_CONFLICT_GETS_A_PASS}-{self._conflict_looks}"):
            return False, None
        self._conflict_passes += 1
        acting = {"who": "tech_lead", "doing": "bringing_the_base_in",
                  "since": workflow.now().isoformat(), "next_at": "", "until": "", "tries": 0}
        self._lead = acting
        try:
            answered = await self._answer_merge_gate(params, result, pr_url, held={
                "answer": "adjust", "source": THE_BASE_MOVED, "by": THE_TECH_LEAD, "seal": "",
                "factory": True,
                "instruction": asked or tl_voice.say(tl_voice.NARRATION, "job.conflict.asked",
                                                     params.language)})
        except ActivityError as exc:
            # A PASS THAT COULD NOT BE MADE STOPS NOTHING: the pull request is as it was, and the
            # person it was to spare is asked, with why
            self._conflict_left = ci_park.short(describe(exc))
            return False, None
        finally:
            self._lead = None
        return True, answered

    def _as_it_was_last_read(self, result: RunResult) -> RunResult:
        """`result` with the latest reading of its head, when one was made after the run."""
        read = self._as_read
        return result if read is None else result.model_copy(update={
            "review": read.review, **{f: getattr(read, f) for f in _WHAT_A_HEAD_IS}})

    def _a_pass_is_counted(self, *, by_the_factory: bool) -> bool:
        """COUNT A PASS about to be made: on the whole (the attempt number) and on whose it is.
        Answers whether it was counted against a person's, for `_a_pass_is_not_spent`. PATCHED,
        decided at the first pass only: a job that began under the old count keeps it."""
        self._apart = workflow.patched(_THE_FACTORYS_PASSES_ARE_APART)
        self._adjust_passes += 1
        if by_the_factory and self._apart:
            self._factory_passes += 1
            return False
        self._person_passes += 1
        return True

    def _a_pass_is_not_spent(self, *, against_a_person: bool) -> None:
        """A pass that ran no agent is given back where it was counted."""
        self._adjust_passes -= 1
        if against_a_person:
            self._person_passes -= 1
        else:
            self._factory_passes -= 1

    def _passes_allowed(self, params: JobParams) -> int:
        """The passes a person may ask for on this card: the project's number, and each grant,
        never past the ceiling of that number."""
        if not self._granted:
            return params.adjust_passes
        return min(ADJUST_PASSES_CEILING, params.adjust_passes + self._granted)

    def _the_persons_passes_left(self, params: JobParams) -> int:
        return max(0, self._passes_allowed(params) - self._person_passes)

    def _the_factory_may_send_a_pass(self, params: JobParams) -> bool:
        """What stops the Tech Lead's pass besides its own bound: a project that allows none, and
        a job under the old count, whose passes were all the person's. A job that counts apart has
        its person's untouched until one answers, and then no pass of the factory's is due."""
        return self._person_passes < params.adjust_passes

    def _what_the_gate_says_of_passes(self, params: JobParams) -> dict:
        """The person's count, and the factory's own apart (only a job that counts them apart)."""
        return {"adjust_passes": self._passes_allowed(params),
                **({"granted_passes": self._granted} if self._granted else {}),
                "adjusts_left": self._the_persons_passes_left(params),
                **({"factory_passes": self._factory_passes} if self._apart else {})}

    async def _the_tech_leads_pass(self, params: JobParams, result: RunResult,
                                   pr_url: str) -> tuple[bool, RunResult | None]:
        """A PASS BEFORE THE MERGE IS PUT TO A PERSON, AND A SECOND WHEN THE FIRST LEFT SOMETHING:
        what the review found not met goes back to the builder by the platform's own rule
        (`review/settles.py`), with the findings as its instruction. Answers whether one was sent,
        and what the gate's arm returned.

        A change waited hours at the merge for a person who could only send it back with the words
        the review had already written.

        THE GATE'S OWN `adjust`, in the Tech Lead's name: the same pass, counted on the same budget
        (`adjust_passes`), its new head read. What that reading comes to is the merge's as after any
        correction of the factory's (`_a_new_review_decides`); what two passes leave goes to the
        person it always went to, with what was tried. Never after a person answered: the passes
        left are then theirs. A pass that pushed nothing has answered, and is not paid for twice.

        PATCHED by the look that asks (`_ONE_PASS_BEFORE_A_PERSON`), and asked only when a pass is
        due, so a job with nothing to send records no marker."""
        if (self._lead_passes or self._a_person_answered or not params.review
                or not self._the_factory_may_send_a_pass(params)
                or (self._verdict or {}).get("stale")):
            if (self._lead_passes and (self._telling_held or self._owed)
                    and not self._a_person_answered
                    and workflow.patched(_THE_UNSETTLED_PASS_WAITS_FOR_WHAT_FOLLOWS)):
                # NOTHING ELSE CAME: no correction follows this unsettled pass, and the Tech
                # Lead's own round tells now, with the reading it already had (ADR-0003, "if the
                # merge is still a person's after the last reading…", #1303 rehearsal merge-3,
                # #230). NOT GUARDED ON CI BEING CONFIRMED CLEAN (delta reading 3, 4e86e098c, L3:
                # this look also runs while a check is pending or asked of a person, so merge-3's
                # own symptom — told before a build that then needs a repair — can recur in that
                # window) — tried and reverted: holding while `ci == "pending"` makes the OTHER
                # held telling (a check pending for ever, nothing else ever coming) never flush
                # (`test_a_pass_that_pushes_nothing_ends_with_the_person_it_is_left_to_told`
                # failed). Left open; L3 is the reviewer's own "not blocking".
                await self._whoever_is_owed_hears_it(params, result, pr_url)
                if self._telling_held:
                    # …AND A HELD TELLING THE LINE ABOVE COULD NOT GIVE: the operators were already
                    # told (a pass that could not say whether it pushed), so it said nothing more,
                    # and the requester would wait for it for ever
                    self._telling_held = False
                    await self._tell_the_requester(params, result, ask_reviewers=True)
            return False, None
        wanted = self._by_a_pass(result)
        if wanted is None:
            return False, None
        self._lead_looks += 1
        if not workflow.patched(f"{_ONE_PASS_BEFORE_A_PERSON}-{self._lead_looks}"):
            return False, None
        self._lead_tries_twice = workflow.patched(
            f"{_A_SECOND_PASS_BEFORE_A_PERSON}-{self._lead_looks}")
        while wanted is not None:
            self._lead_passes += 1
            acting = {"who": "tech_lead", "doing": "settling_the_review",
                      "since": workflow.now().isoformat(), "next_at": "", "until": "",
                      "tries": self._lead_passes - 1}
            self._lead, reads = acting, self._head_reads
            try:
                answered = await self._answer_merge_gate(params, result, pr_url, held={
                    "answer": "adjust", "instruction": wanted.instruction, "said": wanted.said,
                    "by": THE_TECH_LEAD, "seal": "", "factory": True})
            finally:
                self._lead = None
            if answered is not None or result.auto_merge:
                return True, answered   # it parked, or the project's policy merges what it left
            wanted = (self._what_goes_back_next(params, result, sending=True)
                      if self._head_reads != reads else None)
        deferred = False
        if self._head_reads == reads:
            # NOTHING WAS PUSHED, and the card heard nothing of it: the pass ends in words too.
            await self._say_who_acts("review.unsettled")
            left = getattr(self._as_read, "left_to_a_person", None)
            if left:
                self._the_gate_says_what_is_left(params, left)
            # THE TELLING WAITS FOR WHAT FOLLOWS (#1303, rehearsal merge-3, card #230; ADR-0003,
            # "nobody is told before the new review has read"): a correction may still be due or
            # running — a red build about to be repaired, a conflict about to be mended — and a
            # merge that correction's new review approves goes in with nobody; only if none ever
            # comes does the Tech Lead's own next look (above) tell with this reading's reasons.
            if workflow.patched(_THE_UNSETTLED_PASS_WAITS_FOR_WHAT_FOLLOWS):
                if left or self._telling_held:
                    self._owed, deferred = self._owed or ("notice", "requester"), True
            elif left:
                await self._whoever_is_owed_hears_it(params, result, pr_url)
        if self._telling_held and not deferred:  # whoever it is left to hears it, as they would
            self._telling_held = False          # have at the opening, however the pass ended
            await self._tell_the_requester(params, result, ask_reviewers=True)
        if self._head_reads == reads or settles.unmet(self._as_it_was_last_read(result)) \
                or self._as_read is None:
            self._lead = {**acting, "who": "person", "doing": "tried", "tries": self._lead_passes}
        return True, None

    def _a_pass_is_due(self, params: JobParams, result: RunResult) -> bool:
        """WHETHER THE FACTORY WILL SEND ITS OWN PASS before a person is asked (the guard of
        `_the_tech_leads_pass`, without its marker): the first review found a criterion not met."""
        return bool(not (self._lead_passes or self._a_person_answered) and params.review
                    and self._the_factory_may_send_a_pass(params)
                    and not (self._verdict or {}).get("stale")
                    and self._by_a_pass(result) is not None)

    def _by_a_pass(self, result: RunResult) -> settles.Settle | None:
        """What settles the review's findings, by the rule this job waits under."""
        return settles.by_a_pass(
            self._as_it_was_last_read(result),
            by_the_reviewers_word=self._passes_by_the_platforms_rule is False)

    def _what_goes_back_next(self, params: JobParams, result: RunResult, *,
                             sending: bool) -> settles.Settle | None:
        """What the Tech Lead's next pass is sent for, on the reading that just came back, or None.
        `sending`: it was one of its own passes that was read, and a second may follow it; else it
        was another correction of the factory's, and its first is due at the gate's next look.

        None once its passes are made, when a person answered meanwhile, when the project's passes
        are spent, and when what a correction did leaves the merge to a person: another pass does
        not undo that."""
        most = (_PASSES_BEFORE_A_PERSON if self._lead_tries_twice else 1) if sending else 1
        if (self._lead_passes >= most or self._gate is not None or self._a_person_answered
                or (not self._apart and not self._the_factory_may_send_a_pass(params))
                or self._as_read is None
                or what_is_left.by_the_correction(self._as_read.left_to_a_person)):
            return None
        return self._by_a_pass(result)

    async def _a_held_merge_is_decided_again(self, params: JobParams, result: RunResult,
                                             pr_url: str, asked: CiDecision | None,
                                             ) -> tuple[bool, RunResult | None]:
        """A MERGE A PERSON HOLDS ON WHAT THE FACTORY ITSELF COMPUTED IS COMPUTED AGAIN when what
        it was computed with changed: the project corrects what it declares, or a new version of
        the product computes it differently, and the pull request does not move. The review that
        stands is kept and no model is called. Nothing of the people's and no judgement is lifted,
        nor anything after a pass or a correction, nor a merge a person took up at its gate. ONCE
        FOR EACH THING IT IS DECIDED WITH.

        ASKED ONLY ON A LOOK THAT SAYS `decided_with`, a field no older history carries, so a job
        in flight replays as it recorded; and PATCHED by the time it is decided again. Returns
        whether THIS ordered the merge, and the job's ending or None (the watch goes on). A merge
        ordered before it is not its own: the watch that reads `result.auto_merge` for that goes
        round with no rest wherever a merge the machine had is handed to a person."""
        now = asked.decided_with if asked is not None else ""
        made_with = result.decided_with if self._read_with is None else self._read_with
        if not now or now == made_with or now in self._decided_again_with or result.auto_merge:
            return False, None     # "" made with is unknown, which counts as changed
        held = (self.verdict() or {}).get("held_by") or {}
        review = self._as_it_was_last_read(result).review
        if result.read_commit is not None:
            at = result.read_commit
        else:
            at = ((self._as_read.read_commit if self._as_read is not None else "")
                  or result.validated_head)
        if (not params.review or not held.get("kind") or held["kind"] in _NEVER_DECIDED_AGAIN
                or review is None or rejects(review) or not_a_verdict(review) or not at
                or self._after_a_pass or self._was_corrected or self._unread
                or self._a_person_holds_it or self._asked_and_not_made
                or not result.decision_inputs()):
            return False, None  # …and what a person did at its gate keeps it theirs (ADR-0003)
        self._decided_again_looks += 1
        if not workflow.patched(
                f"{A_HELD_MERGE_IS_DECIDED_AGAIN}-{self._decided_again_looks}"):
            return False, None
        go, ended = await self._its_turn(params, result)
        if not go:
            return False, ended
        if self._gate is not None or self._pr_end:
            return False, None  # a person answered while it waited: theirs goes first
        self._decided_again_with += (now,)
        try:
            got = await workflow.execute_activity(
                review_pr,
                ReviewPassInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                sandbox=params.sandbox,
                                attempt=_DECIDED_AGAIN_FROM + self._decided_again_looks,
                                done_again=self._done_again, change=params.change,
                                branch_prefix=params.branch_prefix,
                                correlation_id=params.correlation_id,
                                decided_from=self._what_a_reading_decides_from(result),
                                kept=review, kept_commit=at, asked=list(self._people_asked)),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(review_pr)),
            )
        except ActivityError as exc:
            if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):
                self._decided_again_with = self._decided_again_with[:-1]    # nothing was decided
                raise
            workflow.logger.warning("#%s: the held merge could not be decided again (%s) — what "
                                    "holds it stands", params.issue, exc)
            return False, None
        # A BOX FROM BEFORE THIS says nothing of what it decided with, and is not believed
        if not got.decided_with or self._gate is not None or self._pr_end:
            return False, None
        if got.decided_with not in self._decided_again_with:
            # the pass read the declaration itself, and a look may be told of it a little later
            self._decided_again_with += (got.decided_with,)
        if not (got.auto_merge and got.read_commit == at):
            if got.held_by is not None and self._verdict:
                # STILL HELD, and nobody is told: the gate shows what holds it now
                result.held_by = got.held_by
                self._verdict = {**self._verdict, "held_by": got.held_by.model_dump()}
            return False, None
        answered = await self._the_reading_is_in(
            params, result, pr_url,
            got.model_copy(update={"validations": list(result.validations)}),
            decides=True, again=True)
        return bool(result.auto_merge), answered

    async def _the_reading_is_in(self, params: JobParams, result: RunResult, pr_url: str,
                                 read: RunResult, *, decides: bool,
                                 again: bool = False) -> RunResult | None:
        """A READING OF THE HEAD CAME BACK — a person's re-review, or the platform's own after a
        pass pushed a new head (`_a_new_head_is_read`). It REPLACES THE STALE VERDICT, not sitting
        beside it: two verdicts about two diffs on one screen is the ambiguity #149 was opened to
        kill, and `_reviewed_again` is the one place that swaps a verdict.

        `decides` (K8, behind each caller's marker): the outcome is said on the card — the verdict
        and whether the project's policy now merges it, or the reason nothing was read — and a
        merge the policy allows goes through the gate's own merge arm, as a person's would, the
        forge's protections riding along. Returns what the merge arm returned, or None: the gate
        re-opens."""
        self._as_read = read if read.review is not None else None
        corrected = self._a_new_review_decides()
        if not self._reviewed_again(read):
            # A READING THAT CHANGED NOTHING MUST SAY SO, rather than the same stale reading coming
            # back wearing a fresh minute
            why = (read.note or "the re-review came back without a verdict")[:200]
            self._merge_wait = {"pr_url": pr_url, "auto": False, "can_review": False, "note": why}
            if decides:
                # …ON THE CARD, AND IN THE GATE UNTIL THE NEXT ANSWER (K8): the watch rebuilds its
                # note on every round, and a reason said for one poll is not said
                self._re_review_said = why
                await self._say_the_re_review(params, pr_url, reason=why)
                if self._after_a_pass:
                    # …and with no reading to say it in, whose merge it is from here
                    await self._the_merge_is_a_persons(params, result, pr_url,
                                                       requester="requester" in self._owed)
            return None
        self._unread = False  # a reading of what is on the pull request came back (state)
        self._read_with = read.decided_with
        was_of = result.read_commit
        if result.read_commit is not None:
            result.read_commit = read.read_commit or ""     # …and this is the commit it read
        if read.validations:
            result.validations = list(read.validations)     # …on which it ran the gates itself
        # …AND THE DESCRIPTION CATCHES UP WITH THE READING, before anything the policy merges on it
        await self._the_description_is_current(params, result, pr_url, review=read.review,
                                               read=read)
        if not decides:
            return None
        # AFTER A PASS ONLY A NEW REVIEW OF THE FACTORY'S OWN CORRECTION DECIDES, and only one that
        # says it measured everything and leaves nothing to a person: an older box says neither.
        # Any other reading refreshes the verdict a person reads, and merges nothing
        merges = bool(read.auto_merge) and (
            (corrected and read.left_to_a_person == []) if self._after_a_pass
            else not self._was_corrected)
        # A READING THAT DOES NOT SAY WHICH COMMIT IT READ (read-commit) DECIDES FOR
        # NONE: the forge's present one, asked for in its place, may be a push nobody read
        merges = merges and result.read_commit != ""
        if result.read_commit is not None and rejects(read.review):
            # a rejection never merges, on an advisory project too, nor on a yes to the preview
            merges = result.auto_but_for_the_look = False
        if (result.read_commit is not None and was_of and result.read_commit != was_of
                and self._passes == self._passes_read):
            # nothing of the factory's wrote since the last reading, and it is at another commit:
            # somebody outside pushed, and the merge is a person's for good (ADR-0003)
            merges = corrected = False
            self._after_a_pass, self._why_detail = PUSHED_SINCE_IT_WAS_READ, was_of[:10]
        if (merges and corrected and self._pushed_heads
                and result.read_commit not in self._pushed_heads):
            # NOT A COMMIT THE FACTORY LEFT (#1303 sixth reading, G1): somebody pushed after the
            # factory's own push (or after the forge was asked whose the commits are) and before
            # this reading's checkout. It read their commit, and the merge is a person's for
            # good (ADR-0003)
            merges = corrected = False
            self._after_a_pass, self._why_detail = PUSHED_SINCE_IT_WAS_READ, \
                self._pushed_heads[-1][:10]
        self._passes_read = self._passes
        if result.read_commit is not None and read.review is not None:
            result.review = read.review     # judged by the new one, merged or not
        if (result.auto_merge and not merges and result.read_commit is not None
                and not (self._order_stands and result.read_commit == was_of)
                and workflow.patched(f"{_A_READING_ENDS_THE_MERGE_BEFORE}-{self._review_passes}")):
            # THE MERGE THAT WAS DECIDED WAS OF WHAT STOOD BEFORE THIS READING, which did not decide
            # it again: the commit it read would have gone in on the earlier word
            result.auto_merge = self._order_stands = False
            self._asked_at_the_gate = ""
        # WHAT THE TECH LEAD SENDS BACK NEXT is not put to anybody before it has
        sending = (self._lead or {}).get("who") == "tech_lead"
        waited = self._waited_reading and workflow.patched(_A_WAITED_READING_AWAITS_THE_PASS)
        back = not merges and (sending or corrected or waited) and self._what_goes_back_next(
            params, result, sending=sending) is not None
        left = None if not corrected else [] if merges else (
            read.left_to_a_person or [LeftToAPerson(why="part")])
        await self._say_the_re_review(params, pr_url, review=read.review, merges=merges, left=left,
                                      commit=result.read_commit or "", sent_back=back,
                                      decided_again=again and merges,
                                      after_a_pass="" if back or left else self._after_a_pass)
        if back:
            self._pass_goes_back = waited
            return None
        if merges and self._after_a_pass:
            # THE MERGE IS THE FACTORY'S AGAIN, of this commit and no other. What comes after it is
            # told afresh, and what was owed is owed no more
            self._after_a_pass, self._after_a_pass_said, self._owed = "", False, ()
            self._was_corrected, self._re_review_said = True, ""
        if not merges:
            await self._whoever_is_owed_hears_it(params, result, pr_url)
            self._after_a_pass_said = self._after_a_pass_said or bool(self._after_a_pass)
            self._the_gate_is_open_again(params, result, pr_url, "the pull request was read")
            if left is not None:
                self._the_gate_says_what_is_left(params, left)
            return None
        # WHAT THE MERGE WAS DECIDED ON IS WHAT THE JOB CARRIES FROM HERE: the verdict, and what
        # the head is
        result.review = read.review
        for field in _WHAT_A_HEAD_IS:
            setattr(result, field, getattr(read, field))
        return await self._answer_merge_gate(params, result, pr_url, held={
            "answer": "merge", "instruction": "", "by": _BY_THE_POLICY, "seal": "",
            # decided on a review made earlier: where the merge takes the branch, it is pinned
            # to the commit that was just looked at
            **({"head": read.read_commit} if again and result.read_commit is None else {})})

    async def _whoever_is_owed_hears_it(self, params: JobParams, result: RunResult,
                                        pr_url: str) -> None:
        """The operators, and whoever asked for the card, hear that a new review left the merge of a
        corrected change to a person: told only now, because the review could have approved it. The
        card has the review's own comment.

        A CUT PASS OF THE TECH LEAD'S OWN LEAVES THE OPENING TELLING HELD (#1303 sixth reading,
        G4): the pass was due, so the requester was not asked at the opening — a restart then cut
        it before `_the_tech_leads_pass` reached its own release, and the road after the cut
        reached here with `self._owed` carrying no "requester" of its own. `_telling_held` is
        still pending, and `requester=True` lets `_the_merge_is_a_persons` consume it the same
        way a pass that completes normally does: the forge's reviewers are asked, as for any
        other reading that leaves the merge to a person."""
        if self._owed:
            await self._the_merge_is_a_persons(
                params, result, pr_url, on_the_card=False,
                requester=self._telling_held or "requester" in self._owed,
                why=THE_NEW_REVIEW_LEFT_IT if self._the_factory_wrote_it()
                else self._after_a_pass or (AFTER_THE_WAIT if self._it_waited
                                            else A_CRITERION_SETTLED))

    def _the_gate_says_what_is_left(self, params: JobParams, left: list[LeftToAPerson]) -> None:
        """WHO DECIDES A CORRECTED CHANGE AND WHY, at the gate too, until somebody answers it: the
        Tech Lead's session while it has the merge, then a person."""
        mine = self._the_lead_is_first() and self._who_has_the_merge() == LEAD_HAS_IT
        self._re_review_said = tl_voice.say(
            tl_voice.NARRATION, "gate.corrected.lead" if mine else "gate.corrected.yours",
            params.language, why=what_is_left.said(left, params.language))
        self._left = (left, self._re_review_said)
        self._merge_wait = {**(self._merge_wait or {}), "note": self._re_review_said}

    def _the_gate_is_open_again(self, params: JobParams, result: RunResult, pr_url: str,
                                what: str) -> None:
        """THE MACHINE HOLDS THE GATE NO LONGER THAN IT WORKS. `working` was taken down by the next
        round of the watch alone, after the rest a repair ends in: for two minutes nothing ran and a
        person's Merge was refused with "a repair pass is rewriting this pull request right now".
        The rest wakes for an answer (`_rest`), so it may be given as soon as the reading is in, or
        the pass is over and nothing reads. A FIELD, not a command."""
        was = self._merge_wait or {}
        if was.get("working"):
            passes_left = self._the_persons_passes_left(params)
            note = f"{what} — waiting for the checks"
            if not passes_left and not result.auto_merge:
                # WHO DECIDES, from the first moment they may answer: the next look says it too
                spent = adjusts_spent_note(self._passes_allowed(params), self._factory_passes,
                                           granted=self._granted)
                note = f"{note} — {spent}"
            self._merge_wait = {
                "pr_url": pr_url, "auto": bool(result.auto_merge), "note": note,
                "can_review": not self._re_review_refusal(params),
                **self._what_the_gate_says_of_passes(params),
                **({"cannot_hear": was["cannot_hear"]} if was.get("cannot_hear") else {})}

    async def _a_new_head_is_read(self, params: JobParams, result: RunResult, pr_url: str, *,
                                  why: str, gates=(), gates_at: str = "",
                                  named=()) -> RunResult | None:
        """A PASS PUSHED A NEW HEAD WHILE A PERSON HOLDS THE MERGE, so the platform reads it (the
        stop of 2026-12-12). The one path every head change at a person's gate takes — the
        requester's or an operator's adjust, the pass on the review's comments, a repair of a red
        check: the new head is read (`review_pr`, handed what the decision reads, the pass's own
        `gates` in place of the old head's when it ran them), the verdict replaces the
        out-of-date one and is said on the card. WHETHER IT MERGES: where the factory itself
        corrected the change and the project takes the commit that was read, this reading is as
        whole as the first and decides (`_a_new_review_decides`); anywhere else it merges nothing,
        and the merge is a person's (`_a_pass_may_push`). "Review out of date" is then a state the
        platform leaves by itself, never one a person is told to resolve.

        NOT A PERSON'S GATE, NOT READ: a job the machine merges by itself, or one that runs with no
        reviewer. PATCHED, keyed by the read (`A_NEW_HEAD_IS_READ-<n>`): a job whose pass pushed
        before it replays as it recorded. Not charged to the person's re-reviews (#181)."""
        if result.auto_merge or not params.review:
            return None
        self._head_reads += 1
        if not workflow.patched(f"{A_NEW_HEAD_IS_READ}-{self._head_reads}"):
            return None
        if gates:
            # THE PASS RAN THE PROJECT'S GATES ON THE NEW HEAD (#448): those are the head's, and
            # the old head's say nothing about it
            result.validations = list(gates)
            result.validated_head = gates_at
        if named and result.named_tests is not None:
            # A TEST THE PASS MOVED IS NAMED WHERE IT IS NOW: the reading looks for that one, and
            # for the first decision's where the pass named none
            again = {n.criterion for n in named}
            result.named_tests = [n for n in result.named_tests
                                  if n.criterion not in again] + list(named)
        go, ended = await self._its_turn(params, result)
        if not go:
            return ended
        deaf = (self._merge_wait or {}).get("cannot_hear")
        self._merge_wait = {"pr_url": pr_url, "auto": False, "working": True,
                            "can_review": False,
                            "note": f"{why} — the platform is reading the new head",
                            **({"cannot_hear": deaf} if deaf else {})}
        self._head_read_pending = (result, pr_url, why, tuple(gates), tuple(named))
        if self._a_new_review_decides():
            read = await self._a_correction_is_read(params, result, pr_url)
        else:
            read = await self._the_head_is_read(params, result, pr_url, _HEAD_READS_FROM)
        self._head_read_pending = None
        return await self._the_reading_is_in(params, result, pr_url, read, decides=True)

    async def _a_correction_is_read(self, params: JobParams, result: RunResult,
                                    pr_url: str) -> RunResult:
        """THE NEW REVIEW OF A CHANGE THE FACTORY CORRECTED, handed the commit it was first read at,
        with the gate saying what happens next. One that broke or judged nothing is made once more
        before anybody is called; one the usage limit stopped, once the limit has had its time.
        Whoever wants to decide meanwhile may: the gate is open, and their answer is heard."""
        working = self._merge_wait or {}
        for attempt in (_HEAD_READS_FROM, _READ_ONCE_MORE_FROM):
            self._merge_wait = {**working, "note": tl_voice.say(
                tl_voice.NARRATION, "gate.corrected.reading" if not self._the_lead_is_first()
                else "gate.corrected.reading.lead", params.language)}
            read = await self._the_head_is_read(params, result, pr_url, attempt,
                                                first=self._first_read)
            limit = getattr(read.review, "pause_reason", None)
            if read.state != JobState.PR_OPEN or (read.review is not None and not limit):
                break
            if limit and attempt == _HEAD_READS_FROM:
                nap = self._pause_backoff(0)
                self._merge_wait = {"pr_url": pr_url, "auto": False, "note": tl_voice.say(
                    tl_voice.NARRATION, "gate.corrected.limit", params.language,
                    at=f"{workflow.now() + nap:%H:%M}")}
                await self._rest(nap, True)
                if self._gate is not None or self._pr_end:
                    break
        return read

    def _what_a_reading_decides_from(self, result: RunResult) -> dict:
        """What the first decision read, and THE COMMITS AT WHICH THIS READING MAY WRITE A CRITERION
        ON ANOTHER CARD (`defers_at`, #965): the ones `_the_reading_is_in` would merge, and none
        where the merge is a person's whatever is read. Only the job knows it, and a criterion
        written elsewhere while this change waits for a person is on two cards. Left out where the
        job knows no commit to name."""
        corrected, at = self._a_new_review_decides(), None
        if not (corrected if self._after_a_pass else not self._was_corrected):
            at = []
        else:
            if result.read_commit and self._passes == self._passes_read:
                at = [result.read_commit]
            if corrected and self._pushed_heads:
                at = [c for c in self._pushed_heads if at is None or c in at]
        decided = result.decision_inputs()
        return {**decided, "defers_at": at} if decided and at is not None else decided

    async def _the_head_is_read(self, params: JobParams, result: RunResult, pr_url: str,
                                attempt: int, *, first: str = "") -> RunResult:
        """One reading of the head by `review_pr`, or what broke it as a reading of nothing: the
        pass is pushed, and the job goes back to its gate with the reason on the card."""
        try:
            return await workflow.execute_activity(
                review_pr,
                ReviewPassInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                sandbox=params.sandbox, attempt=attempt + self._head_reads,
                                change=params.change, branch_prefix=params.branch_prefix,
                                correlation_id=params.correlation_id,
                                decided_from=self._what_a_reading_decides_from(result),
                                first=first, asked=list(self._people_asked)),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent
                              else once(review_pr)),
            )
        except ActivityError as exc:
            if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):
                raise  # the worker went, not the read: the next one reads the same head
            return RunResult(ticket_id=result.ticket_id, state=JobState.PR_OPEN, pr_url=pr_url,
                             code_changed=False,
                             note=f"the new head could not be read ({str(exc.cause or exc)[:160]})")

    async def _say_the_re_review(self, params: JobParams, pr_url: str, *,
                                 review: ReviewResult | None = None, merges: bool = False,
                                 reason: str = "", after_a_pass: str = "",
                                 not_pushed: str = "", not_merged: str = "",
                                 taken_back: list[str] | None = None,
                                 left: list[LeftToAPerson] | None = None, commit: str = "",
                                 sent_back: bool = False, decided_again: bool = False) -> None:
        """What a re-review came to, on the card (`say_the_re_review`, K8): the verdict and whether
        the policy merges it, or the reason nothing was read again. Best-effort: the gate re-opens
        whatever is said, and a card that could not be told is the activity's log line."""
        try:
            await workflow.execute_activity(
                say_the_re_review,
                ReReviewSaidInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                  review=review, merges=merges, reason=reason,
                                  after_a_pass=after_a_pass, not_pushed=not_pushed,
                                  not_merged=not_merged,
                                  detail=self._why_detail if after_a_pass else "",
                                  taken_back=taken_back or [], told=self._after_a_pass_said,
                                  lead_next=(not merges and not not_merged
                                             and self._the_lead_is_first()
                                             and not self._the_merge_is_the_peoples()),
                                  no_verdict=not (self._verdict or {}).get("decision"),
                                  left=left, commit=commit, sent_back=sent_back,
                                  decided_again=decided_again),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=once(say_the_re_review))
        except ActivityError:
            workflow.logger.warning("#%s: what the re-review came to was not said on the card",
                                    params.issue)

    def _a_tree_holds_the_pass(self, passed: RunResult, result: RunResult, gate: dict) -> bool:
        """Whether a person's pass stopped because the card's branch is checked out in another
        working tree (#623), and if so, keep it to run again on resume.

        THE HOLD IS RETURNED, NOT DROPPED. The pass came back `ON_HOLD` with `hold_cause` TREE,
        and the gate re-opened over it as if it had run: the person read a fresh gate, pressed
        resume on nothing, and the branch was never asked about again. Returned, the watch ends on
        it and the job parks like any hold, naming the tree and the command that frees it. The
        mark `merge_refused` sends the resume back into this watch (the `hold-resumes-into-merge`
        arm), where `_held_pass` runs the same pass again, and its `prepare` asks again.

        PATCHED, asked only on such a hold: returning here ends a watch where a job already past
        this point recorded the gate re-opening (TMPRL1100), and a job that never meets one
        records no marker."""
        if not (passed.state == JobState.ON_HOLD and passed.hold_cause == CAUSE_TREE
                and workflow.patched("a-tree-in-the-way-holds-the-pass")):
            return False
        passed.merge_refused = True
        self._held_pass = dict(gate)
        self._refused_merge = result
        return True

    def _take_up_what_was_in_hand(self) -> None:
        """A worker that went away took a person's pass with it, not the asking (#1125): the next
        look runs it again, as it does one a working tree held, and it is counted once. The watch
        it goes back to keeps the bounds it had."""
        self._done_again += 1
        self._bounds_kept, self._bounds = self._bounds, None
        if self._in_hand is not None:
            self._held_pass, self._review_passes, self._adjust_passes = self._in_hand
            self._in_hand = None

    def _an_asked_pass_is_listed(self, passed: RunResult, who: str, asked: str) -> None:
        """The pass the gate's adjust act ran, said in the description's list of passes: who asked
        and what it changed or put back (what the card's `adjusted` row says). The machine's line
        for the pass has the agent's own words and its commit; this one keeps them and adds the
        rest, and replaces that line (`description.with_these_passes`). No new command: the list
        is part of what the refresh already sends."""
        for p in passed.agent_passes:
            if p.kind != "adjust":
                continue
            said = [f"{who} {asked}"]
            if passed.pass_changed:
                said.append("changed " + ", ".join(f"`{f}`" for f in passed.pass_changed))
            if passed.pass_restored:
                said.append("put back " + ", ".join(f"`{f}`" for f in passed.pass_restored))
            self._asked_passes.append(PassAccount(
                kind=p.kind, head=p.head, words=f"{'; '.join(said)} — {p.words}"))

    async def _the_pass_is_ready(self, params: JobParams, pr_url: str, who: str,
                                 instruction: str, passed: RunResult | None = None, *,
                                 unchanged: bool = False) -> None:
        """`card_adjusted`, best-effort: the pass is pushed and the gate re-opens whatever is said;
        a telling that failed is the door's record, which the hourly round applies again.
        `unchanged`: the pass pushed nothing, and what is told is what the builder answered.

        THE RECORD SAYS WHAT THE PASS CHANGED, and what it put back (`RunResult.pass_changed`,
        `pass_restored`) — PATCHED: a job whose history predates it records the pass as it did."""
        said = (passed is not None and workflow.patched("an-adjusted-row-says-what-it-changed")
                and bool(passed.pass_changed))      # nothing named: git could not say, not "none"
        try:
            await workflow.execute_activity(
                card_adjusted,
                AdjustedInput(project=params.project, issue=params.issue, pr_url=pr_url,
                              pass_number=self._adjust_passes, by=who,
                              instruction=instruction[:ADJUST_INSTRUCTION_CHARS],
                              changed=list(passed.pass_changed) if said else [],
                              restored=list(passed.pass_restored) if said else [],
                              measured=said or unchanged, unchanged=unchanged,
                              answer=passed.asked_answer if unchanged and passed else ""),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=AGAIN,
            )
        except Exception:  # noqa: BLE001 — never block the watch on a courtesy
            workflow.logger.warning("#%s: adjust pass %s was not recorded as such — the round "
                                    "applies it", params.issue, self._adjust_passes)

    async def _refresh_knowledge(self, params: JobParams) -> None:
        """THE OLD PLACE OF THE REFRESH, INSIDE THE JOB, for a history that recorded it there: a
        job begun before `_refresh_the_map_on_its_own` replays this sequence (TMPRL1100). Nothing
        new comes here — it held the project's lane for as long as it ran."""
        if not workflow.patched("knowledge-pipeline"):
            return
        try:
            outcome = await workflow.execute_activity(
                refresh_knowledge,
                KnowledgeRefreshInput(project=params.project, issue=params.issue),
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=once(refresh_knowledge),
            )
            workflow.logger.info("knowledge refresh: %s", outcome)
        except Exception:
            workflow.logger.warning("knowledge refresh failed for %s#%s (map stays behind)",
                                    params.project, params.issue)

    async def _refresh_the_map_on_its_own(self, params: JobParams) -> None:
        """Post-merge Knowledge Pipeline (§11): reality changed, so the project's module map is
        regenerated and published (§22 D-1/D-2) — by a flight of its own, started here and never
        waited for, so the job ends at its merge and its lane is free.

        A refresh already running is told a merge landed, and reads the new state when it is done.
        One that ended between the two is started again. Best-effort: the ticket has ALREADY
        merged, and the schedule refreshes the map whatever happens here (ADR-0007)."""
        flight = knowledge_after_merge_id(params.project)
        for _ in range(2):
            try:
                await workflow.start_child_workflow(
                    KnowledgeRefreshWorkflow.run, args=[params.project, params.issue],
                    id=flight, parent_close_policy=ParentClosePolicy.ABANDON)
                return
            except WorkflowAlreadyStartedError:
                with contextlib.suppress(ApplicationError):     # it ended meanwhile: start again
                    await workflow.get_external_workflow_handle_for(
                        KnowledgeRefreshWorkflow.run, flight).signal(
                            KnowledgeRefreshWorkflow.merged_again, params.issue)
                    return
            except Exception as exc:  # noqa: BLE001 — the merge stands whatever the engine says
                workflow.logger.warning("the refresh of %s's code map was not started after #%s "
                                        "merged (%s) — the schedule's next one reads it",
                                        params.project, params.issue, exc)
                return
        workflow.logger.warning("the refresh of %s's code map could be neither started nor told "
                                "that #%s merged — the schedule's next one reads it",
                                params.project, params.issue)

    async def _ends_for_refinement(self, params: JobParams, result: RunResult) -> RunResult:
        """The job ends because the run found the card needs refinement: through the card's door it
        goes back to the backlog awaiting refinement with the run's finding, and the product owner
        takes it to its requester (`end_for_refinement`). The workflow then returns, which frees
        the lane; its ending is journalled as `awaiting_refinement`, its claim released.

        THE BUILDER'S FINDING AND THE CAUSE TRAVEL AS DATA (`RunResult.refinement_finding`,
        `refinement.cause_of`): the card's record keeps the finding part by part and the product
        owner's question is built from those parts, word for word — never from the note's prose.

        The park the box already applied travels by its id (`recorded_park`), so the door answers
        it from the card's record and nothing is said twice. BEST-EFFORT: the job ends whatever the
        activity managed, and the log says what it did not."""
        finding = getattr(result, "refinement_finding", None)
        cause = refinement.cause_of(result)
        try:
            await workflow.execute_activity(
                end_for_refinement,
                HoldSyncInput(project=params.project, issue=params.issue,
                              state=result.state.value, note=result.note or "",
                              event_id=recorded_park(result),
                              finding=finding.parts() if finding is not None else None,
                              cause=cause, cost_usd=result.total_cost_usd),
                start_to_close_timeout=timedelta(minutes=20), retry_policy=once(end_for_refinement))
        except Exception:  # noqa: BLE001 — the job ends and the lane frees whatever the door did
            workflow.logger.warning(
                "#%s needed refinement and could not be put back in the backlog through its door "
                "— the job ends and the lane frees; the card may still read as it was",
                params.issue)
        return RunResult(ticket_id=result.ticket_id, state=JobState.NEEDS_REFINEMENT,
                         note=result.note, pr_url=result.pr_url,
                         total_cost_usd=result.total_cost_usd, hold_cause=REFINEMENT_ENDED,
                         refinement_finding=finding, refinement_cause=cause, stop=result.stop)

    async def _file_the_documents(self, params: JobParams, result: RunResult) -> RunResult:
        """FILE THE DOCUMENTS THE CARD DELIVERS INTO THE PRODUCT'S CONTEXT REPOSITORY (T7), through
        the Documents door on the worker (`file_documents`): one commit by the factory, citing the
        card.

        A CARD OF DOCUMENTS ONLY (`DOCUMENTS_READY`) IS DELIVERED BY THE FILING: settled Done
        through its door, whose `delivered` tells its requester where to read them. No pull
        request, no merge wait, no deploy. A CARD OF CODE AND A DOCUMENT, merged: its document is
        filed and said on the card, and the merge's own tail goes on as always (`result` back).

        A FILING THAT FAILED IS A PARK, AND NOTHING IS LOST: the card is not delivered, the
        operators are told by the park's announcement, the documents stay with this job
        (`_documents`, `_unfiled`), and a resume files them again — the same documents, filed once
        whatever happened before (`authoring.file_delivered_documents` is idempotent)."""
        paths = ", ".join(f"`{d.path}`" for d in self._documents)
        try:
            filed = await workflow.execute_activity(
                file_documents,
                FileDocumentsInput(project=params.project, issue=params.issue,
                                   documents=list(self._documents),
                                   delivers=self._delivers or "documents",
                                   pr_url=result.pr_url or "",
                                   title=str(getattr(self, "_title", "") or "")),
                start_to_close_timeout=timedelta(minutes=10), retry_policy=_RETRY)
        except Exception as exc:  # noqa: BLE001 — a filing that could not run is one that failed
            filed = FiledDocuments(ok=False, detail=str(exc)[:300] or "the filing did not run")
        if not filed.ok:
            self._unfiled = result
            note = tl_voice.say(tl_voice.NARRATION, "documents.unfiled", params.language,
                                issue=params.issue, paths=paths, repo=filed.repo or "?",
                                why=filed.detail or "no reason was given")
            return RunResult(ticket_id=params.issue, state=JobState.ON_HOLD, note=note,
                             pr_url=result.pr_url, branch=result.branch,
                             total_cost_usd=result.total_cost_usd,
                             documents=list(self._documents), delivers=self._delivers,
                             documents_unfiled=True, hold_cause=CAUSE_ENVIRONMENT,
                             stop=_a_stop(params, stops.DOCUMENTS_UNFILED, file=paths,
                                          value=filed.repo))
        self._documents, self._unfiled = [], None
        where = ", ".join(f"[`{p}`]({link})" if link else f"`{p}`"
                          for p, link in zip(filed.paths, filed.links, strict=False))
        if result.state == JobState.DOCUMENTS_READY:
            said = tl_voice.say(tl_voice.NARRATION, "documents.filed", params.language,
                                repo=filed.repo, commit=filed.commit[:12], paths=where)
            await self._settle(params, JobState.DONE, said)
            return RunResult(ticket_id=params.issue, state=JobState.DONE, note=said,
                             branch=result.branch, total_cost_usd=result.total_cost_usd,
                             delivers=result.delivers, review=result.review,
                             agent_runs=result.agent_runs, spent_turns=result.spent_turns)
        await self._coord_say(tl_voice.say(tl_voice.NARRATION, "documents.filed-with-the-code",
                                           params.language, issue=params.issue,
                                           repo=filed.repo, commit=filed.commit[:12],
                                           paths=where), "merge")
        return result

    def _pr_left_open(self, result: RunResult) -> str:
        """The pull request a skip of `result`'s park leaves open for a person, or "" (#938).

        ONE THE JOB NAMES IS NOT ONE THAT IS OPEN: a filing that failed is parked after its merge
        (`documents_unfiled`), and one whose ending was seen was merged or closed (`_pr_end`). And
        a park that names none still has the one an earlier pass opened (`_job_pr`)."""
        if result.documents_unfiled or self._pr_end:
            return ""
        return result.pr_url or self._job_pr

    @staticmethod
    def _skip_event() -> str:
        """The id of this job's skip in the card's record. TWO HANDS SETTLE IT — the action row as
        the person decides, and this job's own ending — and one id makes them one transition: the
        second is answered from the first one's row, so the card moves and is commented on once."""
        return f"skipped-{workflow.info().run_id}"

    async def _skip(self, params: JobParams, result: RunResult, why: str, *,
                    by_a_person: bool, pr_closed: bool = False) -> RunResult:
        """A person told the factory to stop. ONE ending for every place they can say it — five,
        and since #409 a sixth: the merge gate's `discard`.

        THERE WERE FIVE, AND THE FIRST FIX CAUGHT ONE (pilot, 2026-08-16). An operator can skip at
        the impediment gate, at a rate-limit pause, during CI repair, on a PR that keeps falling
        behind, and on one that conflicts with its base — and every one of them returned
        `ON_HOLD`, the state the job carried BEFORE anybody decided. The panel went on saying
        `on_hold`, the card stayed in *Needs Action*, and no comment recorded that a human had
        acted: *"o status não on_hold e sim skipped, ou seja, o que realmente aconteceu."*

        Patched at the call site rather than here, so an in-flight job replaying pre-fix history
        skips the new command consistently wherever it happens to be parked (TMPRL1100).

        `why` is kept verbatim from each site: it is the only thing that says what the ticket was
        skipped FROM, and the comment is where that has to survive.

        AND `by_a_person` DECIDES WHETHER ANY OF THIS APPLIES. `_wait_operator` returns its
        DEFAULT when the window elapses, and at the impediment gate that default is `"skip"` — so
        the first version of this recorded an expired deadline as somebody's decision, on the
        client's ticket, under a test of mine asserting it did not. Nobody acted there: the job is
        `ON_HOLD` with the reason it was always going to have.

        A PULL REQUEST STILL OPEN IS LEFT FOR A PERSON, AND SO IS ITS CARD (#938,
        `_pr_left_open`); `pr_closed` is the discard's, which has just closed it."""
        if not by_a_person or not workflow.patched("a-skip-is-recorded"):
            return RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD,
                             pr_url=result.pr_url, note=why, stop=result.stop,
                             failure=result.failure)
        kept_said = await self._keep_its_documents(params, result) if workflow.patched(
            "a-skip-keeps-its-documents") else ""
        pr = "" if pr_closed else self._pr_left_open(result)
        left = (f"The pull request {pr} is left open for a person, and the card waits for them."
                if pr else "Nothing was delivered: the ticket stays open and goes back to the "
                           "backlog.")
        await self._settle(
            params, JobState.SKIPPED,
            f"Skipped from the operator's surface — the factory has stopped working on this and "
            f"the queue is free. {left} What it was skipped from: {why[:400]}"
            + (f"\n\n{kept_said}" if kept_said else ""),
            open_pr=pr, event_id=self._skip_event(), stop=result.stop)
        return RunResult(ticket_id=result.ticket_id, state=JobState.SKIPPED,
                         pr_url=result.pr_url, note=why, failure=result.failure,
                         total_cost_usd=result.total_cost_usd,
                         stop=_a_stop(params, stops.SET_ASIDE, was=stops.code_of(result.stop)))

    async def _keep_its_documents(self, params: JobParams, result: RunResult) -> str:
        """THE DOCUMENTS A SKIPPED CARD'S JOB HAD WRITTEN ARE KEPT, as a stop nobody answered keeps
        them (`_say_it_ends`): a skip ended the job and kept nothing, and the card's next job began
        without what had been written. "" when it wrote none, or they could not be kept."""
        work = self._what_it_did(result)
        if not work.documents:
            return ""
        try:
            return await workflow.execute_activity(
                keep_what_a_skip_leaves,
                StopEndsInput(project=params.project, issue=params.issue, run=_the_jobs_run(),
                              stop=self._waits_over, ended=True, until=workflow.now().isoformat(),
                              note=result.note or "", state=result.state.value,
                              operators_only=True, pr_url=self._job_pr or result.pr_url or "",
                              released=True, work=work),
                start_to_close_timeout=timedelta(minutes=10),
                retry_policy=once(keep_what_a_skip_leaves))
        except ActivityError as exc:
            workflow.logger.warning("#%s: the documents of the card set aside were not kept (%s)",
                                    params.issue, describe(exc))
            return ""

    async def _settle(self, params: JobParams, state: JobState, note: str, *,
                      open_pr: str = "", event_id: str = "",
                      stop: stops.Stop | None = None) -> None:
        """Record a job's terminal outcome on the tracker — the column and one comment.

        ONE HELPER, TWO ENDINGS. `_finish_at_the_merge` and the skip above both need exactly this,
        and both exist because the same defect was found twice in two days: a human acts, the floor
        moves, and the board goes on showing what was true before they did. Best-effort by
        construction — the decision has already been taken and nothing about recording it may
        undo it.

        A MERGE THIS JOB DID NOT MAKE IS SAID FIRST (`_merged_note`): who made it, before what
        follows any merge."""
        if self._merged_note and state in (JobState.MERGED, JobState.DONE):
            note = f"{self._merged_note}\n\n{note}"
        try:
            await workflow.execute_activity(
                settle_ticket,
                HoldSyncInput(project=params.project, issue=params.issue,
                              state=state.value, note=note,
                              pr_url=open_pr, pr_left_open=bool(open_pr),
                              event_id=event_id,
                              merged_by=self._merged_by if state == JobState.MERGED else "",
                              **({"sandbox": params.sandbox, "change": params.change,
                                  "stop": stops.told(stop)}
                                 if state == JobState.SKIPPED else {})),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=AGAIN)
        except Exception:  # noqa: BLE001 — the outcome stands whatever the tracker says
            workflow.logger.warning("could not settle %s#%s as %s — the card may still show what "
                                    "was true before", params.project, params.issue, state.value)

    async def _finish_at_the_merge(self, params: JobParams, result: RunResult) -> None:
        """The merge is the end of the road for this project — say so, on the board and in words.

        THE CARD COULD NOT REACH DONE (pilot, 2026-08-16). `JobState.MERGED` maps to *In review*
        deliberately, because a merged change is still overseen while it deploys; the column past
        it is written by `PromotionRunner`, and the promotion tail runs only when the manifest
        declares `environments:`. A project without them — which is every project this platform's
        own onboarding creates — therefore merged, freed the floor, and left its card in *In
        review* for ever, with the last word on the ticket being "PR ready for review".

        AND SILENCE WAS THE OTHER HALF. The operator asked the right question before merging:
        *"when the merge is done a deploy to staging happens, and I have not seen anywhere that
        picks up the staging domain so somebody can be asked to validate it"*. He was right, and
        nothing said so. The post-merge half of this platform is real — a deploy watch, a
        promotion chain, a production gate, a client asked to try it — and all of it is switched
        on by manifest keys the onboarding never mentions. A factory that quietly does nothing
        looks exactly like a factory whose next step has not arrived yet.

        So the closing comment states what THIS project declared and what follows from it, and
        names the file where that is changed. It is derived from the manifest the run carried, not
        from a template: a project that DOES declare a watch is told what is being watched.

        PATCHED, BEST-EFFORT, AFTER THE MERGE. A job in flight when this shipped must replay
        deterministically (TMPRL1100), and nothing about recording an outcome may fail a ticket
        that has already landed.

        NOT WHERE A WATCHED DEPLOY IS THE LAST STAGE (#448 slice 5): that card waits In review and
        the watch ends it (`DeployWatchWorkflow._the_last_stage`). `watching_a_deploy` is said
        here now only by a history recorded before that, or a merge with no pull request to watch.
        """
        if not workflow.patched("merge-is-the-end-when-nothing-follows"):
            return
        # THE SENTENCES ARE `after_merge`'s (ADR-0049 slice 5), word for word: the attended driver
        # settles at the merge too now, and two copies of what a merge MEANS is how the two
        # drivers came to answer the same question differently in the first place.
        cfg = result.post_merge_deploy
        note = after_merge.watching_a_deploy(cfg) if cfg else after_merge.NOTHING_FOLLOWS
        await self._settle(params, JobState.DONE, note)

    def _confirm_the_stage(self, params: JobParams, staging: RunResult) -> str:
        """What a project whose chain ENDS at its last stage is told (#122).

        It is an ASK, not a status line. There is no production gate behind this, so somebody
        confirming the change is right is the whole of what is left — and a message that merely
        reports "verified, nothing is waiting on an approval" is how the shops with the shortest
        pipelines ended up being the only ones never asked to look at anything.

        AN EMPTY ADDRESS NEVER IMPLIES ONE. Without a declared `url:` this says so and names the
        field, rather than sending a person to look somewhere nobody named."""
        stage = staging.look_stage
        if not stage:
            return tl_voice.say(tl_voice.NARRATION, "stage.no-environment", params.language,
                                issue=params.issue)
        if staging.look_at:
            return tl_voice.say(tl_voice.NARRATION, "stage.confirm-at", params.language,
                                issue=params.issue, stage=stage, where=staging.look_at)
        return tl_voice.say(tl_voice.NARRATION, "stage.confirm-no-url", params.language,
                            issue=params.issue, stage=stage)

    async def _spawn_deploy_watch(self, params: JobParams, result: RunResult, *,
                                  delivers: bool = False) -> bool:
        """On merge, kick off the abandoned deploy-watch child (ADR-0005) and return at once —
        the job ends at the merge, so the floor frees immediately; the watch runs on its own.
        ParentClosePolicy.ABANDON lets it outlive this workflow's completion. Best-effort: a
        failure to start the watch must NEVER fail an already-merged job (worst case: no deploy
        notification), so we swallow errors and let the job complete.

        `delivers` says the deploy is the card's LAST stage (#448 slice 5): the card waits In
        review, and the watch settles it — Done and announced when green, held when not. Returns
        whether a watch is on this change, so a card whose watch never started is not left waiting.

        ONE WATCH PER CHANGE OF THE CARD (#448 slice 4, from the review of #503). The id was the
        project and the card, and a card has more than one change since its requester can say "not
        yet" at the last gate: the first change's watch can still be running when the second
        merges, the engine refuses a second workflow under a running one's id, and the refusal was
        read as a re-run — so the second change's deploy was never watched. A later change's watch
        carries its number, the one its branch carries (`namespace.job_branch`: `-2` for the
        second change), so the two are told apart on the engine as they are on the forge. The first
        change keeps the id it always had, byte for byte: the panel reads it (`view._deploy_state`)
        and every history recorded before this replays it.

        PATCHED, because an id is the shape of a command (TMPRL1100) — and asked only for a later
        change, so a first change records no marker. A later change whose history predates it
        replays the id it had.

        AND A REFUSAL SAYS WHICH IT IS. "Already started" is the engine saying this very watch is
        running — a re-run of the same change; anything else is the engine refusing to start it at
        all, and the log says so rather than passing it off as the harmless case. Either way this
        job started no watch, and one it did not start was not told what this card's last stage is
        (`delivers`): the card is settled at the merge rather than left In review for it."""
        cfg = result.post_merge_deploy
        if not (cfg and result.pr_url):
            return False
        watch_id = f"beeverforge-deploy-{params.project}-{params.issue}"
        if params.change and workflow.patched(_A_LATER_CHANGE_WATCHES_ITS_OWN_DEPLOY):
            watch_id = f"{watch_id}-{params.change + 1}"
        try:
            await workflow.start_child_workflow(
                DeployWatchWorkflow.run,
                DeployWatchInput(
                    project=params.project, issue=params.issue, pr_url=result.pr_url,
                    workflow=cfg.workflow, env=cfg.env, timeout_minutes=cfg.timeout_minutes,
                    url=getattr(cfg, "url", "") or "", delivers=delivers,
                    expects=list(getattr(result, "expected_artefacts", None) or []),
                    correlation_id=params.correlation_id,
                    lead_first=params.lead_is_a_session,
                ),
                id=watch_id,
                # inherit the parent's task queue (beeverforge-jobs in prod) so the same worker
                # fleet
                # runs the watch — no separate deployment, and tests run it on their own queue.
                parent_close_policy=ParentClosePolicy.ABANDON,
            )
        except WorkflowAlreadyStartedError:
            # ALREADY WATCHING THIS CHANGE — a re-run of it. The merge stands and the floor must
            # free regardless. Never let the watch's start block the job (A3).
            workflow.logger.warning("deploy-watch %s is already running — a re-run of %s#%s; it "
                                    "goes on watching", watch_id, params.project, params.issue)
            return False
        except Exception as exc:  # noqa: BLE001 — the merge stands whatever the engine says
            # THE ENGINE REFUSED TO START IT — not a re-run, and nothing is watching this deploy.
            workflow.logger.warning("the engine refused to start deploy-watch %s for %s#%s (%s) — "
                                    "the merge stands, and this deploy will not be reported",
                                    watch_id, params.project, params.issue, exc)
            return False
        return True

    async def _stamp_title(self, params: JobParams) -> None:
        """Stamp the ticket's title into the workflow memo so the panel shows it beside the
        number ("#123 Add health check") for the WHOLE run — done up front, before the long
        run_job. Best-effort: a title is cosmetic, so a lookup failure is swallowed and the job
        proceeds titled only by its number."""
        try:
            title = await workflow.execute_activity(
                fetch_ticket_title,
                TicketRef(project=params.project, issue=params.issue),
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=_TWICE,
            )
            if title:
                workflow.upsert_memo({"title": title})
                self._title = title  # reused by the metrics record so the cost table reads
        except Exception:
            workflow.logger.info("no title stamped for %s#%s", params.project, params.issue)

    async def _preflight(self, params: JobParams, *, again: bool = False) -> RunResult | None:
        """ADR-0013 D2/D3 — size the ticket on the worker BEFORE any Fargate. Returns:
        None → fit/degraded/error: run the job exactly as before;
        SPLIT → the ticket was SPLIT (children created, parent closed): complete, free floor;
        NEEDS_REFINEMENT → unclear: a preformed result the caller parks (Resume re-runs after
        the human clarifies — preflight runs again then, judging the improved text);
        SKIPPED → `not_ready`: the card cannot start (material the builder cannot open, a
        criterion no check can prove, a deliverable that is not code), returned with its reason
        and without holding the floor;
        SKIPPED → `waits` / `undecided` (#1025): the Tech Lead decided the card waits for a card
        not delivered yet, or could not decide what it waits for yet. The card stays in its queue,
        where the pickup holds it on its decision or the next poll asks again.

        `again`: the card is about to be built a second time, under the pull request it has open
        (#1303). What makes it unbuildable as written still stops it. It is not split, which would
        close the parent over that pull request, and it left the door's queue at its first build."""
        try:
            v = await workflow.execute_activity(
                preflight_check,
                PreflightInput(project=params.project, issue=params.issue,
                               correlation_id=params.correlation_id),
                # it reads the verdict the card's door recorded, so another try is quick, and the
                # three together hold a job for less than the one try of twenty minutes it had
                start_to_close_timeout=timedelta(minutes=5),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=AGAIN,
            )
        except Exception as exc:  # noqa: BLE001 — gate trouble → run the job, never block on it
            workflow.logger.warning("#%s: the pre-flight gate did not run (%s) — the job proceeds "
                                    "ungated, so an oversized ticket will not be caught here",
                                    params.issue, exc)
            return None
        if again and v.verdict in ("split", "unverified"):
            return None
        if v.verdict == "unverified":
            # NOT VERIFIED BEFORE THE LANE (ready-before-the-lane): the card changed between its
            # door and this job, or reached the engine past every door. No pass runs: the job ends
            # and frees the lane, and the card, left in its queue, is checked at the next door.
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"not verified before the lane: {v.reasons}"[:400],
                             stop=_a_stop(params, stops.NOT_CHECKED))
        if v.verdict == "not_ready":
            # THE CARD IS RETURNED WITH ITS REASON AND THE FLOOR IS FREE (S1): the activity wrote
            # the reason on the card; this ends the run as SKIPPED, like the gather's question,
            # so the next card in the queue starts instead of waiting behind a park.
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"not ready to start: {v.reasons}"[:400],
                             stop=_a_stop(params, stops.NOT_READY))
        if v.verdict == "waits":
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"waits for a card not delivered yet: {v.reasons}"[:400],
                             stop=_a_stop(params, stops.WAITS_FOR_A_CARD))
        if v.verdict == "undecided":
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"what it waits for is not decided yet: {v.reasons}"[:400],
                             stop=_a_stop(params, stops.WAITS_UNDECIDED))
        if v.verdict == "asked":
            # THE TECH LEAD ASKED BEFORE STARTING (S4): the product role settled the card's
            # questions from the record and the card is back in TO-DO carrying them, or the rest
            # waits on its requester, on the card. Either way the floor is free.
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"asked before starting: {v.reasons}"[:400],
                             stop=_a_stop(params, stops.ASKED_FIRST))
        if v.verdict == "unclear":
            qs = "; ".join(v.questions)[:300] or v.reasons[:300]
            return RunResult(ticket_id=params.issue, state=JobState.NEEDS_REFINEMENT,
                             note=f"pre-flight: can't size this ticket — {qs}",
                             refinement_cause=refinement.CARD_CONTENT,
                             stop=_a_stop(params, stops.NOT_SIZED, question=qs))
        if v.verdict == "split" and v.children:
            rate_waits = 0
            while True:
                try:
                    split_in = SplitInput(project=params.project, issue=params.issue,
                                          children=v.children, reasons=v.reasons,
                                          correlation_id=params.correlation_id)
                    if workflow.patched("split-requires-child-criteria"):
                        split_in.child_criteria_required = v.child_criteria_required
                    note = await workflow.execute_activity(
                        split_ticket,
                        split_in,
                        start_to_close_timeout=timedelta(minutes=5),
                        retry_policy=_TWICE,  # idempotent (search-first)
                    )
                    return RunResult(ticket_id=params.issue, state=JobState.SPLIT, note=note)
                except ActivityError as exc:
                    reset_at = _rate_limit_reset(exc) if workflow.patched(
                        "split-waits-for-rate-limit") else None
                    if reset_at is not None and rate_waits < _MAX_SPLIT_RATE_WAITS:
                        # THE FORGE'S BUDGET IS OUT, NOT THE SPLIT BROKEN (#700): wait for the
                        # reset on a durable timer (it survives a worker restart; no external
                        # scheduler) and ask again. Bounded: the wait is capped and so is the
                        # number of waits.
                        rate_waits += 1
                        wait = min(max(reset_at - workflow.now().timestamp(), 1.0),
                                   _MAX_SPLIT_RATE_WAIT_S)
                        workflow.logger.warning(
                            "#%s: the forge's rate limit is spent — waiting %ds for its reset "
                            "and splitting again (wait %d of %d)", params.issue, int(wait),
                            rate_waits, _MAX_SPLIT_RATE_WAITS)
                        await workflow.sleep(wait)
                        continue
                    workflow.logger.warning("#%s: the automatic split failed (%s) — parking with "
                                            "the proposal for a person to split by hand",
                                            params.issue, exc)
                    # splitting failed → park with the proposal so a human can split by hand
                    refusal = _split_refusal(exc) if workflow.patched(
                        "split-requires-child-criteria") else ""
                    if reset_at is not None:
                        why = (f"the forge's rate limit was still spent after {rate_waits} "
                               f"waits (resets at {_utc(reset_at)})")
                    elif refusal:
                        why = refusal  # the sentence the split was refused with (#1148)
                    else:
                        why = "the auto-split failed"
                    return RunResult(
                        ticket_id=params.issue, state=JobState.NEEDS_REFINEMENT,
                        note=f"pre-flight judged this too large ({v.reasons[:200]}) but "
                             f"{why} — split it manually",
                        # DECLARED, NOT RE-READ: the note names a rate limit, which the tech-lead
                        # would read as throttling and auto-resume — into a run of the ticket the
                        # sizer said is too large. The ticket needs a person. A refusal names the
                        # children, and one called "Retry on a rate limit" read the same way.
                        hold_cause=CAUSE_REQUIREMENT if reset_at is not None or refusal else "",
                        refinement_cause=refinement.CARD_CONTENT,
                        stop=_a_stop(params, stops.SPLIT_FAILED, tried={"wait": rate_waits}),
                    )
        return await self._gather(params, v)  # fit / degraded

    async def _gather(self, params: JobParams, v) -> RunResult | None:
        """ADR-0048 §1 — after a `fit`, gather what the bundle does not know about the files the
        change will touch, BEFORE the plan spends a budget. Its own activity: the sizing is a
        twenty-minute, single-attempt gate, and a clone, an authoring pass, a publish and a
        product-role answer do not fit inside it (refutation 8). Returns None to run the job as
        before — the gather was off, everything was established, or it failed and said so — and a
        preformed SKIPPED result when the question is on the card and the card is parked.

        PATCHED: a job in flight when this shipped replays a history with no second activity here,
        and `workflow.patched` keeps it that way (TMPRL1100 — the same gate four other commands in
        this file carry). Degraded verdicts and verdicts naming no area gather nothing: there is
        nothing to judge, and a sizing that could not run is not a sizing to build on."""
        if (v.verdict != "fit" or v.degraded or not v.touches
                or not workflow.patched("preflight-gathers")):
            return None
        try:
            g = await workflow.execute_activity(
                gather_context,
                GatherInput(project=params.project, issue=params.issue, touches=list(v.touches),
                            correlation_id=params.correlation_id),
                # the sum of its parts: a clone, up to `okf_concept_budget` authoring passes, a
                # publish, and up to QUESTIONS_PER_CARD product-role answers at ~12 minutes each
                start_to_close_timeout=timedelta(minutes=90),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=once(gather_context),  # one that could not run delays no job
            )
        except Exception as exc:  # noqa: BLE001 — the gather informs; it never blocks a job
            workflow.logger.warning("#%s: the gather did not run (%s) — the job proceeds without "
                                    "it", params.issue, exc)
            return None
        if g.verdict == "closed" and not self._starts_over:
            # closed while the gather ran, before any pass of it (#1574). No history recorded
            # before this verdict existed holds it, so there is nothing to patch
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED, note=g.note[:400],
                             stop=_a_stop(params, stops.NOT_CHECKED))
        if g.verdict != "asked":
            return None
        return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                         note=f"asked before starting: {g.note}"[:400],
                         stop=_a_stop(params, stops.ASKED_FIRST))

    async def _until_its_deploys_end(self, look, inp, **options) -> RunResult:
        """A look at the promotion chain (`promote_staging`, `release_prod`), made again every
        `_A_DEPLOY_IS_LOOKED_AT` while a stage's deploy still runs: one that took longer than the
        box waits was held as "not reached", and nothing ever read that it had ended well. The box
        says when the project's time is over (`timeouts.promotion_minutes`). THE NEXT CARDS DO NOT
        WAIT FOR IT. Only a look this code asked for answers `stage_pending`, so a history recorded
        before it looks once, as it did."""
        began = workflow.now()
        seen = await workflow.execute_activity(
            look, inp.model_copy(update={"waited": 0}), **options)
        while seen.stage_pending and workflow.patched(_A_DEPLOY_IS_WAITED_FOR):
            self._gives_its_place_up()
            await workflow.sleep(_A_DEPLOY_IS_LOOKED_AT)
            waited = int((workflow.now() - began).total_seconds() // 60)
            seen = await workflow.execute_activity(
                look, inp.model_copy(update={"waited": max(1, waited)}), **options)
        return seen

    @staticmethod
    def _promotion_box(params: JobParams, *, live: bool) -> dict:
        """Which box the promotion inputs name: the JOB'S, `params.sandbox`.

        The two promotion inputs were built here without a box, so `run_job`, the review pass and
        the CI repair ran on the job's box while promotion ran on the WORKER'S `default_sandbox()`
        — two sources of truth for one job's box, and a job on a remote add-on box promoted on a
        worker whose default is `container` was refused non-retryably with nothing launched.

        `live` is `workflow.patched("promotion-box-kind")`. Naming the box changes an ACTIVITY
        INPUT on a path with jobs in flight; a history that predates the marker built these inputs
        with `""` and let the activity resolve the deployment's box (`_run_promotion`), and it
        keeps doing so — that fallback exists for exactly those histories, not for new ones.
        Pure: `params.sandbox` is data the workflow already holds, so nothing here reads the
        environment under replay."""
        return {"sandbox": params.sandbox} if live else {}

    async def _watch_to_merge(self, params: JobParams, result: RunResult,
                              note: str = "PR open — checking CI") -> RunResult:
        """Hold the floor in the durable merge watch until the pull request lands or parks.

        A METHOD BECAUSE THERE ARE TWO WAYS IN (ADR-0049 slice 3d). The first is an attempt that
        just opened a pull request; the second is a person resuming a hold the forge caused by
        refusing their merge. Written twice, the panel's wait and the `finally` that clears it
        would be two things to keep in step — and the `finally` is the one that matters: without
        it a park inside the watch leaves the panel saying a merge is being watched when the job
        is waiting for a person.

        WITH A NOTE, like the three assignments inside `_ci_merge_loop`. The first entry was the
        only one without, so between here and the loop's first iteration the panel had a wait with
        nothing saying what it was on. A brief window, and briefly showing a wait without its
        reason is still the one thing this platform promises not to do; a suite run caught it as
        an intermittent `assert "note" in mw`.

        Extracting it moves no COMMAND: `_merge_wait` is workflow state and the watch's own
        command sequence is unchanged, so a job in flight replays exactly as it recorded."""
        self._watched = result
        # surface the wait to the panel: auto=False → "waiting for YOUR merge"
        self._merge_wait = {"pr_url": result.pr_url, "auto": bool(result.auto_merge),
                            "note": note}
        if result.waits_for_main is not None:
            self._merge_wait = self._as_it_waits_for_main(params, result)
        # A PULL REQUEST FOUND OPEN, WITH A PASS OF ITS OWN OUT AND UNANSWERED (#1303, rehearsal
        # merge-10b, card #222): `pushed_after_review` says so by name, or says nothing at all and
        # `_a_pass_is_out` is the only word on it — a walk's own reported pass (`A_PASS_AT_THE_
        # MERGE` and the rest of `THE_FACTORYS_CORRECTIONS`) is neither: it names its OWN reason,
        # and the telling below is its to make, not this one's to hold.
        why_reported = result.pushed_after_review
        found_open_here = why_reported in ("", THE_PULL_REQUEST_WAS_ALREADY_OPEN) \
            and self._a_pass_is_out and workflow.patched(_A_FOUND_OPEN_IS_TOLD_BY_ITS_ROAD)
        self._found_open_tells = found_open_here    # …so its road owes the requester itself
        a_pass_is_read_here = bool(why_reported or self._a_pass_is_out)
        if a_pass_is_read_here:
            answered = await self._it_came_pushed_to_after_its_review(params, result)
            if answered is not None:
                return answered
        # THE PERSON WHO ASKED FOR THE CARD HEARS THAT IT IS NOW THEIRS TO TRY (#401). A merge a
        # person decides waits on a look, and on a deployment where the requester is that person
        # the role that promised "eu aviso aqui" said nothing: the card's comment and the panel
        # knew, and the person found out by opening the board. Told here because both ways into a
        # human gate pass through this line, and told once per card and pull request whichever
        # way it came (`events.ready_for_you`).
        #
        # AN ARMED AUTO-MERGE WAITS ON A BUILD, NOT ON A PERSON, so it tells nobody — asked FIRST,
        # so such a job records no marker. PATCHED, because it is a new command on a path jobs are
        # already sitting in (TMPRL1100); a job whose history predates it is told by the
        # tech-lead's round instead, which already lists every gate a person holds.
        #
        # NOT WHILE A PASS IS BEING READ HERE (#1303, rehearsal merge-10b, card #222): the line
        # above already asked for a whole re-reading of the branch, and `_it_came_pushed_to_
        # after_its_review` owns whether and when the requester hears anything about it — ADR-0003
        # says nobody is told before that new review has READ. Falling through to this generic
        # "ready for you" regardless told the requester of a merge of theirs while a reading that
        # had not come back yet was still the only word on it, and the read that then came back —
        # twice, read once more each time CI needed another repair — was never waited for.
        #
        # ASKED IN THE CHAIN, NEVER AHEAD OF IT (delta reading 3, 4e86e098c, L1: computing every
        # condition unconditionally ahead of the chain asked a LATER elif's own marker at a job's
        # first-ever look, where an older job never asked it there at all). A marker asked where
        # an older job never asked it is memoized False on replay, and the place that job DID
        # record it then has no matching command. `found_open_here` stands behind its own
        # marker, so an older job never takes it — this chain is asked in order, as before.
        if found_open_here:
            pass
        elif result.waits_for_main is not None:
            pass        # …and one that waits for the main line is nobody's to do anything about
        elif (not result.auto_merge and self._the_lead_is_first()
                and not self._the_merge_is_the_peoples()):
            self._merge_owed = True         # the Tech Lead's session looks first
        elif (not result.auto_merge and self._a_pass_is_due(params, result)
                and workflow.patched(_A_FIRST_REVIEW_AWAITS_THE_PASS)):
            # A PASS OF THE FACTORY'S IS DUE ON WHAT THE FIRST REVIEW FOUND: nobody is called yet;
            # they hear if it ends with them (`_the_tech_leads_pass`, `_whoever_is_owed_hears_it`)
            self._telling_held = True
        elif not result.auto_merge and workflow.patched("the-requester-hears-it-is-theirs"):
            await self._tell_the_requester(params, result)
        if result.auto_merge:
            # AN ARMED AUTO-MERGE LANDS WITHOUT THE JOB: what the description says is settled now
            await self._the_description_is_current(params, result, result.pr_url or "")
        if self._head_read_pending is not None:
            pending, self._head_read_pending = self._head_read_pending, None
            head_result, head_url, head_why, head_gates, head_named = pending
            answered = await self._a_new_head_is_read(
                params, head_result, head_url, why=head_why, gates=head_gates, named=head_named)
            if answered is not None:
                return answered
        try:
            over = await self._ci_merge_loop(params, result)
            await self._the_grants_are_written()
            return over
        except _ItEnded:
            # SEEN BY THE QUESTION ASKED ON ITS OWN, and answered as the watch's own look would
            if self._pr_end == "merged":
                result.state = JobState.MERGED
                await self._a_person_merged_it(params, result)
                return result
            return await self._the_pr_ended_outside(
                params, result.pr_url or "", status=self._pr_end) or result
        finally:
            self._merge_wait = None
            self._watched = None
            self._goes_back_to_work()   # the watch is over: its wait is not in the stuck hours

    async def _only_the_factory_touched_it(self, params: JobParams, pr_url: str) -> bool:
        """ADR-0003, "One exception, 2026-12-20": whether every commit of `pr_url` after the one
        first read is the factory's — through `only_the_factorys`, which asks in order what the
        factory recorded itself of its own pushes (`_pushed_heads`, every head a completed pass of
        this card's own has already said it pushed), then the identity the forge itself says this
        credential pushes as where it can say, the one commit first read where it cannot, and
        only then raw git fields.

        FALSE WHEN IT CANNOT BE TOLD — an unread pull request, a commit first read that is not
        among its commits, a list that does not reach the head read at the same moment, one
        commit that resolves to none of the three — the same rule the branch itself is read
        under: a person, not a guess, stands at a merge nobody can answer for.

        ANSWERED FOR ONE HEAD (#1303 sixth reading, G1): `only_the_factorys` names the commit it
        read this verdict at, and that head is added to `_pushed_heads` — so a reading of a
        correction at any OTHER commit (somebody pushed between this answer and the checkout) is
        caught as "pushed since" where the reading comes in (`_the_reading_is_in`), not let
        through on a yes that was never about that commit.

        A CALL THAT FAILS OR TIMES OUT EVERY ATTEMPT IS "CAN'T TELL" TOO (#1303, delta reading):
        one commit asks one request of the forge (Azure DevOps names no cheaper read), so the
        ceiling is wide rather than sized to a count this job does not have ahead of asking; past
        it the job does not error — a person stands at a merge nobody could answer for either
        way."""
        try:
            told = await workflow.execute_activity(
                only_the_factorys, WhoseCommitsInput(project=params.project, pr_url=pr_url,
                                                     first_read=self._first_read,
                                                     known=list(self._pushed_heads)),
                start_to_close_timeout=timedelta(minutes=10), retry_policy=_RETRY)
        except ActivityError as exc:
            workflow.logger.warning(
                "#%s: whose the commits are since %s could not be told (%s) — a person's",
                params.issue, self._first_read[:10], str(exc)[:200])
            return False
        if isinstance(told, str) and told:
            self._pushed_heads.append(told)     # the head it answered for, and no later one
        return bool(told)

    async def _a_person_pushed(self, params: JobParams, result: RunResult, pr_url: str) -> None:
        """A COMMIT THAT IS NOT THE FACTORY'S WAS PUSHED ONTO THE PULL REQUEST OF A CARD THAT WAITS
        FOR A PERSON, after the commit the review read or in its place (ADR-0003: the verdict in
        front of a person is of what is there). The verdict is marked out of date, on the card and
        on the board, ONCE for each verdict (one already out of date is not told again), naming
        the commit and who made it. A card whose tracker did not take the line is told at a later
        round, `_TELLS_OF_A_PUSH` tries in all. NO PASS IS USED, nothing is armed or read, and
        the branch is as the person left it: the factory does not review, repair or vouch for it.

        ASKED ONLY OF A CARD WHOSE GATE IS A PERSON'S AND WHOSE VERDICT STANDS READ: not while a
        pass is out, a hand is mending, or a head is unread, and never where the merge is the
        factory's own, so its own pass and its own merge behave as they did. A LOOKUP THAT FAILED
        OR COULD NOT READ IS "CANNOT TELL": logged, nothing is written, and the watch goes on.

        ONCE AN HOUR, NOT AT EVERY ROUND, in a job whose history has grown long
        (`_A_LONG_HISTORY`): its length is the engine's own, and the same on a replay.

        PATCHED: an activity in a loop with jobs sitting in it; a job whose history predates it
        replays unchanged. The mark is a field and the words an ordinary say, so it is replay-safe
        beyond the one activity."""
        if self._untold[1]:     # set below only, so behind the same patch
            await self._tell_of_the_push(*self._untold)
            return
        if (result.auto_merge or not params.review or not self._verdict or not self._verdict_of
                or self._verdict.get("stale") or self._unread or self._a_pass_is_out
                or self._hand is not None or self._held_pass is not None
                or not workflow.patched(_A_PERSONS_PUSH_IS_SEEN)):
            return
        now = workflow.now()
        if (self._looked_for_a_push is not None
                and now - self._looked_for_a_push < _LOOKED_FOR_EVERY
                and workflow.info().get_current_history_length() > _A_LONG_HISTORY):
            return
        self._looked_for_a_push = now
        try:
            pushed = await workflow.execute_activity(
                a_commit_from_outside,
                WhoseCommitsInput(project=params.project, pr_url=pr_url,
                                  first_read=self._verdict_of, known=list(self._left_since)),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=AGAIN)
        except ActivityError as exc:
            workflow.logger.warning("#%s: whether a person pushed onto %s could not be told (%s)",
                                    params.issue, pr_url, describe(exc, limit=200))
            return
        if pushed is None:
            return
        who = f"{pushed.commit[:10]} · {pushed.author}"
        self._outside = tl_voice.say(
            tl_voice.NARRATION, "review.pushed.stale", params.language, why=who)
        self._the_reviewed_code_is_gone(self._outside)
        await self._tell_of_the_push(who, _TELLS_OF_A_PUSH)

    async def _tell_of_the_push(self, who: str, tries: int) -> None:
        """One try at the card's line about a person's push, and what is left where it failed. A
        reading that came meanwhile (`_remember_verdict`) has nothing left to tell."""
        self._untold = (who, tries - 1)
        if await self._say_who_acts("review.pushed", why=who):
            self._untold = ("", 0)

    async def _it_came_pushed_to_after_its_review(self, params: JobParams,
                                                  result: RunResult) -> RunResult | None:
        """THE WALK ITSELF SAYS SOMETHING PUSHED, OR MAY HAVE, AFTER THE REVIEW
        (`RunResult.pushed_after_review`): a builder pass at the merge, or a pull request this
        walk found already open. The job merges nothing by itself on this card, the people are
        told once, and where a pass is known to have written, its head is read so that the
        verdict a person sees is of what is there. Also the catch-up of a pass that died before
        it could be said, and of what was given to the head it may have replaced. The mark is spent
        here: a resume into this watch does not read again.

        A PASS THE WALK SAID A NEW REVIEW DECIDES (`RunResult.a_reading_decides`) is read before
        anybody is told, as a repair's is; the walk's own word, so a walk from before it keeps what
        it told the card.

        A PASS CUT BY A RESTART is a correction like any other (ADR-0003, "One exception,
        2026-12-20"): the walk found this card's pull request open with a pass of its own out and
        unanswered, this project takes the commit that is read, and nobody but the factory touched
        the branch meanwhile (`_only_the_factory_touched_it`) — so the reading after it is the
        whole one, from the commit first read, handed what the pass began from (`_as_it_began`):
        the names of the tests a criterion's proof is, and the document the card also delivers,
        which the walk that merely finds a pull request open knows nothing of itself."""
        why, pr_url = result.pushed_after_review, result.pr_url or ""
        if why and not workflow.patched(f"{A_PASS_ARMS_NOTHING}-on-the-walk"):
            return None
        result.pushed_after_review, self._passes_read = "", -1
        base_cut = (why == THE_PULL_REQUEST_WAS_ALREADY_OPEN and self._a_pass_is_out
                   and bool(self._first_read) and result.read_commit is not None
                   and workflow.patched(_A_CUT_PASS_IS_A_CORRECTION))
        cut = base_cut and await self._only_the_factory_touched_it(params, pr_url)
        was_found_open = why == THE_PULL_REQUEST_WAS_ALREADY_OPEN
        if cut:
            why = A_REPAIR_PASS
            # …AND IS HANDED WHAT THE FIRST DECISION WAS: the walk that found the pull request open
            # knows no test named for a criterion, and no document the card delivers beside it
            for field in ("named_tests", "criteria", "proofs", "files_limited", "documents",
                          "delivers"):
                setattr(result, field, getattr(self._as_it_began, field))
            self._documents, self._delivers = list(result.documents), result.delivers
        self._after_a_pass, result.auto_merge = self._after_a_pass or why, False
        given = await self._what_was_given_before() if self._a_pass_is_out else []
        self._first_read = self._first_read or result.read_commit or ""
        self._no_review_decides = (self._no_review_decides or (self._a_pass_is_out and not cut)
                                   or not (result.a_reading_decides or cut))
        self._a_pass_is_out = False
        self._found_open = self._found_open or was_found_open
        at_the_merge = why == A_PASS_AT_THE_MERGE
        # …AND WHERE THE TECH LEAD'S HANDS PUSH WITH NO JOB TO TELL, one found already open is read
        read = at_the_merge or cut or (why == THE_PULL_REQUEST_WAS_ALREADY_OPEN
                                       and params.lead_is_a_session)
        if result.waits_for_main is not None:
            # A PASS MADE BEFORE A WAIT IS A CORRECTION AFTER IT: marked here, read and told when
            # the line is green, and nothing is read or merged while it is red
            self._owed = ("notice", "requester")
            return None
        if read:
            self._unread = True
            self._the_reviewed_code_is_gone(self._because(params, why))
        # the walk told the card of its own pass, and the watch's entry tells the requester next
        if self._a_new_review_decides():
            self._owed = ("notice", "requester") if self._found_open_tells else ("notice",)
        else:
            # A CUT PASS WHOSE BRANCH TURNED OUT TO BE SOMEBODY ELSE'S, OR THAT CANNOT BE TOLD
            # (#1303, delta reading, G4's other half) ALSO RELEASES A HELD OPENING TELLING, the
            # same way the pass that settled it would have: the forge's reviewers are asked.
            await self._the_merge_is_a_persons(
                params, result, pr_url, on_the_card=not at_the_merge,
                requester=(self._found_open_tells or self._telling_held
                           or "requester" in self._owed), taken_back=given)
        if read:
            return await self._a_new_head_is_read(params, result, pr_url,
                                                  why=self._because(params, why))
        return None

    async def _tell_the_requester(self, params: JobParams, result: RunResult, *,
                                  ask_reviewers: bool = False) -> None:
        """`tell_the_requester`, best-effort: the job waits on a person whether or not they were
        told, and a telling that failed is the tech-lead round's to make on its next pass."""
        try:
            await workflow.execute_activity(
                tell_the_requester,
                ReadyForYouInput(project=params.project, issue=params.issue,
                                 pr_url=result.pr_url or "",
                                 verdict=dict(self._verdict) if self._verdict else None,
                                 ask_reviewers=ask_reviewers),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=once(tell_the_requester),  # never raises; the round is the retry
            )
        except Exception:  # noqa: BLE001 — never block the watch on a courtesy
            workflow.logger.warning("#%s: the requester was not told the change is theirs to "
                                    "try — the tech-lead's round tells them", params.issue)

    async def _tell_the_requester_it_merged(self, params: JobParams, result: RunResult, *,
                                            stages_follow: bool) -> None:
        """THE PERSON WHO ASKED FOR THE CARD HEARS IT WENT IN (#448 slice 3), whoever merged it.

        MEASURED FIRST: with no stage declared the job ends Done at this merge and the delivery is
        announced by the card's door (`delivered`, `loops.announce_what_it_completes`, #414), so
        the event says nothing where that does. With stages the delivery waits for the last one,
        and a card the role opened from a request has no delivery at all — at the merge, the
        requester heard nothing. `stages_follow` says which: it is the promotion's own condition —
        or, since #448 slice 5, a watched deploy that is the card's last stage, which the delivery
        waits for too.

        PATCHED, because it is a new command on a path every job takes (TMPRL1100): a job whose
        history reached its merge before this replays without it. Best-effort like
        `_tell_the_requester` — the change is in whether or not they were told."""
        if not workflow.patched("the-requester-hears-it-went-in"):
            return
        try:
            await workflow.execute_activity(
                tell_the_requester_it_merged,
                MergedInput(project=params.project, issue=params.issue,
                            pr_url=result.pr_url or "", stages_follow=stages_follow,
                            merged_by=self._merged_by,
                            **({"merged_by_hand": True, "note": self._merged_note}
                               if self._merged_by_hand
                               and workflow.patched(_THE_MERGE_NAMES_ITS_COMMITS) else {})),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=AGAIN,  # the card's door says it once, however often it is asked
            )
        except Exception:  # noqa: BLE001 — never hold the floor on a courtesy
            workflow.logger.warning("#%s: the requester was not told the change went in",
                                    params.issue)

    def _the_release_wait(self, params: JobParams) -> dict:
        """What the last gate publishes about "not yet" (#448 slice 4): whether this run hears
        one, the project's budget and what is left of it — the merge gate's numbers, ONE budget —
        and, with none left, what happens next, said where the floor reads it."""
        left = self._the_persons_passes_left(params)
        wait: dict = {**self._what_the_gate_says_of_passes(params),
                      "hears": self._hears_not_yet}
        if self._hears_not_yet and not left:
            wait["note"] = release_passes_spent_note(params.adjust_passes, self._factory_passes)
        return wait

    async def _another_change(self, params: JobParams, asked: dict) -> None:
        """LEAVE THE LAST GATE FOR A NEW CHANGE OF THE CARD (#448 slice 4) — the run continues as
        new, under the same workflow id, so the card's one job builds it and holds the floor.

        A NEW CHANGE, NOT ANOTHER PASS ON THE OLD ONE: that pull request MERGED, so what is wrong
        is built from the base, on a branch of its own (`JobParams.change` names it — the old one
        is never pushed over), with the person's words in the brief (`another_pass`) beside the
        card, whose criteria were corrected before this was sent. The pass is counted here, on
        the project's one budget, and carried (`passes_spent`): the next run starts where this one
        stopped, never at zero. Nothing was released, and the tech-lead says so."""
        self._a_pass_is_counted(by_the_factory=False)
        await self._coord_say(
            tl_voice.say(tl_voice.NARRATION, "prod.another-change", params.language,
                         issue=params.issue, n=self._person_passes, of=params.adjust_passes),
            "pickup")
        workflow.continue_as_new(params.model_copy(update={
            "another_pass": str(asked.get("instruction") or "")[:ADJUST_INSTRUCTION_CHARS],
            "passes_spent": self._adjust_passes, "takes_up": None,
            **({"passes_asked": self._person_passes} if self._apart else {}),
            **({"passes_granted": self._granted} if self._granted else {}),
            "began": params.began or workflow.info().start_time.isoformat(),
            "change": params.change + 1}))

    async def _claimed_elsewhere(self, params: JobParams) -> RunResult | None:
        """Claim the card for the deployment whose worker runs the claim (#749): None when it holds
        the claim, else the job's ending, `claimed_elsewhere`, naming the holder. It frees the slot
        by ending; the one journal line is `run`'s, at the job's one exit.

        A CLAIM THAT COULD NOT BE DECIDED RAISES, through `run`, which ends the job as failed with
        the activity's sentence: never a win, and never a card dropped on a guess."""
        holder = await workflow.execute_activity(
            claim_card,
            ClaimInput(project=params.project, issue=params.issue, run=_the_jobs_run()),
            start_to_close_timeout=timedelta(minutes=2),
            retry_policy=_RETRY,
        )
        if not holder:
            return None
        return RunResult(ticket_id=params.issue, state=JobState.CLAIMED_ELSEWHERE,
                         note=f"another deployment, {holder}, holds this card's claim, so this "
                              f"one did not work it: nothing was moved or written")

    async def _lifecycle(self, params: JobParams) -> RunResult:
        self._params = params  # so _wait_operator can reach the project's coordinator
        # ONE BUDGET ACROSS THE CARD'S CHANGES (#448 slice 4): a run that continued as new from
        # the last gate starts with the passes its job had spent, so `adjust_passes` bounds the
        # card and never starts again. State from the input, not a command — a history that
        # predates the field reads 0, the count it always started from.
        self._adjust_passes = params.passes_spent
        self._person_passes = (params.passes_spent if params.passes_asked is None
                               else params.passes_asked)
        self._apart = params.passes_asked is not None
        self._granted = params.passes_granted
        # THE CLAIM, BEFORE ANYTHING THE JOB SAYS, MOVES OR WRITES (#749): a project whose board
        # another deployment works too (`shared_board`) has its card claimed first, and a job that
        # finds it claimed elsewhere ends here — no narration, no title, no move, no comment.
        if params.shared_board and workflow.patched(_CLAIM_THE_CARD_FIRST):
            elsewhere = await self._claimed_elsewhere(params)
            if elsewhere is not None:
                return elsewhere
        await self._coord_say(tl_voice.say(tl_voice.NARRATION, "pickup", params.language,
                                          issue=params.issue), "pickup")  # the tech-lead narrates
        await self._stamp_title(params)
        # THE JOB RUNS TO A RESOLUTION (ADR-0010). EVERY non-progressing outcome stays here — a
        # rate-limit pause (auto-retries on a backoff, or the operator retries-now/skips), and any
        # impediment (spec, cost, validation, review, e2e, merge conflict, unfixable CI, closed PR,
        # agent auth/token, or a crash) PARKS for the operator to Resume (re-run the fixed ticket)
        # or Skip (set the card aside). It holds its place in the lane while the factory works, and
        # gives it up while it waits for a person (ADR-0065): the cards that depend on it wait for
        # its delivery, never for its place.
        rate_resumes = 0
        attempt = 0  # loop iteration — scopes launcher idempotency so a Resume re-runs for real
        resume_handle: str | None = None  # C2: carries a paused attempt's opaque token into resume
        # ADR-0013 D2/D3: size the ticket on the WORKER before any Fargate spin-up. A `split`
        # completes below (children created, parent closed, floor freed deliberately); an
        # `unclear` becomes a preformed needs_refinement result that PARKS — and a Resume after
        # the human clarifies re-arms the gate to judge the improved ticket. Re-armed ONLY for
        # preflight's own parks: a mid-run resumable hold must never be re-gated (a late `split`
        # would orphan preserved partial work). fit/degraded/error → run exactly as before.
        # NOT FOR A LATER CHANGE OF THE CARD (#448 slice 4): it was sized when it was first taken
        # up, it is merged, and the sizer's `split` would close it and open children over a change
        # its requester is waiting on. Read from the input, so a history that predates it — which
        # never carries one — sizes the card exactly as it did.
        pre_pending = not params.another_pass
        spent_turns = 0  # ticket-wide effort total, carried across every attempt (D4)
        decision = ""  # a resolved human choice to inject into the NEXT run (a resumed blocker)
        if params.takes_up is not None:
            # AN EARLIER JOB OF THE CARD ENDED WITH NO ANSWER, and this one goes on from what it
            # left (ADR-0065): its branch, its documents, its question answered. Sized again only
            # where the sizing was what stopped it, as a resume is. From the input, so no other job
            # reads it
            took = params.takes_up
            pre_pending = took.stopped_on.startswith("pre-flight:")
            spent_turns, decision = took.spent_turns, took.answer
            resume_handle = took.resume_handle
            self._documents, self._delivers = list(took.documents), took.delivers
        # #952: the finished change the last attempt could not open a pull request for. Kept when
        # the attempt that was to open it is lost: the runner opens it only if it is still the work
        finished: FinishedChange | None = None
        result: RunResult | None = None
        # THE PULL REQUEST A RESUME GOES BACK TO, when the hold was the forge refusing a merge
        # (ADR-0049 slice 3d). It carries the live PR result, never a rebuilt one, so the
        # post-merge tail still has the branch, the manifest facts and the auto-merge flag.
        resume_into_merge: RunResult | None = None
        # THE PULL REQUEST A CONFLICT'S "TRY AGAIN" GOES BACK TO ON AN AUTO PROJECT (#1303): the
        # run it re-enters finds the pull request open and reads it again, since the conflict's
        # hold came from the machine's own merge step. "" when the next run is not that retry.
        retrying_the_conflict = ""
        # A RESUME OF A PARK WHOSE CAUSE WAS THE FILING (T7): back to `_file_the_documents` with
        # the result it parked from (`_unfiled`)
        resume_into_filing = False
        lost_in_a_row = 0       # steps that ended with their worker, none finished between (#1125)
        while True:
            began = workflow.now()      # what the run cost in time, for whoever runs it again
            self._retrying_the_conflict_auto = False
            # the step this pass of the loop is at: the run, or the pull request it watches
            step, watched = "", None
            self._in_hand = self._bounds = None     # an earlier watch's are nothing to this step
            try:
                if self._unfiled is not None and resume_into_filing:
                    # FILE AGAIN, NOT THE AGENT (T7): the documents are written and reviewed, and
                    # only the context repository's commit failed
                    resume_into_filing, again, self._unfiled = False, self._unfiled, None
                    result = await self._file_the_documents(params, again)
                elif resume_into_merge is not None:
                    # RE-ENTER THE MERGE, NOT THE AGENT. The work is on the branch and the pull
                    # request is open — what stopped was the merge itself, and the person has just
                    # said they cleared what was in the way. Running the agent again here re-does
                    # work that already exists, at full price, and only then re-attempts the merge.
                    pr_again, resume_into_merge = resume_into_merge, None
                    watched = pr_again
                    result = await self._watch_to_merge(
                        params, pr_again,
                        note=("the worker was restarted — watching the pull request again"
                              if lost_in_a_row else "resumed — trying the merge again"))
                    lost_in_a_row = 0
                elif result is None and pre_pending:
                    pre_pending = False
                    result = await self._preflight(params, again=self._starts_over)
                    if result is not None and result.state == JobState.SPLIT:
                        return result  # split completed — children exist, the parent is closed
                    if result is not None and result.state == JobState.SKIPPED:
                        # ADR-0048 §5: the question is on the card and the card is parked in
                        # Needs Action by the gather itself; the floor is free. Not DONE — the
                        # panel would read "shipped" (#166) — and not a park: nothing here waits.
                        return result
                if result is None and self._job_pr and (self._pr_end or workflow.patched(
                        _ENDED_OUTSIDE_BEFORE_A_PASS)):
                    # A PULL REQUEST MERGED OR CLOSED WHILE THE JOB WAITED ENDS IT (#766). Measured
                    # on a deployment: the job parked on a rebase conflict, a person finished the
                    # work by hand and merged it, and `resume` ran the whole job again from
                    # `spec_validation` on a closed issue — a review-repair broke a gate, it parked
                    # again, and every action that ends a job refused it as delivered. Only a pass
                    # AFTER one of this job's own named a pull request asks (`_job_pr` is empty
                    # until then): a card moved back to the queue after a merge is a new job, and
                    # the box reads that one (`_already_delivered`).
                    ended = await self._the_pr_ended_outside(params, self._job_pr,
                                                             status=self._pr_end)
                    if ended is not None and not ended.documents_unfiled and not (
                            ended.state == JobState.MERGED and self._merged_note):
                        return ended
                    if ended is not None:
                        # merged: the path after every merge, below. Or the filing failed: the
                        # park below keeps the documents
                        result = ended
                if result is None:
                    step = "run"
                    result = await self._run_job_once(params, resume_handle, attempt,
                                                      spent_turns, decision, finished)
                    finished = result.finished
                    step, lost_in_a_row = "", 0
                    self._starts_over = False
                    if retrying_the_conflict:
                        pr_url, retrying_the_conflict = retrying_the_conflict, ""
                        if result.state == JobState.PR_OPEN and result.pr_url == pr_url:
                            self._retrying_the_conflict_auto = True
                    decision = ""  # consumed — a resumed choice applies to exactly one run
                    attempt += 1
                    self._spent_turns = spent_turns = max(spent_turns, result.spent_turns)
                    if result.pr_url:
                        self._carried = result
                    # HERE, AND NOT INSIDE THE MERGE WATCH. This is the one point every attempt
                    # passes through, so a job that parks, is resumed and reviewed again reports
                    # the LATEST reading rather than the first — and a job that never reaches a
                    # pull request still carries what its gates said.
                    self._remember_verdict(result)
                    self._latest_review, self._tests_last_read = None, {}
                    # WHAT THE CARD DELIVERS INTO THE PRODUCT'S CONTEXT REPOSITORY (T7), kept from
                    # the run that wrote it until it is filed
                    # …EACH ATTEMPT'S REPLACING THE LAST'S: documents an earlier attempt held, which
                    # this one (decided as code, or one that wrote none) did not hand back, are
                    # nothing a review read in this run
                    if result.documents or (
                            self._documents and workflow.patched(
                                _THE_RECORD_IS_FILED_WHICHEVER_ROAD_MERGES)):
                        self._documents, self._delivers = list(result.documents), result.delivers
                    # Hold the floor until the PR actually MERGES — auto-merge (ADR-0004) and
                    # the human-review path (ADR-0007) both wait here, repairing red CI.
                    await self._say_it_passed(result)
                    if result.state == JobState.PR_OPEN and result.pr_url:
                        watched = result
                        self._hand_over_the_words(result.pr_url)
                        result = await self._watch_to_merge(params, result)
                    # …AND FILE THE DOCUMENTS: now, for a card that delivers only documents; once
                    # its pull request merged, for one that also changes code
                    if (self._documents and result.state in (JobState.DOCUMENTS_READY,
                                                              JobState.MERGED)
                            and workflow.patched(_DOCUMENTS_ARE_FILED)):
                        result = await self._file_the_documents(params, result)
                elif (self._documents and result.state == JobState.MERGED
                        and workflow.patched(_THE_RECORD_IS_FILED_WHICHEVER_ROAD_MERGES)):
                    # A MERGE REACHED WITHOUT RUNNING THE BUILDER (a refused one, cleared and
                    # resumed): the record the card also delivers is filed here, all the same
                    result = await self._file_the_documents(params, result)
            except asyncio.CancelledError:
                raise  # operator cancelled the workflow → run()'s handler cleans up + frees floor
            except Exception as exc:
                # A crash after the activity's own retries must NOT end the job in silence
                # (ADR-0010): stop any lingering task, then park as an impediment the operator
                # can Resume (retry) or Skip. A determinism/replay error is not caught here (it is
                # not an Exception at this scope) — only genuine job failures reach this.
                await self._cleanup(params, shield=False)
                # THE WORKER WENT, AND THE JOB DID NOT FAIL (#1125): an install restarts it, and the
                # card parked on that as on a verdict. The job goes on from the step it was at: the
                # pull request it was watching, or the run, with the same handle and the same
                # decision. Once: a second such end in a row is something a person has to look at.
                if (step or watched is not None) and _the_job_lost_its_worker(exc) \
                        and workflow.patched(_A_JOB_GOES_ON):
                    if not step and workflow.now() - began > _A_WATCH_THAT_HELD:
                        lost_in_a_row = 0   # it waits for days: two installs are not one after one
                    lost_in_a_row += 1
                    if lost_in_a_row == 1:
                        workflow.logger.warning(
                            "BEEVERFORGE_JOB_GOES_ON #%s: the worker went away (%s); going on from "
                            "%s", params.issue, describe(exc, limit=150),
                            "the run" if step else "the open pull request")
                        attempt += 1 if step else 0  # a launcher starts this one, not the last
                        self._take_up_what_was_in_hand()
                        resume_into_merge, result = watched, None
                        continue
                # `str(exc)` is `describe`'s fallback, not its first move: an exception raised
                # inside an ACTIVITY arrives here as `ActivityError`, and `str(ActivityError)` is
                # the temporalio SDK's fixed placeholder string `"Activity task failed"` — never
                # the real cause, which sits one level down in `__cause__` as an `ApplicationError`
                # carrying the original type and text. `describe` walks the chain for the first
                # message that is not itself a placeholder (#66) — the same fix that upstream
                # diagnostics (`SetupFailed`'s command + output tail, and the box-image resolver's
                # own refusal — see activities.py's `_resolved_image`) were already doing the work
                # to deserve, and were losing the moment they crossed this exact boundary.
                self._head_read_pending = None
                result = _the_park_of_a_failed_run_job(exc, params)
                if lost_in_a_row > 1:
                    result = _the_park_of_a_job_that_keeps_losing_its_worker(exc, params)
                lost_in_a_row = 0
            if not result.documents_unfiled:
                await self._say_it_passed(result)   # a wait that ended in the watch or the filing
            if result.pr_url:
                self._job_pr = result.pr_url
            if result.state == JobState.MERGED or result.documents_unfiled:
                self._the_ending_is_acted_on()      # whichever look saw the merge, this is it
            await self._gives_up_its_turn(
                params, merged=result.state == JobState.MERGED or result.documents_unfiled)
            if result.state in _A_PARK and not result.documents_unfiled and not self._skipped:
                # A PARK THAT HAS A PULL REQUEST HEARS IT END, as the merge watch does. One that
                # ended while a pass was running is acted on now, before anybody is asked anything
                self._watch_the_ending(params, self._job_pr)
                if self._pr_end:
                    result = None
                    continue

            if result.state == JobState.ON_HOLD and result.starts_over and not self._started_over:
                # THE CARD IS BUILT AGAIN FROM THE BASE AS IT IS NOW, once and before anybody is
                # called (#1303). The pre-flight reads it first: what the base brought may have made
                # it impossible as written, and that is a question about the card. No marker here:
                # the hold says so only to a job that was handed the one above.
                self._started_over = self._starts_over = pre_pending = True
                self._refused_merge, resume_handle, result = None, None, None
                continue

            if result.state == JobState.PAUSED:  # rate-limit / usage cap (token ran out)
                # SOON, AND FOR SIX HOURS (`_the_next_try`) — a job that paused before this keeps
                # the pace it recorded: half an hour growing to two, for days
                soon = self._a_service_stop_is_tried_soon()
                trying = self._the_next_try(result.retry_at) if soon else None
                if soon:
                    rate_resumes = self._tries["made"]
                if rate_resumes >= _MAX_PAUSE_RESUMES or (soon and trying is None):
                    # persistent → escalate to a human
                    result = RunResult(
                        ticket_id=result.ticket_id, state=JobState.ON_HOLD,
                        note=f"still rate-limited after {rate_resumes} auto-resumes",
                        # THE NUMBER, NOT ONLY THE SENTENCE (#124). `classify` used to recover
                        # this by matching the prose above; a card about translating that prose
                        # would have disarmed the escalation it feeds.
                        attempts_spent=rate_resumes,
                        stop=_a_stop(params, stops.LIMIT_OUTLASTED,
                                     tried={"auto_resume": rate_resumes}),
                    )
                else:
                    act, _, by_a_person = await self._wait_operator(
                        "rate_limit", result,
                        trying[0] if trying else
                        self._pause_backoff(rate_resumes, result.retry_at), "resume",
                        acting=trying[1] if trying else None)
                    if act == "skip":
                        # A completed-"paused" job would read as "will resume automatically"
                        # (the machine's own ticket comment) when it never will. It is a SKIP: a
                        # person decided, and the record says which person's decision it was.
                        return await self._skip(
                            params, result, "rate-limited — skipped by operator",
                            by_a_person=by_a_person)
                    rate_resumes += 1
                    self._one_more_try()
                    resume_handle = result.resume_handle  # C2: resume the paused attempt, not fresh
                    result = None  # next iteration runs the job again
                    continue  # backoff elapsed (or operator forced retry) → re-run
            # FAILED included (audit HIGH): the Fargate box converts ANY in-task crash into a
            # returned FAILED result — letting it fall through to `break` would COMPLETE the
            # workflow with the ticket abandoned and nobody told (ADR-0010: every non-progressing
            # outcome parks).
            if result.state in _A_PARK and result.state != JobState.PAUSED:
                if self._skipped:  # the operator already gave up inside the merge loop
                    return result
                if self._unanswered:    # a question of the watch nobody answered, or its own time
                    return await self._ends_unanswered(self._stopped or result)
                # REFINEMENT IS THE PRODUCT OWNER'S, NEVER THE LANE'S. A run that found the CARD
                # needs refinement — it changed nothing, the card is not code, its spec or its size
                # is the card's own problem — does not park: the job ends here and the lane frees,
                # the card goes back to the backlog awaiting refinement with the run's finding, and
                # the product owner takes it to its requester. It parked, and as a parked job it
                # held its project's one lane for hours behind a card nothing could build. A park
                # with a decision is about the RUN, and stays one — and so does an end whose CAUSE
                # is not the product owner's (`refinement.goes_to_the_product_owner`: a capability
                # the deployment lacks, a broken environment), which is never put to a person as a
                # card to rewrite. New commands, so patched: a job parked on the old path replays
                # the old path (TMPRL1100).
                if (refinement.goes_to_the_product_owner(result)
                        and workflow.patched(_REFINEMENT_ENDS_THE_JOB)):
                    return await self._ends_for_refinement(params, result)
                parked = result

                # A SERVICE THAT DID NOT ANSWER IS TRIED AGAIN SOON, AND FOR SIX HOURS, before
                # anything else is asked: the forge, the model, a clone. It was tried three times
                # far apart, or not at all where the classifier did not know the sentence, and then
                # parked for days on a person with nothing to decide. Only where a try costs
                # nothing new (`_a_try_is_free`): the rest keeps the bound below.
                silent = unanswered(parked.note or "",
                                    cause=getattr(parked, "hold_cause", "") or "",
                                    spent=int(getattr(parked, "attempts_spent", 0) or 0),
                                    stop=parked.stop)
                soon = silent is not None and self._a_service_stop_is_tried_soon()
                trying = None
                if soon and self._a_try_is_free(parked, silent.costly, workflow.now() - began):
                    trying = self._the_next_try()
                    if trying is not None and not trying[1]["tries"]:
                        await self._say_who_acts("service.trying", detail=silent.detail)
                if trying is not None:
                    act, _, by_a_person = await self._wait_operator(
                        "self_healing", parked, trying[0], "resume", acting=trying[1])
                    if act == "ended":
                        result = None           # its pull request ended: acted on at the top
                        continue
                    if act == "skip":
                        return await self._skip(
                            params, parked, parked.note or "skipped between two tries of a "
                            "service that did not answer", by_a_person=by_a_person)
                    self._one_more_try()
                    result, resume_handle = None, _the_handle_a_park_resumes_with(parked)
                    if parked.documents_unfiled and self._unfiled is not None:
                        resume_into_filing = True       # THE PARK WAS THE FILING (T7)
                    elif parked.merge_refused and self._refused_merge is not None:
                        # BACK TO THE WATCH, NOT TO THE BUILDER: the pull request is open, and
                        # what did not answer was one read of it, or the order to merge it.
                        # THAT ORDER STANDS, as one the forge took stands until it lands, and is
                        # given again by the clock alone: whoever wakes the job by hand is asked
                        resume_into_merge, self._refused_merge = self._refused_merge, None
                        if self._ordered is not None and not by_a_person:
                            self._held_pass = self._ordered
                    self._ordered = None
                    continue
                self._ordered = None        # from here on a person answers, and orders afresh

                # ---- ADR-0020: is this ours to fix? ------------------------------------------
                # Before troubling anybody, ask what would actually resolve this. Throttling, a
                # network blip, a pool that failed one pass — those are the factory's own, and
                # parking them is idleness with paperwork. #478 lost eighteen hours to exactly that.
                #
                # It reuses the mechanism the rate-limit pause has used for months: hold the floor,
                # burn no compute, wake on a timer with `resume` as the default. New command
                # sequence, so it is guarded — a job already parked on the old path must replay the
                # old path.
                ran_again = False       # whether the factory already ran this stop once more
                if not self._given_up and workflow.patched("techlead-self-heal"):
                    # `engine` FROM patched(), NOT the default (#159). classify is pure, but its
                    # verdict DRIVES commands — a job parked under the old classification replays
                    # this call, and a new verdict there is a new command sequence (TMPRL1100).
                    # THE HOLD'S OWN DECLARATION, WHERE IT MADE ONE (`RunResult.hold_cause`), and
                    # `patched` for the reason `engine` above is: this verdict DRIVES commands —
                    # a `transient` one naps and re-runs the agent — so a job parked under the
                    # prose reading must replay the prose reading (TMPRL1100). This is the fix's
                    # own gate: a merge-gate hold whose check a team named "rate-limit tests" was
                    # read as throttling and auto-resumed three times, at a full agent pass each.
                    # `anchored_429` the same way: a bare `429` read card `DAR-429`'s 404 as
                    # throttling, and a job parked on that reading must replay it.
                    verdict = classify(parked.note or "", state=parked.state.value,
                                       engine=workflow.patched("classify-engine-interrupted"),
                                       anchored_429=workflow.patched("classify-anchored-429"),
                                       services=soon,
                                       cause=(getattr(parked, "hold_cause", "") or "")
                                       if workflow.patched("a-hold-says-its-own-cause") else "",
                                       # a job that reads its holds by their words reads no code
                                       stop=parked.stop
                                       if workflow.patched("a-hold-says-its-own-cause") else None)
                    tried = self._remedied.get(verdict.cause, 0)
                    remedy = remedy_for(
                        verdict, already_tried=tried, language=params.language,
                        already_spent=int(getattr(parked, "attempts_spent", 0) or 0))
                    if remedy.action == "retry" and remedy.wait_seconds > 0:
                        self._remedied[verdict.cause] = tried + 1
                        # SAY IT WHILE DOING IT: a channel that goes quiet during an incident
                        # teaches people to go and check the panel instead.
                        await self._coord_say(
                            tl_voice.say(tl_voice.NARRATION, "self-heal", params.language,
                                         issue=params.issue, say=remedy.say), "self_heal")
                        if soon and not tried:
                            # the box called nobody about it (`RunJobInput.tried_again`): the
                            # card hears from here, once, that it is run again
                            self._paid_since = workflow.now()
                            await self._say_who_acts("service.paid", detail=silent.detail,
                                                     minutes=remedy.wait_seconds // 60)
                        act, _, by_a_person = await self._wait_operator(
                            "self_healing", parked,
                            timedelta(seconds=remedy.wait_seconds), "resume",
                            acting={"who": "factory", "doing": "trying_again", "until": "",
                                    "since": (self._paid_since or workflow.now()).isoformat(),
                                    "next_at": (workflow.now() + timedelta(
                                        seconds=remedy.wait_seconds)).isoformat(),
                                    "tries": tried} if soon else None)
                        if act == "ended":
                            result = None       # its pull request ended: acted on at the top
                            continue
                        if act == "resume" and parked.documents_unfiled and \
                                self._unfiled is not None:
                            # THE PARK WAS THE FILING (T7): filed again, the builder not re-run
                            resume_into_filing, result = True, None
                            continue
                        if act == "resume":
                            # THE PARKED ATTEMPT'S HANDLE TRAVELS, as it does from the other two
                            # parks that resume (#302). This arm dropped it, so a hold that had
                            # pushed its partial work and said so — `agent stopped: connection
                            # reset`, handle in hand — came back as a first run, and the runner
                            # rebuilt the branch that work was on. None stays None: a park the
                            # workflow made out of an exception carries no handle, and whether
                            # THAT attempt delivered is read from the forge by the runner, which
                            # is the only place the answer survives a lost result.
                            #
                            # No `patched` marker: this changes the next activity's INPUT, which
                            # replay records rather than compares, and not the command sequence.
                            resume_handle = _the_handle_a_park_resumes_with(parked)
                            result = None
                            continue
                        if act == "skip":
                            # A person interrupted the self-heal wait. The sixth place they can
                            # say it, and the last one still returning the parked result.
                            return await self._skip(
                                params, parked,
                                parked.note or "skipped during the self-heal wait",
                                by_a_person=by_a_person)
                    # ANY OTHER STOP A SECOND RUN MAY WELL NOT MEET IS RUN ONCE MORE, and said on
                    # the card; what comes back goes to a person, with what was tried
                    ran_again = verdict.cause in self._tried_once
                    wait = 0 if remedy.action == "retry" else self._one_more_run(
                        parked, verdict, workflow.now() - began)
                    if wait:
                        self._tried_once.add(verdict.cause)
                        await self._say_who_acts("stop.tried-once", minutes=wait // 60,
                                                 why=ci_park.short(parked.note or "—"))
                        nap = timedelta(seconds=wait)
                        act, _, by_a_person = await self._wait_operator(
                            "self_healing", parked, nap, "resume",
                            acting={"who": "factory", "doing": "running_it_again", "until": "",
                                    "since": workflow.now().isoformat(),
                                    "next_at": (workflow.now() + nap).isoformat(), "tries": 0})
                        if act == "skip":
                            return await self._skip(
                                params, parked, parked.note or "skipped before the factory ran it "
                                "once more", by_a_person=by_a_person)
                        result, resume_handle = None, parked.resume_handle
                        if act == "ended":
                            continue        # its pull request ended: acted on at the top
                        if parked.documents_unfiled and self._unfiled is not None:
                            resume_into_filing = True
                        elif parked.merge_refused and self._refused_merge is not None:
                            resume_into_merge, self._refused_merge = self._refused_merge, None
                        continue
                # RECONCILE THE BOARD (#394): the in-job orchestrator normally sets the tracker to
                # Needs Action as it parks — but a crash/timeout kills the job first, leaving the
                # ticket reading "In progress" while it's actually waiting for a human. Set it from
                # the workflow so the board tells the truth. Idempotent (a clean park already set
                # it). patched(): an in-flight job replaying its pre-fix history must skip this new
                # command to stay deterministic; new runs and their live tail set it.
                author = ""
                # …AND THE TECH LEAD'S SESSION BEFORE ANYBODY, where the project has one: what
                # follows, up to the wait, is what a person is told, and is for a person alone
                # WHAT THE WATCH GOES BACK TO when words for the builder are given at this stop
                open_at = (parked.finished.result.model_copy(update={
                    "state": JobState.PR_OPEN, "pr_url": parked.pr_url, "auto_merge": False})
                    if parked.finished is not None else
                    self._refused_merge if parked.merge_refused else watched)
                its_words = self._hears_adjust_at_a_stop(params, parked, open_at)
                came = await self._the_lead_hears_first(parked, its_words)
                # WORDS GIVEN IN THAT HOUR ARE CHECKED NOW TOO: a place in the lane or a run comes
                # before the watch, and a seal is good for minutes. One refused leaves a stop
                # nobody settled, so it is told to people as any other
                if (came is not None and came[0] == "adjust" and self._gate is not None
                        and workflow.patched(_THE_SESSIONS_WORDS_ARE_CHECKED)):
                    while True:
                        try:
                            if not await self._judged_at_the_park(True):
                                came = None
                            break
                        except ActivityError:
                            continue
                #
                # A PARK THE BOX REACHED WAS APPLIED BY THE WORKER ALREADY (#414): its id goes with
                # the reconcile, which the door answers from the card's record. Only the input
                # changes, which replay records rather than compares — no new command.
                if came is None and workflow.patched("park-marks-needs-action"):
                    try:
                        author = await workflow.execute_activity(
                            mark_needs_action,
                            HoldSyncInput(project=params.project, issue=params.issue,
                                          state=parked.state.value,
                                          note=self._with_what_it_tried(parked.note or ""),
                                          event_id=recorded_park(parked),
                                          # WHY IT DELIVERED NOTHING, AND WHAT IT COST: a cause
                                          # the operators own is told to them and its requester,
                                          # and counted as ESCAPED (ready-before-the-lane §5)
                                          cause=refinement.cause_of(parked),
                                          finding=(parked.refinement_finding.parts()
                                                   if getattr(parked, "refinement_finding", None)
                                                   is not None else None),
                                          cost_usd=parked.total_cost_usd,
                                          stop=stops.told(parked.stop)),
                            start_to_close_timeout=timedelta(minutes=1), retry_policy=AGAIN)
                    except Exception:  # noqa: BLE001 — reconciliation must never block the park
                        # The board now LIES: the card still reads "In progress" while the ticket
                        # waits for a person. Worth knowing about; not worth blocking a park.
                        workflow.logger.warning(
                            "could not mark #%s as needing action — its card may still read "
                            "In progress", params.issue)
                if came is None and self._given_up:
                    # IT SAYS WHAT IT TRIED, where the first try said it was trying
                    await self._say_who_acts(
                        "service.over", detail=silent.detail if silent else "throttled")
                # …AND NOT WHERE THE SESSION LOOKED AND SAID WHAT IT FOUND: that is its diagnosis
                unread = came is None and not self._lead_left.get("lead_tried")
                park_branch = job_branch(params.branch_id or params.issue, change=params.change,
                                         prefix=params.branch_prefix)
                # TECH-LEAD DIAGNOSIS (ADR-0015): investigate the impediment against the real repo +
                # ticket and post a humanized HandOff to the ticket AND Slack — so the human gets a
                # diagnosis, not a raw stderr. Best-effort, generous timeout (clone + a read-only
                # agent pass); it NEVER blocks the park. New command → its own patch guard so an
                # in-flight job replaying pre-fix history stays deterministic.
                if unread and workflow.patched("park-techlead-diagnosis"):
                    try:
                        await workflow.execute_activity(
                            diagnose_impediment,
                            HoldSyncInput(project=params.project, issue=params.issue,
                                          state=parked.state.value, note=parked.note or "",
                                          pr_url=parked.pr_url or "",
                                          branch=park_branch,
                                          # THE WHOLE CAUSE, which `note` is the short sentence
                                          # of: only the input changes, so no new command
                                          failure=parked.failure or "", stop=self._as_told(parked),
                                          declared_checks=list(parked.declared_checks),
                                          asks=conflict_question.asked_by(parked.decision)),
                            start_to_close_timeout=timedelta(minutes=10),
                            retry_policy=once(diagnose_impediment))
                    except Exception:  # noqa: BLE001 — the diagnosis is additive; never block the park
                        # THE ONE THAT COST EIGHTEEN HOURS. When this failed it took the only Slack
                        # message with it and #478 sat unmentioned. The alert no longer rides on it,
                        # but a diagnosis that cannot run is itself a symptom — usually the agent or
                        # the forge being unreachable, which is worth seeing in the log.
                        workflow.logger.warning(
                            "tech-lead diagnosis failed for #%s — the park is still announced, but "
                            "nobody explained it", params.issue)
                # ROUTE THE ESCALATION (no assignee in a lights-out flow): the coordinator SPEAKS
                # the needs-action back to whoever CREATED the ticket — a panel toast now, a Slack
                # @mention later (same API). New command → its own patch guard.
                if came is None and workflow.patched("park-says-needs-action"):
                    who = _who_is_named(parked, author)
                    note = self._with_what_it_tried(
                        conflict_question.asked_by(parked.decision)
                        or ci_park.short(parked.note or "needs your input"))
                    if ran_again:       # …WITH WHAT WAS TRIED, so nobody begins by trying it
                        note = f"{note}\n" + tl_voice.say(
                            tl_voice.NARRATION, "stop.was-tried", params.language)
                    # THE ALERT, and it no longer DEPENDS on the diagnosis above having worked.
                    # That diagnosis is best-effort and its failure is swallowed by design, so
                    # routing the only Slack message through it made a parked job silent whenever
                    # it could not run — which is exactly what happened to #478 for eighteen hours.
                    #
                    # It stays AFTER the diagnosis in the sequence rather than before: reordering
                    # these commands would diverge the replay of any job already parked on the old
                    # order. The delay is one activity timeout at worst; the silence was total.
                    #
                    # It carries what to DO, because a message saying only that something stopped
                    # leaves the reader to find the panel and work out their options — the same
                    # silence with extra steps. When the CLASS of failure has its own way out
                    # (C-27: a policy that held on purpose, the client's own config), the
                    # remedy's sentence replaces the generic one — same commands, richer string,
                    # replay-safe (activity inputs are recorded, not compared).
                    # The same declaration, behind the same marker: this verdict picks which
                    # sentence the channel gets AND whether `resume` is offered at all, and a
                    # gate is never resumable. (Only the activity's INPUT changes, which replay
                    # records rather than compares — the marker keeps the two readings together.)
                    verdict_here = classify(
                        parked.note or "", state=parked.state.value,
                        anchored_429=workflow.patched("classify-anchored-429"),
                        services=soon,      # only the sentence: nothing is ordered by this one
                        cause=(getattr(parked, "hold_cause", "") or "")
                        if workflow.patched("a-hold-says-its-own-cause") else "",
                        stop=parked.stop
                        if workflow.patched("a-hold-says-its-own-cause") else None)
                    remedy_here = (given_up(
                        silent or verdict_here, language=params.language,
                        tries=self._tries["made"] if self._tries else 0)
                        if self._given_up else remedy_for(
                        verdict_here, language=params.language,
                        already_tried=self._remedied.get(verdict_here.cause, 0),
                        already_spent=int(getattr(parked, "attempts_spent", 0) or 0)))
                    steer = remedy_here.say
                    # `resume` IS OFFERED ONLY WHERE IT COULD WORK (pilot, 2026-08-16). This line
                    # was unconditional, so a park whose cause is the TICKET — where a re-run
                    # re-parks on the same blocker at full price — was answered with "responda
                    # resume para tentar de novo" directly under a sentence explaining that the
                    # execution was never the problem. Two instructions, contradicting each other,
                    # in one message; the pilot's reply was "não entendi".
                    #
                    # The remedy already knows: `action == "retry"` is the platform's own test for
                    # "trying again could help", and it is what the self-heal gates on.
                    retryable = remedy_here.action == "retry" or not steer
                    commands = tl_voice.say(
                        tl_voice.NARRATION,
                        "park.both-verbs" if retryable else "park.skip-only",
                        params.language, issue=params.issue)
                    # ASKED, NOT MATCHED (#124). This tested `"resume" not in steer and "skip"
                    # not in steer` — a substring check against the very sentence a translation
                    # card was about to rewrite, so the first rendering in another language would
                    # have printed the verbs twice or dropped them, depending on the wording. The
                    # remedy's author knows what the remedy says; nobody downstream should infer it.
                    ways = (f"{steer}\n{commands}"
                            if steer and not remedy_here.teaches_the_verbs
                            else steer or commands)
                    if conflict_question.asked_by(parked.decision):
                        ways = conflict_question.answers(params.language)  # neither verb does
                    await self._coord_say(
                        tl_voice.say(tl_voice.NARRATION, "park.needs-you", params.language,
                                     issue=params.issue, who=who, note=note, ways=ways),
                        "needs_action")
                # A park that carries a DecisionRequest waits as long as the job may live (owner:
                # decisions are always human — no timeout-default), and so does every stop of a
                # project whose Tech Lead owns them (`deadline_skips` False, stamped at start); a
                # plain impediment waits the project's `stopped_days`. NO CLOCK SKIPS A CARD: the
                # job ends with words, and the card stays with the people (`_answered_in_time`).
                held = bool(parked.decision) or not getattr(params, "deadline_skips", True)
                deadline = (_UNTIL_ANSWERED if held else
                            timedelta(days=params.impediment_deadline_days))
                self._stopped = parked
                act, choice, by_a_person = came or await self._wait_at_the_park(
                    parked, deadline, "skip", {**self._hears_merge(parked), **its_words},
                    acting=self._it_passed_to_the_operators() if self._given_up else
                    {"who": "person", "doing": "tried", "since": workflow.now().isoformat(),
                     "next_at": "", "until": "", "tries": 1} if ran_again else None)
                # WHOEVER ANSWERED STARTS IT AGAIN: a service that stops it next has its own hours
                self._tries, self._given_up = None, False
                if act == "ended":
                    result = None               # its pull request ended: acted on at the top
                    continue
                if conflict_question.asked_by(parked.decision):
                    # its two answers ARE the verbs: nothing of them is the builder's to read
                    act, choice = ("skip" if choice == SKIP else act), None
                    # an in-run hold's "try again" re-runs the job on the open pull request; that
                    # run is handed back as a person's gate (`_already_delivered`), so the machine
                    # is told here that it still merges this pull request, as before the conflict
                    if act == "resume" and not parked.merge_refused and parked.pr_url:
                        retrying_the_conflict = parked.pr_url
                if act == "merge" and parked.finished is not None:
                    # A MERGE OVER RED GATES (#574): its seal was checked at the park, and the
                    # watch acts on the answer first — the forge's refusal and what follows a
                    # merge are its own
                    resume_into_merge = parked.finished.result.model_copy(update={
                        "state": JobState.PR_OPEN, "pr_url": parked.pr_url, "auto_merge": False})
                    finished, result = None, None
                    continue
                if act == "adjust":
                    # THE WORDS ARE THE WATCH'S TO ACT ON: the same pass as at the gate, on the
                    # same budget. A place in the lane first
                    came = await self._takes_its_place(params)
                    if came == "skip":
                        return await self._skip(
                            params, parked, parked.note or "set aside while it waited for a place "
                            "in the lane", by_a_person=True)
                    if came == "over":
                        return await self._ends_unanswered(parked)
                    resume_into_merge, result = open_at, None
                    self._refused_merge = None
                    if open_at is None:     # the run goes first, and finds the pull request open
                        self._words = (parked.pr_url, self._held_pass, self._gate)
                        self._held_pass = self._gate = None
                        resume_handle = _the_handle_a_park_resumes_with(parked)
                        pre_pending = (parked.note or "").startswith("pre-flight:")
                    continue
                if act == "resume" and parked.documents_unfiled and self._unfiled is not None:
                    # THE PARK WAS THE FILING (T7): the resume files the documents again
                    resume_into_filing, result = True, None
                    continue
                if act == "resume":
                    rate_resumes = 0
                    # ADR-0013 D1: a hold that CARRIES a handle is resumable — the stop preserved
                    # partial work (turn cap / agent stop / cost ceiling), so Resume CONTINUES it.
                    # A hold without one (spec refinement etc.) restarts clean as before.
                    resume_handle = _the_handle_a_park_resumes_with(parked)
                    # THE HOLD THE FORGE CAUSED IS ANSWERED WHERE IT HAPPENED (slice 3d). Asked
                    # ONLY when the mark is set, so an ordinary resume emits no marker it never
                    # had; `patched` because skipping `run_job` is a different COMMAND SEQUENCE,
                    # and a job parked on the old build must replay the old one (TMPRL1100).
                    #
                    # `_refused_merge` is checked as well as the mark: the mark travels on the
                    # result and the pull request it names lives in workflow state, so a hold
                    # carrying one without the other — a mark deserialised into a fresh instance,
                    # say — falls through to today's behaviour rather than into a merge with
                    # nothing to merge.
                    if (parked.merge_refused and self._refused_merge is not None
                            and workflow.patched("hold-resumes-into-merge")):
                        resume_into_merge, self._refused_merge = self._refused_merge, None
                        result = None
                        continue
                    # a held pass is run again only inside the watch it was held in (#623).
                    # A DEFENCE, unreachable under the new marker: `_held_pass` is set
                    # only beside `_refused_merge` and the mark, so such a resume takes the
                    # arm above. It keeps a history without that arm from carrying one.
                    self._held_pass = None
                    # Resolve the picked option into text the resumed agent gets, so it proceeds
                    # with that choice instead of re-asking (durable, auditable — the decision was
                    # also recorded on the ticket when the human/bot answered).
                    if parked.decision and choice:
                        opt = parked.decision.option(choice)
                        if opt:
                            decision = opt.as_told()
                    if (parked.note or "").startswith("pre-flight:"):
                        pre_pending = True  # the gate itself parked → re-judge the fixed ticket
                    # A PLACE IN THE LANE FIRST (ADR-0065): the next one free, before any new card
                    came = await self._takes_its_place(params)
                    if came == "skip":
                        return await self._skip(
                            params, parked, parked.note or "set aside while it waited for a place "
                            "in the lane", by_a_person=True)
                    if came == "over":
                        return await self._ends_unanswered(parked)
                    result = None  # next iteration runs the job again
                    continue
                # SKIPPING IS AN ACT, AND THE RECORD MUST SHOW IT (pilot, 2026-08-16). This
                # returned the PARKED result untouched: the floor freed, and the panel went on
                # showing `on_hold` — the state the job had BEFORE a person decided — with the
                # card still in *Needs Action* and nothing on the ticket saying anybody had
                # decided anything. *"o status não on_hold e sim skipped, ou seja, o que realmente
                # aconteceu."* The same shape as the merge that could not reach Done: a human acts
                # and the record does not move.
                #
                # The DEADLINE is deliberately not this: nobody acted there, and `on_hold` with a
                # note about an elapsed window is exactly what happened.
                # WHO IS NOT CLAIMED anywhere in `_skip`: `act_on_impediment` carries the
                # action and a decision key, never an actor. Naming a person the signal never
                # delivered would be the same lie this session spent the day removing.
                if act == "skip" and by_a_person:
                    return await self._skip(params, result,
                                            parked.note or "no reason recorded",
                                            by_a_person=True)
                # THE DEADLINE RETURNS THE PARK UNTOUCHED. Nobody acted, so the job keeps the
                # state it parked in — `needs_refinement` stays `needs_refinement` — and rebuilding
                # it as ON_HOLD here would relabel a gate failure as an impediment. WITH WORDS
                # (ADR-0065), and the card where it is: a person's answer goes on from it
                return await self._ends_unanswered(parked) if self._unanswered else result
            break  # resolved (merged / pr_open) → deploy-watch + promotion below

        # Promote when requested OR when the project's manifest declares environments —
        # the CONFIG decides (three-layer model), not a start-time flag (A2/C3). Read before the
        # merge's own steps, because the requester's telling says whether stages follow (#448).
        should_promote = params.promote or bool(result.environments)
        # `--promote` ON A MANIFEST THAT DECLARES A DEPLOY AND NO CHAIN PROMOTES INTO NOTHING
        # (#501). The flag asked for a promotion the manifest has no stage for, so the box walked
        # an empty chain, wrote Done, and the job's end announced the delivery — while the deploy
        # the factory was still watching had not happened and could still fail. The watched
        # deploy is this card's last stage exactly as it is without the flag, so the job takes
        # that path instead (`deploy_is_last` below), and the empty promotion never runs.
        # PATCHED, because skipping the promotion changes the commands such a job records
        # (TMPRL1100); asked LAST, so a job of any other shape records no marker.
        if (should_promote and not result.environments and result.state == JobState.MERGED
                and bool(result.post_merge_deploy) and bool(result.pr_url)
                and workflow.patched("promote-on-a-deploy-only-manifest-watches-it")):
            should_promote = False
        # THE WATCHED DEPLOY IS THE LAST STAGE (#448 slice 5) when the project declares one and no
        # chain: the card is Done — and its delivery announced — when that deploy is green, and the
        # watch is what says so (`DeployWatchWorkflow._the_last_stage`). Until this the card was
        # settled Done right here, and Done is what a delivery is announced from: the requester
        # was asked "did it work?" about a change the one stage they have had not received yet.
        # PATCHED, because it changes the commands at the merge every such job takes (TMPRL1100);
        # asked LAST, so a job with nothing to watch records no marker. No pull request means no
        # watch (`_spawn_deploy_watch`), and a card nobody watches is settled where it always was.
        deploy_is_last = (result.state == JobState.MERGED and not should_promote
                          and bool(result.post_merge_deploy) and bool(result.pr_url)
                          and workflow.patched("delivered-at-the-last-declared-stage"))
        watched = False
        # Merged → observe the project's own dev deploy (ADR-0005). An ABANDONED child does the
        # watching; this returns immediately, so the merge frees the floor for the next ticket
        # right away and the deploy notification arrives async — watching never gates.
        if result.state == JobState.MERGED:
            await self._coord_say(tl_voice.say(tl_voice.NARRATION, "merged", params.language,
                                          issue=params.issue), "merge")  # the tech-lead
            # OF WHAT MERGED, not of what a pass has mended since: the first reading said "rejected"
            # of a change read again and approved, and nothing of one whose last reading rejected
            # it. Only where a pass pushed: a card no pass touched takes the commands it always did.
            read = (self._as_it_was_last_read(result)
                    if self._after_a_pass and self._as_read is not None
                    and workflow.patched("flag-the-last-reading") else result)
            await self._flag_review_findings(params, read)
            if deploy_is_last:
                # IN REVIEW, SAID ON THE CARD, AND BEFORE THE WATCH STARTS: a deploy already green
                # at its first probe settles Done, and a settle after it would put the card back
                # …AND WHAT IS STILL TO BE SEEN AFTER IT (proof at the source). A NOTE IS NOT A
                # COMMAND: the activity's input changes, which replay records rather than compares,
                # and a result recorded before proofs carries none, so its note is the same
                await self._settle(params, JobState.MERGED,
                                   after_merge.delivered_when_deployed(
                                       result.post_merge_deploy,
                                       still=list(getattr(result, "after_merge", None) or []),
                                       inside=list(getattr(result, "expected_artefacts", None)
                                                   or [])))
            watched = await self._spawn_deploy_watch(params, result, delivers=deploy_is_last)
            on_its_own = workflow.patched(_THE_MAP_HAS_ITS_OWN_FLIGHT)
            if not on_its_own:
                await self._refresh_knowledge(params)
            await self._tell_the_requester_it_merged(
                params, result, stages_follow=should_promote or deploy_is_last)
            if on_its_own:
                await self._refresh_the_map_on_its_own(params)
        if result.state not in (JobState.PR_OPEN, JobState.MERGED) or not should_promote:
            # A WATCH THAT COULD NOT START ends nothing, so the card is settled here as it always
            # was rather than left In review for a watch that is not coming
            if result.state == JobState.MERGED and not (deploy_is_last and watched):
                await self._finish_at_the_merge(params, result)
            return result
        if not result.pr_url:
            return result

        # Never promote an unmerged change: wait for the ACTUAL merge (A2). A closed-unmerged
        # PR or the deadline both skip promotion and hand back — never poll on forever.
        merge = await self._wait_for_merge(params, result.pr_url)
        if merge != "merged":
            reason = (
                "PR was closed without merging — promotion skipped" if merge == "closed"
                else f"PR not merged within {params.merge_deadline_days}d — promotion skipped"
            )
            return RunResult(
                ticket_id=result.ticket_id, state=JobState.ON_HOLD,
                note=reason, pr_url=result.pr_url,
                stop=_a_stop(params, stops.CLOSED_OUTSIDE if merge == "closed" else
                             stops.NOT_MERGED_IN_TIME, pull_request=result.pr_url),
            )

        await self._takes_its_place(params, may_skip=False)
        staging = await self._until_its_deploys_end(
            promote_staging,
            PromoteInput(project=params.project, issue=params.issue,
                         correlation_id=params.correlation_id,
                         **self._promotion_box(
                             params, live=workflow.patched("promotion-box-kind"))),
            start_to_close_timeout=timedelta(minutes=40),  # > the launcher's 30min (R2)
            heartbeat_timeout=timedelta(seconds=120),
            # single-attempt: it posts a non-idempotent "staging verified" comment, so a
            # retry would duplicate it. A transient failure fails visibly (L5).
            retry_policy=once(promote_staging),
        )
        # WHERE A PERSON LOOKS, carried back from the box that read the client's manifest (#122).
        # Set before every return below, so the query answers for a job parked at the gate AND for
        # one that finished at its last stage.
        if staging.look_stage:
            self._look = {"stage": staging.look_stage, "url": staging.look_at,
                          "verified": staging.look_verified}
        if staging.state != JobState.AWAITING_PROD_APPROVAL:
            # ANNOUNCED LIKE EVERY OTHER STALL. This tail returned raw: staging could fail, the
            # approval window could elapse, the release could land, and not one message was sent.
            # It surfaced only if somebody opened the panel's inbox unprompted — a silent wait on
            # the one gate that puts software in front of the client's users.
            #
            # DONE IS NOT A FAILURE, and this branch called it one (#122). A project whose chain
            # ends at its last stage — no production declared, an ordinary and supported shape —
            # finishes here with `DONE`, and every one of them was announced as "staging did not
            # verify". The one flow this card exists to serve was being told its green deploy had
            # gone wrong.
            if workflow.patched("promotion-tail-speaks"):
                if staging.state == JobState.DONE:
                    await self._coord_say(self._confirm_the_stage(params, staging), "needs_action")
                else:
                    await self._coord_say(
                        tl_voice.say(tl_voice.NARRATION, "stage.unverified", params.language,
                                     issue=params.issue,
                                     why=staging.note or staging.state),
                        "needs_action")
            return staging

        # Durable human-in-the-loop: park here (days) until the panel signals an
        # approval. No compute burned, no polling, nothing lost if we crash. The gate
        # flag makes the signal only count while we're actually parked here (M6).
        self._awaiting_approval = True
        self._gives_its_place_up()
        # "NOT YET" IS HEARD AT THIS GATE TOO (#448 slice 4). Its requester's "não funcionou"
        # was answered "I'll take this back to the team and come back when it is fixed", and
        # nothing took anything anywhere: the job waited out the window here and held. Asked
        # ONCE, at the gate, so a run that parked here before the code existed replays deaf —
        # and publishes that it is (`release_wait`), so the seam refuses one by name.
        self._hears_not_yet = workflow.patched(_NOT_YET_AT_THE_LAST_GATE)
        # A GRANT IS FOR THE PULL REQUEST IT WAS GIVEN AT, and that one is merged: what was not
        # used of it goes, and what was used stays counted
        self._granted = min(self._granted,
                            max(0, self._person_passes - params.adjust_passes))
        self._release_wait = self._the_release_wait(params)
        another: dict | None = None
        try:
            deadline = workflow.now() + timedelta(days=params.approval_deadline_days)
            window = timedelta(days=params.approval_deadline_days)
            while True:
                try:
                    await workflow.wait_condition(
                        lambda: self._approval is not None or self._not_yet is not None,
                        timeout=window)
                except TimeoutError:
                    # NO CLOCK ABANDONS A RELEASE (ADR-0065): the window is said to have passed,
                    # once, and the gate waits on for as long as the job may live. PATCHED: a job
                    # whose window passed before this ended there
                    if self._unanswered or not workflow.patched(_A_RELEASE_GOES_ON_WAITING):
                        raise
                    await self._coord_say(
                        tl_voice.say(tl_voice.NARRATION, "prod.still-waits", params.language,
                                     issue=params.issue, days=params.approval_deadline_days),
                        "needs_action")
                    deadline = self._no_later_than_its_own_end(workflow.now() + _UNTIL_ANSWERED)
                    if not await self._answered_in_time(
                            lambda: self._approval is not None or self._not_yet is not None,
                            deadline, RunResult(ticket_id=params.issue, state=JobState.ON_HOLD,
                                                note="its release waits for an approval",
                                                stop=_a_stop(params, stops.RELEASE_UNANSWERED))):
                        raise
                if self._approval is not None:
                    # AN APPROVAL IS ACTED ON ONLY WITH THE PANEL'S SEAL (`gate_seal`). One
                    # without it — sent straight to the engine — is dropped and the gate waits
                    # on, for what is left of the SAME window: a forged answer must not buy the
                    # job more time. The answer is taken as it stands NOW: another signal can land
                    # while the seal is checked, and it must not ride out on this one's verdict.
                    approval, seal = self._approval, self._approval_seal
                    if not workflow.patched("signed-gates") or await self._gate_sealed(
                            "approve_prod",
                            [approval["version"], approval["approver"], approval["comment"]],
                            seal):
                        self._approval = approval
                        break
                    if self._approval is approval:
                        self._approval, self._approval_seal = None, ""
                else:
                    # A "NOT YET" (#448 slice 4), consumed first, whatever happens next — the seal
                    # checked like every answer a gate acts on, and the budget the merge gate
                    # spends: with a pass left the job leaves for a new change; with none it stays
                    # here, saying a person decides, for what is left of the same window.
                    asked, self._not_yet = self._not_yet, None
                    if await self._gate_sealed(
                            "not_yet", [str(asked.get("instruction") or ""),
                                        str(asked.get("by") or "")],
                            str(asked.get("seal") or "")):
                        if self._person_passes < params.adjust_passes:
                            another = asked
                            break
                    self._release_wait = self._the_release_wait(params)
                window = deadline - workflow.now()
                if window <= timedelta(0):
                    raise TimeoutError("prod approval window elapsed")
        except TimeoutError:
            # The workflow used to COMPLETE here with the card still reading "In review" and
            # nothing said. A release nobody approved is not a release nobody wanted.
            if self._unanswered:
                await self._say_it_ends(
                    RunResult(ticket_id=params.issue, state=JobState.ON_HOLD,
                              note="its release waits for an approval",
                              stop=_a_stop(params, stops.RELEASE_UNANSWERED)), None, released=False)
            elif workflow.patched("promotion-tail-speaks"):
                await self._coord_say(
                    tl_voice.say(tl_voice.NARRATION, "prod.window-elapsed", params.language,
                                 issue=params.issue,
                                 days=params.approval_deadline_days),
                    "needs_action")
            return RunResult(
                ticket_id=params.issue,
                state=JobState.ON_HOLD,
                note="prod approval window elapsed",
                stop=_a_stop(params, stops.RELEASE_UNANSWERED, limit=params.approval_deadline_days),
            )
        finally:
            self._awaiting_approval = False  # gate is closed; further signals are ignored

        await self._takes_its_place(params, may_skip=False)     # released, or built again
        if another is not None:
            await self._another_change(params, another)    # continues as new; never returns
        assert self._approval is not None
        self._releasing = True      # `stop` does not end it in the middle (`working`)
        try:
            released = await self._until_its_deploys_end(
                release_prod,
                ReleaseInput(project=params.project, issue=params.issue, **self._approval,
                             correlation_id=params.correlation_id,
                             **self._promotion_box(
                                 params, live=workflow.patched("promotion-box-kind"))),
                start_to_close_timeout=timedelta(minutes=40),  # > the launcher's 30min (R2)
                heartbeat_timeout=timedelta(seconds=120),
                # single-attempt: it posts a non-idempotent "prod release approved by @x"
                # comment before the idempotent tag, so a retry would duplicate it (M7).
                retry_policy=once(release_prod),
            )
        finally:
            self._releasing = False
        # THE OUTCOME, EITHER WAY. A production release that succeeded and a production release
        # that failed were equally silent — and the second is the one somebody needs to hear.
        if workflow.patched("promotion-tail-speaks"):
            ok = released.state not in (JobState.ON_HOLD, JobState.FAILED)
            await self._coord_say(
                tl_voice.say(tl_voice.NARRATION,
                             "prod.released" if ok else "prod.failed", params.language,
                             issue=params.issue, why=released.note or released.state),
                "merge" if ok else "needs_action")
        return released
