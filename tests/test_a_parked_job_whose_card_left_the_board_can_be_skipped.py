# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace


class _Tracker:
    def __init__(self, card: str) -> None:
        self.card = card
        self.states: list[tuple[str, object]] = []
        self.comments: list[tuple[str, str]] = []

    def get_ticket(self, ref):
        if self.card == "removed":
            raise KeyError(ref)
        closed = self.card in ("closed", "completed")
        # "completed" is GitHub's default close, what a person closing a card by hand gets
        return SimpleNamespace(state="closed" if closed else "open",
                               state_reason="completed" if self.card == "completed" else "",
                               title="the parked one", raw="", id=ref, labels=[])

    def set_state(self, ref, state, reason=None, **_kw):
        self.states.append((ref, state))

    def comment(self, ref, body):
        self.comments.append((ref, body))
