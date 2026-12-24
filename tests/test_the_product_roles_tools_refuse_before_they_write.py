"""Every refusal of the product role's tools, and what is left on the board when one is made
(#1276, ADR-0061): the words are not theirs, they came before the terms went out, the person may
not, the proposal was never shown here or is already recorded, the requirement is not agreed, a card
cannot be built, a card is unknown, a card is taken up.

A REFUSAL IS AN ANSWER THE ROLE READS IN THE SAME TURN, and it is made before anything is written:
each test says what it refused and then looks at the board and the corpus, which are as they were.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product.role import ProductAnswer, RequirementDraft
from beeverforge.roles import waiting
from tests.a_product_session import ADMIN, OUTSIDER, Session, git_bed, session  # noqa: F401

TERMS = {"title": "Monthly closing pack", "why": "Finance closes the month by hand today.",
         "must_be_true": ["closing the month produces one pack with every ledger line"]}
CARD = {"title": "Closing pack: collect the ledger lines",
        "objective": "Finance gets every ledger line of the month in one place.",
        "criteria": [{"must": "collecting a month with 3 lines returns 3 lines", "proof": "test"}]}
#: the agreed requirement the context repository starts with
AGREED = 1


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _board(session: Session) -> list:
    return session.board()


def _a_card(session: Session, **more) -> str:
    """A card written through the tool, as a fault: the board holds it in the backlog."""
    desk = session.desk(turn="setup")
    text, refused = session.call(desk, "write_cards", cards=[{**CARD, **more}], fault=True,
                                 requirement_number=AGREED)
    assert not refused, text
    return next(a.on for a in desk.acts() if a.written)


def _a_proposed_requirement(session: Session) -> int:
    """A requirement written and NOT agreed, as a person's own request is recorded."""
    made = session.desk().module(fresh=True).propose(
        ProductAnswer(ok=True, draft=RequirementDraft(
            title="Not agreed yet", why="because", must_be_true=["it holds"])),
        actor=ADMIN, asked_by=ADMIN, date="2026-12-18", source="test", on_own_behalf=True)
    assert made.ok, made.detail
    return int(made.number)


def _proposal_shown(session: Session, turn: str = "p") -> int:
    desk = session.desk(turn=turn)
    text, refused = session.call(desk, "propose_requirement", **TERMS)
    assert not refused, text
    waiting.mark_shown(desk.project, desk.turn, desk._now().timestamp())
    return max(desk.proposals())


# ── whose words ─────────────────────────────────────────────────────────────────────────────────











