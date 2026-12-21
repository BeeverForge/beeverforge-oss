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
from collections.abc import Coroutine, Mapping, Sequence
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
    from beeverforge.contracts.project import ADJUST_PASSES
    from beeverforge.contracts.review import not_a_verdict
    from beeverforge.contracts.review_threads import ThreadAnswer
    from beeverforge.contracts.run import (
        FAILURE_MAX,
        FROM_THE_FORGE,
        OLD_RED_REBASE_PARK,
        ConflictRecord,
        DeliveredDocument,
        FinishedChange,
        PassAccount,
    )
    from beeverforge.contracts.state import (
        A_CANCELLED_JOB,
        AWAITING_REFINEMENT,
        KEEPS_ITS_CLAIM,
        REFINEMENT_ENDED,
    )

    # a refresh of the code map's own limit, beside the round it bounds: plain `timedelta`s
    from beeverforge.knowledge.rounds import ROUND_CEILING as KNOWLEDGE_ROUND_CEILING
    from beeverforge.knowledge.rounds import ROUND_HEARTBEAT as KNOWLEDGE_ROUND_HEARTBEAT
    from beeverforge.lifecycle.handed_back import recorded_park
    from beeverforge.namespace import job_branch

    # #237 — an asked onboarding's bounds, beside the run they bound: plain `timedelta`s
    from beeverforge.onboarding.onboard import ONBOARD_CEILING, ONBOARD_HEARTBEAT

    # #1200: whether NOT VERIFIED alone holds a result — pure, of the result, so a poll carries
    # the result only when the project's named check may settle it
    from beeverforge.orchestrator.merge_policy import a_check_may_settle

    # #1004 — an asked refresh's bounds, beside the pass they bound: plain `timedelta`s
    from beeverforge.product.refresh import PASS_CEILING as KNOWLEDGE_PASS_CEILING
    from beeverforge.product.refresh import PASS_HEARTBEAT as KNOWLEDGE_PASS_HEARTBEAT

    # #448 slice 3: whether the reading standing now still admits a merge nobody presses — pure,
    # on the `verdict` query's own shape, so replay reads the same answer it recorded
    from beeverforge.review import settles
    from beeverforge.review.verdict import of_result, still_admits_the_merge
    from beeverforge.runtime import ci_park
    from beeverforge.runtime.temporal.activities import (
        adjust_pr,
        answer_review_threads,
        back_up_product_state,
        card_adjusted,
        card_question_sweep,
        check_ci_status,
        check_deploy_status,
        check_pr_status,
        claim_card,
        close_pr,
        coordinator_advise,
        deploy_failure_detail,
        diagnose_impediment,
        distil_conversations,
        end_for_refinement,
        fetch_ticket_title,
        file_documents,
        force_merge_pr,
        gather_context,
        ingest_documents,
        mark_needs_action,
        merge_cannot_be_pinned,
        merge_pr_now,
        merge_pr_saying_why,
        notify_coordinator,
        notify_coordinator_say,
        notify_deploy,
        onboard_product,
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
        run_job,
        say_the_re_review,
        say_who_acts,
        settle_conflict,
        settle_ticket,
        split_ticket,
        stop_job,
        techlead_ask,
        techlead_watch,
        tell_the_operators_the_map_is_behind,
        tell_the_operators_the_memory_is_behind,
        tell_the_requester,
        tell_the_requester_it_merged,
        the_claim_id,
        the_pr_ending,
        update_pr_branch,
        verify_gate_seal,
        work_history_projects,
    )
    from beeverforge.runtime.temporal.io import (
        BREAKDOWN_RE_RUNS,
        BREAKDOWN_ROUNDS,
        HELD_WHATEVER_A_CHECK_SAYS,
        REVIEW_THREAD,
        THE_NAMED_CHECK_PASSED,
        AdjustedInput,
        AdjustInput,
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
        MergeCheckInput,
        MergedInput,
        OnboardInput,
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
        TicketRef,
        WhoActsInput,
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
        adjusts_spent_note,
        merge_wait_note,
        pr_unverified_note,
        release_passes_spent_note,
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
        remedy_for,
        unanswered,
    )

    # THE LIFECYCLE'S OWN PHRASEBOOK (#160). Eleven sentences were welded into this file, half of
    # them Portuguese and half English, so one client heard "Dividi o #12" and another "staging did
    # not verify" — both unprompted, neither in the language the project declares. Imported HERE,
    # inside the sandbox pass-through, because rendering is a dict lookup plus `format`: pure, and
    # therefore replay-safe. The language is `params.language`, a field for exactly this reason.
    from beeverforge.techlead import voice as tl_voice
    from beeverforge.util.causes import describe, describe_whole

# run_job is one COARSE activity (the whole JobRunner): re-running it re-invokes
# the agent (cost) and duplicates tracker comments, so it stays single-attempt
# until the sandbox is externalized (Fargate) and the job is split into finer,
# individually-idempotent activities. Fail loud instead.
_ONCE = RetryPolicy(maximum_attempts=1)


def _the_head_a_pass_pushed(passed: RunResult) -> str:
    """The last commit a factory pass's own account names (`PassAccount.head`), or "" when the
    pass names none — an older box, whose result falls back to the next clean read as before."""
    for row in reversed(passed.agent_passes or []):
        head = getattr(row, "head", "") or ""
        if head:
            return head
    return ""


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


