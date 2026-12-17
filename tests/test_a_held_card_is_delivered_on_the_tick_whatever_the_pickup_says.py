"""A card its watched deploy left undelivered is read again on every poll tick for every project
whose rounds are on, whatever its pickup says; pickup still gates only taking new cards.

SEEN ON A LIVE CHECK: with pickup on, a card parked by a failed deploy was delivered by itself two
minutes after the pipeline's next green run; with pickup off it stayed parked for twelve minutes
after the green run, and only a person's recheck delivered it. The poll list leaves a pickup-off
project out, and the hourly round was the only other look.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.runtime import later_deploy
from beeverforge.runtime.temporal import activities


def _project(name, *, enabled, rounds):
    return SimpleNamespace(name=name, enabled=enabled, rounds=rounds,
                           tracker=SimpleNamespace(options={"board_owner": "o", "board_number": "1",
                                                            "pickup_status": "To do"}))


@pytest.fixture
def registry(monkeypatch):
    rows = [_project("idle", enabled=False, rounds="on"),
            _project("quiet", enabled=False, rounds="off"),
            _project("busy", enabled=True, rounds="on")]
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(list=lambda: rows))
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *_a, **_k: object())
    looked: list[str] = []
    monkeypatch.setattr(later_deploy, "read_again",
                        lambda project, every=later_deploy.READ_AGAIN_EVERY:
                        looked.append(project.name if every == activities.HELD_LOOK_EVERY else "?"))
    return looked


def test_a_pickup_off_project_with_rounds_on_has_its_held_cards_read_on_the_tick(registry):
    asyncio.run(activities.scan_projects())

    assert "idle" in registry and "busy" in registry


def test_a_project_whose_rounds_are_off_is_not_looked_at(registry):
    asyncio.run(activities.scan_projects())

    assert "quiet" not in registry


def test_pickup_off_still_takes_no_new_card(registry):
    polled = [row["project"] for row in asyncio.run(activities.scan_projects())]

    assert polled == ["busy"]


def test_a_look_that_fails_does_not_stop_the_tick(registry, monkeypatch):
    def boom(project, every=0):
        raise RuntimeError("the forge is down")

    monkeypatch.setattr(later_deploy, "read_again", boom)

    assert [row["project"] for row in asyncio.run(activities.scan_projects())] == ["busy"]


def test_the_ticks_own_period_is_not_the_hourly_throttle(monkeypatch):
    seen = []
    monkeypatch.setattr(later_deploy, "_any_held", lambda name: seen.append(name) or False)
    later_deploy._READ_AT.clear()
    project = SimpleNamespace(name="p")

    later_deploy.read_again(project, every=activities.HELD_LOOK_EVERY)
    later_deploy._READ_AT["p"] -= activities.HELD_LOOK_EVERY + 1
    later_deploy.read_again(project, every=activities.HELD_LOOK_EVERY)

    assert seen == ["p", "p"] and activities.HELD_LOOK_EVERY < later_deploy.READ_AGAIN_EVERY


def test_a_slow_look_never_costs_the_tick_its_list(registry, monkeypatch):
    """The poll list comes first: a tracker that answers slowly holds the tick at most the budget."""
    import time

    monkeypatch.setattr(activities, "HELD_LOOK_BUDGET", 0.2)
    monkeypatch.setattr(later_deploy, "read_again", lambda *_a, **_k: time.sleep(1.5))

    async def tick():  # timed inside the loop: asyncio.run itself waits for the threads at its end
        started = time.monotonic()
        rows = await activities.scan_projects()
        return [row["project"] for row in rows], time.monotonic() - started

    polled, took = asyncio.run(tick())
    assert polled == ["busy"]
    assert took < 1.2
