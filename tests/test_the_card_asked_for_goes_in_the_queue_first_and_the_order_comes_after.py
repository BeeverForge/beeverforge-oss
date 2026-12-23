# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import staging
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    ADMIN,
    ASKER,
    _board,
    _tracker,
)

ROOM = "the-room"


#: where what this person is asked waits, as a turn stages it
KEY = staging.key_for(ROOM, ADMIN)


QUEUE, BACKLOG = "TO-DO", "Backlog"


@pytest.fixture
def ready(monkeypatch):
    """THE START CHECK ANSWERS WHAT A TEST SAYS — the one part stood in for here, with its own
    tests: None for a card it finds ready, else the refusal. Which cards it was asked about."""
    asked: list[str] = []
    refuses: dict[str, str] = {}

    def verdict(self, card):
        from beeverforge.techlead.sight import NotReady

        ref = str(card.id).lstrip("#")
        asked.append(ref)
        if ref in refuses:
            return NotReady(ref=ref, title="", reason=refuses[ref], kinds=("not_ready",),
                            about=((),))
        return None

    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", verdict)
    return SimpleNamespace(asked=asked, refuses=refuses)


@pytest.fixture
def cards(deployment):
    """Four cards queued, in this order, and one in the backlog: `(the queued refs, the other)`."""
    refs = [_tracker(deployment).create_ticket(title=t, body="x", requester=ASKER).lstrip("#")
            for t in ("Invoices", "Reports", "Exports", "Imports", "Clean up the old records")]
    for ref in refs[:4]:
        assert _board(deployment).set_column(issue=ref, issue_url="", name=QUEUE)
    forget_board()
    return refs[:4], refs[4]


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging.forget(KEY)
    yield
    staging.forget(KEY)


class _Role(ProductModule):
    """The real module, whose role answers with the words a test writes — read by the role's own
    parser, so a marker is read the way the model's is."""

    def __init__(self, project, says: str):
        super().__init__(project, token="t")
        self.says = says

    def context(self):
        return SimpleNamespace(available=True, reason="", corpus=None)

    def answer(self, question, *, context="", conversation="", **_):
        return read_answer(self.says)


def _column_order(project, name: str) -> list[str]:
    return _board(project).items_in_status(name)


def _staged(project) -> dict | None:
    return staging.pending_for(KEY, project=project)
