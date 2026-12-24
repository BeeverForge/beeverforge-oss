"""The product's board page is drawn from the one board read: the tracker is not asked again card by
card, which on a hosted tracker was a round trip for each card of the backlog and the queue (#948)."""

# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from beeverforge.adapters.tracker.local import LocalTracker
from beeverforge.product import board_view
from beeverforge.product.board import forget_board
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_a_person_queues_exactly_the_cards_they_name import _card


def test_a_board_of_many_cards_is_read_without_asking_for_any_of_them(deployment, monkeypatch):
    backlog = [_card(deployment, f"waiting {i}") for i in range(12)]
    queued = [_card(deployment, f"queued {i}", column="TO-DO") for i in range(3)]
    forget_board()
    asked = []
    real = LocalTracker.get_ticket
    monkeypatch.setattr(LocalTracker, "get_ticket",
                        lambda self, ref: asked.append(ref) or real(self, ref))

    board = board_view.product_board(deployment, language="en")

    assert asked == []
    assert {c["ref"] for c in board["columns"]["backlog"]} == set(backlog)
    assert [c["ref"] for c in board["columns"]["todo"]] == queued
    assert [c["position"] for c in board["columns"]["todo"]] == [1, 2, 3]
