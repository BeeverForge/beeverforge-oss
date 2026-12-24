"""A wait somebody decided while the Tech Lead judged it: a card outside the queue is not said to
start by itself."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.contracts.ticket import TECH_LEAD, Ticket, WaitsDecision
from beeverforge.runtime import waits


@pytest.mark.parametrize("column, key", [("Backlog", "unqueued_one"), ("TO-DO", "waits_one")])
def test_the_sentence_follows_the_column(column, key):
    card = Ticket(id="#60", title="A card", objective="Do it.", repo="x/y", depends_on=["#12"],
                  waits_decided=WaitsDecision(by=TECH_LEAD, at="2026-01-01", because=""))
    tracker = SimpleNamespace(get_ticket=lambda ref: card,
                              board=SimpleNamespace(columns=lambda: {"#60": column}))

    said = acts._decide_the_waits(SimpleNamespace(name="books", language="en"), tracker, card,
                                  [("#12", "")], ["#12"], "", lang="en")

    assert said.startswith(waits._words("en")[key].format(cards="#12"))
