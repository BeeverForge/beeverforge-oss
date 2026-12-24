"""A card held because something else must exist first says why, on the card, once per reason."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.runtime.temporal.activities as acts
from beeverforge.contracts import refinement
from beeverforge.contracts.ticket import TECH_LEAD, Ticket, WaitsDecision
from beeverforge.product import contract


class _Tracker:
    def __init__(self, card):
        self.card, self.said = card, []

    def get_ticket(self, ref):
        return self.card

    def comment(self, ref, body):
        self.said.append(body)

    def comments(self, ref, *, limit=0):
        return [SimpleNamespace(body=b) for b in self.said]


def _look(tracker, card, said, *, named=""):
    missing = [contract.Missing(needed=said, looked=(), who=contract.TECH_LEAD,
                                cause=refinement.WAIT, card=named)]
    acts._route_not_ready(SimpleNamespace(name="books", language="en"), tracker, card, missing,
                          said, "en", {})


@pytest.mark.parametrize("named, decided", [
    ("", None),
    ("#12", WaitsDecision(by=TECH_LEAD, at="2026-01-01", because="")),
], ids=["no card named", "the card already decided it waits for nothing"])
def test_the_reason_is_on_the_card_once_and_again_only_when_it_changes(named, decided):
    acts._WAITS_SAID.clear()
    card = Ticket(id="#60", title="A card", objective="Do it.", repo="x/y",
                  waits_decided=decided)
    tracker = _Tracker(card)

    for _ in range(3):
        _look(tracker, card, "the orders table must exist first", named=named)
    assert tracker.said == ["the orders table must exist first"]

    _look(tracker, card, "the orders view must exist first", named=named)
    assert tracker.said[1:] == ["the orders view must exist first"]
