"""Start one JobWorkflow and wait for its result.

    python -m beeverforge.runtime.temporal.starter <project> <issue> [--sandbox container]
    [--promote]

The workflow runs on the worker (start it separately); this just kicks it off,
prints the workflow id (find it in the Temporal UI), and blocks for the outcome.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path

from dotenv import load_dotenv

from beeverforge import former_names, plugins
from beeverforge.adapters.sandbox.registry import AXIS as BOX_AXIS
from beeverforge.adapters.sandbox.registry import BOXES
from beeverforge.contracts.tech_lead import deadline_skips, is_a_session
from beeverforge.factory import resolve_box_image
from beeverforge.namespace import operator_path
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.card_repo import branch_id_of_a_job
from beeverforge.runtime.claims import shared_board
from beeverforge.runtime.temporal import TASK_QUEUE
from beeverforge.runtime.temporal.connection import (
    EngineNotDeclared,
    EngineNotListening,
    connect_at_birth,
)
from beeverforge.runtime.temporal.io import JobParams
from beeverforge.runtime.temporal.job_life import job_ends_by
from beeverforge.runtime.temporal.stamp import image_the_registry_names, stamped_at_the_start
from beeverforge.runtime.temporal.workflow import JobWorkflow

log = logging.getLogger("beeverforge.starter")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("issue")
    ap.add_argument("--sandbox", default="container",
                    choices=plugins.known(BOX_AXIS, BOXES))    # an add-on's box too (#1435)
    ap.add_argument("--promote", action="store_true")
    ap.add_argument("--force", action="store_true",
                    help="start beyond the project's lane, a card unchanged since it last ended "
                         "without delivering, or a card the factory did not verify before the "
                         "lane (each recorded in the log); the floor still holds")
    args = ap.parse_args()

    # #863: only the working directory's own `.env`, never one found by searching upwards from
    # the package (a bare `load_dotenv()`), nor from the working directory (`find_dotenv(usecwd=
    # True)` still walks to the root); then the operator file, which only fills what is unset.
    load_dotenv(Path.cwd() / ".env")
    load_dotenv(operator_path("env"))
    former_names.warn(former_names.carry_over())  # an OpenFactory 0.7 `.env` too (#264)
    # Dialled as the worker is born (#73): the bare `connect()` ended an unreachable engine in a
    # traceback; this waits a bounded time for it to listen, then says so in one sentence. An
    # engine nobody declared is refused at once, and its message is the sentence too.
    from beeverforge.observability import logs

    try:
        client = await connect_at_birth()  # dev-server or Temporal Cloud, per env
    except (EngineNotListening, EngineNotDeclared) as exc:
        raise logs.exiting(log, f"starter: {exc}") from None

    # THE LANE AND THE FLOOR HOLD HERE TOO, asked as the action layer's `start` asks them
    # (`lanes.holds_a_start`): a shell on the host may force the lane, and the log says so; the
    # floor is the deployment's one budget of agent slots, and `--force` does not lift it.
    from beeverforge.contracts.project import stopped_days
    from beeverforge.runtime import kept, lane_places, lanes
    from beeverforge.runtime.temporal import max_concurrent_jobs

    project, everyone = ProjectRegistry().get(args.project), ProjectRegistry().list()
    lane, slots = lanes.lane_of(project), max_concurrent_jobs()
    sized = {**{p.name: lanes.lane_of(p) for p in everyone}, args.project: lane}

    async def counted() -> lane_places.Floor:
        return await lane_places.floor(
            client, 'WorkflowType="JobWorkflow" AND ExecutionStatus="Running"',
            names=[p.name for p in everyone])

    floor, given = await counted(), lane_places.given()
    held, mine = lanes.holds_a_start(floor, args.project, args.issue, sized=sized, slots=slots,
                                     given=given)
    if held == lanes.FLOOR_FULL:
        raise logs.exiting(log, "starter: " + lanes.said_the_floor_is_full(
            args.issue, lane_places.used(floor, sized, slots, given), slots,
            language=getattr(project, "language", None)))
    if held == lanes.LANE_FULL:
        if not args.force:
            raise logs.exiting(log, "starter: " + lanes.said_waits(
                args.project, lane, args.issue, [str(r) for r in mine if r],
                language=getattr(project, "language", None)) + " Pass --force to start it now.")
        log.warning("%s %s #%s started beyond its lane of %d (%d running) — forced from the "
                    "command line", lanes.LANE_FORCED, args.project, args.issue, lane, len(mine))

    # A CARD UNCHANGED SINCE ITS LAST RUN ENDED WITHOUT DELIVERING is not started from here either
    # (`runtime/endings.py`): the shell is told why, and `--force` starts it as it is, recorded
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal.activities import _tracker_for

    history = endings.history_of(project, args.issue)
    if history is not None and endings.streak(history):
        tracker = _tracker_for(project)
        try:
            held = endings.held_for(project, tracker.get_ticket(args.issue), tracker=tracker,
                                    history=history)
        except Exception as exc:  # noqa: BLE001 — a card that cannot be read starts as it would
            log.info("#%s could not be read to ask how it last ended (%s)", args.issue, exc)
            held = None
        if held is not None and not args.force:
            raise logs.exiting(log, "starter: " + endings.said(
                held, language=getattr(project, "language", None)) + " Pass --force to start it "
                "as it is.")
        if held is not None:
            endings.forced(project, args.issue, held, "the command line")

    # …AND IT IS VERIFIED BEFORE IT TAKES THE LANE (ready-before-the-lane), as at every door:
    # `--force` starts a card the door did not verify as it is, recorded
    from beeverforge.runtime import ready

    answer = ready.before_the_lane(project, args.issue, by="the command line")
    if not answer.ok:
        said = answer.said or answer.could_not_run or "it was not verified"
        never = answer.split or bool(answer.circle)
        if never or not args.force:
            raise logs.exiting(log, f"starter: #{args.issue} is not started: {said}" + (
                "" if never else " Pass --force to start it as it is."))
        ready.force(project, args.issue, by="the command line", digest=endings.digest(
            _tracker_for(project).get_ticket(args.issue)))
    # …AND STILL OPEN, asked after the check, which takes its time
    from beeverforge.runtime import authorised

    if why := authorised.not_open(project, args.issue):
        raise logs.exiting(log, "starter: " + why)

    # THE PREFIX OF THE JOB'S BRANCH (#742), refused in a sentence and never in a traceback
    from beeverforge.namespace import BadJobBranchPrefix
    from beeverforge.runtime import job_branch

    try:
        prefix = job_branch.for_a_new_job(project, args.issue)
    except (BadJobBranchPrefix, job_branch.PullRequestUnread) as exc:
        raise logs.exiting(log, "starter: " + str(exc)) from None

    resolve_box_image(project, sandbox=args.sandbox)     # a `box.image` it cannot honour
    wf_id = f"beeverforge-{args.project}-{args.issue}"
    # ITS PLACE, COUNTED AGAIN AND WRITTEN DOWN AS IT STARTS: the checks above can take minutes, and
    # another door may have given the place away meanwhile. `--force` passes the lane, never the
    # floor
    floor = await counted()
    if (why := lane_places.take(
            wf_id, args.project, args.issue,
            allowed=lambda now: lanes.holds_a_start(
                floor, args.project, args.issue, sized=sized, slots=slots, given=now)[0])) and not (
                    args.force and why == lanes.LANE_FULL):
        raise logs.exiting(log, f"starter: #{args.issue} is not started: the place it was to take "
                                f"was given to another card meanwhile ({why}).")
    try:
        handle = await client.start_workflow(
            JobWorkflow.run,
            JobParams(
                project=args.project, issue=args.issue, sandbox=args.sandbox, promote=args.promote,
                image=image_the_registry_names(project),
                **stamped_at_the_start(project, args.sandbox),  # #1435
                adjust_passes=ProjectRegistry().get(args.project).adjust_passes,  # #448
                shared_board=shared_board(ProjectRegistry().get(args.project)),  # #749
                lead_is_a_session=is_a_session(ProjectRegistry().get(args.project)),
                deadline_skips=deadline_skips(project),
                stops_have_codes=True,
                impediment_deadline_days=stopped_days(project),
                branch_id=branch_id_of_a_job(ProjectRegistry().get(args.project), args.issue),
                branch_prefix=prefix,
                **kept.for_the_next_job(args.project, args.issue),
            ),
            id=wf_id,
            task_queue=TASK_QUEUE,
            execution_timeout=job_ends_by(),
        )
    except Exception:
        lane_places.give_back(wf_id)    # nothing began, so the place is not this card's
        raise
    kept.taken_up(args.project, args.issue)
    print(f"started workflow id={wf_id} (run {handle.result_run_id}) — awaiting…", flush=True)
    result = await handle.result()
    print("RESULT:", result.model_dump_json(indent=2), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
