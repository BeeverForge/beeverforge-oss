"""What the start of a card asks of a person is put in front of them WITH its start, and a start
that their yes could not give is not shown at all (#1276).

SEEN IN A REHEARSAL: "it may go ahead, I check by hand what it says". The role answered that the
check by hand was foreseen, only the queue was shown, they said yes, and the start was refused: a
person must accept verifying it by hand. They had just said so.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import readiness
from tests.a_product_session import ADMIN, Session, a_session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board

BY_HAND = {**CARD, "title": "My bookings: a calendar file", "criteria": [
    {"must": "each booking has a button that downloads a calendar file", "proof": "manual-verify"}]}


@pytest.fixture(autouse=True)
def _the_start_check_asks_only_for_their_word(monkeypatch):
    """The start check as it stands for these cards: it refuses one nobody accepted."""
    class No:
        def __init__(self, ref):
            self.ref, self.title, self.kinds, self.about = ref, "", ("manual_verify_unaccepted",), ()
            self.reason = "a person must accept verifying this by hand"

    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: (
        No(str(card.id).lstrip("#")) if readiness.awaits_acceptance(card) else None))


def _written(session: Session, *cards: dict, by: str = ADMIN) -> list[str]:
    """Cards of `by`'s, with nothing left in front of anybody."""
    before = {str(t.number) for t in _board(session)}
    session.wrote("we need these", person=by)
    text, refused = session.call(session.desk(turn="writes", person=by), "write_cards",
                                 cards=list(cards), fault=True, requirement_number=AGREED)
    assert not refused, text
    return sorted((str(t.number) for t in _board(session) if str(t.number) not in before), key=int)


def _queued(session: Session) -> set[str]:
    return {str(t.number) for t in _board(session) if str(t.column or "") == "TO-DO"}


def _accepted_by(session: Session, ref: str) -> str:
    return str(session.desk().module(fresh=True)._tracker().get_ticket(
        ref).manual_verify_accepted_by or "")








