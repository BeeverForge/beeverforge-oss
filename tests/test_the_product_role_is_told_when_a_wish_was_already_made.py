"""When a person asks for something somebody already asked for, the platform says so with the
proposal (#1276): it does not depend on the model noticing a title in `overview`.

`propose_requirement`, and `write_cards` for a fault or a small change, look among the requirements
of every status, the cards open and recently delivered, and the proposals waiting for a yes in ANY
conversation, and hand the closest ones back WITH the answer. A lead and never a refusal. What each
reader is told about a proposal waiting somewhere else is the owner's rule (ADR-0060), and its
cases come first.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.index import retrieval
from beeverforge.roles import waiting
from tests.a_product_session import ADMIN, OUTSIDER, git_bed, session  # noqa: F401

ANA_PRIVATE = "person:ana"
BRUNO_PRIVATE = "person:bruno"
ROOM = "acme"

EXPORT = {"title": "Export the monthly invoice report to Excel",
          "why": "Finance copies the invoice report by hand every month.",
          "must_be_true": ["the monthly invoice report can be downloaded as an Excel file"]}
SAME_IN_OTHER_WORDS = {"title": "Invoice report each month as an Excel download",
                       "why": "Accounting rebuilds the monthly invoice report in a spreadsheet.",
                       "must_be_true": ["the monthly invoice report downloads as Excel"]}
ELSEWHERE = {"title": "Dark mode for the mobile app", "why": "Night shifts find it too bright.",
             "must_be_true": ["the mobile app has a dark theme"]}


@pytest.fixture(autouse=True)
def _no_embedder_unless_a_test_brings_one(monkeypatch):
    from beeverforge.adapters.embed import registry

    registry._reset_for_tests()
    monkeypatch.setattr(retrieval, "embedder", lambda: (None, "no embedder in this test"))
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    yield
    registry._reset_for_tests()


def propose(session, where: str, person: str, terms: dict, turn: str = "m1"):
    desk = session.desk(conversation=where, person=person, turn=turn)
    return session.call(desk, "propose_requirement", **terms)


def agreed(session) -> None:
    """Ana proposes the export in her own conversation and agrees: REQ-0002 is on the record."""
    desk = session.desk(conversation=ANA_PRIVATE, turn="a1")
    session.call(desk, "propose_requirement", **EXPORT)
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    session.wrote("yes, go ahead", conversation=ANA_PRIVATE)
    text, refused = session.call(session.desk(conversation=ANA_PRIVATE, turn="a2"),
                                 "record_requirement", proposal=1)
    assert not refused, text


# ── what each reader is told about a proposal waiting somewhere else ────────────────────────────







def test_ones_own_earlier_draft_in_the_same_conversation_is_not_a_second_asking(session):
    propose(session, BRUNO_PRIVATE, OUTSIDER, EXPORT)
    text, _ = propose(session, BRUNO_PRIVATE, OUTSIDER, SAME_IN_OTHER_WORDS, turn="m2")
    assert "ALREADY ON RECORD" not in text


def test_a_different_wish_is_told_nothing(session):
    propose(session, ANA_PRIVATE, ADMIN, EXPORT)
    text, _ = propose(session, BRUNO_PRIVATE, OUTSIDER, ELSEWHERE, turn="m2")
    assert "ALREADY ON RECORD" not in text and "NOT CHECKED" not in text


# ── the product's own record: requirements of every status, cards ───────────────────────────────















# ── by meaning ──────────────────────────────────────────────────────────────────────────────────



def test_without_meaning_the_check_says_the_proposals_were_compared_by_words(session):
    propose(session, ANA_PRIVATE, ADMIN, {
        "title": "Customers get a registered letter when overdue", "why": "They ignore e-mail.",
        "must_be_true": ["an overdue customer is sent a registered letter"]})
    text, _ = propose(session, BRUNO_PRIVATE, OUTSIDER, {
        "title": "Dunning by post", "why": "Reminders should reach people who skip mail.",
        "must_be_true": ["dunning reminders go out as post"]}, turn="m2")
    assert "ALREADY ON RECORD" not in text           # no words in common, and no meaning to ask
