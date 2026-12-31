"""A card refused for its title leaves a record, and the limit is the same at every door.

A refusal of a tool that writes a card used to leave nothing: the audit of acts and the logs held
nothing, so nobody could count the refusals. And a breakdown wrote a title over the limit and only
warned, while a small change or a fault refused it. Now every door refuses it, says how long the
title was and what the limit is, and the audit keeps who, which tool, why and when — never the
card's text.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import json

import pytest

from beeverforge.observability import audit
from beeverforge.product.cards import TITLE_LIMIT
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401

AGREED = 1
SECRET = ("Closing pack: collect every ledger line of the salary of Maria Souza " * 2).strip()
CARD = {"title": SECRET,
        "objective": "Finance gets every ledger line of the month in one place.",
        "criteria": [{"must": "collecting a month with 3 lines returns 3 lines", "proof": "test"}]}


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _refusals() -> list[audit.AuditRecord]:
    return audit.records(action="role_tool_refused")


# ── criterion 2 and 3: one rule at every door, and the answer says the lengths ──────────────────

@pytest.mark.parametrize("more", [{"requirement_number": AGREED},
                                  {"requirement_number": AGREED, "fault": True},
                                  {}], ids=["breakdown", "fault", "small change"])
def test_every_door_that_writes_a_card_refuses_a_title_over_the_limit(session, more):
    text, refused = session.call(session.desk(), "write_cards", cards=[CARD], **more)
    assert refused
    assert f"the title has {len(SECRET)} characters; the limit is {TITLE_LIMIT}" in text
    assert session.board() == []


def test_a_card_whose_title_is_at_the_limit_is_written(session):
    text, refused = session.call(session.desk(), "write_cards", requirement_number=AGREED,
                                 cards=[{**CARD, "title": "t" * TITLE_LIMIT}])
    assert not refused, text
    assert len(session.board()) == 1


def test_correcting_a_card_to_a_title_over_the_limit_is_refused_the_same(session):
    desk = session.desk(turn="setup")
    text, refused = session.call(desk, "write_cards", requirement_number=AGREED, fault=True,
                                 cards=[{**CARD, "title": "short"}])
    assert not refused, text
    ref = next(a.on for a in desk.acts() if a.written)
    text, refused = session.call(session.desk(turn="t2"), "change_card", number=ref, title=SECRET)
    assert refused
    assert f"{len(SECRET)} characters" in text and f"limit is {TITLE_LIMIT}" in text


def test_the_page_of_limits_says_the_rule_every_door_applies():
    page = open("docs/reference/limits.md", encoding="utf-8").read()
    row = next(line for line in page.splitlines() if "product/cards.py::TITLE_LIMIT" in line
               and "a card's title" in line)
    assert "refused" in row and "shortened" not in row


# ── criterion 1: the refusal is kept in the audit ───────────────────────────────────────────────

def test_a_refusal_is_kept_with_who_which_tool_why_and_when_and_never_the_title(session):
    session.call(session.desk(person=ADMIN), "write_cards", cards=[CARD],
                 requirement_number=AGREED)
    (kept,) = _refusals()
    assert kept.actor_id == ADMIN and not kept.ok and kept.ts
    assert kept.params["tool"] == "write_cards"
    assert f"{len(SECRET)} characters" in kept.reason and f"limit is {TITLE_LIMIT}" in kept.reason
    assert list(kept.params["title_lengths"]) == [len(SECRET)]
    everything = json.dumps(kept.as_dict(), ensure_ascii=False)
    assert "Maria" not in everything and "ledger" not in everything


def test_a_call_that_is_not_refused_leaves_no_refusal(session):
    text, refused = session.call(session.desk(), "write_cards", requirement_number=AGREED,
                                 cards=[{**CARD, "title": "short"}])
    assert not refused, text
    assert _refusals() == []


def test_a_refusal_is_kept_even_when_the_audit_store_cannot_be_written(session, monkeypatch):
    def broken(*_a, **_k):
        raise OSError("disk full")

    monkeypatch.setattr(audit, "emit", broken)
    text, refused = session.call(session.desk(), "write_cards", cards=[CARD],
                                 requirement_number=AGREED)
    assert refused and "characters" in text      # the writer is still answered


def test_the_refused_card_is_kept_whole_in_the_turns_own_record(session):
    desk = session.desk()
    session.call(desk, "write_cards", cards=[CARD], requirement_number=AGREED)
    (call,) = [c for c in desk.calls() if c.tool == "write_cards"]
    assert call.refused and call.given["cards"][0]["title"] == SECRET
