"""A write that was made is never answered as if nothing were known of it (#1276, ADR-0061).

SEEN IN A REVIEW. The tracker stopped answering just after the write: the decision was in the
requirement, the wait on the card, the requirement withdrawn, and each tool said "the board could
not be read, nothing is known about it", as a refusal, with no act for the platform to show. Every
tool that writes is walked here, with the board gone from the moment its verb has written; and what
happens when the worker itself goes, half-way through a yes, is the last part.

ALSO HERE: what is refused is refused before the first write, at once, and a thing asked twice is
said as there already.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.module import ProductModule
from tests.a_product_session import ADMIN, Session, a_session, git_bed, session  # noqa: F401
from tests.test_a_sessions_reply_is_held_against_what_happened import Scripted, turn
from tests.test_the_product_roles_tools_refuse_before_they_write import (
    AGREED,
    CARD,
    TERMS,
)


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _a_card(session: Session, title: str) -> str:
    made = session.desk().module(fresh=True).file_ticket(
        title=title, described="Finance needs it in the export.", reported_by=ADMIN)
    assert made.ok, made.detail
    return str(made.ref).lstrip("#")


def _the_board_goes_after(monkeypatch, verb: str) -> dict:
    """The board cannot be read from the moment the module's `verb` has written."""
    state = {"down": False, "wrote": 0}
    real_verb, real_read = getattr(ProductModule, verb), ProductModule._read_board

    def did(self, *a, **k):
        out = real_verb(self, *a, **k)
        state.update(down=True, wrote=state["wrote"] + 1)
        return out

    def read(self, *a, **k):
        return ([], "the tracker timed out") if state["down"] else real_read(self, *a, **k)

    monkeypatch.setattr(ProductModule, verb, did)
    monkeypatch.setattr(ProductModule, "_read_board", read)
    return state


#: every tool that writes → `(the module's verb, their message, what it is called with, the act)`.
#: `{a}`, `{b}` are two cards, `{n}` a requirement written and not agreed.
WRITING = {
    "record_decision": ("record_decision", "REQ-0001: the pack is a PDF",
                        {"requirement_number": AGREED, "decision": "the pack is a PDF"},
                        "decision"),
    "change_card waits": ("correct_split", "#{b} waits for #{a}",
                          {"number": "{b}", "waits_for": ["#{a}"]}, "waits"),
    "change_card text": ("correct_card", "rename #{a}: Export the VAT rate",
                         {"number": "{a}", "title": "Export the VAT rate"}, "correct"),
    "close_card": ("close_card", "close #{a}", {"number": "{a}", "why": "not wanted"}, "close"),
    "order_cards": ("reorder", "#{b} first, then #{a}", {"cards": ["{b}", "{a}"]}, "reorder"),
    "record_requirement": ("accept", "I accept REQ-{n:04d}", {"requirement_number": "{n}"},
                           "accept"),
    "withdraw_requirement": ("drop", "withdraw REQ-{n:04d}", {"number": "{n}", "why": "no"},
                             "drop"),
    "mark_replaced": ("supersede", "REQ-0001 was replaced by REQ-{n:04d}",
                      {"number": AGREED, "by": "{n}"}, "supersede"),
    "remember": ("note_fact", "note that the year ends in March",
                 {"kind": "business", "term": "Fiscal year", "fact": "It ends in March."}, "fact"),
    "propose_requirement": ("propose", "we need a pack", {**TERMS, "cards": [CARD]}, "accept"),
    "write_cards": ("file_ticket", "write it", {"cards": [CARD]}, "ticket"),
}


def _filled(given, **names):
    if isinstance(given, dict):
        return {k: _filled(v, **names) for k, v in given.items()}
    if isinstance(given, list):
        return [_filled(v, **names) for v in given]
    if given == "{n}":
        return names["n"]
    return given.format(**names) if isinstance(given, str) and "{" in given else given






# ── refused before the first write, and at once ─────────────────────────────────────────────────











# ── the worker goes half-way through a yes ──────────────────────────────────────────────────────

def _shown_to_close(session: Session) -> tuple[str, object]:
    card = _a_card(session, "One")
    session.wrote("is it still wanted?")
    desk = session.desk(turn="asks")
    session.call(desk, "close_card", number=card, why="not wanted")
    return card, desk








# ── what comes after the first write of a yes ───────────────────────────────────────────────────

def _raises(*_a, **_k):
    raise AttributeError("'NoneType' object has no attribute 'by_number'")


def _a_proposal_shown(session: Session, harness: Scripted):
    return turn(session, harness, "finance closes the month by hand, we need a monthly closing pack")


