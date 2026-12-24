"""A card the pickup's door turned away stays in the queue and holds no card behind it.

The lane keeps the first cards of the queue. One that waits for "the generation card", in words that
name none, was refused by its door, left where it was, and asked again at every poll, first each
time: the ready cards behind it were never looked at. The real scan, the real door, a lane of one.
"""

# ruff: noqa: F811 — `world` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.runtime import lane_places, ready
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import ReadyInput, ScanInput
from tests import test_a_card_is_rehearsed_before_the_lane as door
from tests.in_a_worker import run_in_a_worker
from tests.test_a_card_is_rehearsed_before_the_lane import git_bed, world  # noqa: F401

pytestmark = pytest.mark.the_door

IN_WORDS = {"criterion": 1, "kind": "wait", "who": "tech-lead", "card": "THE GENERATION CARD",
            "looked": ["src/invoices"], "needed": "the generation mechanism, on no branch yet"}


@pytest.fixture
def poll(world, monkeypatch):
    """One look of the pickup: what the scan offers, and what the door lets start of it."""
    for kept in (ready._TRIED, ready._SPENT, ready._TURNED_AWAY, acts._WAITS_SAID):
        kept.clear()
    monkeypatch.setattr(ready, "mode_of", lambda project: "gate")
    monkeypatch.setattr("beeverforge.box_prove.gate_reason", lambda *a, **k: None)
    monkeypatch.setattr(acts, "engine_client", lambda: None)

    async def floor(*a, **k):
        return lane_places.Floor(jobs=(), proofs=0)

    async def free():
        return 3

    monkeypatch.setattr(lane_places, "floor", floor)
    monkeypatch.setattr(acts, "_floor_free", free)

    def look() -> tuple[list[str], list[str]]:
        offered = run_in_a_worker(acts.scan_todo, ScanInput(
            project="acme", board_owner="", board_number="1"), client=None)
        return offered, run_in_a_worker(
            acts.ready_to_start, ReadyInput(project="acme", issues=offered), client=None)

    return look


def test_the_ready_card_behind_it_starts_at_the_next_look(world, poll, monkeypatch):
    now = [1_000_000.0]
    monkeypatch.setattr(ready.time, "time", lambda: now[0])
    first = door.queued(world)
    second = door.queued(world, "Show the totals by month")
    world.model.queue = [door.answer(missing=[IN_WORDS])]     # of the first; the second is fit

    assert poll() == ([first], []), "its door refuses the first of the queue"
    assert door._column(world, first) == door._column(world, second), "and leaves it in the queue"
    assert poll() == ([second], [second]), "the one behind it is offered, and starts"

    now[0] += 30 * 60 + 1     # the half hour the release note promises
    assert poll()[0] == [first], "half an hour later it is asked again, at its own place"


def test_two_turned_away_take_turns_and_the_rest_keep_their_order():
    ready._TURNED_AWAY.clear()
    for ref in ("2", "1"):
        ready.the_door_answered("acme", ref, False)
    assert ready.the_turned_away_last("acme", ["1", "2", "3", "4"]) == ["3", "4", "2", "1"]
    ready.the_door_answered("acme", "2", True)
    assert ready.the_turned_away_last("acme", ["1", "2", "3", "4"]) == ["2", "3", "4", "1"]
    assert ready.the_turned_away_last("other", ["1", "2"]) == ["1", "2"], "of its own project only"
