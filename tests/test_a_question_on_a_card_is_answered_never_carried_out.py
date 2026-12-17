"""A comment the order reader did not read as an order is answered, and nothing is carried out.

SEEN ON A LIVE CHECK: a product admin asked on a card whose last run ended without delivering
"Question: why did this card go back to the Backlog?". The order reader of the Tech Lead's answer
read no order in it, as it should. The free reply was then still offered the queue's order for
every kind of card a comment can lift — and told "Nobody has started this card", which was false
for a card that ran and ended. Its answer handed the order back, and the platform carried it out:
the card was queued on a question.

THE RULE, held here: where the order reader ran (a held card), what it read is the whole of what
the comment orders, and the free reply carries out nothing. The free reply is the reader of an
order only on a card nothing ever held (`not_started`), and what it is told of the card there is
true. On every other kind it is told that its answer carries nothing out, and how a person asks
for what they want; whatever order its answer hands back is never carried out.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from beeverforge.techlead import comments
from tests.test_a_persons_comment_on_a_card_is_answered_on_the_card import SINCE, said

QUESTION = "Question: why did this card go back to the Backlog?"
#: The free reply's answer — and the order to queue the card it hands back with it.
ANSWER = "It went back because its last run ended without delivering."
#: Every kind a comment is answered on by the free reply — the parked and the unread have their
#: own answers, and nothing the reply says is carried out on them either.
ANSWERED_KINDS = tuple(k for k in card_state.KINDS
                       if k not in (card_state.PARKED, card_state.UNREADABLE))


class _Recorded:
    """A world whose every act is recorded, its free reply handing back the queue's order."""

    def __init__(self, kind: str, *, held: bool, orders=comments.Orders()):  # noqa: B008 — frozen
        self.kind, self.held, self.orders = kind, held, orders
        self.acts: list[str] = []
        self.asked: list[str] = []
        self.offered: list[tuple[str, ...]] = []
        self.prompts: list[str] = []

    def world(self) -> comments.World:
        def done(act):
            def it(pending):
                self.acts.append(act)
                return True, "Done."
            return it

        def may(pending, act):
            self.asked.append(act)
            return ""

        def reply(prompt, can):
            self.prompts.append(prompt)
            self.offered.append(tuple(can))
            return ANSWER, comments._START

        return comments.World(
            state_of=lambda card: SimpleNamespace(kind=self.kind),
            lifted=lambda card, pending: self.held, reply=reply,
            orders=lambda pending, need, question, options: self.orders, may=may,
            start=done(comments.QUEUE), send_back=done(comments.PASS),
            go_on=lambda pending: (self.acts.append(comments.GO_ON) or True, "Done."),
            choose=lambda pending, option: (self.acts.append(comments.CHOOSE) or True, "Done."),
            merge=done(comments.MERGE), instructed=lambda pending: True)


def _reply(world: _Recorded, body: str = QUESTION, *, author: str = "po-admin-12"):
    [one] = comments.people_said("12", [said(author, body)], answered=set(), since=SINCE)
    return comments.reply_to(SimpleNamespace(name="acme", language="en"), world.world(), one)


def test_THE_CHECK_an_admins_question_on_an_ended_card_queues_nothing():
    world = _Recorded(card_state.ENDED, held=True)
    got = _reply(world)

    assert world.acts == [] and comments.QUEUE not in world.asked, world.acts
    assert got.outcome == "answered" and comments._START not in got.text, got
    assert world.offered == [()], "the free reply was offered an order the order reader did not read"


@pytest.mark.parametrize("kind", comments._LIFTABLE)
def test_a_question_the_order_reader_read_queues_nothing_on_any_kind_it_can_lift(kind):
    world = _Recorded(kind, held=True)
    got = _reply(world)

    assert world.acts == [] and got.outcome == "answered", (world.acts, got)
    assert "Nobody has started" not in world.prompts[0]


@pytest.mark.parametrize("kind", [k for k in ANSWERED_KINDS if k != card_state.NOT_STARTED])
@pytest.mark.parametrize("held", [True, False], ids=["held", "not held"])
def test_the_free_reply_carries_nothing_out_on_any_card_but_one_nothing_holds(kind, held):
    """Every act the free reply could take: on every kind but `not_started`, none."""
    world = _Recorded(kind, held=held)
    got = _reply(world)

    assert world.acts == [] and got.outcome == "answered", (world.acts, got)
    assert world.offered == [()], world.offered
    assert comments._START not in world.prompts[0]


@pytest.mark.parametrize("kind", [k for k in ANSWERED_KINDS if k != card_state.NOT_STARTED])
def test_the_reply_is_told_it_carries_nothing_out_and_how_to_ask(kind):
    world = _Recorded(kind, held=True)
    _reply(world)

    assert comments._CARRIES_NOTHING_OUT in world.prompts[0]


def test_on_a_card_nothing_holds_the_reply_reads_the_order_and_what_it_is_told_is_true():
    """The one card where the free reply is the order's reader: what it hands back is asked of the
    writer's permission and carried out, as before; it is never told nobody started the card."""
    world = _Recorded(card_state.NOT_STARTED, held=False)
    got = _reply(world, "Go ahead with this one.")

    assert world.offered == [(comments._START,)] and world.asked == [comments.QUEUE]
    assert world.acts == [comments.QUEUE] and got.outcome == "queued", (world.acts, got)
    assert "Nobody has started" not in world.prompts[0]
    assert comments._CARRIES_NOTHING_OUT not in world.prompts[0]


def test_an_order_the_order_reader_read_is_carried_out_as_before():
    world = _Recorded(card_state.ENDED, held=True, orders=comments.Orders(go_on=True))
    got = _reply(world, "The spreadsheet is in the shared folder now; run it again.")

    assert world.acts == [comments.QUEUE] and got.outcome == "queued", (world.acts, got)
    assert world.prompts == [], "the free reply was asked on top of the order reader"
