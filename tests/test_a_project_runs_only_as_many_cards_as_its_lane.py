# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from tests.test_the_action_layer import (
    _AsyncReturns,
    _CardsThatWaitOn,
    _FakeBoard,
    _FakeTemporalClient,
    _scan_project,
    _WorkflowAlreadyStartedError,
)

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"


def _lane(monkeypatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv(LANE, raising=False)
    else:
        monkeypatch.setenv(LANE, value)


class _EngineThatStartsNoJobTwice(_FakeTemporalClient):
    """`_FakeTemporalClient`, and as the engine does it refuses to start a job whose id is among
    the running ones."""

    async def start_workflow(self, workflow_type, params, *, id, task_queue, **_kw):  # noqa: A002
        if id in self._running:
            raise _WorkflowAlreadyStartedError(id)
        await super().start_workflow(workflow_type, params, id=id, task_queue=task_queue)


@pytest.fixture
def button(monkeypatch):
    from beeverforge.registry import ProjectRegistry

    project = _scan_project()  # registered as `demo`
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr(ProjectRegistry, "list",
                        lambda self: [SimpleNamespace(name=n) for n in ("demo", "demo-admin")])
    monkeypatch.setattr("beeverforge.credentials.tracker_token", lambda: "tok")
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setattr("beeverforge.runtime.temporal.activities._tracker_for",
                        lambda p: _CardsThatWaitOn())

    def _set(todo: list[str], running: list[str], lane: str | None, *, floor: int = 3,
             started_since_the_count: tuple[str, ...] = ()) -> _FakeTemporalClient:
        monkeypatch.setattr("beeverforge.runtime.temporal.max_concurrent_jobs", lambda: floor)
        client = _EngineThatStartsNoJobTwice(running=running,
                                             fail_started=set(started_since_the_count))
        monkeypatch.setattr("beeverforge.adapters.board.build_board",
                            lambda *_a, **_kw: _FakeBoard(todo))
        monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                            lambda: _AsyncReturns(client))
        _lane(monkeypatch, lane)
        return client
    return _set
