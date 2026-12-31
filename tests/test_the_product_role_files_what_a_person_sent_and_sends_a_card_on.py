"""A file a person sent becomes a product document on their word, and a card goes on with what its
next run must do, as their instruction, through the doors the classic role's yes goes through
(#1276, ADR-0061).

SEEN IN USE. A session had no tool for either: a person attached the document a card needed and was
told how to file it on a page; a person who said what a stopped card must do next was thanked.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts.project import ADJUST_INSTRUCTION_CHARS
from beeverforge.product import attachments
from beeverforge.product.key import product_key
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import (
    _cards,
    _columns,
)
from tests.test_the_product_roles_tools_refuse_before_they_write import _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _sent(session: Session, name: str, *, by: str = ADMIN, text: str = "here it is") -> dict:
    """A file sent with a message of `by`'s here, as the panel keeps it."""
    one = attachments.store(product_key(session.project), conversation=ROOM, name=name,
                            data=b"code;rate\nA;1.5\n")
    at = session.tick()
    session.rows.append({"ticket": ROOM, "role": "person", "ts": at.isoformat(),
                         "extra": {"text": text, "actor": by,
                                   "attachments": [{"id": one.id, "name": one.name}]}})
    return {"id": one.id, "name": one.name}


# ── a file they sent ────────────────────────────────────────────────────────────────────────────

def test_a_file_they_sent_is_filed_on_their_word_and_listed_on_the_card(session):
    [card] = _cards(session, "Rates: read the published table")
    _sent(session, "rates.csv")
    session.wrote(f"file rates.csv under #{card}")
    desk = session.desk(turn="files")
    text, refused = session.call(desk, "file_documents",
                                 files=[{"name": "rates.csv", "title": "Official rates table"}],
                                 card=card)
    assert not refused, text
    assert [(a.act, a.on, a.written) for a in desk.acts()] == [("file", f"#{card}", True)]
    assert "rates.csv" in next(t.body for t in _board(session) if str(t.number) == card)
    assert [row["cards"] for row in desk.filed()] == [[card]]


def test_a_file_nobody_sent_here_is_named_and_nothing_is_filed(session):
    _sent(session, "rates.csv")
    session.wrote("file the budget too")
    text, refused = session.call(session.desk(), "file_documents",
                                 files=[{"name": "budget.xlsx"}])
    assert refused and "Nobody sent budget.xlsx" in text and "rates.csv" in text






@pytest.mark.parametrize("audience", ["everyone", "public"])
def test_an_audience_that_is_not_one_is_refused(session, audience):
    _sent(session, "rates.csv")
    session.wrote("file it")
    text, refused = session.call(session.desk(), "file_documents",
                                 files=[{"name": "rates.csv", "audience": audience}])
    assert refused and "internal or client" in text


# ── a card sent on ──────────────────────────────────────────────────────────────────────────────







def _in_progress(session: Session, ref: str) -> None:
    from beeverforge.adapters.board import build_board
    from beeverforge.product.board import forget_board

    assert build_board(session.project).set_column(issue=ref, issue_url="", name="In progress")
    forget_board()






def test_an_instruction_too_long_or_empty_writes_nothing(session):
    [card] = _cards(session, "Rates: read the published table")
    session.wrote("x")
    for instruction in ("", "x" * (ADJUST_INSTRUCTION_CHARS + 1)):
        text, refused = session.call(session.desk(turn=str(len(instruction))), "send_card_on",
                                     number=card, instruction=instruction)
        assert refused and "characters" in text
    assert set(_columns(session).values()) == {"Backlog"}
