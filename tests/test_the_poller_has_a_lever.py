# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.floor.ladder import FloorInputs


class _State:
    def __init__(self, paused: bool, note: str = "") -> None:
        self.paused, self.note = paused, note


class _Handle:
    """Enough of Temporal's ScheduleHandle to hold the two facts this feature turns on."""

    def __init__(self, paused: bool, note: str = "") -> None:
        self.state = _State(paused, note)
        self.calls: list[tuple[str, str]] = []

    async def describe(self):
        return type("Desc", (), {"schedule": type("S", (), {"state": self.state})()})()

    async def pause(self, *, note: str) -> None:
        self.calls.append(("pause", note))
        self.state = _State(True, note)

    async def unpause(self, *, note: str) -> None:
        self.calls.append(("unpause", note))
        self.state = _State(False, note)


def _engine(handle: _Handle, monkeypatch):
    from beeverforge.runtime.temporal import schedule as sched

    monkeypatch.setattr(sched, "connect", lambda: _coro(
        type("C", (), {"get_schedule_handle": lambda self, _id: handle})()))
    return handle


async def _coro_value(value):
    return value


def _coro(value):
    return _coro_value(value)


def _reading(monkeypatch, *, on: bool, note: str = "", jobs: list[dict] | None = None,
             known: bool = True):
    from beeverforge.floor import reading as floor

    intake = {"known": known, "on": on, "note": note, "every_s": 180, "next_in_s": 42}

    async def fake_gather(client=None, *, want=(), **kw):
        return FloorInputs(intake=intake, jobs=list(jobs or []), breakdowns=[], turns=[], other=[])

    monkeypatch.setattr(floor, "gather", fake_gather)
