"""The product role changes what a card waits for, and sees what a wait stands on.

SEEN IN USE. A person said yes to a card's wait being corrected, and the role answered that nothing it
had could change it: the tool that corrects a card took its title, its objective and its criteria, and
not what it waits for. The correction was not needed either: the card waited for one that had been
split, the factory already followed the parts, and the role was shown only the number.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _card(session: Session, title: str) -> str:
    """One more card in the backlog, under its own title."""
    text, refused = session.call(session.desk(turn=f"card {title}"), "write_cards",
                                 cards=[{**CARD, "title": title}], fault=True,
                                 requirement_number=AGREED)
    assert not refused, text
    return f"#{next(t.number for t in _board(session) if t.title == title)}"


#: what the person wrote: a wait is their decision, and this names no card, so they read it first
SAID = "that is what it waits for"


@pytest.fixture(autouse=True)
def _they_said_it(session):
    session.wrote(SAID)


def _waits(session: Session, ref: str) -> list[str]:
    return session.desk(turn="look").module(fresh=True).waits_held(ref.lstrip("#"))


def _body(session: Session, ref: str) -> str:
    return next(t.body for t in _board(session) if str(t.number) == ref.lstrip("#"))




def _made_to_wait(session: Session, card: str, waits: list[str], turn: str) -> None:
    desk = session.desk(turn=turn)
    text, refused = session.call(desk, "change_card", number=card, waits_for=waits)
    assert not refused, text
    session.yes(desk)
    assert _waits(session, card) == [w.lstrip("#") for w in waits]


def test_a_wait_is_taken_off(session):
    first, card = _card(session, "Card A"), _card(session, "Card B")
    _made_to_wait(session, card, [first], "m2")
    _made_to_wait(session, card, [], "m3")
    assert "Nothing." in session.call(session.desk(turn="m4"), "read_card", number=card)[0].split(
        "## What it waits for, as the board is now", 1)[1].split("## What happened")[0]


def test_a_wait_that_closes_a_circle_or_names_no_card_is_refused_and_nothing_changes(session):
    first, card = _card(session, "Card A"), _card(session, "Card B")
    _made_to_wait(session, card, [first], "m2")
    for wait in (card, "#88"):
        desk = session.desk(turn=f"on {wait}")
        text, refused = session.call(desk, "change_card", number=first, waits_for=[wait])
        assert refused and text.startswith(f"What {first} waits for was not changed:"), text
        assert _waits(session, first) == [], "refused before it is shown"






def test_a_part_that_cannot_be_written_refuses_all_of_it_before_any_is(session):
    """The wait used to be written and the rest refused beside it."""
    first, card = _card(session, "Card A"), _card(session, "Card B")
    session.wrote(f"{card} waits for {first}")
    desk = session.desk(turn="m3")
    text, refused = session.call(desk, "change_card", number=card, waits_for=[first],
                                 criteria=[{"must": "x"}])
    assert refused and "Nothing was changed" in text and _waits(session, card) == []
    assert desk.acts() == []


def test_reading_a_card_says_what_it_waits_for_and_follows_a_split_to_its_parts(session):
    """The card said it waited for one that had been split, the factory already waited for the
    parts, and the role offered to correct the wait and raised a question to the operators. Each
    wait is said as the factory reads it (`test_the_product_role_tells_each_wait_as_the_factory_
    reads_it.py` holds the waits only a person ends)."""
    from tests.test_the_product_role_tells_each_wait_as_the_factory_reads_it import _split

    card = _card(session, "Closing pack")
    nothing, _ = session.call(session.desk(turn="m1"), "read_card", number=card)
    assert "## What it waits for, as the board is now\n\nNothing." in nothing

    whole, _parts = _split(session, "Import the ledger", "Read the file", "Check the lines")
    _made_to_wait(session, card, [f"#{whole}"], "m2")
    text, _ = session.call(session.desk(turn="m3"), "read_card", number=card)
    said = text.split("## What it waits for, as the board is now", 1)[1].split("## What happened")[0]
    assert f"#{whole}" in said
    assert "split into other cards. It starts by itself once every one of them is delivered" in said
