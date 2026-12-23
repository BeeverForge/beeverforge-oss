"""A turn that is cut and run again does not write twice, and one message that asks for two things
gets both (#1276, ADR-0061).

THE CUT TURN: the worker dies after `write_cards` wrote and before the session heard of it; the turn
is run again, the role asks for the same cards, and the platform answers with what the first attempt
did. The base does it (`hands.Hands._already`); this proves it with the real tool and the real
board, where a second card would be there to count.

TWO THINGS IN ONE MESSAGE: a person who changes their mind about a requirement and reports a fault
in the same breath gets the decision written and the fault filed, in the one turn.

A CARD THAT FAILS TO BE WRITTEN AFTER OTHERS WERE: what was written stays, the answer and the acts
say exactly which were and which were not, and a card that stands on one that was not written is not
written either.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.module import ProductModule
from tests.a_product_session import Session, git_bed, session  # noqa: F401

AGREED = 1
FIRST = {"title": "Closing pack: collect the ledger lines",
         "objective": "Finance gets every ledger line of the month in one place.",
         "criteria": [{"must": "collecting a month with 3 lines returns 3 lines", "proof": "test"}]}
SECOND = {"title": "Closing pack: write the CSV",
          "objective": "Finance receives the collected lines as one CSV file.",
          "criteria": [{"must": "the CSV of 3 lines has 3 rows and a header", "proof": "test"}],
          "builds_on": [1]}


def _board(session: Session) -> list:
    return session.board()


def test_a_turn_cut_after_the_cards_were_written_and_run_again_writes_no_second_card(session):
    session.wrote("write the cards")
    cards = {"cards": [FIRST, SECOND], "requirement_number": AGREED}

    text, refused = session.call(session.desk(turn="m1"), "write_cards", **cards)
    assert not refused, text
    assert len(_board(session)) == 2

    # the same message, run again: a new attempt, a new desk, the same turn
    again = session.desk(turn="m1")
    text, refused = session.call(again, "write_cards", **cards)

    assert not refused and text.startswith("This was already done, before your answer was cut")
    assert "It was not done again" in text and "Closing pack: write the CSV" in text
    assert [t.title for t in _board(session)] == [FIRST["title"], SECOND["title"]]
    # the acts are the first attempt's, once each: the platform does not say them twice
    assert [(a.act, a.written) for a in again.acts()] == [("breakdown", True)] * 2




def test_a_card_that_fails_after_others_were_written_is_said_by_name_in_the_answer_and_the_acts(
        session, monkeypatch):
    real = ProductModule._file_one
    calls = []

    def breaks_on_the_second(self, draft, *args, **kwargs):
        calls.append(draft.title)
        if len(calls) == 2:
            raise RuntimeError("the tracker went away")
        return real(self, draft, *args, **kwargs)

    monkeypatch.setattr(ProductModule, "_file_one", breaks_on_the_second)
    third = {**FIRST, "title": "Closing pack: send it", "builds_on": []}
    desk = session.desk()
    text, refused = session.call(desk, "write_cards", requirement_number=AGREED,
                                 cards=[FIRST, SECOND, third])

    assert not refused
    assert text.startswith("ONLY 2 OF 3 CARDS WERE WRITTEN")
    assert "- #1 Closing pack: collect the ledger lines" in text
    assert "- NOT written: Closing pack: write the CSV" in text
    assert "- #2 Closing pack: send it" in text
    assert [(a.written, a.on) for a in desk.acts()] == [(True, "#1"), (False, ""), (True, "#2")]
    assert [t.title for t in _board(session)] == [FIRST["title"], third["title"]]


def test_a_card_that_stands_on_one_not_written_is_not_written(session, monkeypatch):
    real = ProductModule._file_one

    def breaks_on_the_first(self, draft, *args, **kwargs):
        if draft.title == FIRST["title"]:
            raise RuntimeError("the tracker went away")
        return real(self, draft, *args, **kwargs)

    monkeypatch.setattr(ProductModule, "_file_one", breaks_on_the_first)
    desk = session.desk()
    text, refused = session.call(desk, "write_cards", requirement_number=AGREED,
                                 cards=[FIRST, SECOND])

    assert not refused and text.startswith("ONLY 0 OF 2 CARDS WERE WRITTEN")
    assert f"it is built on “{FIRST['title']}”, which was not written" in text
    assert [a.written for a in desk.acts()] == [False, False]
    assert _board(session) == []


@pytest.mark.parametrize("name", ["overview", "read_requirement"])
def test_reading_tools_leave_no_record_of_a_write(session, name):
    desk = session.desk()
    text, refused = session.call(desk, name, **({"number": AGREED} if name != "overview" else {}))
    assert not refused, text
    assert desk.acts() == [] and [c.tool for c in desk.calls()] == [name]
