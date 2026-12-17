"""What the reply over a queue proposal says the proposal does is what the staged proposal does.

WHAT HAPPENED (a test product, one evening). In a reply whose wait and card were both refused, the
product owner's own sentence said "#41 goes to the end of the queue" right above the platform's
"#41 does not go in the queue". Every sentence about a card the reply's own act names was let
through as the proposal's, and never compared with what the proposal came to.

THE RULES.
  1. Once the proposal is staged, the reply's sentences are read against it: one that says a card
     goes in the queue when the staged proposal does not take it (refused, already where it was
     asked, taken up, beside a card that is not queued), or that gives a card a place the staged
     proposal does not give it, is not said. The platform's own sentence about that card, already
     in the reply, says what is so.
  2. A sentence that agrees with the proposal, one that says the card does NOT go, a question, and
     a sentence about anything else stay as they were.
"""
# ruff: noqa: F811 — `deployment`, `cards` and `ready` are fixtures, imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.product import board_claims
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _tracker,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    ROOM,
    _asked,
    _nothing_staged,
    _Role,
    _staged,
    cards,
    ready,
)
from tests.the_chat_turn import chat_turn

BODY = "## Objective\n\nCount the records.\n\n## Acceptance criteria\n\n- [ ] the count is shown\n"


def _waiting(*on: str) -> str:
    return f"---\ndepends_on: {json.dumps([f'#{n}' for n in on])}\n---\n\n{BODY}"


@pytest.fixture
def circle(deployment):
    """Two cards in the backlog, each waiting for the other: neither can go in the queue."""
    tracker = _tracker(deployment)
    one = tracker.create_ticket(title="Store the records", body=BODY).lstrip("#")
    two = tracker.create_ticket(title="Show the records", body=_waiting(one)).lstrip("#")
    tracker.update_body(f"#{one}", _waiting(two))
    return one, two


# ── 1. a card the proposal does not take ───────────────────────────────────────────────────────

def test_THE_CONVERSATION_a_card_the_proposal_refuses_is_not_said_to_go_in(deployment, circle):
    one, _two = circle

    reply = _asked(deployment, f"Põe o #{one} no fim da fila",
                   f"Combinado. O #{one} vai para o fim da fila.\n[[FILA: {one}]]")

    assert _staged(deployment) is None
    assert f"#{one} não entra na fila" in reply, reply
    assert "vai para o fim da fila" not in reply, reply
    assert reply.startswith("Combinado."), reply


class _Says(_Role):
    """The role, answering each time it is asked with the next of the replies a test writes."""

    def __init__(self, project, *says: str):
        super().__init__(project, says[0])
        self.replies = list(says)

    def answer(self, question, *, context="", conversation="", **_):
        return read_answer(self.replies.pop(0) if len(self.replies) > 1 else self.replies[0])


def test_THE_CONVERSATION_beside_a_refused_wait_too(deployment, circle, cards):
    """The wait was refused, the role wrote its reply again with the card alone, and the card was
    refused too: its sentence stood above the platform's."""
    one, _two = circle
    _queued, other = cards
    first = (f"#{other} waits for itself, and #{one} goes to the end of the queue.\n"
             f"[[ESPERA: {other}; {other}]]\n[[FILA: {one}]]")
    again = f"Understood. #{one} goes to the end of the queue.\n[[FILA: {one}]]"

    reply = str(chat_turn(deployment, text="Put it at the end and make it wait", user=ADMIN,
                          thread=ROOM, module=_Says(deployment, first, again)))

    assert f"#{one} does not go in the queue" in reply, reply
    assert "goes to the end of the queue" not in reply and "Understood." in reply, reply


def test_a_card_already_where_it_was_asked_is_not_said_to_be_put_there(deployment, cards, ready):
    queued, _other = cards

    reply = _asked(deployment, "Put it first",
                   f"Right away: I will put #{queued[0]} first in the queue.\n"
                   f"[[FILA: {queued[0]}; primeiro]]")

    assert _staged(deployment) is None
    assert reply == f"#{queued[0]} is already first in the queue, so nothing changes.", reply


def test_a_card_the_factory_took_up_is_not_said_to_go_in(deployment, cards, ready):
    _queued, other = cards
    assert _board(deployment).set_column(issue=other, issue_url="", name="In progress")

    reply = _asked(deployment, "Queue it", f"#{other} goes in the queue now.\n[[FILA: {other}]]")

    assert _staged(deployment) is None
    assert "goes in the queue now" not in reply, reply


# ── 1. a place the proposal does not give ──────────────────────────────────────────────────────

def test_a_place_the_proposal_does_not_give_is_not_said(deployment, cards, ready):
    _queued, other = cards

    reply = _asked(deployment, "Queue it", f"Done deal. #{other} goes first in the queue.\n"
                                           f"[[FILA: {other}]]")

    assert _staged(deployment)["numbers"] == [other]
    assert "goes first" not in reply and reply.startswith("Done deal."), reply
    assert f"I will put #{other} in the queue, after the cards already there." in reply, reply


# ── 2. what agrees with the proposal stays ─────────────────────────────────────────────────────

@pytest.mark.parametrize("said, place", [
    ("#{o} goes at the end of the queue.", ""),
    ("#{o} goes first in the queue.", "primeiro"),
    ("O #{o} entra na fila em primeiro lugar.", "primeiro"),
    ("#{o} goes in the queue right after #{q0}.", "depois de {q0}"),
    ("#{o} goes in the queue right before #{q1}.", "antes de {q1}"),
    ("#{o} goes first, right before #{q0}.", "primeiro"),
])
def test_a_sentence_that_agrees_with_the_proposal_stays(deployment, cards, ready, said, place):
    queued, other = cards
    text = said.format(o=other, q0=queued[0], q1=queued[1])

    reply = _asked(deployment, "Queue it",
                   f"{text}\n[[FILA: {other}; {place.format(q0=queued[0], q1=queued[1])}]]")

    assert _staged(deployment)["numbers"] == [other]
    assert reply.startswith(text), reply


@pytest.mark.parametrize("said", [
    "#{o} does not go in the queue: it waits for #{t}.",
    "Should #{o} go first?",
    "#{o} counts the records.",
])
def test_a_sentence_that_says_it_does_not_go_or_asks_or_is_about_something_else_stays(
        deployment, circle, said):
    one, two = circle
    text = said.format(o=one, t=two)

    reply = _asked(deployment, "Queue it", f"{text}\n[[FILA: {one}]]")

    assert reply.startswith(text), reply


# ── the reading, on its own ────────────────────────────────────────────────────────────────────

def test_cards_of_one_move_after_each_other_agree_with_it():
    moves = [{"numbers": ["3", "4"], "place": "after", "anchor": "2"}]
    text = "#3 goes right after #2, and #4 right after #3, in the queue."

    assert board_claims.as_staged(text, [{"numbers": "3, 4"}], moves) == text


def test_a_sentence_of_a_card_no_act_named_is_not_read():
    moves = [{"numbers": ["3"], "place": "add", "anchor": ""}]
    text = "#9 goes first in the queue, and that is the board's business."

    assert board_claims.as_staged(text, [{"numbers": "3"}], moves) == text
