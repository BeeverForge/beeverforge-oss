"""A card that another card already waits for BY ITS TITLE cannot be written to wait for that card:
the circle closes through the title as it would through a number.

WHAT HAPPENED (a test product, one evening). A card waited on a part not filed yet, by the part's
title. A card was then opened under that very title, waiting for the first one, and the board showed
the circle at once (#2 → #3 → #2). The rule every door asks (`waits_written.a_wait_refused`) judged
the new card as one nothing could be waiting for, and followed only waits written as numbers; the
board, which resolves a wait on a part's title to the card carrying it, saw what the rule did not.

THE RULES.
  1. A card opened, or edited — its text, or its title and its text — that adds a wait closing a
     circle through a wait on ITS OWN title is refused in the words of every door that refuses a
     circle, and nothing is written.
  2. The title is read as the board reads it (`circles.of_the_board`): only a part of the same
     requirement, and only where no other card carries the title. A title nobody waits for, or a
     wait that closes nothing, is written as before.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.contracts.waiting import section
from tests.test_every_door_that_writes_a_wait_asks_the_one_rule import (  # noqa: F401
    TEXT,
    _act,
    _as_it_is,
    _opened,
    _text,
    _the_rules_words,
    _tracker,
    deployment,
)

PART = "Export the records"


def _waits_on_the_title(title: str = PART) -> str:
    """A card that waits on a part not filed yet, by its title, as a breakdown files one."""
    done = _act("card_create", title="Show the records", body=TEXT + section(title))
    assert done.ok, done.message
    return str(done.data["issue"])


def _count(project) -> int:
    return len(_tracker(project).list_tickets(state="all") or [])


# ── 1. opened ────────────────────────────────────────────────────────────────────────────────────

def test_THE_CONVERSATION_a_card_opened_under_a_title_waited_for_cannot_wait_for_its_waiter(
        deployment):
    waiting = _waits_on_the_title()
    listed = _count(deployment)

    out = _act("card_create", title=PART, body=_text(waiting))

    assert not out.ok and out.code == "invalid", out
    assert out.message == _the_rules_words(
        f"“{PART}”", f"{waiting}, which already waits for it (“{PART}” → {waiting} → “{PART}”)"), \
        out.message
    assert _count(deployment) == listed, "the card was opened"


def test_the_title_is_compared_as_the_board_compares_it(deployment):
    waiting = _waits_on_the_title()

    out = _act("card_create", title="  export THE records ", body=_text(waiting))

    assert not out.ok and "already waits for it" in out.message, out.message


# ── 1. edited ────────────────────────────────────────────────────────────────────────────────────

def test_a_card_renamed_to_a_title_waited_for_cannot_wait_for_its_waiter(deployment):
    waiting = _waits_on_the_title()
    other = _opened("Count the rows")
    before = _as_it_is(deployment, other)

    out = _act("card_edit", issue=other, title=PART, body=_text(waiting))

    assert not out.ok and out.code == "invalid", out
    assert f"{waiting}, which already waits for it ({other} → {waiting} → {other})" in out.message, \
        out.message
    assert _as_it_is(deployment, other) == before
    assert _tracker(deployment).get_ticket(other).title == "Count the rows"


def test_a_card_that_carries_the_title_already_cannot_wait_for_its_waiter(deployment):
    waiting = _waits_on_the_title()
    carrier = _opened(PART)

    out = _act("card_edit", issue=carrier, body=_text(waiting))

    assert not out.ok and "already waits for it" in out.message, out.message


# ── 2. what closes nothing ───────────────────────────────────────────────────────────────────────

def test_a_title_nobody_waits_for_is_opened_waiting(deployment):
    waiting = _waits_on_the_title()

    new = _opened("Archive the records", waiting)

    assert [str(w) for w in _tracker(deployment).get_ticket(new).depends_on] == [waiting]


def test_a_card_opened_under_the_title_with_no_wait_is_opened(deployment):
    _waits_on_the_title()

    assert _opened(PART)


@pytest.mark.parametrize("carriers", [1], ids=["another-card-carries-it"])
def test_a_title_another_card_carries_already_is_that_cards(deployment, carriers):
    """Two cards with the title: the board cannot say which the wait means, and holds the wait as
    one nobody could place; the rule reads it the same way, so the second is opened."""
    waiting = _waits_on_the_title()
    _opened(PART)

    new = _opened(PART, waiting)

    assert [str(w) for w in _tracker(deployment).get_ticket(new).depends_on] == [waiting]
