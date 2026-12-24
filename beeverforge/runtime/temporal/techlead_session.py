"""One stop told to a project's tech lead, on the engine (#1294, ADR-0061).

THE ENGINE IS WHAT MAKES A STOP REACH IT. The turn outlives the round that saw the stop, a worker
that dies under it hands it to the next one, and a project has one at a time: the workflow is named
by the project, and one that is already running is not started again (`activities.wake_tech_lead`).

WHAT WAKES IT IS A SCHEDULE OF ITS OWN, never a step of the round that starts cards: a project whose
board does not answer costs that project its look and nobody else a card (`TechLeadWakeWorkflow`).
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

from temporalio import workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    from beeverforge.runtime.temporal.activities import (
        tech_lead_projects,
        techlead_session_turn,
        wake_tech_lead,
    )
    from beeverforge.runtime.temporal.attempts import AGAIN, once
    from beeverforge.runtime.temporal.io import TechLeadStopInput

#: The turn's ceiling, past the wall its own harness runs under (`roles/techlead_session.SECONDS`)
#: AND the longest a tool may be waiting when that wall is reached (`techlead_tools.WAIT_AT_MOST`),
#: and how soon a dead worker is noticed. The harness is given what is left of it (`running.ask`),
#: so a turn that waited for the lock or the ground is shortened, never run again whole.
CEILING = timedelta(minutes=60)
HEARTBEAT = timedelta(seconds=30)

#: Once more when its worker died: the session goes on from where it was, and a write it finished is
#: told to it and not made again (`roles/hands.py`).
RETRY = RetryPolicy(maximum_attempts=2, initial_interval=timedelta(seconds=1))


#: ONE PROJECT'S LOOK, at most: it reads the engine's job list and the board, and no model. A look
#: that hangs ends here, and the round goes on without it.
LOOK_LIMIT = timedelta(minutes=2)

#: How many projects are looked at at once.
LOOKS_AT_ONCE = 4

def workflow_id(project: str) -> str:
    """One per project: its tech lead is told of one stop at a time."""
    return f"techlead-session-{project}"


@workflow.defn
class TechLeadSessionWorkflow:
    """A stop, told to the tech lead's session; ends when the session has done what it could."""

    @workflow.run
    async def run(self, inp: TechLeadStopInput) -> str:
        return await workflow.execute_activity(
            techlead_session_turn, inp, start_to_close_timeout=CEILING,
            heartbeat_timeout=HEARTBEAT, retry_policy=RETRY)


@workflow.defn
class TechLeadWakeWorkflow:
    """The look at every project whose tech lead is a session, on a schedule of its own.

    ONE ACTIVITY PER PROJECT under its own limit, and no limit on the round: the poller's tick used
    to hold this look, and one tracker that did not answer ended the tick before any card started,
    every round, for as long as it was slow. Here that project loses its look and the others are
    looked at; the schedule skips a tick that would overlap a round still running."""

    @workflow.run
    async def run(self) -> list[str]:
        names = await workflow.execute_activity(
            tech_lead_projects, start_to_close_timeout=timedelta(minutes=1), retry_policy=AGAIN)
        gate = asyncio.Semaphore(LOOKS_AT_ONCE)

        async def _one(name: str) -> str:
            async with gate:
                try:
                    return await workflow.execute_activity(
                        wake_tech_lead, name, start_to_close_timeout=LOOK_LIMIT,
                        retry_policy=once(wake_tech_lead))
                except ActivityError as exc:
                    workflow.logger.warning("the tech lead of %s was not looked at (%s)", name,
                                            getattr(exc, "cause", None) or exc)
                    return ""

        return list(await asyncio.gather(*(_one(name) for name in names)))
