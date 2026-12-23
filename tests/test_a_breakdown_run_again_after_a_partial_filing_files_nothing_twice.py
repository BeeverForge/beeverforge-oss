# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.lifecycle import record
from beeverforge.observability.metrics import InMemoryMetricsSink
from beeverforge.product.role import IssueDraft
from tests.test_a_refused_front_files_its_dependents_as_waiting import _module  # noqa: F401 — imported from here by another test

ALPHA, BETA, GAMMA = ("Store every delivered version", "Show the history of versions",
                      "Export the list of clients")


@pytest.fixture(autouse=True)
def _the_record(monkeypatch):
    """A deployment's store that keeps a card's record, shared by the door and by what reads it."""
    sink = InMemoryMetricsSink()
    monkeypatch.setattr(record, "keyed_sink", lambda: sink)
    return sink


class _Killed(BaseException):
    """The worker going away: nothing in the module may catch it."""


class _Forge:
    """A tracker and its board that outlive a killed run, as the real ones do."""

    def __init__(self):
        self.cards: list[SimpleNamespace] = []
        self.placed: list[tuple[str, str]] = []
        self.die_on_create_number: int | None = None
        self.die_before_placing: str | None = None
        self.die_before_the_door: bool = False
        self.queued_by_a_person: set[str] = set()

    # tracker
    def find_ticket(self, *, title: str):
        found = [c for c in self.cards if c.title == title and c.state == "open"]
        return found[-1].number if found else None

    def create_ticket(self, *, title: str, body: str, **_kw) -> str:
        if self.die_on_create_number == len(self.cards) + 1:
            raise _Killed
        number = f"#{100 + len(self.cards) + 1}"
        self.cards.append(SimpleNamespace(number=number, title=title, body=body, state="open"))
        return number

    def ticket_url(self, ref: str) -> str:
        return f"https://forge/a/b/issues/{ref.lstrip('#')}"

    def get_ticket(self, ref: str):
        if self.die_before_the_door:
            raise _Killed
        card = next((c for c in self.cards if c.number == ref), None)
        return SimpleNamespace(title=card.title if card else "", id=ref,
                               state=card.state if card else "open",
                               raw=card.body if card else "")

    def comment(self, *_a, **_k):
        return None

    # board
    def add_item(self, *, issue_url):
        return True

    def set_column(self, *, issue, issue_url, name):
        if self.die_before_placing == issue:
            raise _Killed
        self.placed.append((issue, name))
        return True

    def read(self, **_k):
        """The board as the module reads it: a card's number bare (`101`), as vendors give it."""
        return [SimpleNamespace(number=c.number.lstrip("#"), title=c.title, body=c.body,
                                state=c.state, column=getattr(c, "column", ""))
                for c in self.cards], ""

    @property
    def titles(self) -> list[str]:
        return [c.title for c in self.cards]


def _front(title: str, **kw) -> IssueDraft:
    return IssueDraft(title=title, objective="o", acceptance_criteria=["an observable criterion"],
                      proves_with=["test"], cites=66, builds_on=[], depends_on=[], **kw)
