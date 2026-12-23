"""A turn that is run again recognises a write by WHAT IT ACTS ON, not by its prose (ADR-0061): the
same card, requirement or proposal with a full stop more is the same act, and a list of cards with
other titles than the ones an earlier attempt wrote is looked at before anything more is written.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.roles.tools import PARTS as TOOLS
from tests.a_product_session import git_bed, session  # noqa: F401

CARD = {"title": "Reports: the total filter keeps its choice",
        "objective": "Finance keeps the filter they chose when they open the report again.",
        "criteria": [{"must": "choosing a total and opening the report again shows that total",
                      "proof": "test"}]}


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _cut_and_run_again(session, name: str, first: dict, again: dict, *, turn: str = "m1"):
    one = session.desk(turn=turn)
    text, refused = session.call(one, name, **first)
    assert not refused, text
    other = session.desk(turn=turn)
    return session.call(other, name, **again), other


def test_the_same_cards_in_other_words_are_not_written_again(session):
    session.wrote("o filtro do total perde a escolha")
    first = {"cards": [CARD], "fault": True}
    second = {"cards": [{**CARD, "objective": CARD["objective"] + " Soon.",
                         "criteria": [{"must": CARD["criteria"][0]["must"] + ".",
                                       "proof": "test"}]}], "fault": True}
    (text, refused), _ = _cut_and_run_again(session, "write_cards", first, second)
    assert not refused and text.startswith("This was already done")
    assert len(session.board()) == 1


def test_other_titles_after_cards_were_written_are_looked_at_first_and_then_written(session):
    session.wrote("o filtro do total perde a escolha")
    first = {"cards": [CARD], "fault": True}
    reworded = {"cards": [{**CARD, "title": "Reports: the total filter remembers its choice"}],
                "fault": True}
    session.call(session.desk(turn="m1"), "write_cards", **first)
    desk = session.desk(turn="m1")                 # run again: the same hands answer both calls
    hands = session.hands(desk)
    tool = next(t for t in TOOLS if t.name == "write_cards")
    text, refused = hands.call(tool, reworded)
    assert not refused and "other titles" in text and CARD["title"] in text
    assert len(session.board()) == 1, "one message, one card, not two"
    text, refused = hands.call(tool, reworded)
    assert not refused and len(session.board()) == 2, "asked again after being told, it is meant"




def test_a_write_whose_words_look_like_a_credential_is_known_when_run_again(session):
    session.wrote("o login aceita qualquer senha")
    card = {**CARD, "title": "Login: a wrong password is refused",
            "criteria": [{"must": "signing in with password: hunter2secret is refused with a "
                                  "message", "proof": "test"}]}
    first = session.desk(turn="m1")
    text, refused = session.call(first, "write_cards", cards=[card], fault=True)
    assert not refused, text
    again = session.desk(turn="m1")
    assert again.earlier("write_cards", {"cards": [card], "fault": True}) is not None
