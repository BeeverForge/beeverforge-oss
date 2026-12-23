"""THE DOOR OF A HAND-OVER TO THE TECH LEAD: started in the background, durable, once (ADR-0061).

A fault, a small change or a card to correct is the Tech Lead's to write, and it takes minutes: the
reply comes back at once, and the conversation is told when it ends (`techlead_writes_cards`). The
same hand-over asked again (a retry of the same message) is the one that runs, never a second."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

#: A hand-over was started, or one of the same order is running already.
STARTED, RUNNING = "started", "running"


def order_id() -> str:
    """What names a hand-over: random, one for each call of the tool, never made from the words,
    the card or the requirement: two faults on one card are two."""
    import secrets

    return secrets.token_hex(8)


async def start(project, order: dict, *, client=None) -> str:
    """Start the hand-over on the worker: `STARTED`, or `RUNNING` when the engine refused a second
    start of it. RAISES when the engine cannot be reached; the caller says that nothing was
    handed over."""
    from beeverforge.product.door import _engine

    try:
        from temporalio.exceptions import WorkflowAlreadyStartedError

        from beeverforge.runtime.temporal import TASK_QUEUE
        from beeverforge.runtime.temporal.io import TechLeadCardsInput, techlead_cards_workflow_id
    except ImportError as exc:
        from beeverforge.runtime.host import why_the_engine_cannot_be_read

        raise RuntimeError(why_the_engine_cannot_be_read(exc)) from exc
    name = getattr(project, "name", "") or str(project)
    client = client or await _engine()
    try:
        await client.start_workflow(
            "TechLeadCardsWorkflow",
            TechLeadCardsInput(project=name, order=order, conversation=str(order.get("asked_in")
                                                                           or ""),
                               room=str(order.get("channel") or ""),
                               requester=str(order.get("by") or ""),
                               actor=str(order.get("actor") or ""),
                               language=str(order.get("language") or "")),
            id=techlead_cards_workflow_id(name, str(order["id"])), task_queue=TASK_QUEUE)
    except WorkflowAlreadyStartedError:
        log.info("BEEVERFORGE_TECHLEAD_CARDS_RUNNING project=%s order=%s", name, order["id"])
        return RUNNING
    return STARTED


def start_now(project, order: dict, **kwargs) -> str:
    """`start`, for the tools, which are not async."""
    from beeverforge.product.door import _run

    return _run(start(project, order, **kwargs))


def running_now(project, order: str) -> bool:
    """Whether the engine is at work on this hand-over. RAISES when the engine cannot be asked."""
    from beeverforge.product.door import _run

    return bool(_run(running(project, order)))


async def running(project, order: str, *, client=None) -> bool:
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.service import RPCError, RPCStatusCode

    from beeverforge.product.door import _engine
    from beeverforge.runtime.temporal.io import techlead_cards_workflow_id

    name = getattr(project, "name", "") or str(project)
    client = client or await _engine()
    try:
        described = await client.get_workflow_handle(
            techlead_cards_workflow_id(name, order)).describe()
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return False
        raise
    return described.status == WorkflowExecutionStatus.RUNNING
