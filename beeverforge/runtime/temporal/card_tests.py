"""The project's pipeline, run on the current version after a person's yes, for the evidence of a
card's tests (`runtime/test_evidence.py`).

THE YES IS THE CALLER'S (`start`): this starts one run, watches it, and says what it came to — on
the card, and in the conversation it was asked in — in the same words the evidence is given in when
nobody had to run anything. One run at a time per card, held by the workflow's id.

THE RUN IS ASKED FOR ONCE. Asking is not idempotent, so it is never retried: one that failed is
said as "nothing ran". The run watched is the first of that pipeline the forge lists that was not
there before the request.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from beeverforge.runtime.temporal.attempts import AGAIN, once
    from beeverforge.runtime.temporal.io import CardTestsRun, CardTestsTold

_THREE = RetryPolicy(maximum_attempts=3)
#: How often the run is looked at, and how long it is watched for.
EVERY = timedelta(minutes=1)
WATCHED = timedelta(minutes=90)


def workflow_id(project: str, card: str) -> str:
    return f"card-tests-{project}-{card}"


async def start(client, inp: CardTestsRun) -> bool:
    """Whether a run was started: False when one for this card is already going."""
    from temporalio.exceptions import WorkflowAlreadyStartedError

    from beeverforge.runtime.temporal import TASK_QUEUE

    try:
        await client.start_workflow(
            "CardTestsWorkflow", inp, id=workflow_id(inp.project, inp.card),
            task_queue=TASK_QUEUE, execution_timeout=WATCHED + timedelta(minutes=30))
    except WorkflowAlreadyStartedError:
        return False
    return True


@activity.defn
async def ask_for_card_tests(inp: CardTestsRun) -> str:
    """Ask the forge for the run. Returns the id of the run there was before it (`""` for none).
    RAISES when the run that was there could not be read — the one asked for could then not be told
    from it — and nothing is asked."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import test_evidence

    def ask() -> str:
        forge, _manifest = test_evidence._the_forge(ProjectRegistry().get(inp.project), inp.card)
        before = forge.latest_run(workflow=inp.pipeline)
        forge.dispatch_workflow(workflow=inp.pipeline, ref=inp.branch)
        return str((before or {}).get("id") or "")

    return await asyncio.to_thread(ask)


@activity.defn
async def look_at_card_tests(inp: CardTestsTold) -> str:
    """The id of the run asked for, once it has ended; `""` while it has not, or is not listed."""
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import test_evidence

    def look() -> str:
        forge, _manifest = test_evidence._the_forge(ProjectRegistry().get(inp.project), inp.card)
        run = forge.latest_run(workflow=inp.pipeline) or {}
        new = str(run.get("id") or "")
        done = str(run.get("status") or "").lower() == "completed"
        return new if new and new != inp.before and done else ""

    return await asyncio.to_thread(look)


@activity.defn
async def tell_card_tests(inp: CardTestsTold) -> str:
    """What it came to — the evidence of the run `inp.run`, or why there is none — on the card and
    in the conversation that asked."""
    return await asyncio.to_thread(_tell, inp)


def _tell(inp: CardTestsTold) -> str:
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import test_evidence as evidence
    from beeverforge.techlead.comments import note
    from beeverforge.techlead.conversation import tracker_for

    project = ProjectRegistry().get(inp.project)
    tracker = tracker_for(project)
    words = dict(card=_label(inp.card), pipeline=inp.pipeline)
    if inp.run:
        text = "\n\n".join((
            evidence.say("ended", inp.language, by=inp.display or inp.by or "?", **words),
            evidence.of_one_run(project, inp.card, inp.run, tracker=tracker,
                                language=inp.language)))
    elif inp.asked:
        text = evidence.say("never_ended", inp.language,
                            minutes=int(WATCHED.total_seconds() // 60), **words)
    else:
        text = evidence.say("not_started", inp.language, **words)
    try:
        tracker.comment(inp.card, note(text))
    except Exception as exc:  # noqa: BLE001 — the conversation still hears it
        activity.logger.warning("BEEVERFORGE_TEST_EVIDENCE_UNTOLD project=%s card=%s the card (%s)",
                                inp.project, inp.card, str(exc)[:160])
    if inp.conversation:
        from beeverforge.product import door

        once = inp.run or activity.info().workflow_run_id
        door.announce_now(project, id=f"card-tests:{inp.card}:{once}",
                          conversation=inp.conversation, text=text)
    else:
        from beeverforge.memory import messages

        messages.say(inp.project, text, channel=inp.project)
    return text


def _label(card: str) -> str:
    from beeverforge.contracts.refs import ref_label

    return ref_label(card)


CARD_TEST_ACTIVITIES = [ask_for_card_tests, look_at_card_tests, tell_card_tests]


@workflow.defn
class CardTestsWorkflow:
    """One run of the project's pipeline for one card's tests, from the yes to what it came to."""

    @workflow.run
    async def run(self, inp: CardTestsRun) -> str:
        told = CardTestsTold(**inp.model_dump())
        try:
            told.before = await workflow.execute_activity(
                ask_for_card_tests, inp, start_to_close_timeout=timedelta(minutes=2),
                retry_policy=once(ask_for_card_tests))
            told.asked = True
        except ActivityError:
            workflow.logger.warning("the pipeline %s could not be asked to run for %s#%s",
                                    inp.pipeline, inp.project, inp.card)
        until = workflow.now() + WATCHED
        while told.asked and not told.run and workflow.now() < until:
            await workflow.sleep(EVERY)
            try:
                told.run = await workflow.execute_activity(
                    look_at_card_tests, told, start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=AGAIN)
            except ActivityError:
                continue      # a look that failed is looked again in a minute
        return await workflow.execute_activity(
            tell_card_tests, told, start_to_close_timeout=timedelta(minutes=3),
            retry_policy=_THREE)
