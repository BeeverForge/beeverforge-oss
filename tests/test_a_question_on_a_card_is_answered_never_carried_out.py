# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from types import SimpleNamespace

from beeverforge.techlead import comments
from tests.test_a_persons_comment_on_a_card_is_answered_on_the_card import SINCE, said

QUESTION = "Question: why did this card go back to the Backlog?"


#: The free reply's answer — and the order to queue the card it hands back with it.
ANSWER = "It went back because its last run ended without delivering."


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
