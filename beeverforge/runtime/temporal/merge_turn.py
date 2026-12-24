"""One repository's merges go one at a time, where its project runs more than one card (ADR-0064).

WHAT IT STOPS (#1324). A change is merged on the base it was validated on (ADR-0003). With two
lanes, the second job could merge between the first one's rebase and its merge, and the first then
landed on a base no gate had run on. So the rebase, the validation that follows it and the merge are
done by one job of the repository at a time, in the order they were ready.

THE LINE IS A WORKFLOW, `beeverforge-merge-turn-<repository>`, started by the first job that asks
and over when nobody waits. The first in the line is told it has the turn. It leaves when its change
merged, or before it waits for a person. A job that was stopped halfway says nothing, so the line
looks at its first job every `_LOOKS_EVERY` and goes on when that run is over.

A JOB THAT CANNOT ASK DOES NOT MERGE: it says why and what to do, and waits for a person
(`JobWorkflow._waits_for_its_turn`).
"""

from __future__ import annotations

import contextlib
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError, FailureError

with workflow.unsafe.imports_passed_through():
    from pydantic import BaseModel

    from beeverforge.runtime.temporal.io import MergeCheckInput

#: How often the line looks at whether the job that has the turn still runs.
_LOOKS_EVERY = timedelta(minutes=10)
#: How long one job keeps the turn while others wait. Its merge may hang on a check that never
#: reports; it is then asked to let the next one pass and to come back at the end of the line.
_LONGEST = timedelta(hours=2)


class Turn(BaseModel):
    """One job's place in the line. `number` tells a job's asks apart: a turn given to the last one
    is not taken for the present one's."""

    workflow_id: str
    run_id: str
    card: str
    number: int


class TurnInput(BaseModel):
    project: str
    issue: str
    turn: Turn


@activity.defn
async def ask_for_the_merge_turn(inp: TurnInput) -> str:
    """Put a job in its repository's line, and the line's workflow id. Asked again, it keeps its
    place. Raises when the engine refuses or the project cannot be read: no merge on a guess."""
    import asyncio

    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.card_repo import _ref_repo
    from beeverforge.runtime.temporal import TASK_QUEUE
    from beeverforge.runtime.temporal.activities import engine_client

    project = await asyncio.to_thread(ProjectRegistry().get, inp.project)
    repo, _ = _ref_repo(project, inp.issue)
    line = f"beeverforge-merge-turn-{(repo or inp.project).lower()}"
    await engine_client().start_workflow(
        "MergeTurnWorkflow", id=line, task_queue=TASK_QUEUE, args=[[]],
        start_signal="ask", start_signal_args=[inp.turn])
    return line


@activity.defn
async def the_job_still_runs(turn: Turn) -> bool:
    """Whether the run that has the turn is still running. Raises when the engine does not say."""
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.service import RPCError, RPCStatusCode

    from beeverforge.runtime.temporal.activities import engine_client

    handle = engine_client().get_workflow_handle(turn.workflow_id, run_id=turn.run_id)
    try:
        return (await handle.describe()).status == WorkflowExecutionStatus.RUNNING
    except RPCError as exc:
        if exc.status == RPCStatusCode.NOT_FOUND:
            return False
        raise


@activity.defn
async def withdraw_the_merge(inp: MergeCheckInput) -> None:
    """Withdraw a pull request's automatic merge, before its job lets the next one merge."""
    import asyncio

    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import _forge_for

    forge = _forge_for(await asyncio.to_thread(ProjectRegistry().get, inp.project))
    await asyncio.to_thread(lambda: forge.disable_auto_merge(pr=inp.pr_url))


MERGE_TURN_ACTIVITIES = [ask_for_the_merge_turn, the_job_still_runs, withdraw_the_merge]


_THREE = RetryPolicy(maximum_attempts=3)


@workflow.defn
class MergeTurnWorkflow:
    """One repository's line of jobs that are ready to merge; the first one has the turn."""

    def __init__(self) -> None:
        self._line: list[Turn] = []
        self._asked_again = False

    @workflow.signal
    def ask(self, turn: Turn) -> None:
        if turn not in self._line:
            self._line.append(turn)
        elif turn == self._line[0]:
            self._asked_again = True    # it has not heard that the turn is its own

    @workflow.signal
    def leave(self, turn: Turn) -> None:
        if turn in self._line:
            self._line.remove(turn)

    @workflow.query
    def line(self) -> list[str]:
        """The cards in the line, the one that has the turn first."""
        return [turn.card for turn in self._line]

    @workflow.run
    async def run(self, line: list[Turn]) -> None:
        self._line = [*line, *(t for t in self._line if t not in line)]
        with contextlib.suppress(TimeoutError):
            await workflow.wait_condition(lambda: bool(self._line), timeout=timedelta(minutes=1))
        while self._line:
            first = self._line[0]
            if await self._said(first, "merge_turn"):
                await self._until_it_leaves(first)
            else:
                self.leave(first)
            if workflow.info().is_continue_as_new_suggested():
                workflow.continue_as_new([self._line])

    async def _until_it_leaves(self, first: Turn) -> None:
        since = workflow.now()
        while self._line and self._line[0] == first:
            self._asked_again = False
            try:
                await workflow.wait_condition(
                    lambda: not self._line or self._line[0] != first or self._asked_again,
                    timeout=_LOOKS_EVERY)
            except TimeoutError:
                if not await self._runs(first):
                    self.leave(first)
                elif len(self._line) > 1 and workflow.now() - since >= _LONGEST:
                    await self._said(first, "merge_turn_wanted")
                if workflow.info().is_continue_as_new_suggested():
                    return
            if self._asked_again:
                await self._said(first, "merge_turn")

    async def _said(self, turn: Turn, signal: str) -> bool:
        """Tell a job, and whether it was there to be told: a run that is over takes no signal."""
        try:
            await workflow.get_external_workflow_handle(
                turn.workflow_id, run_id=turn.run_id).signal(signal, turn.number)
            return True
        except FailureError:
            workflow.logger.info("#%s is over and leaves the line to merge", turn.card)
            return False

    async def _runs(self, turn: Turn) -> bool:
        """Whether the job with the turn still runs. NOT KNOWN IS YES: passing the turn on while its
        merge may land is what the line exists to prevent, and the next look asks again."""
        try:
            return await workflow.execute_activity(
                the_job_still_runs, turn, start_to_close_timeout=timedelta(minutes=1),
                retry_policy=_THREE)
        except ActivityError:
            workflow.logger.warning("whether the job of #%s still runs could not be read — it "
                                    "keeps the turn to merge until the next look", turn.card)
            return True
