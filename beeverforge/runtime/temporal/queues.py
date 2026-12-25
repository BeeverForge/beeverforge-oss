"""WHICH QUEUE AN ACTIVITY WAITS ON (#1297). One queue with one limit made an answer to a person
wait behind builds and rounds. The long activities of each kind go to a queue of their own, taken by
their own worker; a short one (a check, a read, a notice) stays where its workflow is.

ONE TABLE, APPLIED BY THE WORKER, so no workflow's call says a queue. IT NEEDS NO
`workflow.patched`: a replay matches an activity by its type and id, never by its queue, and an
activity already scheduled stays on the queue it was scheduled on, which is still polled.
"""

from __future__ import annotations

from temporalio import workflow
from temporalio.worker import (
    Interceptor,
    StartActivityInput,
    WorkflowInboundInterceptor,
    WorkflowInterceptorClassInput,
    WorkflowOutboundInterceptor,
)

from beeverforge.runtime.temporal import (
    BUILDS_QUEUE,
    CONVERSATIONS_QUEUE,
    ROUNDS_QUEUE,
    TASK_QUEUE,
)

#: activity name -> its queue; one not named stays on its workflow's
QUEUE_OF: dict[str, str] = {
    # work on a card or a repository that takes minutes to hours
    **dict.fromkeys((
        "run_job", "repair_ci", "adjust_pr", "review_pr", "settle_conflict", "go_on_after_main",
        "gather_context", "product_role_break_down", "techlead_writes_cards",
        "product_role_baseline", "prove_box", "onboard_product", "preview_materialise",
        "preview_up"), BUILDS_QUEUE),
    # a person is waiting for the answer
    **dict.fromkeys((
        "conversation_turn", "conversation_fast", "conversation_report",
        "conversation_overheard", "techlead_ask", "product_role_ask", "product_role_say",
        "product_role_answer", "product_role_card", "product_role_queue",
        "product_role_needs_action", "work_out_card_comment"), CONVERSATIONS_QUEUE),
    # what a schedule starts, and nobody waits for
    **dict.fromkeys((
        "card_question_sweep", "product_sweep", "techlead_watch", "wake_tech_lead",
        "techlead_session_turn", "ready_to_start", "refresh_knowledge",
        "refresh_product_knowledge", "ingest_documents", "distil_conversations",
        "remember_conversations", "publish_work_history", "purge_expired_records",
        "back_up_product_state", "reap_previews"), ROUNDS_QUEUE),
}

KIND_QUEUES = (BUILDS_QUEUE, CONVERSATIONS_QUEUE, ROUNDS_QUEUE)


class ByKind(Interceptor):
    """Sends each activity of `QUEUE_OF` to its queue."""

    def workflow_interceptor_class(
        self, input: WorkflowInterceptorClassInput
    ) -> type[WorkflowInboundInterceptor]:
        return _Inbound


class _Inbound(WorkflowInboundInterceptor):
    def init(self, outbound: WorkflowOutboundInterceptor) -> None:
        super().init(_Outbound(outbound))


class _Outbound(WorkflowOutboundInterceptor):
    def start_activity(self, input: StartActivityInput) -> workflow.ActivityHandle:
        # ONLY FROM THIS DEPLOYMENT'S OWN QUEUE: a workflow on 0.7's queue keeps its activities
        # there, and one on a queue of its own (a test's) is served by one worker
        if input.task_queue is None and workflow.info().task_queue == TASK_QUEUE:
            input.task_queue = QUEUE_OF.get(input.activity)
        return super().start_activity(input)
