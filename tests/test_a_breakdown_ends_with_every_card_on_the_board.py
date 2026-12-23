# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.product.triage import Ticket as BoardCard


class _Live:
    """A board that keeps what is written to it: the tracker the breakdown files in, and the read
    of the board (`tickets`)."""

    def __init__(self, *tickets):
        self.cards = {t.number: t for t in tickets}
        self.comments_on: dict[str, list[str]] = {}
        self.writes: list[str] = []

    def _at(self, ref) -> str:
        return str(ref).lstrip("#")

    def find_ticket(self, *, title):
        return next((f"#{n}" for n, t in self.cards.items()
                     if t.title == title and t.state == "open"), None)

    def create_ticket(self, *, title, body, **_kw):
        number = str(max((int(n) for n in self.cards), default=100) + 1)
        self.cards[number] = BoardCard(number=number, title=title, body=body, column="Backlog")
        return f"#{number}"

    def ticket_url(self, ref):
        return f"https://forge/a/b/issues/{self._at(ref)}"

    def get_ticket(self, ref):
        t = self.cards[self._at(ref)]
        return parse_ticket_body(id=f"#{t.number}", title=t.title, body=t.body,
                                 repo="a/b").model_copy(update={"state": t.state})

    def update_body(self, ref, body):
        self.writes.append(self._at(ref))
        self.cards[self._at(ref)] = self.cards[self._at(ref)].model_copy(update={"body": body})

    def comment(self, ref, body):
        self.comments_on.setdefault(self._at(ref), []).append(body)

    def comments(self, ref):
        return [SimpleNamespace(body=b) for b in self.comments_on.get(self._at(ref), [])]

    def read(self, **_kw):
        return list(self.cards.values()), ""

    def titled(self, title) -> str:
        return next(n for n, t in self.cards.items() if t.title == title)


@pytest.fixture(autouse=True)
def _a_door_of_this_tests(monkeypatch, tmp_path):
    """The card's door with the board the test keeps: nothing is placed, nothing is remembered."""
    import beeverforge.lifecycle as lifecycle
    from beeverforge.memory import store as loops

    kept: dict[str, list] = {}
    monkeypatch.setattr(loops, "read", lambda name, **_k: list(kept.get(name, [])))
    monkeypatch.setattr(loops, "write", lambda name, rows: kept.setdefault(name, []).extend(rows)
                        or True)

    def door(project, ref, event, *, by, facts, act=None, tracker=None, **_kw):
        answer = act() if act is not None else None
        if answer is None and facts.get("note"):
            tracker.comment(ref, facts["note"])
        return SimpleNamespace(refused="", answer=answer, unread=False,
                               outcome=lambda _name: "placed")

    monkeypatch.setattr(lifecycle, "transition", door)
