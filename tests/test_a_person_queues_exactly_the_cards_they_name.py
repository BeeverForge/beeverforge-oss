# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.product.board import forget_board
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ADMIN, _board, _tracker
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (
    ROOM,
    _Role,
)
from tests.the_chat_turn import chat_turn

READY = "## Objective\n\nAn analysis\n\n## Acceptance criteria\n\n- every rule is listed\n"


def _card(project, title: str, *, body: str = READY, waits: str = "", column: str = "") -> str:
    fence = f"---\ndepends_on: [{waits}]\n---\n" if waits else ""
    ref = _tracker(project).create_ticket(title=title, body=fence + body).lstrip("#")
    if column:
        assert _board(project).set_column(issue=ref, issue_url="", name=column)
    forget_board()
    return ref


class _NoPlan(_Role):
    """The real module, whose own proposal of what should start must never be asked for here."""

    def propose_queue(self, **_kw):
        raise AssertionError("the platform planned a queue over the cards the person named")


def _said(project, text: str, says, *, module=None) -> str:
    return str(chat_turn(project, text=text, user=ADMIN, thread=ROOM,
                         module=module or _NoPlan(project, says)))
