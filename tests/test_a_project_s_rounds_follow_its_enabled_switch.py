# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import asyncio

import pytest

PROJECT = "acme"


class _Listed:
    def __init__(self, sid):
        self.id = sid


class _Engine:
    namespace = "default"

    def __init__(self, existing=()):
        self.existing = set(existing)
        self.events: list[tuple[str, str]] = []

    async def create_schedule(self, sid, _schedule):
        from temporalio.client import ScheduleAlreadyRunningError

        if sid in self.existing:
            raise ScheduleAlreadyRunningError()
        self.events.append(("create", sid))
        self.existing.add(sid)

    async def list_schedules(self, *_a, **_k):
        listed = [_Listed(sid) for sid in sorted(self.existing)]

        async def _iterate():
            for item in listed:
                yield item

        return _iterate()

    def get_schedule_handle(self, sid):
        engine = self

        class _Handle:
            async def delete(self, *_a, **_k):
                if sid not in engine.existing:
                    from temporalio.service import RPCError, RPCStatusCode

                    raise RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
                engine.events.append(("delete", sid))
                engine.existing.discard(sid)

            async def update(self, fn, *_a, **_k):
                engine.events.append(("update", sid))

        return _Handle()


def _register(tmp_path, monkeypatch, *, enabled: bool, name: str = PROJECT) -> None:
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().add(Project(name=name, repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo=name, options={}),
                                  enabled=enabled))


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal import schedule

    fake = _Engine()

    async def _connect(*_a, **_k):
        return fake

    monkeypatch.setattr(schedule, "connect", _connect)
    _register(tmp_path, monkeypatch, enabled=False)
    return fake


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))