def _the_park_of_a_failed_run_job(exc: BaseException, params: JobParams) -> RunResult:
    """What a `run_job` that failed past its own retries parks as: a timed-out attempt's park
    (`_an_attempt_past_its_limit`), else the failure named, as it always was."""
    return _an_attempt_past_its_limit(exc, params) or RunResult(
        ticket_id=params.issue, state=JobState.ON_HOLD,
        note=f"job errored after retries: {describe(exc, limit=150)}",
        failure=describe_whole(exc, limit=FAILURE_MAX),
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
    branch = job_branch(params.issue, change=params.change, prefix=params.branch_prefix)
    return RunResult(
        ticket_id=params.issue, state=JobState.ON_HOLD, branch=branch,
        # NO NUMBER: a job begun before an upgrade ran under the ceiling its history recorded
        note=("the attempt ran past its time limit and was ended; "
              f"what it had written is kept on `{branch}` once its push lands (the journal says "
              "whether it did), and Resume continues from that branch — from the base if nothing "
              "reached it"),
        resume_handle=FROM_THE_FORGE,
    )
# Promotion steps are read-mostly and their one write (create_tag) is idempotent
# (find-or-create), so transient GitHub/network failures during a release can be
# retried safely — exactly where resilience matters most.
_RETRY = RetryPolicy(maximum_attempts=4, initial_interval=timedelta(seconds=2))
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
_A_CONFLICT_GETS_A_PASS = "a-conflict-gets-a-pass-before-a-person"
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
#: How much of a human's `adjust` instruction reaches the agent (#68). It is free text typed into
#: a panel, and it lands in an agent's context at the same trust level as the ticket body — so it
#: is bounded here, at the boundary, rather than trusted to be short.
_ADJUST_CHARS = 2000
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
#: THE MARKER OF THE ONE PASS THE TECH LEAD SENDS BEFORE A PERSON IS ASKED, suffixed with the look
#: that asked for it: a job already at its gate replays the looks it recorded, and takes it at the
#: next.
_ONE_PASS_BEFORE_A_PERSON = "the-tech-lead-sends-one-pass-before-a-person-is-asked"
#: Who asks for that pass, on the card and in the gate's sentence.
THE_TECH_LEAD = "the Tech Lead"
#: Who merges when a re-review's verdict lets the project's policy merge (K8).
_BY_THE_POLICY = "the merge policy, on a fresh review"
#: THE MARKER OF A NEW HEAD AT A PERSON'S GATE BEING READ (the stop of 2026-12-12), suffixed with
#: the read it is (`-1`, `-2`, …): a job whose pass pushed before it replays as it recorded.
A_NEW_HEAD_IS_READ = "a-new-head-at-the-gate-is-read"
#: Where the platform's own head reads number their attempts, apart from a person's re-reviews
#: (`ReviewPassInput.attempt`, the launcher's idempotency scope).
_HEAD_READS_FROM = 1000
#: What a reading says of the head it read, carried by the job once the policy merges on it.
_WHAT_A_HEAD_IS = ("touched_components", "undeclared_paths", "undeclared_count", "protected_hits",
                   "protected_count", "floor_unreadable", "added_suppressions", "checks_loosened",
                   "diff_unreadable", "document", "prose_only", "reading_criteria",
                   "tests_changed", "named_tests")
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
#: Who the record names when the forge cannot say who merged a pull request by hand.
_UNNAMED = "somebody the forge did not name"
#: THE MARKER OF A PULL REQUEST'S DESCRIPTION BROUGHT BACK TO WHAT IS TRUE (`_the_description_is_
#: current`): a command at every look that reads a new head and before a merge the policy makes, so
#: a job whose history predates it replays without it (TMPRL1100).
_THE_DESCRIPTION_SAYS_WHAT_IS_TRUE_NOW = "the-description-says-what-is-true-now"

#: `the_pr_ending` fails while nothing changed, and this asks it again each minute, for as long as
#: the job waits. No backoff: the wait it exists to end is a person's, and it may end any minute.
_UNTIL_THE_ANSWER_CHANGES = RetryPolicy(
    initial_interval=timedelta(minutes=1), backoff_coefficient=1.0,
    maximum_interval=timedelta(minutes=1), non_retryable_error_types=["NotFoundError"])
#: How many times one job says its forge stopped answering, or answers again, before it only says
#: the ending: each is a few events of a history that has a ceiling.
_TURNS_SAID = 40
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
    when the worker is restarted), which is no cause of the refresh's."""
    cause = exc.__cause__
    if isinstance(cause, TimedOut) and cause.type == TimeoutType.HEARTBEAT:
        return "", next((str(d) for d in (cause.last_heartbeat_details or ()) if d), "")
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
# that run on the merge commit and notify its outcome. Poll gently — a deploy is minutes.
_DEPLOY_POLL = timedelta(minutes=1)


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
             f"time: {describe(exc, limit=150)}. Resume it when the worker stays up",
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
            retry_policy=RetryPolicy(maximum_attempts=3),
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
        return await workflow.execute_activity(
            techlead_ask, inp,
            # clone + read-only agent pass; generous, and far under the merge-watch scale
            start_to_close_timeout=timedelta(minutes=6),
            retry_policy=RetryPolicy(maximum_attempts=1),  # a question is not idempotent spend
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

    ONE ATTEMPT, like its sibling: a draft is spend, not an idempotent read, and a retry would
    produce a DIFFERENT text for the same words — which is the one thing `product_propose` exists
    to prevent."""

    @workflow.run
    async def run(self, inp: ProductAskInput) -> dict:
        return await workflow.execute_activity(
            product_role_ask, inp,
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=RetryPolicy(maximum_attempts=1),
        )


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
    of promising a round that will not run, and each round's telling says what it did. The caller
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
        try:
            while True:
                try:
                    rows = await workflow.execute_activity(
                        product_role_break_down,
                        inp.model_copy(update={"rounds_left": rounds_left}),
                        start_to_close_timeout=_ROUND_CEILING,
                        heartbeat_timeout=_ROUND_HEARTBEAT,
                        retry_policy=RetryPolicy(maximum_attempts=1),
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
                        retry_policy=RetryPolicy(maximum_attempts=3),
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
            retry_policy=RetryPolicy(maximum_attempts=2),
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
            retry_policy=RetryPolicy(maximum_attempts=2),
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
            retry_policy=RetryPolicy(maximum_attempts=1),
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
                    DeployStatusInput(project=inp.project, pr_url=inp.pr_url,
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
                await self._notify(inp, status, last_url, seen)
                await self._the_last_stage(inp, status, seen)
                return status
            # "none" (run not dispatched yet) / "pending" (still deploying) → keep watching
            await workflow.sleep(_DEPLOY_POLL)
        await self._notify(inp, "timeout", last_url)  # a stuck deploy notifies, never hangs
        # A WATCH THAT NEVER GOT AN ANSWER SAYS WHY on the card's row (patched: the row's words)
        await self._the_last_stage(inp, "timeout",
                                   why=unread if workflow.patched(_LEAVES_ITS_ROW) else "")
        return "timeout"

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
                    start_to_close_timeout=timedelta(minutes=3), retry_policy=_ONCE)
            except Exception:  # noqa: BLE001 — the park stands without its reason
                workflow.logger.warning("could not read why %s#%s's %s deploy did not go green",
                                        inp.project, inp.issue, inp.env)
        try:
            await workflow.execute_activity(
                settle_ticket,
                HoldSyncInput(project=inp.project, issue=inp.issue, state=state.value, note=note,
                              deploy=deploy),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
        except Exception:  # noqa: BLE001 — the deploy's outcome stands whatever the board says
            workflow.logger.warning("could not settle %s#%s as %s after its %s deploy",
                                    inp.project, inp.issue, state.value, inp.env)
        try:
            await workflow.execute_activity(
                record_outcome,
                HoldSyncInput(project=inp.project, issue=inp.issue, state=state.value,
                              note=note[:400], correlation_id=inp.correlation_id),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_RETRY)
        except Exception:  # noqa: BLE001 — never fail a watch over its record
            workflow.logger.warning("%s#%s reached %s and its journal does not say so",
                                    inp.project, inp.issue, state.value)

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
                start_to_close_timeout=timedelta(minutes=1), retry_policy=_ONCE)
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
                        heartbeat_timeout=timedelta(seconds=120), retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
                retry_policy=_ONCE,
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
                retry_policy=_ONCE,
            )
        if not workflow.patched("documents-ingested"):
            return refreshed
        documents = await workflow.execute_activity(
            ingest_documents,
            KnowledgeRefreshInput(project=project_name),
            start_to_close_timeout=timedelta(minutes=10),
            retry_policy=_ONCE,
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
                    retry_policy=_ONCE,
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
                    retry_policy=_ONCE,
                )
            except ActivityError as exc:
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
                        retry_policy=_ONCE,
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
                retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
            retry_policy=_ONCE,
        )
        gate = asyncio.Semaphore(WORK_HISTORY_AT_ONCE)

        async def _one(name: str) -> str:
            async with gate:
                try:
                    return await workflow.execute_activity(
                        publish_work_history, name,
                        start_to_close_timeout=WORK_HISTORY_PROJECT_LIMIT,
                        heartbeat_timeout=timedelta(seconds=WORK_HISTORY_HEARTBEAT_SECONDS),
                        retry_policy=_ONCE,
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
            retry_policy=_ONCE,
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
                        heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=_ONCE)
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
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=_ONCE)
            if not got.ok or got.layout is None:
                self._state = "failed"
                return 0
            planned = await workflow.execute_activity(
                preview_plan, PreviewPlanInput(step=step, layout=got.layout),
                start_to_close_timeout=timedelta(minutes=10),
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=_ONCE)
            if not planned.ok or planned.plan is None:
                self._state = "failed"
                return 0
            up = await workflow.execute_activity(
                preview_up, PreviewUpInput(step=step, plan=planned.plan),
                start_to_close_timeout=timedelta(minutes=minutes + 5),
                heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=_ONCE)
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
                    heartbeat_timeout=_PREVIEW_HEARTBEAT, retry_policy=_ONCE)
            except ActivityError:
                workflow.logger.warning("preview %s %s: %s did not finish", step.project,
                                        step.unit, fn.__name__)
        self._state = "ended" if record else "starting"
        return self._state


@workflow.defn
class JobWorkflow:
    def __init__(self) -> None:
        self._approval: dict | None = None
        self._approval_seal = ""
        #: Why the last answer to a human gate was NOT acted on — "" when it was, or none came. The
        #: panel told the person their answer was delivered; this is how it learns otherwise.
        self._gate_refused = ""
        #: Seals already acted on. A seal travels in the signal, so anybody who can read this
        #: history can copy a fresh one; spent once, it cannot be spent again.
        self._seals_used: set[str] = set()
        self._awaiting_approval = False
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
        # Set while the job is in the durable merge watch — the PR exists and the job is
        # waiting for it to land. The panel reads this so "waiting for YOUR merge" (human
        # path) is never invisible again (#69 sat 7.5h showing "starting…"). Display-only:
        # no signal acts on it, so adding it is replay-safe for in-flight workflows.
        self._merge_wait: dict | None = None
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
        self._given_up = False
        self._service_stops = 0
        #: since when a run that costs a pass is run again by itself, on its own shorter bound
        self._paid_since: datetime | None = None
        #: WHO ACTS ON WHAT THE REVIEW FOUND UNMET, while the Tech Lead's pass runs and after it
        #: (`_the_tech_leads_pass`): what `awaiting_merge` publishes as `acting`
        self._lead: dict | None = None
        self._lead_passes = self._lead_looks = 0
        self._a_person_answered = False
        #: the latest reading of the pull request's head, when one was read after the run
        self._as_read: RunResult | None = None
        # How many `adjust` passes this job has already spent. Per JOB, like `_remedied`: every
        # pass is a paid agent run holding the single-slot floor, so an uncapped adjust is a
        # human-driven infinite loop with the 14-day deadline as its only backstop.
        self._adjust_passes = 0
        #: the review threads a pass answered whose reply or resolve is still to be made (#1273)
        self._threads_left: list[ThreadAnswer] = []
        #: THE PASSES ASKED THROUGH THE GATE'S ADJUST ACT (a person's, the Tech Lead's), each with
        #: who asked and what it changed or put back: the description lists them beside the
        #: machine's own (`result.agent_passes`), which never held them
        self._asked_passes: list[PassAccount] = []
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
        self._described: tuple = ()      # what the pull request's description was last made to say
        # SINCE WHEN THE MERGE WATCH LOOKS OFTEN (`_it_moves_soon`): when it began, or when
        # something last made the pull request move. `_moves` counts those, and `_landing_itself`
        # is whether the machine's own order of this head already counted.
        self._quick_from: datetime | None = None
        self._moves = 0
        self._landing_itself = False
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
        (re-run the fixed ticket / retry now) or 'skip' (free the floor, leave it for the owner).
        `choice` is the DecisionRequest option key picked when the park carried options (a planner
        blocker etc.) — round-tripped into the resumed run so the agent proceeds with that choice
        instead of re-asking. Only honored while actually parked — a premature or replayed signal
        is dropped (M6), so it can never auto-fire the instant a park begins."""
        if self._paused is None:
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
        return self._with_change(self._as_verified(self._paused))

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
        # A REFUSED ANSWER IS SAID ON THE GATE ITSELF: the panel draws `note` beside the buttons,
        # so the person who pressed Merge reads why nothing happened, where they pressed it.
        if self._merge_wait and self._gate_refused:
            return self._with_change(
                {**self._merge_wait, "refused": self._gate_refused,
                 "note": f"your last answer was not acted on — {self._gate_refused}"})
        return self._with_change(self._as_verified(
            {**self._merge_wait, "acting": dict(self._lead)}
            if self._merge_wait and self._lead else self._merge_wait))

    @workflow.query
    def gate_refused(self) -> str:
        """Why the last answer to this job's human gate was not acted on, or "" (`gate_seal`)."""
        return self._gate_refused

    @workflow.query
    def where_to_look(self) -> dict | None:
        """The stage a person is asked to confirm and the address they open — or None (#122).

        `{"stage": "qa", "url": "https://qa.example.com"}`, with `url` EMPTY when the project
        declares a stage worth confirming and no address for it.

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

        `{decision, score, summary, findings: [{severity, description, file}], gates: [{name,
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
        """
        return self._verdict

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
        if getattr(result, "review", None) is None:
            return False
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
        if self._verdict and result.code_changed is False:
            self._verdict = {k: v for k, v in self._verdict.items() if k != "stale"}

    def _remember_verdict(self, result: RunResult) -> None:
        """Keep the reviewer's reading and the gate results where a query can reach them.

        TRIMMED HERE, not by the reader. A query response crosses the wire on every panel refresh
        that asks for it, and a reviewer's `summary` plus a dozen findings is prose measured in
        kilobytes; the caller that wants all of it reads the closed job's result, which has always
        carried the whole thing.

        THE PROJECTION IS `verdict.of_result` since #414: the worker that applies the pull request
        the box handed back tells its requester the review's word from the same result, and two
        hand-listed copies of it would come to disagree. Pure — no command, replay-safe."""
        projected = of_result(result)
        if projected is None:
            return  # nothing was measured — say nothing rather than an empty verdict
        self._verdict = projected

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
                start_to_close_timeout=timedelta(minutes=1), retry_policy=_ONCE)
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
                    start_to_close_timeout=timedelta(minutes=1), retry_policy=_ONCE)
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

    def _not_merged(self, result: RunResult, pr_url: str | None, note: str) -> RunResult:
        """The park of a merge that was not made, and what its resume goes back to: the watch on
        the open pull request, never the builder (slice 3d).

        THE MARK, AND NOT THE SENTENCE BESIDE IT. `merge_refused` is what the resume path reads,
        and this is its one writer here; the note is prose, in the forge's words or ours, and
        either may be rewritten by a card about wording without anybody thinking about this."""
        self._refused_merge = result
        return RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=pr_url,
                         merge_refused=True, note=note)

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
                     f"repository's line to merge ({describe(exc, limit=160)}): check that the "
                     "engine answers and the project is still registered, then resume")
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
                # the job tries a service again by itself: the box puts such a stop to nobody
                tried_again=self._tries["made"] if self._tries else 0,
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
            retry_policy=_RETRY_REATTACHING if params.traits().idempotent else _ONCE,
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
                    ),
                    start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=_ONCE,
                )
            except Exception:  # noqa: BLE001 — telemetry is additive; never fail the job
                workflow.logger.info("metrics record skipped for %s#%s",
                                     params.project, params.issue)
        return result

    async def _wait_operator(
        self, kind: str, result: RunResult, timeout: timedelta, default: str,
        hears: Mapping[str, object] = _HEARS_NOTHING, acting: dict | None = None,
        declared: Sequence[str] = (),
    ) -> tuple[str, str | None, bool]:
        """Park the job — hold the floor, burn no compute — exposing the reason (and, when the
        stage asked a question, its OPTIONS) to every channel via `awaiting_action`, and return
        (decision, choice). On timeout return `default`: a rate-limit pause's timeout is the
        backoff (default='resume', auto-retry once the limit clears); an impediment's is the
        deadline (default='skip', a forgotten block eventually frees the floor). A resume/skip
        signal wakes it immediately — the operator/bot can act without waiting out the timer.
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
        nobody has to say `resume` about it, and its caller goes on from the ending."""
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
        self._paused = {"kind": kind, "state": result.state.value, "note": result.note or "",
                        "retry_at": getattr(result, "retry_at", None),
                        "parked_at": parked_at.isoformat(),
                        # A DECISION PARK PASSES TEN YEARS (see the caller) because a decision is
                        # always human and must never time out. Rendering that as a date would be
                        # a screen inventing a deadline nobody set, so a horizon this far out is
                        # reported as no deadline at all and the reader says "until answered".
                        "wakes_at": ((parked_at + timeout).isoformat()
                                     if timeout <= _HELD_UNTIL_ANSWERED else None),
                        # WHAT `wakes_at` DOES (#660): `skip` sets the card aside and frees its
                        # slot, `resume` carries on. A bare date was read as "it wakes up by
                        # itself" about an impediment whose deadline skips it. State, no command,
                        # like the two lines above.
                        "at_deadline": default if timeout <= _HELD_UNTIL_ANSWERED else None,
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
                        **({"acting": dict(acting)} if acting else {}),
                        **hears}
        self._action = None
        self._choice = None
        # A real decision → hand it to the project's ALWAYS-ALIVE tech-lead coordinator for a
        # humanized take (v0: advisory; it signals its briefing back via advise_decision).
        if result.decision and self._params:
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
                    start_to_close_timeout=timedelta(minutes=1), retry_policy=_ONCE)
            except Exception:  # noqa: BLE001 — advice is additive; never block the park
                workflow.logger.warning(
                    "coordinator advice failed for #%s — the park holds without it",
                    self._params.issue if self._params else "?")
        answered = False
        try:
            # OR THE PULL REQUEST ENDED (`_watch_the_ending`): whoever merged or closed it has
            # answered what this park asks, and waiting for `resume` about it held the lane
            await workflow.wait_condition(lambda: self._answered(hears) or bool(self._pr_end),
                                          timeout=timeout)
            act = self._action or ("ended" if self._pr_end else self._unasked(hears, default))
            answered = True
        except TimeoutError:
            # Not a failure: the timeout IS the mechanism — a rate-limit backoff elapsing means
            # "resume", an impediment deadline elapsing means "skip".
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
        return act, choice, answered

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
        """`_wait_operator` for the impediment park, which lets a `merge` through only when it
        carries the panel's seal (#574).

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
            if act != "merge" or not hears.get("hears_merge"):
                return act, choice, by_a_person
            gate, self._gate = self._gate, None
            if gate and await self._gate_sealed(
                    "human_merge_gate",
                    [gate.get("answer") or "", gate.get("instruction") or "",
                     gate.get("by") or "", *([gate["head"]] if gate.get("head") else [])],
                    gate.get("seal") or ""):
                # A PERSON ANSWERED: what follows is theirs, not the Tech Lead's to precede
                self._a_person_answered, self._lead, self._re_review_said = True, None, ""
                self._held_pass = dict(gate)
                return act, choice, by_a_person
            if workflow.now() - began >= timeout:
                return default, None, False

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

    async def _say_who_acts(self, said: str, *, detail: str = "",
                            minutes: int = TRY_AGAIN_SECONDS[0] // 60) -> None:
        """`say_who_acts`, best-effort: what is said to happen happens whatever it manages."""
        try:
            await workflow.execute_activity(
                say_who_acts,
                WhoActsInput(project=self._params.project, issue=self._params.issue, said=said,
                             detail=detail, minutes=minutes,
                             hours=TRY_FOR_SECONDS // 3600,
                             tries=self._tries["made"] if self._tries else 0),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
        except ActivityError:
            workflow.logger.warning("#%s: who acts now (%s) was not said on the card",
                                    self._params.issue, said)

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
            raise
        except Exception as exc:
            await self._cleanup(params, shield=False)  # failed after retries → stop tasks
            await self._journal_outcome(params, JobState.FAILED.value, describe(exc, limit=200))
            await self._release_claim(params)  # failed: the card is free (#750)
            raise
        # A JOB THAT ENDED FOR REFINEMENT holds nothing: it is journalled as what it is — the card
        # awaits refinement with the product owner, not an operator's park to dismiss — and its
        # claim is released like any ending's. Only the activity's input and a release on a new
        # path change, which replay records (`_ends_for_refinement` is patched)
        refined = getattr(result, "hold_cause", "") == REFINEMENT_ENDED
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
                          note=(note or "")[:400], pr_url=pr_url,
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
                                          *, review: ReviewResult | None = None) -> None:
        """THE PULL REQUEST'S DESCRIPTION SAYS WHAT IS TRUE NOW. It is composed once, when the
        pull request opens, and a pass that undid what the builder's repair loosened, or a re-read
        that approved what a review rejected, left it saying the opposite at the merge. Asked at
        every look that reads a new head and before a merge the policy makes, from the forge's own
        state (`orchestrator/description.py`): the latest verdict, whether the change still
        loosens anything (re-read from its diff), whether the repair was undone, the passes.

        ONCE PER STATE: asked again with nothing changed, it is not asked. BEST-EFFORT: a merge
        never waits on a description, and a failed refresh is said in the log. PATCHED, as one
        marker for every place that asks (memoised per id for the run), because it is a new
        command on paths jobs are already sitting in (TMPRL1100)."""
        if not pr_url or not workflow.patched(_THE_DESCRIPTION_SAYS_WHAT_IS_TRUE_NOW):
            return
        review = review or result.review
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
                                       "agent_account": "", "agent_passes": []})),
                start_to_close_timeout=timedelta(minutes=3), retry_policy=_ONCE)
        except ActivityError as exc:
            workflow.logger.warning("#%s: the description of %s was not brought up to date (%s)",
                                    params.issue, pr_url, str(exc.cause or exc)[:160])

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
        held = result.model_copy(update={"state": JobState.ON_HOLD, "note": note})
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
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE) or {}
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

        PATCHED, because it adds a command at a merge every such job reaches (TMPRL1100)."""
        if result.auto_merge or not workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):
            return
        pr_url = result.pr_url or self._job_pr or ""
        who, mine = await self._who_ended_it(params, pr_url)
        if mine is True:
            return
        note = (f"{pr_url} was merged by hand on the forge by "
                f"{who or 'somebody it could not name'}, outside this job: the merge policy held "
                f"it for a person, and nothing here merged it.")
        self._merged_note, self._merged_by = note, who or _UNNAMED
        result.note, result.merged_by, result.merged_by_hand = note, who, True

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
        self._the_ending_is_acted_on()
        who, mine = await self._who_ended_it(params, pr_url)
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
            landed = RunResult(ticket_id=params.issue, state=JobState.MERGED, pr_url=pr_url,
                               note=note)
            like_any = workflow.patched(_A_MERGE_MADE_OUTSIDE_LANDS_LIKE_ANY)
            if like_any:
                self._merged_note = note
                if mine is not True and workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):
                    self._merged_by = who or _UNNAMED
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
        return RunResult(ticket_id=params.issue, state=JobState.SKIPPED, pr_url=pr_url, note=note)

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
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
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
                                   consequence="free the floor; leave the PR for a human")],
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
                                   consequence="free the floor; leave the PR for a human")],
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
                        "in the working copy.",
                options=[
                    DecisionOption(key="resume", label="I cleared it — re-check",
                                   consequence="re-check mergeability and continue",
                                   recommended=True),
                    DecisionOption(key="skip", label="Skip this ticket",
                                   consequence="free the floor; leave the PR for a human")],
                default="resume")
            note = "the forge will not merge this pull request as it stands"
        parked = RunResult(ticket_id=result.ticket_id, state=JobState.BLOCKED,
                           pr_url=result.pr_url, decision=dr, note=note)
        self._merge_wait = None  # it's a DECISION now, not a passive wait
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
                                  state=parked.state.value, note=note),
                    start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
            except Exception:  # noqa: BLE001 — the board move is additive; never block the park
                workflow.logger.warning(
                    "board not moved for the merge decision on #%s", params.issue)
            keys = " / ".join(f"*{o.key}*" for o in dr.options)
            await self._coord_say(
                tl_voice.say(tl_voice.NARRATION, "park.decision", params.language,
                             issue=params.issue, question=dr.question, note=note, keys=keys),
                "needs_action")
        return await self._wait_operator(
            "impediment", parked, timedelta(days=3650), "skip",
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
                "adjust_passes": params.adjust_passes,
                "adjusts_left": max(0, params.adjust_passes - self._adjust_passes)}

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
                lambda: bool(self._pr_end) or (heard and self._gate is not None), timeout=nap)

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
        compared on replay."""
        may = (not result.auto_merge and not self._no_check_settles
               and a_check_may_settle(result))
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
        RUNNING until the merge, so the floor is held until the ticket actually lands (ADR-0007)
        — the next ticket builds on a base that includes this one. Only an unfixable CI (after
        the cap) or the merge deadline holds for a human. Durable: a minutes-to-days wait never
        burns a worker or gets lost on a restart."""
        deadline = workflow.now() + timedelta(days=params.merge_deadline_days)
        self._quick_from, self._landing_itself = workflow.now(), False
        pr_url = result.pr_url or ""
        attempts = 0
        pause_resumes = 0
        rebases = 0  # times we've auto-updated a BEHIND PR (bounded by _REBASE_MAX)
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
                )
            await self._answer_the_threads(params, pr_url)  # what an earlier try left undone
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
            try:
                if workflow.patched("checks-are-read-for-what-they-are"):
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
                if attempts >= _CI_REPAIR_MAX:
                    return RunResult(
                        ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=result.pr_url,
                        # THE FAILING CHECKS, WITH THEIR STEP, LINK AND LOG LINES (#1022): the
                        # typed `asked` was in hand and the note dropped it, so nobody could say
                        # what failed. The first line is the old sentence, unchanged.
                        note=ci_park.note(attempts, asked),
                        # THE PARK SAYS WHAT IT IS (see `RunResult.hold_cause`). The repair passes
                        # are spent and the checks are still red: that is the change's problem and
                        # an engineer's, and no rule in the classifier matched this sentence — it
                        # escalated as `unknown`, saying "I could not identify the cause" about a
                        # hold whose cause the watch knew exactly. A FIELD on the result, which an
                        # in-flight job simply carries as "" (ADR-0001 D-16).
                        hold_cause=CAUSE_CODE,
                        # …AND WHICH DECLARED REVIEW CHECKS THE BUDGET WAS SPENT ON (#1206): the
                        # one park whose findings exist, so the tech lead's diagnosis is told they
                        # are in the declared comment and never suggests `skip`. A field, like
                        # `hold_cause`: the diagnosis's INPUT changes, and no command.
                        declared_checks=list(asked.declared) if asked is not None else [],
                    )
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
                rep = await workflow.execute_activity(
                    repair_ci,
                    CiRepairInput(
                        project=params.project, issue=params.issue,
                        pr_url=pr_url, sandbox=params.sandbox, attempt=attempts,
                        done_again=self._done_again,
                        change=params.change,  # #448 slice 4: the branch of this change
                        correlation_id=params.correlation_id,
                        branch_prefix=params.branch_prefix,
                    ),
                    start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                    heartbeat_timeout=timedelta(seconds=120),
                    retry_policy=(_RETRY_REATTACHING
                                  if params.traits().idempotent else _ONCE),
                )
                # THE PASS IS OVER, so the gate is a question again — for a job that can hear the
                # answer. One that cannot (it was in this loop before the marker above) says so
                # instead: `cannot_hear` is read at the one seam every surface answers through
                # (`view.gate_cannot_hear`), so no button is offered over a path that reads none.
                self._merge_wait = {
                    "pr_url": pr_url, "auto": bool(result.auto_merge),
                    "note": f"repair pass {attempts} is over — waiting for the checks to run again",
                    **({} if heard else {"cannot_hear": _DEAF_WHILE_RED}),
                }
                self._reviewed_again(rep)  # the pass's own reading of what it pushed (#155)
                self._the_reviewed_code_is_still_here(rep)  # …or nothing was pushed at all (#179)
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
                            if await workflow.execute_activity(
                                    force_merge_pr,
                                    MergeCheckInput(project=params.project, pr_url=pr_url),
                                    start_to_close_timeout=timedelta(minutes=2),
                                    retry_policy=_RETRY):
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
                        self._it_moves_soon()
                    await self._rest(_CI_POLL, heard)  # let the update re-trigger CI
                elif mstate == "dirty":
                    # A CONFLICT IS THE FACTORY'S TO SETTLE BEFORE IT IS A PERSON'S (#1303): the
                    # merge step's own pass, on the pull request as it stands. A pass that pushed
                    # goes back to the checks; one that found nothing to settle (the forge says
                    # `dirty` of more than conflicts) leaves the question below as it was. PATCHED:
                    # a job already parked on that question replays it, and answers as before.
                    if conflicts < _CONFLICT_PASS_MAX and workflow.patched(_A_CONFLICT_GETS_A_PASS):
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
                    continue  # 'resume' → re-check mergeability (human resolved the conflict)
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
                    await self._rest(_CI_POLL, heard)  # not landed yet → re-poll (named check)
                elif (mstate in ("clean", "unstable") and result.auto_merge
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
                            held = result.model_copy(update={"state": JobState.ON_HOLD,
                                                             "note": note})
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
                        return result
                    if merged_ok and not self._landing_itself:
                        # ONCE A HEAD: this runs at every look that finds the pull request clean,
                        # and a forge that takes each order and lands none would keep the watch
                        # quick to its deadline, past the history the engine keeps
                        self._landing_itself = self._it_moves_soon()
                    await self._rest(_CI_POLL, heard)  # refused, or not landed yet → re-poll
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
                    said = [merge_wait_note(auto)]
                    if unverified:
                        said.append(nothing_ran_note(quiet, _NOTHING_RAN_GRACE))
                    if asked is not None and asked.advisory:
                        said.append(advisory_note(asked.advisory))
                    # PAST THE PROJECT'S PASSES, THE STANDING WAIT SAYS WHO DECIDES (#448) — on
                    # every look, not only in the one answer refused: this dict is rebuilt each
                    # round, and a note set by a refusal lasted until the next read of the checks
                    if not auto and self._adjust_passes >= params.adjust_passes:
                        said.append(adjusts_spent_note(params.adjust_passes))
                    if self._re_review_said:
                        # WHY THE LAST RE-REVIEW READ NOTHING, until the next answer (K8)
                        said.append(self._re_review_said)
                    self._merge_wait = {"pr_url": pr_url, "auto": auto, "note": " — ".join(said)}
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
                    self._merge_wait["adjust_passes"] = params.adjust_passes
                    self._merge_wait["adjusts_left"] = max(
                        0, params.adjust_passes - self._adjust_passes)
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
                        # THE TECH LEAD FIRST: what the review found unmet and a pass can settle
                        # is sent back once, before anybody is asked to merge it or not
                        sent, answered = await self._the_tech_leads_pass(params, result, pr_url)
                        if answered is not None:
                            return answered
                        if sent:
                            continue
                    if gate_live:
                        with contextlib.suppress(TimeoutError):
                            await workflow.wait_condition(
                                lambda: self._gate is not None or bool(self._pr_end),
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
        )

    async def _a_pass_waits_out_its_limit(self, params: JobParams, result: RunResult,
                                          rep: RunResult, resumes: int,
                                          what: str) -> RunResult | None:
        """A pass of the watch hit a usage limit: a VISIBLE park that tries again by itself on the
        backoff, with Retry now and Skip for the operator. None when the watch goes on."""
        if resumes >= _MAX_PAUSE_RESUMES:
            return RunResult(ticket_id=result.ticket_id, state=JobState.ON_HOLD,
                             pr_url=result.pr_url,
                             note=f"still rate-limited during {what} after {resumes} resumes")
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
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent else _ONCE),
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
        """
        if not params.review:
            return "this job ran with review turned off — there is no reviewer to ask"
        if not (self._verdict or {}).get("decision"):
            return "nothing has reviewed this pull request yet, so there is nothing to re-read"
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
            # A PERSON ANSWERED: what is done from here is theirs, not the Tech Lead's to precede
            self._a_person_answered, self._lead = True, None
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
                                                          total_cost_usd=result.total_cost_usd),
                                        said, by_a_person=True, pr_closed=True)
            return RunResult(
                ticket_id=result.ticket_id, state=JobState.ON_HOLD, pr_url=pr_url, note=said,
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
                                decided_from=result.decision_inputs() if decides else None),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING
                              if params.traits().idempotent else _ONCE),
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
        if self._adjust_passes >= params.adjust_passes:
            # NEVER A BARE REFUSAL (#448). "2 adjust passes already spent" told the person what
            # they could not do and nothing about what happens instead; the wall is the project's
            # number, and past it the change is a person's to decide. Reached only by an answer
            # that raced the seam's own refusal (`view.answer_merge_gate`), which says the same.
            self._merge_wait = {"pr_url": pr_url, "auto": False,
                                "adjust_passes": params.adjust_passes, "adjusts_left": 0,
                                "note": adjusts_spent_note(params.adjust_passes)}
            return None
        self._adjust_passes += 1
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
        passed = await workflow.execute_activity(
            adjust_pr,
            AdjustInput(project=params.project, issue=params.issue, pr_url=pr_url,
                        sandbox=params.sandbox, attempt=self._adjust_passes,
                        done_again=self._done_again,
                        instruction=("" if threads else
                                     str(gate.get("instruction") or "")[:_ADJUST_CHARS]),
                        correlation_id=params.correlation_id,
                        branch_prefix=params.branch_prefix,
                        source=REVIEW_THREAD if threads else "", by=who,
                        change=params.change),
            start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
            heartbeat_timeout=timedelta(seconds=120),
            retry_policy=(_RETRY_REATTACHING if params.traits().idempotent else _ONCE),
        )
        self._in_hand = None
        # AND THE VERDICT CATCHES UP WITH THE CODE (#155). The stale marker above went up before
        # the push, so a worker dying mid-pass leaves no confident reading; this replaces it with
        # the pass's own, when the pass had one to give.
        self._reviewed_again(passed)
        self._an_asked_pass_is_listed(passed, who, asked)
        # …AND IF IT PUSHED NOTHING, THE MARKER COMES BACK DOWN (#179). An adjust that could not
        # act on the instruction (#178) is the commonest way to get here having changed nothing,
        # and it must not cost the person the verdict they came to the gate to read.
        self._the_reviewed_code_is_still_here(passed)
        await self._answer_the_threads(params, pr_url, passed.threads)
        if self._a_tree_holds_the_pass(passed, result, gate):
            self._adjust_passes -= 1  # no agent ran: the pass is not spent
            return passed
        # …AND A PASS THAT REWROTE THE PULL REQUEST ENDS THE WAY THE FIRST ONE DID (#413, #448):
        # the card's door records `adjusted`, the live preview is rebuilt from the new head, and
        # the requester hears that this pass is theirs to try. PATCHED: a new command on a path
        # jobs are already sitting in (TMPRL1100); a job whose history predates it carries on as
        # it recorded, and its requester hears nothing new — as before.
        if passed.code_changed is True and workflow.patched("an-adjust-pass-ends-like-the-first"):
            await self._the_pass_is_ready(params, pr_url, who, str(
                gate.get("said") or gate.get("instruction") or ""), passed)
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
        return None  # the pass pushed to the same PR; keep watching, the gate re-opens

    def _as_it_was_last_read(self, result: RunResult) -> RunResult:
        """`result` with the latest reading of its head, when one was made after the run."""
        read = self._as_read
        return result if read is None else result.model_copy(update={
            "review": read.review, **{f: getattr(read, f) for f in _WHAT_A_HEAD_IS}})

    async def _the_tech_leads_pass(self, params: JobParams, result: RunResult,
                                   pr_url: str) -> tuple[bool, RunResult | None]:
        """ONE PASS BEFORE THE MERGE IS PUT TO A PERSON: what the review found not met, when a pass
        can settle it (`review/settles.py`), goes back to the builder with the findings as its
        instruction. Answers whether one was sent, and what the gate's arm returned.

        A change waited hours at the merge for a person who could only send it back with the words
        the review had already written.

        THE GATE'S OWN `adjust`, in the Tech Lead's name: the same pass, counted on the same budget
        (`adjust_passes`), its new head read and the merge decided on it as after anybody's. WHO
        MERGES DOES NOT CHANGE: what it leaves goes to the person it always went to, now with what
        was tried. Once for a change, and only before a person answered: after that the passes left
        are theirs.

        PATCHED by the look that asks (`_ONE_PASS_BEFORE_A_PERSON`), and asked only when a pass is
        due, so a job with nothing to send records no marker."""
        if (self._lead_passes or self._a_person_answered or not params.review
                or self._adjust_passes >= params.adjust_passes
                or (self._verdict or {}).get("stale")):
            return False, None
        wanted = settles.by_a_pass(self._as_it_was_last_read(result))
        if wanted is None:
            return False, None
        self._lead_looks += 1
        if not workflow.patched(f"{_ONE_PASS_BEFORE_A_PERSON}-{self._lead_looks}"):
            return False, None
        self._lead_passes += 1
        acting = {"who": "tech_lead", "doing": "settling_the_review",
                  "since": workflow.now().isoformat(), "next_at": "", "until": "", "tries": 0}
        self._lead, reads = acting, self._head_reads
        try:
            answered = await self._answer_merge_gate(params, result, pr_url, held={
                "answer": "adjust", "instruction": wanted.instruction, "said": wanted.said,
                "by": THE_TECH_LEAD, "seal": ""})
        finally:
            self._lead = None
        if answered is not None or result.auto_merge:
            return True, answered       # it parked, or the project's policy merges what it left
        if self._head_reads == reads:
            # NOTHING WAS PUSHED, and the card heard nothing of it: the pass ends in words too
            await self._say_who_acts("review.unsettled")
        if self._head_reads == reads or settles.unmet(self._as_it_was_last_read(result)) \
                or self._as_read is None:
            self._lead = {**acting, "who": "person", "doing": "tried", "tries": 1}
        return True, None

    async def _the_reading_is_in(self, params: JobParams, result: RunResult, pr_url: str,
                                 read: RunResult, *, decides: bool) -> RunResult | None:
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
            return None
        # …AND THE DESCRIPTION CATCHES UP WITH THE READING, before anything the policy merges on it
        await self._the_description_is_current(params, result, pr_url, review=read.review)
        if not decides:
            return None
        merges = bool(read.auto_merge)
        await self._say_the_re_review(params, pr_url, review=read.review, merges=merges)
        if not merges:
            return None
        # WHAT THE MERGE WAS DECIDED ON IS WHAT THE JOB CARRIES FROM HERE: the verdict, and what
        # the head is
        result.review = read.review
        for field in _WHAT_A_HEAD_IS:
            setattr(result, field, getattr(read, field))
        return await self._answer_merge_gate(params, result, pr_url, held={
            "answer": "merge", "instruction": "", "by": _BY_THE_POLICY, "seal": ""})

    async def _a_new_head_is_read(self, params: JobParams, result: RunResult, pr_url: str, *,
                                  why: str, gates=(), gates_at: str = "",
                                  named=()) -> RunResult | None:
        """A PASS PUSHED A NEW HEAD WHILE A PERSON HOLDS THE MERGE, so the platform reads it (the
        stop of 2026-12-12). The one path every head change at a person's gate takes — the
        requester's or an operator's adjust, the pass on the review's comments, a repair of a red
        check: the new head is read (`review_pr`, handed what the decision reads, the pass's own
        `gates` in place of the old head's when it ran them), the verdict replaces the
        out-of-date one and is said on the card, and the same `should_auto_merge` decides — merge,
        or hold
        (`_the_reading_is_in`). "Review out of date" is then a state the platform leaves by
        itself, never one a person is told to resolve.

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
        self._merge_wait = {"pr_url": pr_url, "auto": False, "working": True,
                            "can_review": False,
                            "note": f"{why} — the platform is reading the new head"}
        self._head_read_pending = (result, pr_url, why, tuple(gates), tuple(named))
        try:
            read = await workflow.execute_activity(
                review_pr,
                ReviewPassInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                sandbox=params.sandbox,
                                attempt=_HEAD_READS_FROM + self._head_reads,
                                change=params.change, branch_prefix=params.branch_prefix,
                                correlation_id=params.correlation_id,
                                decided_from=result.decision_inputs()),
                start_to_close_timeout=timedelta(seconds=ACTIVITY_CEILING),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=(_RETRY_REATTACHING if params.traits().idempotent else _ONCE),
            )
        except ActivityError as exc:
            if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):
                raise  # the worker went, not the read: the next one reads the same head
            self._head_read_pending = None
            # A READ THAT BROKE IS A READING OF NOTHING, said as one: the pass is pushed, and the
            # job goes back to its gate with the reason on the card
            read = RunResult(ticket_id=result.ticket_id, state=JobState.PR_OPEN, pr_url=pr_url,
                             code_changed=False,
                             note=f"the new head could not be read ({str(exc.cause or exc)[:160]})")
        else:
            self._head_read_pending = None
        return await self._the_reading_is_in(params, result, pr_url, read, decides=True)

    async def _say_the_re_review(self, params: JobParams, pr_url: str, *,
                                 review: ReviewResult | None = None, merges: bool = False,
                                 reason: str = "") -> None:
        """What a re-review came to, on the card (`say_the_re_review`, K8): the verdict and whether
        the policy merges it, or the reason nothing was read again. Best-effort: the gate re-opens
        whatever is said, and a card that could not be told is the activity's log line."""
        try:
            await workflow.execute_activity(
                say_the_re_review,
                ReReviewSaidInput(project=params.project, issue=params.issue, pr_url=pr_url,
                                  review=review, merges=merges, reason=reason),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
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
                                 instruction: str, passed: RunResult | None = None) -> None:
        """`card_adjusted`, best-effort: the pass is pushed and the gate re-opens whatever is said;
        a telling that failed is the door's record, which the hourly round applies again.

        THE RECORD SAYS WHAT THE PASS CHANGED, and what it put back (`RunResult.pass_changed`,
        `pass_restored`) — PATCHED: a job whose history predates it records the pass as it did."""
        said = (passed is not None and workflow.patched("an-adjusted-row-says-what-it-changed")
                and bool(passed.pass_changed))      # nothing named: git could not say, not "none"
        try:
            await workflow.execute_activity(
                card_adjusted,
                AdjustedInput(project=params.project, issue=params.issue, pr_url=pr_url,
                              pass_number=self._adjust_passes, by=who,
                              instruction=instruction[:_ADJUST_CHARS],
                              changed=list(passed.pass_changed) if said else [],
                              restored=list(passed.pass_restored) if said else [],
                              measured=said),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_ONCE,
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
                retry_policy=_ONCE,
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
                start_to_close_timeout=timedelta(minutes=20), retry_policy=_ONCE)
        except Exception:  # noqa: BLE001 — the job ends and the lane frees whatever the door did
            workflow.logger.warning(
                "#%s needed refinement and could not be put back in the backlog through its door "
                "— the job ends and the lane frees; the card may still read as it was",
                params.issue)
        return RunResult(ticket_id=result.ticket_id, state=JobState.NEEDS_REFINEMENT,
                         note=result.note, pr_url=result.pr_url,
                         total_cost_usd=result.total_cost_usd, hold_cause=REFINEMENT_ENDED,
                         refinement_finding=finding, refinement_cause=cause)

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
                             documents_unfiled=True, hold_cause=CAUSE_ENVIRONMENT)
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
                             pr_url=result.pr_url, note=why)
        pr = "" if pr_closed else self._pr_left_open(result)
        left = (f"The pull request {pr} is left open for a person, and the card waits for them."
                if pr else "Nothing was delivered: the ticket stays open and goes back to the "
                           "backlog.")
        await self._settle(
            params, JobState.SKIPPED,
            f"Skipped from the operator's surface — the factory has stopped working on this and "
            f"the queue is free. {left} What it was skipped from: {why[:400]}",
            open_pr=pr, event_id=self._skip_event())
        return RunResult(ticket_id=result.ticket_id, state=JobState.SKIPPED,
                         pr_url=result.pr_url, note=why,
                         total_cost_usd=result.total_cost_usd)

    async def _settle(self, params: JobParams, state: JobState, note: str, *,
                      open_pr: str = "", event_id: str = "") -> None:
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
                              merged_by=self._merged_by if state == JobState.MERGED else ""),
                start_to_close_timeout=timedelta(minutes=2), retry_policy=_ONCE)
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
                retry_policy=RetryPolicy(maximum_attempts=2),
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
                start_to_close_timeout=timedelta(minutes=20),
                heartbeat_timeout=timedelta(seconds=120),
                retry_policy=_ONCE,  # a flaky gate must not delay the job — degrade instead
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
                             note=f"not verified before the lane: {v.reasons}"[:400])
        if v.verdict == "not_ready":
            # THE CARD IS RETURNED WITH ITS REASON AND THE FLOOR IS FREE (S1): the activity wrote
            # the reason on the card; this ends the run as SKIPPED, like the gather's question,
            # so the next card in the queue starts instead of waiting behind a park.
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"not ready to start: {v.reasons}"[:400])
        if v.verdict == "waits":
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"waits for a card not delivered yet: {v.reasons}"[:400])
        if v.verdict == "undecided":
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"what it waits for is not decided yet: {v.reasons}"[:400])
        if v.verdict == "asked":
            # THE TECH LEAD ASKED BEFORE STARTING (S4): the product role settled the card's
            # questions from the record and the card is back in TO-DO carrying them, or the rest
            # waits on its requester, on the card. Either way the floor is free.
            return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                             note=f"asked before starting: {v.reasons}"[:400])
        if v.verdict == "unclear":
            qs = "; ".join(v.questions)[:300] or v.reasons[:300]
            return RunResult(ticket_id=params.issue, state=JobState.NEEDS_REFINEMENT,
                             note=f"pre-flight: can't size this ticket — {qs}",
                             refinement_cause=refinement.CARD_CONTENT)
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
                        retry_policy=RetryPolicy(maximum_attempts=2),  # idempotent (search-first)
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
                retry_policy=_ONCE,  # a gather that could not run must not delay the job
            )
        except Exception as exc:  # noqa: BLE001 — the gather informs; it never blocks a job
            workflow.logger.warning("#%s: the gather did not run (%s) — the job proceeds without "
                                    "it", params.issue, exc)
            return None
        if g.verdict != "asked":
            return None
        return RunResult(ticket_id=params.issue, state=JobState.SKIPPED,
                         note=f"asked before starting: {g.note}"[:400])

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
        # surface the wait to the panel: auto=False → "waiting for YOUR merge"
        self._merge_wait = {"pr_url": result.pr_url, "auto": bool(result.auto_merge),
                            "note": note}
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
        if not result.auto_merge and workflow.patched("the-requester-hears-it-is-theirs"):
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
            return await self._ci_merge_loop(params, result)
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

    async def _tell_the_requester(self, params: JobParams, result: RunResult) -> None:
        """`tell_the_requester`, best-effort: the job waits on a person whether or not they were
        told, and a telling that failed is the tech-lead round's to make on its next pass."""
        try:
            await workflow.execute_activity(
                tell_the_requester,
                ReadyForYouInput(project=params.project, issue=params.issue,
                                 pr_url=result.pr_url or "",
                                 verdict=dict(self._verdict) if self._verdict else None),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_ONCE,  # never raises; the round is the retry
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
                            merged_by=self._merged_by),
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=_ONCE,  # never raises; a telling is never repeated
            )
        except Exception:  # noqa: BLE001 — never hold the floor on a courtesy
            workflow.logger.warning("#%s: the requester was not told the change went in",
                                    params.issue)

    def _the_release_wait(self, params: JobParams) -> dict:
        """What the last gate publishes about "not yet" (#448 slice 4): whether this run hears
        one, the project's budget and what is left of it — the merge gate's numbers, ONE budget —
        and, with none left, what happens next, said where the floor reads it."""
        left = max(0, params.adjust_passes - self._adjust_passes)
        wait: dict = {"adjust_passes": params.adjust_passes, "adjusts_left": left,
                      "hears": self._hears_not_yet}
        if self._hears_not_yet and not left:
            wait["note"] = release_passes_spent_note(params.adjust_passes)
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
        self._adjust_passes += 1
        await self._coord_say(
            tl_voice.say(tl_voice.NARRATION, "prod.another-change", params.language,
                         issue=params.issue, n=self._adjust_passes, of=params.adjust_passes),
            "pickup")
        workflow.continue_as_new(params.model_copy(update={
            "another_pass": str(asked.get("instruction") or "")[:_ADJUST_CHARS],
            "passes_spent": self._adjust_passes,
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
        # SINGLE-LINE STRICT (ADR-0010): the job runs to a resolution, and the queue advances
        # ONLY on a clean merge. EVERY non-progressing outcome holds the floor here — a rate-limit
        # pause (auto-retries on a backoff, or the operator retries-now/skips), and any impediment
        # (spec, cost, validation, review, e2e, merge conflict, unfixable CI, closed PR, agent
        # auth/token, or a crash) PARKS for the operator to Resume (re-run the fixed ticket) or
        # Skip (free the floor). So a ticket that needs attention never lets the next one start —
        # dependency-safe by construction, without any `depends_on` bookkeeping.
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
                    spent_turns = max(spent_turns, result.spent_turns)
                    if result.pr_url:
                        self._carried = result
                    # HERE, AND NOT INSIDE THE MERGE WATCH. This is the one point every attempt
                    # passes through, so a job that parks, is resumed and reviewed again reports
                    # the LATEST reading rather than the first — and a job that never reaches a
                    # pull request still carries what its gates said.
                    self._remember_verdict(result)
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
                    if result.state == JobState.PR_OPEN and result.pr_url:
                        watched = result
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
                # A crash after the activity's own retries must NOT silently free the floor
                # (single-line): stop any lingering task, then park as an impediment the operator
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
            # workflow and silently free the floor with the ticket abandoned, violating
            # single-line strict (ADR-0010: every non-progressing outcome parks).
            if result.state in _A_PARK and result.state != JobState.PAUSED:
                if self._skipped:  # the operator already gave up inside the merge loop
                    return result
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
                                    spent=int(getattr(parked, "attempts_spent", 0) or 0))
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
                                       if workflow.patched("a-hold-says-its-own-cause") else "")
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
                # RECONCILE THE BOARD (#394): the in-job orchestrator normally sets the tracker to
                # Needs Action as it parks — but a crash/timeout kills the job first, leaving the
                # ticket reading "In progress" while it's actually waiting for a human. Set it from
                # the workflow so the board tells the truth. Idempotent (a clean park already set
                # it). patched(): an in-flight job replaying its pre-fix history must skip this new
                # command to stay deterministic; new runs and their live tail set it.
                author = ""
                #
                # A PARK THE BOX REACHED WAS APPLIED BY THE WORKER ALREADY (#414): its id goes with
                # the reconcile, which the door answers from the card's record. Only the input
                # changes, which replay records rather than compares — no new command.
                if workflow.patched("park-marks-needs-action"):
                    try:
                        author = await workflow.execute_activity(
                            mark_needs_action,
                            HoldSyncInput(project=params.project, issue=params.issue,
                                          state=parked.state.value, note=parked.note or "",
                                          event_id=recorded_park(parked),
                                          # WHY IT DELIVERED NOTHING, AND WHAT IT COST: a cause
                                          # the operators own is told to them and its requester,
                                          # and counted as ESCAPED (ready-before-the-lane §5)
                                          cause=refinement.cause_of(parked),
                                          finding=(parked.refinement_finding.parts()
                                                   if getattr(parked, "refinement_finding", None)
                                                   is not None else None),
                                          cost_usd=parked.total_cost_usd),
                            start_to_close_timeout=timedelta(minutes=1), retry_policy=_ONCE)
                    except Exception:  # noqa: BLE001 — reconciliation must never block the park
                        # The board now LIES: the card still reads "In progress" while the ticket
                        # waits for a person. Worth knowing about; not worth blocking a park.
                        workflow.logger.warning(
                            "could not mark #%s as needing action — its card may still read "
                            "In progress", params.issue)
                if self._given_up:
                    # IT SAYS WHAT IT TRIED, where the first try said it was trying
                    await self._say_who_acts(
                        "service.over", detail=silent.detail if silent else "throttled")
                park_branch = job_branch(params.issue, change=params.change,
                                         prefix=params.branch_prefix)
                # TECH-LEAD DIAGNOSIS (ADR-0015): investigate the impediment against the real repo +
                # ticket and post a humanized HandOff to the ticket AND Slack — so the human gets a
                # diagnosis, not a raw stderr. Best-effort, generous timeout (clone + a read-only
                # agent pass); it NEVER blocks the park. New command → its own patch guard so an
                # in-flight job replaying pre-fix history stays deterministic.
                if workflow.patched("park-techlead-diagnosis"):
                    try:
                        await workflow.execute_activity(
                            diagnose_impediment,
                            HoldSyncInput(project=params.project, issue=params.issue,
                                          state=parked.state.value, note=parked.note or "",
                                          pr_url=parked.pr_url or "",
                                          branch=park_branch,
                                          # THE WHOLE CAUSE, which `note` is the short sentence
                                          # of: only the input changes, so no new command
                                          failure=parked.failure or "",
                                          declared_checks=list(parked.declared_checks),
                                          asks=conflict_question.asked_by(parked.decision)),
                            start_to_close_timeout=timedelta(minutes=10), retry_policy=_ONCE)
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
                if workflow.patched("park-says-needs-action"):
                    who = _who_is_named(parked, author)
                    note = (conflict_question.asked_by(parked.decision)
                            or ci_park.short(parked.note or "needs your input"))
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
                        if workflow.patched("a-hold-says-its-own-cause") else "")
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
                # A park that carries a DecisionRequest HOLDS until answered (owner: decisions are
                # always human — no timeout-default); a plain impediment keeps the deadline+skip.
                deadline = timedelta(days=3650 if parked.decision else
                                     params.impediment_deadline_days)
                act, choice, by_a_person = await self._wait_at_the_park(
                    parked, deadline, "skip", self._hears_merge(parked),
                    self._it_passed_to_the_operators() if self._given_up else None)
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
                            decision = f"DECISION {opt.key} — {opt.label}" + (
                                f" ({opt.consequence})" if opt.consequence else "")
                    if (parked.note or "").startswith("pre-flight:"):
                        pre_pending = True  # the gate itself parked → re-judge the fixed ticket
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
                # it as ON_HOLD here would relabel a gate failure as an impediment.
                return result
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
            await self._flag_review_findings(params, result)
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
            )

        staging = await workflow.execute_activity(
            promote_staging,
            PromoteInput(project=params.project, issue=params.issue,
                         correlation_id=params.correlation_id,
                         **self._promotion_box(
                             params, live=workflow.patched("promotion-box-kind"))),
            start_to_close_timeout=timedelta(minutes=40),  # > the launcher's 30min (R2)
            heartbeat_timeout=timedelta(seconds=120),
            # single-attempt: it posts a non-idempotent "staging verified" comment, so a
            # retry would duplicate it. A transient failure fails visibly (L5).
            retry_policy=_ONCE,
        )
        # WHERE A PERSON LOOKS, carried back from the box that read the client's manifest (#122).
        # Set before every return below, so the query answers for a job parked at the gate AND for
        # one that finished at its last stage.
        if staging.look_stage:
            self._look = {"stage": staging.look_stage, "url": staging.look_at}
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
        # "NOT YET" IS HEARD AT THIS GATE TOO (#448 slice 4). Its requester's "não funcionou"
        # was answered "I'll take this back to the team and come back when it is fixed", and
        # nothing took anything anywhere: the job waited out the window here and held. Asked
        # ONCE, at the gate, so a run that parked here before the code existed replays deaf —
        # and publishes that it is (`release_wait`), so the seam refuses one by name.
        self._hears_not_yet = workflow.patched(_NOT_YET_AT_THE_LAST_GATE)
        self._release_wait = self._the_release_wait(params)
        another: dict | None = None
        try:
            deadline = workflow.now() + timedelta(days=params.approval_deadline_days)
            window = timedelta(days=params.approval_deadline_days)
            while True:
                await workflow.wait_condition(
                    lambda: self._approval is not None or self._not_yet is not None,
                    timeout=window)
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
                        if self._adjust_passes < params.adjust_passes:
                            another = asked
                            break
                    self._release_wait = self._the_release_wait(params)
                window = deadline - workflow.now()
                if window <= timedelta(0):
                    raise TimeoutError("prod approval window elapsed")
        except TimeoutError:
            # The workflow used to COMPLETE here with the card still reading "In review" and
            # nothing said. A release nobody approved is not a release nobody wanted.
            if workflow.patched("promotion-tail-speaks"):
                await self._coord_say(
                    tl_voice.say(tl_voice.NARRATION, "prod.window-elapsed", params.language,
                                 issue=params.issue,
                                 days=params.approval_deadline_days),
                    "needs_action")
            return RunResult(
                ticket_id=params.issue,
                state=JobState.ON_HOLD,
                note="prod approval window elapsed",
            )
        finally:
            self._awaiting_approval = False  # gate is closed; further signals are ignored

        if another is not None:
            await self._another_change(params, another)    # continues as new; never returns
        assert self._approval is not None
        released = await workflow.execute_activity(
            release_prod,
            ReleaseInput(project=params.project, issue=params.issue, **self._approval,
                         correlation_id=params.correlation_id,
                         **self._promotion_box(
                             params, live=workflow.patched("promotion-box-kind"))),
            start_to_close_timeout=timedelta(minutes=40),  # > the launcher's 30min (R2)
            heartbeat_timeout=timedelta(seconds=120),
            # single-attempt: it posts a non-idempotent "prod release approved by @x"
            # comment before the idempotent tag, so a retry would duplicate it (M7).
            retry_policy=_ONCE,
        )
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
