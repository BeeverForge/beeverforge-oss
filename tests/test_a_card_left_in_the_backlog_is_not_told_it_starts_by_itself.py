"""A card waiting outside the queue is told to be put there; a queued one starts by itself."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.contracts.ticket import TECH_LEAD, WaitsDecision
from beeverforge.runtime import waits


class _Board:
    def __init__(self, column):
        self.column = column

    def columns(self):
        return {"#60": self.column}


@pytest.mark.parametrize("column, queued", [("Backlog", False), ("TO-DO", True)])
def test_what_the_card_is_told_follows_where_it_is(column, queued):
    tracker = SimpleNamespace(board=_Board(column))
    assert acts._left_in_the_backlog(SimpleNamespace(name="books"), tracker, "#60") is not queued


def test_the_sentence_of_a_card_outside_the_queue_is_another():
    said = dict(decision=WaitsDecision(by=TECH_LEAD, at="2026-01-01", because=""), card="#60",
                language="en")
    queued = waits.said_waits(["#12"], **said)
    outside = waits.said_waits(["#12"], queued=False, **said)
    assert queued != outside
    assert outside.startswith(waits._words("en")["unqueued_one"].format(cards="#12"))
