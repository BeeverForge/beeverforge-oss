"""A card whose issue the forge closed at the merge is still moved to Done, and a move that is
refused says why on the card's record (#1468).

A pull request's closing word closes the issue at the merge. The job's settle then found a card
that was closed as finished, was refused "delivered" from there, and answered `already-settled`:
the board showed it in Needs Review for ever."""

# ruff: noqa: F811 — `deployment` is a fixture, imported by name
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState
from beeverforge.lifecycle import CardEvent, record, transition
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import HoldSyncInput
from tests.test_the_requesters_loop_walks_through_the_door import ROOM, deployment  # noqa: F401


class _ClosedByTheForge:
    """A hosted tracker's card after `Closes #12` acted: closed, its board not yet moved."""

    def __init__(self, reason: str) -> None:
        self.ticket = SimpleNamespace(id="12", title="t", raw="", state="closed",
                                      state_reason=reason, belongs_to="")
        self.moved: list[JobState] = []
        self.said: list[str] = []

    def get_ticket(self, ref):
        return self.ticket

    def set_state(self, ref, state, reason=None, *, needs_person=None):
        self.moved.append(state)
        return True

    def comment(self, ref, body):
        self.said.append(body)

    def comments(self, ref, *, limit=0):
        return []


@pytest.fixture
def merged(deployment, monkeypatch):
    def _with(reason: str = "completed") -> _ClosedByTheForge:
        tracker = _ClosedByTheForge(reason)
        monkeypatch.setattr(acts, "_tracker_for", lambda project: tracker)
        return tracker

    return _with


async def _settle() -> str:
    return await acts.settle_ticket(HoldSyncInput(
        project=ROOM, issue="12", state=JobState.DONE.value, note="Nothing follows the merge."))


def _rows():
    return record.read(record.keyed_sink(), ROOM, "12").rows


async def test_the_card_goes_to_done_after_the_forge_closed_it_at_the_merge(merged, deployment):
    tracker = merged()
    # the job's own telling, which reaches the door before the settle does and writes no column
    told = transition(deployment, "12", CardEvent.MERGED, by="Ana", tracker=tracker,
                      facts={"stages_follow": False, "pr_url": "https://x/pull/1", "note": ""})
    assert not told.refused and not tracker.moved

    assert await _settle() == JobState.DONE.value
    assert tracker.moved == [JobState.DONE]
    assert _rows()[-1].event == CardEvent.DELIVERED.value

    assert await _settle() == "already-settled"
    assert tracker.moved == [JobState.DONE]


async def test_a_refused_move_says_why_on_the_cards_record(merged):
    tracker = merged("not_planned")

    assert await _settle() == "refused"

    assert not tracker.moved
    [row] = _rows()
    assert row.event == CardEvent.MOVE_REFUSED.value
    assert row.facts["event"] == "delivered"
    assert "#12" in row.why and row.facts["reason"] == row.why
    assert record.read(record.keyed_sink(), ROOM, "12").latest_move is None
