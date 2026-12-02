"""The Temporal durable-execution runtime (ADR-0001 D-16).

Our generic SDLC logic runs as a Temporal *workflow*; every side-effecting
adapter call is a Temporal *activity* (auto retry/timeout, resumable on crash);
the human prod-approval is a *signal*; long waits are *timers*. This is the
engine layer of the three-layer model (docs/architecture.md; the cloud realisation is drawn
in the runtime document that ships with the beeverforge-aws add-on package) — it adds
durability around the existing JobRunner/PromotionRunner without changing them.
"""

TASK_QUEUE = "beeverforge-jobs"

#: OpenFactory 0.7's task queue, POLLED BY THE WORKER UNTIL 1.0 and never a destination (#264).
#: A 0.7 deployment upgraded in place against the same Temporal server has workflows 0.7 started,
#: and activities they scheduled, waiting on this queue; a worker polling only `TASK_QUEUE` would
#: strand every one of them — a job in flight, a merge gate a person answers hours later, a deploy
#: watch. The worker runs a second `Worker` on it with the same workflows and activities; nothing
#: starts a workflow or aims a schedule at it, so it drains and stays empty. Removed in 1.0.
FORMER_TASK_QUEUE = "openfactory-jobs"

#: OpenFactory 0.7's workflow ids, READ BESIDE BEEVERFORGE'S UNTIL 1.0 and never given to a new
#: workflow (#264). A workflow picked up from `FORMER_TASK_QUEUE` keeps the id 0.7 started it under,
#: which is BeeverForge's id with this prefix in place of `beeverforge-` (read at v0.7.0: a job
#: `openfactory-<project>-<issue>`, the tech-lead `openfactory-coordinator-<project>`, a deploy
#: watch `openfactory-deploy-<project>-<issue>`, a breakdown
#: `openfactory-product-breakdown-<project>-<n>`). So whatever finds or addresses a job, a
#: coordinator, a deploy watch or a breakdown by id reads both: a 0.7 job listed, its gate
#: answered, its tech-lead signalled rather than doubled. Removed in 1.0.
FORMER_WORKFLOW_ID_PREFIX = "openfactory-"


def max_concurrent_jobs() -> int:
    """The floor size — how many jobs may be IN FLIGHT at once. v1 is **1**: a single agent
    token, so tickets run strictly one at a time. The poller and the manual scan start at most
    (this − currently-running) new tickets per pass, so a batch dropped in TO-DO is picked up in
    order, one at a time, instead of all launching at once. Tunable via
    BEEVERFORGE_MAX_CONCURRENT_JOBS
    (0 pauses pickup entirely; the schedule pause is the other lever)."""
    import os

    try:
        return max(0, int(os.environ.get("BEEVERFORGE_MAX_CONCURRENT_JOBS", "1")))
    except ValueError:
        return 1


def jobs_per_project() -> int:
    """The lane: how many jobs of ONE project the poller and the manual scan keep in flight at
    once, inside the floor (#473). A card started by name reads neither.

    The floor is shared by every project, and the poller takes TO-DO cards in board order until it
    is full, so with a floor above 1 one project could take every slot, and cards of one project
    that build on each other (create a record, then edit it) started together, each from a base the
    earlier ones had not reached yet. Tunable via BEEVERFORGE_JOBS_PER_PROJECT; unset, empty, `0`,
    below `0` or not a whole number (said in the log) is no lane, and the floor alone decides."""
    import logging
    import os

    raw = (os.environ.get("BEEVERFORGE_JOBS_PER_PROJECT") or "").strip()
    if not raw:
        return 0
    try:
        return max(0, int(raw))
    except ValueError:
        logging.getLogger("beeverforge.runtime.temporal").warning(
            "BEEVERFORGE_JOBS_PER_PROJECT=%r is not a whole number of jobs; no lane per project",
            raw)
        return 0
