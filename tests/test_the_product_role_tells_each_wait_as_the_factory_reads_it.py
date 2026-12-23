"""What a card waits for is told to the role as the factory reads each wait, by the reading the
pickup decides with, in the factory's own words (#1276, ADR-0061).

SEEN IN REVIEW. `read_card` said of every wait "the factory follows this by itself, with nobody
asking", a wait on a card closed without being delivered included, whose rule is the opposite: only a
person ends it. A role told so leaves a card that never starts and tells the person nothing needs
doing.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.board import forget_board
from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _card(session: Session, title: str) -> str:
    text, refused = session.call(session.desk(turn=f"card {title}"), "write_cards",
                                 cards=[{**CARD, "title": title}], fault=True,
                                 requirement_number=AGREED)
    assert not refused, text
    return next(str(t.number) for t in _board(session) if t.title == title)


def _tracker(session: Session):
    return session.desk().module(fresh=True)._tracker()


def _waits_for(session: Session, card: str, *waits: str) -> None:
    """What `card` waits for, written on it as the board's own edit writes it."""
    body = next(t.body for t in _board(session) if str(t.number) == card)
    listed = "\n".join(f"- '{w}'" for w in waits)
    _tracker(session).update_body(card, body.replace("depends_on: []", f"depends_on:\n{listed}"))
    forget_board()


def _waits(session: Session, card: str) -> str:
    text, _ = session.call(session.desk(turn=f"read {card}"), "read_card", number=card)
    return text.split("## What it waits for, as the board is now", 1)[1].split("## What happened")[0]


def _split(session: Session, title: str, *parts: str) -> tuple[str, list[str]]:
    """A card split as the factory splits one: its parts titled and linked to it, and it closed."""
    whole = _card(session, title)
    made = [_card(session, f"{p} [auto-split of #{whole}]") for p in parts]
    for part in made:
        _tracker(session).link_child(whole, part)
    _tracker(session).close_ticket(whole, "split", delivered=False)
    forget_board()
    return whole, made


def test_a_wait_on_a_card_closed_without_delivery_is_one_only_a_person_ends(session):
    gone, card = _card(session, "Card gone"), _card(session, "Closing pack")
    _waits_for(session, card, f"#{gone}")
    _tracker(session).close_ticket(gone, "not planned", delivered=False)
    forget_board()
    said = _waits(session, card)
    assert "closed without being delivered" in said and "ONLY A PERSON ENDS THIS WAIT" in said
    assert "by itself" not in said, said


def test_a_split_whose_part_was_closed_without_delivery_is_one_only_a_person_ends(session):
    whole, (one, two) = _split(session, "Import the ledger", "Read the file", "Check the lines")
    card = _card(session, "Closing pack")
    _waits_for(session, card, f"#{whole}")
    _tracker(session).close_ticket(one, "delivered", delivered=True)
    _tracker(session).close_ticket(two, "not planned", delivered=False)
    forget_board()
    said = _waits(session, card)
    assert f"#{two}, a part of #{whole}" in said and "ONLY A PERSON ENDS THIS WAIT" in said, said


def test_a_split_whose_parts_are_open_is_followed_by_the_factory(session):
    whole, _parts = _split(session, "Import the ledger", "Read the file", "Check the lines")
    card = _card(session, "Closing pack")
    _waits_for(session, card, f"#{whole}")
    said = _waits(session, card)
    assert "split into other cards. It starts by itself once every one of them is delivered" in said
    assert "ONLY A PERSON" not in said


def test_an_open_wait_a_delivered_one_and_one_nobody_can_find(session):
    first, done, card = _card(session, "Card A"), _card(session, "Card B"), _card(session, "Pack")
    _tracker(session).close_ticket(done, "delivered", delivered=True)
    _waits_for(session, card, f"#{first}", f"#{done}", "#99")
    forget_board()
    said = _waits(session, card)
    assert f"#{first} “Card A”: open, in Backlog. The card starts by itself once it is delivered." \
        in said
    assert f"#{done} “Card B”: delivered." in said
    assert "#99" in said and "not found" in said and "ONLY A PERSON ENDS THIS WAIT" in said


def test_a_wait_written_in_words_that_name_no_card_is_said_as_that(session):
    card = _card(session, "Pack")
    _waits_for(session, card, "card 1 — the list")
    said = _waits(session, card)
    assert "Written in words that name no card: “card 1 — the list”" in said
    assert "Nothing." not in said


def test_a_card_that_waits_for_nothing_says_so(session):
    assert _waits(session, _card(session, "Pack")).strip() == "Nothing."


def test_the_tech_lead_reads_the_same_words_when_it_looks_at_the_card(session, monkeypatch):
    """The Tech Lead's `look` reads a card through the product's `read_card`: the role that acts on
    a dead wait is told it is one."""
    from beeverforge.roles import techlead_tools

    gone, card = _card(session, "Card gone"), _card(session, "Closing pack")
    _waits_for(session, card, f"#{gone}")
    _tracker(session).close_ticket(gone, "not planned", delivered=False)
    forget_board()
    monkeypatch.setattr(techlead_tools, "_job", lambda desk, ref: {})
    monkeypatch.setattr(techlead_tools, "_pr_of", lambda desk, ref, job: None)
    looked = techlead_tools.look(session.desk(), card)
    assert "ONLY A PERSON ENDS THIS WAIT" in looked and "closed without being delivered" in looked


def test_a_part_of_a_split_card_renamed_keeps_its_mark_and_the_wait_on_the_split_holds(session):
    """The first independent review (F1.7): a part renamed with `change_card` lost its mark, and
    the waiter read no part where the factory still followed one."""
    whole, (one, _two) = _split(session, "Import the ledger", "Read the file", "Check the lines")
    card = _card(session, "Closing pack")
    _waits_for(session, card, f"#{whole}")
    session.wrote("call the first part: read the ledger file")
    desk = session.desk(turn="rename")
    _, refused = session.call(desk, "change_card", number=one, title="Read the ledger file")
    assert not refused
    session.yes(desk)       # their message named no card, so they read it first
    renamed = next(t.title for t in _board(session) if str(t.number) == one)
    assert renamed == f"Read the ledger file [auto-split of #{whole}]", renamed
    assert "split into other cards. It starts by itself once every one of them is delivered" \
        in _waits(session, card)
