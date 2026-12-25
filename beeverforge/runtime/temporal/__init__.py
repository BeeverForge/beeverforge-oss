"""The Temporal durable-execution runtime (ADR-0001 D-16).

Our generic SDLC logic runs as a Temporal *workflow*; every side-effecting
adapter call is a Temporal *activity* (auto retry/timeout, resumable on crash);
the human prod-approval is a *signal*; long waits are *timers*. This is the
engine layer of the three-layer model (docs/architecture.md; the cloud realisation is drawn
in the runtime document that ships with the beeverforge-aws add-on package) — it adds
durability around the existing JobRunner/PromotionRunner without changing them.
"""

TASK_QUEUE = "beeverforge-jobs"

#: WHERE THE LONG ACTIVITIES OF EACH KIND WAIT (#1297), so that one kind does not wait behind
#: another: each queue has its own worker and limit, in the one worker process. Workflows and every
#: other activity stay on `TASK_QUEUE` (`queues.py` says which goes where).
BUILDS_QUEUE = "beeverforge-builds"
CONVERSATIONS_QUEUE = "beeverforge-conversations"
ROUNDS_QUEUE = "beeverforge-rounds"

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


#: queue -> (the setting of how many of its activities run at once, its default)
CONCURRENCY = {
    TASK_QUEUE: (None, 8),
    BUILDS_QUEUE: ("BEEVERFORGE_MAX_CONCURRENT_BUILDS", 8),
    CONVERSATIONS_QUEUE: ("BEEVERFORGE_MAX_CONCURRENT_CONVERSATIONS", 8),
    ROUNDS_QUEUE: ("BEEVERFORGE_MAX_CONCURRENT_ROUNDS", 4),
}


def max_concurrent_activities(queue: str) -> int:
    """How many activities of `queue` one worker runs at once; 0.7's queue is as `TASK_QUEUE`.
    At least 1: a queue nobody takes from would hold its work for ever."""
    import os

    name, unset = CONCURRENCY.get(queue, CONCURRENCY[TASK_QUEUE])
    try:
        return max(1, int(os.environ.get(name, unset))) if name else unset
    except ValueError:
        return unset
