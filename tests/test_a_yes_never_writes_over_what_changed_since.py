"""A yes given to a session of the product role writes what its person was shown, and never over
what changed since: the cards of the text of before, a card already being built, the text in the
repository, another person's request.

Played on the real module, a git repository and the local board, through the role's own tools.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from beeverforge.roles import waiting
from tests.a_product_session import ADMIN, ROOM, Session, git_bed  # noqa: F401
from tests.test_what_was_read_before_the_yes_decides_the_write import (  # noqa: F401
    FIRST,
    OTHER,
    SECOND,
    _by_hand,
    _card,
    _criteria,
    _numbers,
    _one,
    _proposed,
    _said_on,
    _starts,
    _with_its_card,
    session,
)


def _agrees_to_a_new_text(s: Session, number: int, *, person: str = ADMIN):
    """The role proposes `SECOND` in the place of requirement `number`: `(the desk, what it said)`."""
    desk = s.desk(person=person)
    s.wrote("one pack per client, please", person=person)
    said, refused = s.call(desk, "propose_requirement", title="Close pack",
                           why="finance closes the month", must_be_true=[SECOND],
                           replaces=number)
    assert not refused, said
    return desk


def _still_asked(s: Session, person: str = ADMIN) -> list:
    return waiting.waiting(s.project, person, ROOM)


def test_the_open_cards_of_the_text_of_before_are_stopped(session):
    number, ref = _with_its_card(session)

    session.yes(_agrees_to_a_new_text(session, number))

    assert SECOND in _one(session, number).body and FIRST not in _one(session, number).body
    assert _card(session, ref).earlier_text, "the card waits to be written again"


def test_a_card_being_built_is_never_changed(session, monkeypatch):
    number, ref = _with_its_card(session)
    _starts(session, monkeypatch, ref)
    before = _card(session, ref).raw

    session.yes(_agrees_to_a_new_text(session, number))

    assert SECOND in _one(session, number).body
    assert _card(session, ref).raw == before and _said_on(session, ref) == []


def test_a_card_that_started_after_it_was_shown_stops_the_write(session, monkeypatch):
    number, ref = _with_its_card(session)
    desk = _agrees_to_a_new_text(session, number)
    _starts(session, monkeypatch, ref)
    before = _card(session, ref).raw

    session.yes(desk)

    assert FIRST in _one(session, number).body and SECOND not in _one(session, number).body
    assert _card(session, ref).raw == before
    assert _still_asked(session), "the person is asked again"


def test_a_text_changed_by_hand_after_it_was_shown_is_not_written_over(session):
    number = _proposed(session)
    desk = _agrees_to_a_new_text(session, number)
    _by_hand(session, number, FIRST, "one pack per country")

    session.yes(desk)

    body = _one(session, number).body
    assert "one pack per country" in body and SECOND not in body
    assert _still_asked(session), "the person is asked again"


def test_one_persons_request_is_never_written_over_with_anothers_words(session):
    number = _proposed(session)
    was = _one(session, number)

    session.yes(_agrees_to_a_new_text(session, number, person=OTHER))

    now = _one(session, number)
    assert FIRST in now.body and SECOND not in now.body and now.asked_by == was.asked_by
    [new] = [n for n in _numbers(session) if n > number]
    assert SECOND in _one(session, new).body
