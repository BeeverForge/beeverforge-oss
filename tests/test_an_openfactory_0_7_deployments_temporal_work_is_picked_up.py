# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import asyncio


class _Worker:
    """`temporalio.worker.Worker`, recorded: what each was built with, and whether it ran."""

    built: list[_Worker] = []
    #: the queue whose worker's `run` raises; every other one then waits until it is cancelled,
    #: or until `release` is set — so a worker that is never stopped fails the test, not hangs it
    failing: str | None = None
    release: asyncio.Event

    def __init__(self, client, **kwargs):
        self.client = client
        self.kwargs = kwargs
        self.ran = False
        self.cancelled = False
        _Worker.built.append(self)

    async def run(self):
        self.ran = True
        if _Worker.failing is None:
            return
        if self.kwargs.get("task_queue") == _Worker.failing:
            raise RuntimeError(f"polling {_Worker.failing} was refused")
        try:
            await _Worker.release.wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


def _boot_faked(monkeypatch, *, schedules: bool = False):
    """Everything around `worker.main()`'s engine faked: no `.env`, no registry seed, no toolbox
    copy, no listeners, no health port and, unless `schedules`, no schedules reconciled."""
    from beeverforge.runtime.temporal import worker

    _Worker.built = []
    _Worker.failing = None

    async def _client():
        return "the client"

    async def _no_schedules(**_k):
        return []

    async def _no_health():
        return None

    # what the worker announces it is connected to: declared, as a deployment's would be
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    monkeypatch.setattr(worker, "Worker", _Worker)
    monkeypatch.setattr(worker, "load_dotenv", lambda *_a, **_k: False)
    monkeypatch.setattr(worker, "connect_at_birth", _client)
    monkeypatch.setattr(worker, "start_channel_listeners", lambda _projects: [])
    monkeypatch.setattr("beeverforge.registry.seed_registry", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.toolbox.populate", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.observability.health.listen", _no_health)
    monkeypatch.setattr("beeverforge.namespace.announce_build", lambda *_a, **_k: None)
    if not schedules:
        monkeypatch.setattr("beeverforge.runtime.temporal.schedule.ensure_all", _no_schedules)
    return worker


class _BothQueues:
    """The boot's decision about 0.7's install, for the tests that are not about it: this
    deployment is the upgrade, so the former queue is polled."""

    poll_former = True
    listed = True
    to_retire: tuple[str, ...] = ()


async def _decided_upgrade():
    return _BothQueues()
