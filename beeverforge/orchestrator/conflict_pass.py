"""The merge step's pass on a conflict, for a pull request that is already open (#1303).

A pull request can conflict hours after its job opened it: another card merges first, and the forge
reports it `dirty`. The merge watch parked it for a person, who was asked to rebase it. It now asks
for what the merge step does in the same place (`JobRunner._onto_the_current_base`): the branch on
the latest base, one builder pass on what conflicts, every gate, and a new review.

WHAT IS DIFFERENT IS ONLY WHAT AN OPEN PULL REQUEST ADDS: the branch comes from the forge, the
first decision's inputs travel with the call (`RunResult.decision_inputs`), an armed merge is
withdrawn before anything is pushed under it, and where a person merges the person still does.

IT IS ALSO THE MERGE OF A CHANGE WHOSE TURN IT IS (#1324, `runtime/temporal/merge_turn.py`): with
more than one lane the run leaves the rebase, the gates and the merge to the job's turn.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from beeverforge.adapters.sandbox.base import (
    AgentStillRunning,
    BranchHeldElsewhere,
    DaemonTimedOut,
)
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts import stop as stops
from beeverforge.contracts.handover import in_the_file
from beeverforge.orchestrator.errors import SetupFailed
from beeverforge.techlead.classify import TREE

if TYPE_CHECKING:
    from beeverforge.orchestrator.machine import JobRunner

log = logging.getLogger("beeverforge.orchestrator")

#: How many times one turn puts the change on a base that moved again under it.
_BASES = 3

#: How the job ends when a person merged or closed its pull request before the pass got to it.
_THE_PULL_REQUEST_IS_OVER = (JobState.MERGED, JobState.DONE, JobState.SKIPPED)


def on_an_open_pull_request(job: JobRunner, ticket_ref: str, pr_url: str, *, auto: bool,
                            decided_from: dict | None, may_start_over: bool,
                            in_turn: bool = False, unread: bool = False) -> RunResult:
    """Put the pull request's branch on the latest base, with the passes the merge step gives.

    `auto` is whether the machine merges this pull request; the merge is then asked for again on
    what was read (`decided_from`, the first decision's inputs, with this head's in their place).
    Where a person merges, the new reading goes to them. `in_turn` is a change whose turn to merge
    it is: it merges though the base had not moved, and never on one that moved since its gates ran.
    `unread` is a branch a pass that never came back may have pushed to: it is read first.

    `code_changed` on what comes back says whether a new head was pushed. A hold carries
    `merge_refused`, so a resume goes back to the watch and not through the card's build: the pull
    request is already open, whether or not this pass pushed to it."""
    job._may_start_over = may_start_over
    job._names_tests, job._handed = _named(decided_from)
    job._no_mend_yet()
    job._agent_runs, job._cost_on_the_pr = [], 0.0  # this call's spend and nothing else (#310)
    job._conflicts = []
    ticket = job.tracker.get_ticket(ticket_ref)
    owner = job._owner_of(ticket_ref)
    base = ticket.base_branch or job.manifest.base_branch
    branch = job._job_branch(ticket)

    def as_it_was(note: str, stop: stops.Stop, **more) -> RunResult:
        return job._hold(ticket, owner, note, JobState.ON_HOLD, branch=branch, pr_url=pr_url,
                         merge_refused=True, code_changed=False, stop=stop, **more)

    job._set_state(ticket, JobState.VALIDATING if in_turn else JobState.REPAIRING)
    job._lend_the_product(ticket, at=job._lent_to_the_run(ticket))
    try:
        ws = job.sandbox.prepare(
            repo_path=job.repo_path, base_branch=base, branch=branch, checkout_existing=True,
            remote_url=job.forge.push_remote())  # the branch lives on the forge, not in the cache
    except (BranchHeldElsewhere, DaemonTimedOut) as exc:
        job._give_back_the_product()
        if isinstance(exc, BranchHeldElsewhere):
            stop = stops.of(stops.BRANCH_HELD, branch=branch, file=exc.path)
            return as_it_was(str(exc), stop, hold_cause=TREE)
        return as_it_was(str(exc), stops.of(stops.BOX_HOST_SILENT, value=exc.name))
    except BaseException:
        job._give_back_the_product()
        raise
    pushed = False
    try:
        job._the_box_opens_the_product(ticket, ws)
        try:
            job._run_setup(ticket, ws)
        except SetupFailed as exc:
            return as_it_was(str(exc), job._stop_of_the_setup("", exc, mended=False))
        result, read = _the_first_decision(job, ticket, ws, base, decided_from)
        result.branch, result.pr_url = branch, pr_url
        result.auto_merge = auto = auto and read
        moved = True
        for _ in range(_BASES if in_turn else 1):
            held = job._onto_the_current_base(ticket, ws, pr_url, base, branch, result, owner,
                                              watched=True, unread=unread)
            moved, unread = job._published_onto_the_base, False
            pushed = pushed or moved
            if held is not None or not moved:
                break       # …else it is read once more: a merge may have landed meanwhile
        if held is None and in_turn and moved:
            held = job._hold(
                ticket, owner, f"{base} moved {_BASES} times while PR {pr_url} was being checked "
                "on it, so it was not merged: resume it when fewer changes are merged by hand.",
                JobState.ON_HOLD, branch=branch, pr_url=pr_url,
                stop=stops.of(stops.REBASE_FAILED, base=base, tried={"update": _BASES}))
        if held is None and auto and (pushed or in_turn):
            held = job._merge_it(ticket, ws, pr_url, base, branch, result, owner)
        if held is not None and held.state in _THE_PULL_REQUEST_IS_OVER:
            # NO MERGE WAS REFUSED, and nothing is written on a pull request that is over. What was
            # pushed is left unsaid, which the watch answers by reading the pull request again: it
            # ends the job there, with what follows a merge, where "nothing was pushed" would have
            # it ask a person about a conflict that no longer matters
            return held.model_copy(update={"code_changed": None, "merge_refused": False})
        if held is not None:
            job._republish_review(pr_url)  # its `Cost:` line counts what this pass spent
            return held.model_copy(update={"code_changed": pushed, "merge_refused": True})
        if not (auto and (pushed or in_turn)):
            job._set_state(ticket, JobState.PR_OPEN, needs_person=not auto)
            result.state = JobState.PR_OPEN
        result.code_changed = pushed
        return job._charged(result)
    except AgentStillRunning as exc:  # a pass's, which pushes nothing until it is over (#455)
        return job._beside_a_running_agent(ticket, owner, ws, branch, exc, pr_url=pr_url,
                                           merge_refused=True, code_changed=pushed)
    finally:
        job._clean_up_the_box(ticket, ws)
        job._give_back_the_product()
        job._drop_published_bundle()


def _named(decided_from: dict | None):
    from beeverforge.orchestrator.machine import _named_by

    return _named_by((decided_from or {}).get("named_tests"))


def _the_first_decision(job: JobRunner, ticket, ws, base: str,
                        decided_from: dict | None) -> tuple[RunResult, bool]:
    """What the first merge decision read, as the result this pass writes its own reading over, and
    whether it could be read: a machine merges on nothing less. On the runner it leaves what a
    run's start leaves there: the card, its criteria, its document, the project's class, the tests.

    THE CENSUS IS TAKEN OF THE BRANCH AS IT IS, since the commit the card started from is not
    checked out: its tests in the files the card touched are the card's, and must still be there
    after the pass; the others are the base's, and may not fall in number."""
    from pydantic import ValidationError

    from beeverforge.policy.profiles import ProfileError, resolve_profile
    from beeverforge.product.readiness import docs_folders, document_in_the_repository

    job._proof_card, job._named = ticket, None
    job._criteria = list(ticket.acceptance_criteria)
    job._document = document_in_the_repository(ticket, docs_folders(job.manifest))
    read = bool(decided_from)
    try:
        job._profile = resolve_profile(job.manifest.profile, project_dir=job.repo_path)
        result = RunResult.model_validate(
            {**(decided_from or {}), "ticket_id": ticket.id, "state": JobState.PR_OPEN})
    except (ValidationError, ProfileError) as exc:
        log.warning("BEEVERFORGE_MERGE_NOT_DECIDED_AGAIN — the conflict pass leaves the merge to a "
                    "person (%s)", str(exc)[:200])
        job._profile, read = None, False
        result = RunResult(ticket_id=ticket.id, state=JobState.PR_OPEN)
    result.environments = list(job.manifest.environments)
    result.post_merge_deploy = job.manifest.post_merge_deploy
    job._inventory = job._census_before = job._take_census(ws)
    if job._inventory:
        mine = job._pr_paths_or_none(ws, base) or set()
        job._census_before = tuple(t for t in job._inventory if in_the_file(t)[0] not in mine)
    return result, read
