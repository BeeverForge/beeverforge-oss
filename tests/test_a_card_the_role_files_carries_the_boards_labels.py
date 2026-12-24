"""A card the product role files carries labels the board already uses, one of them the project's
own pickup label where it has any (#946)."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

from beeverforge.product.module import ProductModule
from tests.a_product_session import git_bed, session  # noqa: F401

CARD = {"title": "A monthly report", "objective": "Accounts get one report a month.",
        "criteria": [{"must": "A report of the month can be downloaded.", "proof": "test"}]}


def test_the_labels_of_a_drafted_card_are_the_boards_and_are_written_on_it(session):
    tracker = ProductModule(session.project)._tracker()
    old = tracker.create_ticket(title="An older one", body="")
    tracker.add_label(old, "feature")
    session.project = session.project.model_copy(update={"pickup_priority": ["p1", "p2"]})
    desk = session.desk()
    session.wrote("write the card")

    text, refused = session.call(desk, "write_cards", cards=[{**CARD, "labels": ["feature"]}])
    assert refused and "p1, p2" in text
    text, refused = session.call(desk, "write_cards", cards=[{**CARD, "labels": ["made-up", "p1"]}])
    assert refused and "made-up" in text and "feature" in text
    assert len(session.board()) == 1

    text, refused = session.call(desk, "write_cards",
                                 cards=[{**CARD, "labels": ["Feature", "P2"]}])

    assert not refused and "[feature, p2]" in text, text
    assert sorted(session.board()[-1].labels) == ["feature", "p2"]
