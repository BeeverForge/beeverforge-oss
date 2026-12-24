"""#1297 — a worker told to stop (SIGTERM) stops taking work and waits for what it runs.

Without it the signal ended the process where it stood. What a shutdown does to an activity that
does not end in time is the engine's, and the workflows already go on from it
(`test_a_job_goes_on_when_its_worker_goes`)."""

from __future__ import annotations

import asyncio
import os
import signal

from temporalio.exceptions import ApplicationError

from beeverforge.runtime.temporal import worker, workflow


class _Worker:
    """Runs until shut down; its shutdown takes as long as what it was running."""

    def __init__(self, finishes_in: float) -> None:
        self.finishes_in, self.finished = finishes_in, False
        self.stopped = asyncio.Event()

    async def run(self) -> None:
        await self.stopped.wait()

    async def shutdown(self) -> None:
        await asyncio.sleep(self.finishes_in)
        self.finished = True
        self.stopped.set()


async def test_a_sigterm_lets_every_worker_finish_what_it_runs():
    quick, slow = _Worker(0.01), _Worker(0.3)
    serving = asyncio.ensure_future(worker.serve([quick, slow]))
    await asyncio.sleep(0.1)    # the handler is on the loop before anything is awaited

    os.kill(os.getpid(), signal.SIGTERM)
    await asyncio.wait_for(serving, 10)

    assert quick.finished and slow.finished, (quick.finished, slow.finished)


def test_a_try_cut_by_a_shutdown_is_interrupted_not_a_cause_of_its_own():
    """A killed worker is found by its heartbeat stopping; one told to stop fails the try by name."""
    ended = RuntimeError("Activity task failed")
    ended.__cause__ = ApplicationError("Worker is shutting down", type="WorkerShutdown")

    assert workflow._a_tries_end(ended) == ("", "")  # noqa: SLF001
