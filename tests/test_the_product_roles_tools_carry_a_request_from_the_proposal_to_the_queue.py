"""The product role's tools carry one request the whole road, through the hands a session is given
(#1276, ADR-0061): a proposal, the reply that shows it, the person's yes, the requirement written
and agreed, two cards, the work started — and what is on the corpus and the board afterwards is
what the tools said they did.

THROUGH `Hands.call`, never by calling a function: the record of calls and the acts are what the
platform says beside the reply, and a function called directly would skip both. No model is asked.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401

TERMS = {"title": "Monthly closing pack", "why": "Finance closes the month by hand today.",
         "must_be_true": ["closing the month produces one pack with every ledger line"],
         "decided_by_you": ["the pack is a CSV"]}


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    """What the start check answers is not what this file is about: every card is ready."""
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _two_cards() -> list[dict]:
    return [
        {"title": "Closing pack: collect the ledger lines",
         "objective": "Finance gets every ledger line of the month in one place.",
         "criteria": [{"must": "collecting a month with 3 lines returns 3 lines",
                       "proof": "test"}]},
        {"title": "Closing pack: write the CSV",
         "objective": "Finance receives the collected lines as one CSV file.",
         "criteria": [{"must": "the CSV of a month with 3 lines has 3 rows and a header",
                       "proof": "test"}],
         "builds_on": [1]},
    ]


def _board_of(desk) -> dict:
    board, error = desk.module(fresh=True)._read_board(whole=True)
    assert not error
    return {str(t.number): t for t in board}






def test_a_card_that_cannot_be_built_refuses_the_proposal_before_it_is_shown(session):
    """Mended by the role now, and not found out after the person's yes."""
    cards = session.project.cards.model_copy(update={"author": "product"})   # its role writes cards
    session.project = session.project.model_copy(update={"cards": cards})
    session.wrote("we need a closing pack")
    desk = session.desk(turn="m1")
    bad = {**_two_cards()[0], "criteria": [{"must": "the pack is good", "proof": "it will feel it"}]}
    text, refused = session.call(desk, "propose_requirement", **TERMS, cards=[bad])
    assert refused and text.startswith("NOTHING was written") and "will be proven" in text, text
    assert desk.proposals() == {} and desk.laid() == []






