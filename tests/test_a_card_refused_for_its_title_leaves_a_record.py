"""A card refused for its title leaves a record, and the limit is the same at every door.

A refusal of a tool that writes a card used to leave nothing: the audit of acts and the logs held
nothing, so nobody could count the refusals. And a breakdown wrote a title over the limit and only
warned, while a small change or a fault refused it. Now every door refuses it, says how long the
title was and what the limit is, and the audit keeps who, which tool, why and when — never the
card's text.
"""

from __future__ import annotations

import json

import pytest

from beeverforge.observability import audit
from beeverforge.product.cards import TITLE_LIMIT
from beeverforge.roles import hands
from tests.a_product_session import ADMIN, git_bed, session
from tests.a_techlead_session import floor

__all__ = ["floor", "git_bed", "session"]  # the fixtures, imported by name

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
    before = [(t.title, t.body) for t in session.board()]
    text, refused = session.call(session.desk(turn="t2"), "change_card", number=ref, title=SECRET)
    assert refused
    assert f"{len(SECRET)} characters" in text and f"limit is {TITLE_LIMIT}" in text
    assert [(t.title, t.body) for t in session.board()] == before


def _a_card(session, title: str = "short") -> str:
    desk = session.desk(turn="setup")
    text, refused = session.call(desk, "write_cards", requirement_number=AGREED, fault=True,
                                 cards=[{**CARD, "title": title}])
    assert not refused, text
    return str(next(a.on for a in desk.acts() if a.written)).lstrip("#")


def _title(session, ref: str) -> str:
    return next(t.title for t in session.board() if str(t.number) == ref)


@pytest.mark.parametrize("original", ["The first title", "The first part [auto-split of #7]"])
@pytest.mark.parametrize("suffix", [
    " [auto-split of #", " [auto-split of #7", " [auto-split of #]",
    " [auto-split of # [auto-split of #7]", " [auto-split of #7 and more words [draft]"])
def test_an_incomplete_split_mark_is_part_of_the_written_title(session, original, suffix):
    ref = _a_card(session, original)
    session.wrote(f"change the title of card #{ref}")
    given = "t" * TITLE_LIMIT + suffix
    text, refused = session.call(session.desk(turn="t2"), "change_card", number=ref, title=given)
    assert refused and f"The title has {len(given)} characters" in text
    assert _title(session, ref) == original
    (kept,) = _refusals()
    assert list(kept.params["title_lengths"]) == [len(given)]


@pytest.mark.parametrize("parent", ["CONT-412", "REQ-12", "acme/web#3"])
def test_a_complete_split_marker_keeps_the_trackers_own_reference(parent):
    from beeverforge.roles.product_tools import title_as_written

    assert title_as_written(f"first [auto-split of #{parent}] part") == "first part"


@pytest.mark.parametrize("given, length", [
    ("t" * TITLE_LIMIT, TITLE_LIMIT),
    ("t" * TITLE_LIMIT + " [auto-split of #7]", TITLE_LIMIT),
    ("t" * (TITLE_LIMIT + 1), TITLE_LIMIT + 1),
    ("t" * (TITLE_LIMIT + 1) + " [auto-split of #7]", TITLE_LIMIT + 1)])
def test_a_part_of_a_split_is_measured_without_the_platforms_mark(session, given, length):
    ref = _a_card(session, "The first part [auto-split of #7]")
    session.wrote(f"call the first part of it, card #{ref}, by its new name")
    desk = session.desk(turn="t2")
    text, refused = session.call(desk, "change_card", number=ref, title=given)
    if length <= TITLE_LIMIT:
        assert not refused, text
        if _title(session, ref).startswith("The first part"):
            session.yes(desk)       # their message did not carry the title, so they read it first
        assert _title(session, ref) == "t" * TITLE_LIMIT + " [auto-split of #7]"
        return
    assert refused and f"The title has {length} characters" in text
    (kept,) = _refusals()
    assert list(kept.params["title_lengths"]) == [length]


def test_the_tech_leads_correction_refuses_a_title_over_the_limit_and_writes_nothing(floor):
    ref = _a_card(floor.session)
    before = next(t for t in floor.session.board() if str(t.number) == ref)
    floor.call("look", number=ref)
    text, refused = floor.call("correct_card", number=ref, why="clearer", title=SECRET,
                               objective="Another objective, which is not written either.")
    assert refused
    assert f"The title has {len(SECRET)} characters; the limit is {TITLE_LIMIT}" in text
    after = next(t for t in floor.session.board() if str(t.number) == ref)
    assert (after.title, after.body) == (before.title, before.body)
    (kept,) = _refusals()
    assert kept.params["tool"] == "correct_card"
    assert list(kept.params["title_lengths"]) == [len(SECRET)]
    assert "Maria" not in json.dumps(kept.as_dict(), ensure_ascii=False)


def test_the_tech_leads_correction_writes_a_title_at_the_limit(floor):
    ref = _a_card(floor.session)
    floor.call("look", number=ref)
    text, refused = floor.call("correct_card", number=ref, why="clearer", title="t" * TITLE_LIMIT)
    assert not refused, text
    assert _title(floor.session, ref) == "t" * TITLE_LIMIT


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_a_card_filed_directly_is_told_both_lengths_too(session, language):
    module = session.desk().module()
    module.project = module.project.model_copy(update={"language": language})
    for made in (module.file_ticket(title=SECRET, described="What it does.", reported_by=ADMIN),
                 module.file_defect(title=SECRET, restated="It fails.", reported_by=ADMIN,
                                    violates=None)):
        assert not made.ok
        assert str(len(SECRET)) in made.detail and str(TITLE_LIMIT) in made.detail
    assert session.board() == []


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


def test_a_refused_correction_is_kept_the_same(session):
    ref = _a_card(session)
    session.call(session.desk(turn="t2", person=ADMIN), "change_card", number=ref, title=SECRET)
    (kept,) = _refusals()
    assert kept.actor_id == ADMIN and kept.params["tool"] == "change_card"
    assert list(kept.params["title_lengths"]) == [len(SECRET)]
    assert f"{len(SECRET)} characters" in kept.reason
    assert "Maria" not in json.dumps(kept.as_dict(), ensure_ascii=False)


@pytest.mark.parametrize("more", [
    {"title": "short", "labels": ["Maria Souza's salary"]},
    {"title": "short", "labels": ["Maria"]},
    {"title": "short", "waits_for": ["the salary of\nMaria Souza"]},
    {"title": "Collect ” the salary of Maria Souza, and every ledger line of the month after it"},
    {"title": "short", "criteria": [{"must": "it adds up", "proof": "Maria reads her salary"}]},
], ids=["label", "short label", "wait", "a closing quote in the title", "a proof in words"])
def test_no_text_of_the_card_reaches_the_audit_quoted_or_not(session, more):
    text, refused = session.call(session.desk(), "write_cards", requirement_number=AGREED,
                                 cards=[{**CARD, **more, "repository": "nobody/declared-this"}])
    assert refused, text
    (kept,) = _refusals()
    everything = json.dumps(kept.as_dict(), ensure_ascii=False)
    assert "Maria" not in everything and "salary" not in everything
    assert kept.reason.startswith("NOTHING was written.")      # why is still said


def test_a_credential_across_the_bound_is_scrubbed_before_the_cut():
    token = "ghp_" + "a1B2" * 9
    kept = hands._without_the_text("x " * 295 + token, {"title": "short"})
    assert len(kept) <= 600 and "ghp_a1" not in kept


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
