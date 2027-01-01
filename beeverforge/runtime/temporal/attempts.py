"""HOW MANY TIMES AN ACTIVITY IS TRIED (#1297). A worker that goes away ends a single attempt and
the work with it, so a single attempt is a decision with a reason: `MUST_NOT_RUN_TWICE`, the one
table, and `once` is the only way a workflow gets such a policy. Everything else is safe to run
again and says so with retries.

A retry's command is the same command: changing a policy changes nothing a history replays.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta

from temporalio.common import RetryPolicy

#: Safe to run again: it only reads, or a second run is answered by what the first one recorded
#: (the card's door knows an event it has decided), or ends in the same place.
#: A worker that does not know the activity will not know it on the next try either.
AGAIN = RetryPolicy(maximum_attempts=3, initial_interval=timedelta(seconds=1),
                    non_retryable_error_types=["NotFoundError"])

_AGENT = ("in a box that runs on the worker a second run pays the builder again, and may write "
          "beside a first one still at work; a box that can be taken up again is retried instead")
_POSTS = "it says something to people, and a second run says it twice"
_ROUND = "the next round does it; a run repeated beside a slow one does the same work twice"
_SPENDS = "it pays a model for the whole answer, and a second run pays again and may answer twice"
_WRITES_CARDS = "it writes cards and tells the person; a second run can file or tell them twice"
_PUBLISHES = "it writes what models derived, and a second run beside a slow one races it"

#: activity name -> why it must not run twice
MUST_NOT_RUN_TWICE: dict[str, str] = {
    # agent passes
    "run_job": _AGENT,
    "repair_ci": _AGENT,
    "adjust_pr": _AGENT,
    "review_pr": _AGENT,
    "settle_conflict": _AGENT,
    "go_on_after_main": _AGENT,
    # model answers and what they write
    "techlead_ask": _SPENDS,
    "product_role_answer": "it carries out what a person said yes to; the yes is spent once",
    "product_role_break_down": _WRITES_CARDS,
    "techlead_writes_cards": _WRITES_CARDS,
    "product_role_card": _WRITES_CARDS,
    "product_role_baseline": _WRITES_CARDS,
    "coordinator_advise": _POSTS,
    "diagnose_impediment": _POSTS,
    "work_out_card_comment": "the answer can act on the card, and a second try can act twice",
    "gather_context": "it asks the card's question and parks the card; a second run asks again",
    "end_for_refinement": "it asks the product owner, who could be asked twice",
    "wake_tech_lead": "it opens a paid turn of the session; the next round looks again",
    # words to people
    "promote_staging": "it comments that staging was verified, and a second run says it twice",
    "release_prod": "it comments the release's approval before it tags, and would say it twice",
    "notify_coordinator": "a second signal hands the coordinator the same decision twice",
    "notify_coordinator_say": _POSTS,
    "say_who_acts": _POSTS,
    "say_the_re_review": _POSTS,
    "tell_a_stop_ends": _POSTS,
    "tell_the_requester": "the forge's reviewers are asked at each run, and may be told twice",
    "tell_the_operators_the_map_is_behind": _POSTS,
    "tell_the_operators_the_memory_is_behind": _POSTS,
    "card_question_sweep": _POSTS,
    "product_sweep": _POSTS,
    "techlead_watch": "the rounds resume stops and post; the next round looks again",
    # acts on the forge, the board, the machine
    "look_at_authorised_merge": "it merges; the next look is the retry, and the last has its own",
    "rerun_declared_check": "each run orders the pipeline again",
    "ask_for_card_tests": "each run dispatches the pipeline again",
    "keep_what_a_skip_leaves": "it pushes the documents to a branch; a second push is not proven",
    "ready_to_start": "it checks cards with a model and writes on them; the next scan asks again",
    "read_card_comments": "it starts an answer for each comment; the next look reads again",
    "record_job_metrics": "a second run writes the cost rows again, and the spend counts twice",
    "preview_materialise": "it rebuilds the preview's trees under a first run still using them",
    "preview_plan": "a refusal removes the work directory; the card's start is asked again instead",
    "preview_up": "it starts containers; two starts of one preview race each other",
    "reap_previews": "the next tick does it; two at once tear down the same preview",
    "onboard_product": "it can backfill with paid agent passes and opens pull requests",
    "prove_box": "it runs the client's whole suite, for as long as that takes",
    # periodic work
    "refresh_knowledge": _PUBLISHES,
    "refresh_product_knowledge": _PUBLISHES,
    "ingest_documents": _ROUND,
    "distil_conversations": _ROUND,
    "remember_conversations": _ROUND,
    "publish_work_history": "it reads within the tracker's budget, which a second run spends again",
}


#: The periodic ones: a run a restart cuts is done by the next round.
NEXT_ROUND_DOES_IT = frozenset({
    "card_question_sweep", "product_sweep", "techlead_watch", "read_card_comments",
    "ingest_documents", "distil_conversations", "remember_conversations",
    "publish_work_history", "reap_previews", "ready_to_start", "wake_tech_lead"})


#: The ones their own workflow runs again when the worker went away: whether that is safe, and why.
#: A breakdown is another one, and has a list of its own.
ITS_WORKFLOW_RUNS_IT_AGAIN: dict[str, tuple[bool, str]] = {
    "techlead_writes_cards": (True, "and it finds what it wrote"),
    "look_at_authorised_merge": (True, "and a change that went in is found merged"),
    "work_out_card_comment": (False, "unless this was its last try, and what the comment "
                                     "ordered may be done twice"),
}


def after_a_restart(activity: str, attempt: int, maximum: int) -> tuple[bool, str]:
    """Whether a restart under this try of `activity` is safe, and why — `maximum` being the tries
    it was scheduled with, 0 for no bound."""
    if maximum == 0 or attempt < maximum:
        return True, "it is run again on the new worker"
    # ONLY THE LAST LOOK IS GIVEN RETRIES, and its workflow's loop ends after it
    if activity == "look_at_authorised_merge" and maximum > 1:
        return False, "this is the last try of the last look, and nothing looks again"
    if activity in ITS_WORKFLOW_RUNS_IT_AGAIN:
        safe, what = ITS_WORKFLOW_RUNS_IT_AGAIN[activity]
        return safe, f"its workflow runs it again on the new worker, {what}"
    if activity in NEXT_ROUND_DOES_IT:
        return True, "this round is cut, and the next one does it"
    why = MUST_NOT_RUN_TWICE.get(activity)
    return False, f"this is its only try: {why}" if maximum == 1 and why else "this is its last try"


def once(activity: str | Callable) -> RetryPolicy:
    """The single attempt of `activity` — refused for one with no reason in the table."""
    name = activity if isinstance(activity, str) else activity.__name__
    if name not in MUST_NOT_RUN_TWICE:
        raise KeyError(f"{name}: a single attempt needs its reason in MUST_NOT_RUN_TWICE")
    return RetryPolicy(maximum_attempts=1)
