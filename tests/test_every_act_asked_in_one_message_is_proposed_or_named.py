"""Every act a person asks for in one message is proposed, or named with why it is not.

WHAT HAPPENED (a test product). One message decided what a card waits for, a wait that closed a
circle, and asked for another card to go in the queue. The reply answered the wait alone and put
the queue off with a sentence that was not true — "I can only propose one thing at a time" — when
what cards wait for and the cards put in the queue are one proposal. The cards to queue reach the
proposal only through a marker the model writes, and the rule it read, "ONE ACT PER REPLY", let it
drop one.

THE RULES.
  1. The role is told to write a marker for EVERY act asked for, and never to say it can do only one
     thing at a time: the platform stages what one proposal holds and says what waits.
  2. The platform reads the person's message for the cards it asks to put in the queue, and compares
     them with what the reply staged. A reply that left one out is written again, once, told which;
     still left out, the card is named under the proposal, with why.
  3. An act one proposal cannot hold beside the one staged is named, each by what it would have done,
     with that reason; the role's own "one at a time" is never said.
"""

# ruff: noqa: F811 — `board` and friends are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import acts, queueing
from beeverforge.product.role import read_answer
from tests.test_a_batch_of_decisions_is_one_proposal import (  # noqa: F401
    _clean_stage,
    _Project,
    _say,
    _staged,
)
from tests.test_a_confirmed_decision_is_written_or_the_reply_says_it_was_not import (  # noqa: F401
    _Holds,
    board,
)

WAIT_AND_QUEUE = "#301 waits for #401. And put #302 in the queue."
PUT_OFF = ("Noted what #301 waits for. I can only propose one thing at a time, so the queue comes "
           "next.\n[[ESPERA: 301; 401; the report needs the data]]")
BOTH = ("Noted what #301 waits for, and #302 goes in the queue.\n"
        "[[ESPERA: 301; 401; the report needs the data]]\n[[FILA: 302]]")


class _Twice(_Holds):
    """A role that writes `first`, and `again` once the platform sends its reply back."""

    def __init__(self, first: str, again: str, **kw) -> None:
        super().__init__(first, **kw)
        self.again, self.notes = again, []

    def answer(self, question, **kw):
        said = str(kw.get("conversation") or "") + str(kw.get("elsewhere") or "")
        if "NOT SENT" in said:
            self.notes.append(said)
            return read_answer(self.again)
        return read_answer(self.said)


# ── 1. what the role is told ───────────────────────────────────────────────────────────────────

def test_the_role_is_told_every_act_has_its_marker_and_never_one_at_a_time():
    grammar = acts.grammar("facts")
    inline = acts.inline()

    for said in (grammar, inline):
        assert "ONE ACT PER REPLY" not in said
        assert "end with the first" not in said
        assert "EVERY ACT THEY ASKED FOR" in said, said
        assert "one thing at a time" in said and "never" in said.lower()


# ── 2. the platform compares the cards asked for with what was staged ──────────────────────────

@pytest.mark.parametrize("text, cards", [
    (WAIT_AND_QUEUE, ["302"]),
    ("O #301 espera pelo #401, e põe o #302 na fila.", ["302"]),
    ("põe o 14 e o 15 na fila", ["14", "15"]),
    ("Put #14 in the queue, right after #7.", ["14"]),
    ("Mete o #30 na fila depois do #12.", ["30"]),
    ("Start with #20.", ["20"]), ("Começa pelo #20.", ["20"]),
    ("Can you put #14 first in the queue?", ["14"]), ("Podes pôr o #14 na fila?", ["14"]),
    ("Queue CONT-14 and CONT-15 at the end.", ["CONT-14", "CONT-15"]),
    ("Put acme/web#3 in the queue.", ["acme/web#3"]),
])
def test_the_cards_a_message_asks_to_queue_are_read(text, cards):
    assert queueing.asked_to_queue(text) == cards


@pytest.mark.parametrize("text", [
    "Should #14 go in the queue?", "Não ponhas o #14 na fila.", "Põe os 3 cartões na fila.",
    "#12 waits for #7.", "What is in the queue?", "The queue has #14 first.",
    "Put #9 first, then #3.", "Coloca o #9 em primeiro lugar.",
])
def test_a_mention_a_question_or_a_count_asks_for_no_card(text):
    assert queueing.asked_to_queue(text) == []


def test_THE_CONVERSATION_a_queue_the_reply_put_off_is_asked_again_and_proposed_with_the_wait(
        board):
    module = _Twice(PUT_OFF, BOTH)

    shown = _say(module, WAIT_AND_QUEUE)

    entry = _staged()
    assert entry and entry["kind"] == "together", (entry, shown)
    assert "#401" in shown and "#302" in shown, shown
    assert len(module.notes) == 1 and "#302" in module.notes[0], module.notes
    assert "one thing at a time" not in shown, shown


def test_still_left_out_it_is_named_under_the_proposal_with_why(board):
    module = _Twice(PUT_OFF, PUT_OFF)

    shown = _say(module, WAIT_AND_QUEUE)

    assert _staged()["kind"] == "waits", _staged()
    assert "one thing at a time" not in shown, shown
    assert "#302" in shown and "my reply did not prepare it" in shown, shown


def test_one_card_of_two_left_out_beside_the_wait_is_named_under_the_proposal_of_both(board):
    module = _Twice(BOTH, BOTH)

    shown = _say(module, "#301 waits for #401. And put #302 and #303 in the queue.")

    assert _staged()["kind"] == "together", _staged()
    assert len(module.notes) == 1 and "#303" in module.notes[0], module.notes
    assert "put #303 in the queue, which you asked for" in shown, shown


def test_the_cards_asked_for_and_staged_say_nothing_more(board):
    module = _Twice(BOTH, PUT_OFF)

    shown = _say(module, WAIT_AND_QUEUE)

    assert _staged()["kind"] == "together" and module.notes == [], shown
    assert "did not prepare" not in shown and "Not in this proposal" not in shown, shown


# ── 3. what one proposal cannot hold is named, with why ────────────────────────────────────────

def test_an_act_one_proposal_cannot_hold_beside_another_is_named_by_what_it_would_do(board):
    module = _Twice("Noted, and let us start.\n[[ESPERA: 301; 401]]\n[[FILA]]", "")

    shown = _say(module, "#301 waits for #401, and let us go on")

    assert _staged()["kind"] == "waits", _staged()
    assert "Not in this proposal: start the agreed work" in shown, shown
    assert "one proposal holds one kind of decision" in shown, shown


def test_a_queue_beside_another_kind_of_act_is_named_with_its_cards():
    answer = read_answer("Done.\n[[FECHAR: #40]]\n[[FILA: 302; primeiro]]")

    assert answer.gesture == "close" and answer.queue_acts == [], answer
    assert answer.acts_left == ["queue"], answer
    assert [a["numbers"] for a in answer.queue_left] == ["302"], answer


def test_the_roles_own_one_at_a_time_is_never_said(board):
    module = _Twice("Two things at once. Só posso propor uma coisa de cada vez.\n"
                    "[[ESPERA: 301; 401]]\n[[FILA: 302]]", "")

    shown = _say(module, "o #301 espera pelo #401 e põe o #302 na fila")

    assert "uma coisa de cada vez" not in shown and "Two things at once." in shown, shown
    assert _staged()["kind"] == "together", _staged()