def test_a_fault_that_belongs_to_no_requirement_is_written_with_its_proofs(session):
    """A test that fails by chance, a broken page nobody specified: nothing to cite, still work."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body

    desk = session.desk(turn="t1", person="ana")
    text, refused = session.call(desk, "write_cards", cards=[CARD], fault=True)
    assert not refused, text
    [card] = session.board()
    read = parse_ticket_body(id="", title="", body=card.body, repo="")
    assert [c.verified_by for c in read.acceptance_criteria] == [
        c["proof"] for c in CARD["criteria"]]




# ── who may ─────────────────────────────────────────────────────────────────────────────────────

WRITING = [
    ("record_requirement", {"requirement_number": AGREED}),
    ("write_cards", {"cards": [CARD], "requirement_number": AGREED}),
    ("record_decision", {"requirement_number": AGREED, "decision": "x"}),
    ("change_card", {"number": "1", "title": "x"}),
    ("start_work", {"cards": ["1"]}),
    ("close_card", {"number": "1", "why": "x"}),
]








# ── what was proposed and shown ─────────────────────────────────────────────────────────────────











# ── the requirement behind the cards ────────────────────────────────────────────────────────────

def test_cards_are_not_written_for_a_requirement_nobody_agreed_to(session):
    proposed = _a_proposed_requirement(session)
    text, refused = session.call(session.desk(), "write_cards", cards=[CARD],
                                 requirement_number=proposed)
    assert refused and f"REQ-{proposed:04d} is proposed, not agreed" in text
    assert _board(session) == []


def test_cards_are_not_written_for_a_requirement_that_does_not_exist(session):
    text, refused = session.call(session.desk(), "write_cards", cards=[CARD],
                                 requirement_number=77)
    assert refused and "There is no requirement 77" in text and _board(session) == []


# ── a card that cannot be built ─────────────────────────────────────────────────────────────────

def test_when_a_card_cannot_be_built_nothing_is_written_and_every_problem_is_named(session):
    good = CARD
    no_proof = {**CARD, "title": "The second", "criteria": [
        {"must": "the pack has a header", "proof": "it will feel right"}]}
    waits = {**CARD, "title": "The third", "builds_on": [3], "waits_for": ["#99"]}
    text, refused = session.call(session.desk(), "write_cards", cards=[good, no_proof, waits],
                                 requirement_number=AGREED)
    assert refused and text.startswith("NOTHING was written")
    assert "card 2 “The second”" in text
    assert "builds_on [3]" in text and "waits_for ['#99']" in text and "card 3" in text
    assert "card 1" not in text
    assert _board(session) == []


def test_a_card_missing_its_parts_is_named_with_what_is_missing(session):
    text, refused = session.call(session.desk(), "write_cards", requirement_number=AGREED,
                                 cards=[{"title": "x", "objective": "y", "criteria": []},
                                        {"title": "z", "criteria": [{"must": "a"}]}])
    assert refused and "card 1 has no criteria" in text
    assert "card 2 has no `objective`" in text and "criterion 1: give `must` and `proof`" in text
    assert _board(session) == []


def test_an_empty_list_of_cards_is_refused(session):
    text, refused = session.call(session.desk(), "write_cards", cards=[],
                                 requirement_number=AGREED)
    assert refused and "No card was given" in text


# ── what is not a refusal ───────────────────────────────────────────────────────────────────────

def test_a_title_over_eighty_characters_is_a_warning_and_the_card_is_written(session):
    long = "Closing pack: collect every ledger line of the month from every entity " * 2
    assert len(long) > 80
    text, refused = session.call(session.desk(), "write_cards", requirement_number=AGREED,
                                 cards=[{**CARD, "title": long}])
    assert not refused, text
    assert "Warning, card 1" in text and "over 80 characters" in text
    assert len(_board(session)) == 1


def test_an_interface_criterion_proved_by_a_component_test_is_not_refused_for_a_missing_browser(
        session):
    screen = {**CARD, "criteria": [{"must": "the Close button on the closing page is shown in "
                                    "blue", "proof": "test"}]}
    text, refused = session.call(session.desk(), "write_cards", cards=[screen],
                                 requirement_number=AGREED)
    assert not refused, text
    assert len(_board(session)) == 1


def test_a_gate_a_card_names_that_the_project_lacks_still_refuses(session):
    """What a card DECLARES is a fact, and is not among the two that are let through."""
    named = {**CARD, "criteria": [{"must": "the closing page looks right", "proof": "gate:e2e"}]}
    text, refused = session.call(session.desk(), "write_cards", cards=[named],
                                 requirement_number=AGREED)
    assert refused and "Nothing can prove" in text
    assert _board(session) == []


# ── unknown and taken-up cards ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("tool, given", [
    ("read_card", {"number": "88"}),
    ("change_card", {"number": "88", "title": "x"}),
    ("close_card", {"number": "88", "why": "x"}),
    ("start_work", {"cards": ["88"]}),
])
def test_a_card_that_is_not_on_the_board_is_refused_by_name(session, tool, given):
    session.wrote("yes")
    text, refused = session.call(session.desk(), tool, **given)
    assert refused and "#88" in text and "no card" in text.lower()


def test_a_card_the_factory_took_up_is_not_changed_and_the_platforms_reason_is_given(session):
    card = _a_card(session)
    ref = card.lstrip("#")
    desk = session.desk(turn="m2")
    from beeverforge.adapters.board import build_board

    assert build_board(session.project).set_column(issue=ref, issue_url="", name="In progress")
    from beeverforge.product.board import forget_board

    forget_board()
    text, refused = session.call(desk, "change_card", number=card, title="A new title")
    assert refused and text.startswith(f"{card} was not changed:")
    assert "In progress" in text
    assert [t.title for t in _board(session)] == [CARD["title"]]
