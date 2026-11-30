"""The floor's box read is shared by concurrent readers and bounded by a deadline (#85).

`gather` ran `_projects` through `asyncio.to_thread` with no single flight and no bound: ten
concurrent floor reads on 19 projects made 1520 git calls, and a forge that hangs held the answer
for the repo cache's own 300 s per call.

WHAT IS DOUBLED: `reading._projects`, the one function that runs git per project — by a blocking
call that counts and can be held on an event. The real `gather`, the real single flight and the
real ladder are the things under test.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from datetime import UTC, datetime

import pytest

from beeverforge.floor import ladder, reading

T0 = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
ROWS = [{"name": "a", "enabled": True, "box": {"state": "proven"}}]
_HELD_FOR = 5.0


@pytest.fixture(autouse=True)
def _fresh_slot():
    reading._projects_read.forget()
    yield
    reading._projects_read.forget()


class _Read:
    def __init__(self) -> None:
        self.calls = 0
        self.release = threading.Event()
        self.started = threading.Event()
        self.holds = False

    def __call__(self):
        self.calls += 1
        self.started.set()
        if self.holds:
            self.release.wait(_HELD_FOR)
        return list(ROWS)


@pytest.fixture
def read(monkeypatch):
    made = _Read()
    monkeypatch.setattr(reading, "_projects", made)
    yield made
    made.release.set()


async def test_floor_reads_together_share_one_box_read(read, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "5")
    read.holds = True
    readers = [asyncio.ensure_future(reading.gather(want=("projects",), now=T0))
               for _ in range(6)]
    for _ in range(100):
        if read.started.is_set():
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    read.release.set()
    got = await asyncio.gather(*readers)

    assert read.calls == 1, f"{read.calls} box reads for six floor reads asking together"
    assert all(g.projects == ROWS for g in got)


async def test_a_read_that_returns_in_time_gives_the_projects(read):
    got = await reading.gather(want=("projects",), now=T0)

    assert got.projects == ROWS
    assert got.projects_timed_out is False


async def test_a_box_read_past_the_deadline_leaves_projects_unread(read, monkeypatch):
    read.holds = True
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "0.05")

    started = time.monotonic()
    got = await reading.gather(want=("projects",), now=T0)
    took = time.monotonic() - started
    read.release.set()

    assert got.projects is None, "a box read that ran out of time must be unread, never []"
    assert got.projects_timed_out is True
    assert took < _HELD_FOR / 2


@pytest.mark.parametrize("value", ["", "soon", "0", "-3"])
def test_the_deadline_falls_back_to_the_default_with_a_warning(monkeypatch, caplog, value):
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", value)
    with caplog.at_level(logging.WARNING, logger="beeverforge.floor"):
        got = reading.projects_deadline()

    assert got == reading._PROJECTS_DEADLINE_S
    assert (value == "") == (not caplog.records), "a bad value warns; an unset one does not"


def test_the_deadline_is_read_per_call(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "2.5")
    assert reading.projects_deadline() == 2.5
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "7")
    assert reading.projects_deadline() == 7.0


def test_the_ladder_says_the_boxes_were_not_read_in_time_and_not_that_there_are_none():
    inputs = ladder.FloorInputs(projects=None, projects_timed_out=True, jobs=[], connected=True,
                                now=T0)
    text = " ".join(f"{c.clause} {c.detail}" for c in ladder.causes(inputs))

    assert "could not be read in time" in text
    assert "no projects" not in text.lower()


async def test_a_read_after_a_timeout_joins_the_box_read_still_in_flight(read, monkeypatch):
    """The waiter that gave up does not cancel the shared read (`_OneAtATime` waits through
    `asyncio.shield`), so the next floor read joins it instead of starting a second git sweep, and
    gets its rows when it lands (the review of #85)."""
    read.holds = True
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "0.05")
    first = await reading.gather(want=("projects",), now=T0)
    assert first.projects is None and first.projects_timed_out

    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "5")
    second = asyncio.ensure_future(reading.gather(want=("projects",), now=T0))
    await asyncio.sleep(0.01)
    read.release.set()
    got = await second

    assert read.calls == 1, f"the second floor read started its own box read ({read.calls})"
    assert got.projects == ROWS and not got.projects_timed_out


def test_a_bad_deadline_is_warned_about_once_per_wait(read, monkeypatch, caplog):
    read.holds = True
    monkeypatch.setattr(reading, "_PROJECTS_DEADLINE_S", 0.05)
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "soon")
    async def once():
        try:
            return await reading.gather(want=("projects",), now=T0)
        finally:
            read.release.set()   # let the held read land, so `asyncio.run` does not wait for it

    with caplog.at_level(logging.WARNING):
        asyncio.run(once())
    said = [r.getMessage() for r in caplog.records if "is not a number" in r.getMessage()]
    assert len(said) == 1, said


# --- #87: the box reads never fill the loop's default executor ---------------------------------

def _default_workers() -> int:
    """The loop's default executor size, `ThreadPoolExecutor`'s default: `os.cpu_count()` on 3.12;
    3.13 uses `os.process_cpu_count()`, which is never larger, so `+ 8` readers still fill it."""
    return min(32, (os.cpu_count() or 1) + 4)


@pytest.fixture
def budget(monkeypatch):
    """A budget read that answers at once; the memo and its slot are emptied around the test."""
    reading.forget_budget()
    monkeypatch.setattr(reading, "_budget", lambda: {"state": "ok"})
    yield
    reading.forget_budget()


async def _many_floor_reads_with_the_box_read_held(read, monkeypatch) -> tuple[object, set, list]:
    """More floor reads than the default executor has workers, the box read held on its thread,
    and a budget read made among them: `(the budget's floor read, the box read's threads, readers)`.
    """
    monkeypatch.setenv("BEEVERFORGE_PROJECTS_DEADLINE", "10")
    monkeypatch.setenv("BEEVERFORGE_BUDGET_DEADLINE", "1")
    threads: set[int] = set()
    inner = read.__call__

    def noting():
        threads.add(threading.get_ident())
        return inner()

    monkeypatch.setattr(reading, "_projects", noting)
    read.holds = True
    readers = [asyncio.ensure_future(reading.gather(want=("projects",), now=T0))
               for _ in range(_default_workers() + 8)]
    for _ in range(100):
        if read.started.is_set():
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)

    got = await reading.gather(want=("budget",), now=T0)
    read.release.set()
    await asyncio.gather(*readers)
    return got, threads, readers


async def test_a_budget_read_due_among_many_floor_reads_is_answered_in_time(
        read, budget, monkeypatch):
    """#87: a budget read falling due among more floor reads than the default executor has workers
    answers — not `unread`. THIS TEST ASSERTS THE BUDGET AND NOTHING ELSE, so plan 87's row (each
    floor read runs its own box read) can turn it red only by starving the budget read: the
    executor fills, the budget's `to_thread` queues, and its one-second deadline passes."""
    got, _threads, _readers = await _many_floor_reads_with_the_box_read_held(read, monkeypatch)

    assert got.budget == {"state": "ok"}, f"the budget read starved: {got.budget}"


async def test_many_floor_reads_hold_one_executor_thread_for_their_box_read(
        read, budget, monkeypatch):
    """…because the box read they share runs once, on one thread, not one per floor read."""
    _got, threads, readers = await _many_floor_reads_with_the_box_read_held(read, monkeypatch)

    assert read.calls == 1 and len(threads) == 1, (
        f"{read.calls} box reads on {len(threads)} threads for {len(readers)} floor reads")
