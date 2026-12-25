"""A WORKER THAT RETIRES, AND THE CUT OF ONE THAT IS STOPPED (#1297).

On SIGUSR1 a worker retires: it takes no new work and lets what runs go on, for `seconds()`.
A stop (SIGTERM) still waits `worker.DRAIN_SECONDS`.

THE SDK FIXES ITS GRACE WHEN A WORKER IS BUILT, so each one is built with the retire's, and the
shorter grace of a stop is kept here. `cut_after` does to each activity what the SDK does when a
grace ends, a cancel marked as a worker shutdown, and `AsACut` reports it to the engine as the
SDK does. It reaches into `Worker._activity_worker`; the retire's test holds both against what the
SDK does on its own, so an upgrade that moves them fails there. A deployment can install one
never tested here: there a stop ends the process at its time, not at the retire's."""

from __future__ import annotations

import asyncio
import logging
import os

from temporalio import activity
from temporalio.bridge.proto.activity_task import (
    ActivityCancellationDetails,
    ActivityCancelReason,
    Cancel,
)
from temporalio.exceptions import ApplicationError, CancelledError
from temporalio.worker import ActivityInboundInterceptor, ExecuteActivityInput, Interceptor

from beeverforge.adapters.sandbox.timeouts import ACTIVITY_CEILING

log = logging.getLogger("beeverforge.worker")

#: How long a retiring worker lets what runs go on
VARIABLE = "BEEVERFORGE_RETIRE_SECONDS"

#: the tasks cut here and not yet answered
_CUT: set[bytes] = set()


def seconds() -> int:
    """`VARIABLE`, or `ACTIVITY_CEILING`: the longest the engine waits for any run of a build, so a
    retire cuts nothing the engine would still have waited for. It follows the agent's own limit."""
    raw = (os.environ.get(VARIABLE) or "").strip()
    if not raw:
        return ACTIVITY_CEILING
    if raw.isdecimal() and int(raw) > 0:
        return int(raw)
    log.error("%s=%r is not a whole number of seconds above 0 — a retiring worker waits %s",
              VARIABLE, raw, ACTIVITY_CEILING)
    return ACTIVITY_CEILING


def held(workers) -> int | str:
    """How many activities `workers` are running."""
    try:
        return sum(len(worker._activity_worker._running_activities) for worker in workers)
    except AttributeError:
        return "an unknown number of"


def _cut(workers) -> None:
    """What still runs, cancelled. IT NEVER LEAVES A STOP WAITING THE RETIRE'S BOUND: where this
    SDK cannot be reached the process ends, and the engine finds the work by its heartbeat."""
    try:
        _cancel_what_runs(workers)
    except Exception:  # noqa: BLE001 — said, and the process ends
        log.exception("BEEVERFORGE_STOP_CUT this temporalio does not let what runs be cancelled: "
                      "the process ends here, and the engine hands the work on once its "
                      "heartbeat is missed")
        _end()


def _end() -> None:
    logging.shutdown()
    os._exit(1)


def _cancel_what_runs(workers) -> None:
    for worker in workers:
        of_it = worker._activity_worker
        for token, running in list(of_it._running_activities.items()):
            # one already cancelled keeps its first reason, as under the SDK
            if running.done or running.cancellation_details.details is not None:
                continue
            _CUT.add(token)
            of_it._handle_cancel_activity_task(token, Cancel(
                reason=ActivityCancelReason.WORKER_SHUTDOWN,
                details=ActivityCancellationDetails(is_worker_shutdown=True)))


def cut_after(workers, after: float) -> asyncio.TimerHandle:
    """Cancel, `after` seconds from now, what `workers` still run."""
    return asyncio.get_running_loop().call_later(after, _cut, workers)


class AsACut(Interceptor):
    """An activity this module cut ends as one the SDK cut: a "WorkerShutdown" failure."""

    def intercept_activity(
        self, next: ActivityInboundInterceptor
    ) -> ActivityInboundInterceptor:
        return _AsACut(next)


class _AsACut(ActivityInboundInterceptor):
    async def execute_activity(self, input: ExecuteActivityInput):
        token = activity.info().task_token
        try:
            return await super().execute_activity(input)
        except (asyncio.CancelledError, CancelledError):
            if token not in _CUT:
                raise
            raise ApplicationError("Worker is shutting down and this activity did not complete "
                                   "in time", type="WorkerShutdown") from None
        finally:
            _CUT.discard(token)
