"""What is handed to the Tech Lead, and the reason of a corrected wait, have the bound of the words
for a card's next run and reach where they are read whole.

SEEN IN USE. A role held to a shorter bound than the next step takes cuts what a person asked.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import pytest

from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.product import breaking
from beeverforge.roles import handing, outbox
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards
from tests.test_the_requester_asks_for_another_pass import _act
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    AGREED,
    TERMS,
    _run_order,
    call,
    card,
    handed,
    world,
    writes,
)
from tests.test_the_words_for_a_cards_next_run_have_one_bound import BOUND, _wording

LANGUAGES = ["en", "pt-BR"]


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _hand(world, words: str, found: str, **given):
    world.session.wrote(words)
    desk = world.session.desk(turn=f"h{len(world.orders)}")
    return call(world, desk, "hand_to_the_tech_lead", what_they_said=words,
                what_you_found=found, **given)


# ── a hand-over: their words and what was found ────────────────────────────────────────────────

@pytest.mark.parametrize("language", LANGUAGES)
def test_a_hand_over_at_the_bound_reaches_the_tech_leads_prompt_whole(handed, language):
    words, found = _wording(BOUND, language), _wording(BOUND, language).replace("END", "FIM")

    text, refused = _hand(handed, words, found, fault=True)

    assert not refused, text
    [order] = handed.orders
    [row] = outbox.rows(handed.project)
    assert (row["order"]["said"], row["order"]["found"]) == (words, found)
    _run_order(handed, writes(card()), order=order, language=language)
    told = handed.lead.runs[-1].message
    assert words in told and found in told


def test_a_hand_over_kept_behind_a_breakdown_is_started_with_the_words_whole(handed, monkeypatch):
    words, found = _wording(BOUND), _wording(BOUND).replace("END", "FIN")
    monkeypatch.setattr(breaking, "running_now", lambda project, number: number == AGREED)
    text, refused = _hand(handed, words, found, requirement_number=AGREED)
    assert not refused and not handed.orders, text

    monkeypatch.setattr(breaking, "running_now", lambda project, number: False)
    monkeypatch.setattr(breaking, "_a_change_at_work", lambda *_a: False)
    breaking.release_waiting(handed.project, AGREED)

    [order] = handed.orders
    assert (order["said"], order["found"]) == (words, found)


@pytest.mark.parametrize("which", ["words", "found"])
def test_a_hand_over_one_character_past_it_is_refused_with_both_sizes(handed, which):
    long, short = _wording(BOUND + 1), "the export has no tax column"
    words, found = (long, short) if which == "words" else (short, long)

    text, refused = _hand(handed, words, found)

    assert refused and str(BOUND + 1) in text and str(BOUND) in text.replace(str(BOUND + 1), "")
    assert not handed.orders and not outbox.rows(handed.project)
    assert handing.RUNNING not in text


# ── a proposal: what the role found for the Tech Lead ──────────────────────────────────────────

def _propose(world, found: str):
    world.session.wrote("I need the month's closing in one pack")
    desk = world.session.desk(turn="p1")
    return desk, call(world, desk, "propose_requirement", **TERMS, build=True,
                      for_the_tech_lead=found)


@pytest.mark.parametrize("language", LANGUAGES)
def test_what_was_found_for_a_proposal_reaches_the_tech_leads_prompt_whole(world, language):
    found = _wording(BOUND, language)
    desk, (text, refused) = _propose(world, found)
    assert not refused, text

    _after, did = world.session.yes(desk, "yes, please")

    assert did and did["outcome"] == "done", did
    [start] = world.started
    world.run(writes(card()), number=start["number"], language=language,
              for_the_tech_lead=start["for_the_tech_lead"])
    assert found in world.lead.runs[-1].message


def test_more_found_than_the_bound_for_a_proposal_is_refused_with_both_sizes(world):
    desk, (text, refused) = _propose(world, _wording(BOUND + 1))

    assert refused and str(BOUND + 1) in text and str(BOUND) in text.replace(str(BOUND + 1), "")
    assert not desk.proposals() and not world.started


# ── the reason of a corrected wait ─────────────────────────────────────────────────────────────

def _reason(chars: int, language: str) -> str:
    return " ".join(_wording(chars, language).splitlines())


def _correct(card_ref: str, other: str, reason: str):
    return _act("product_correct_split", who=ADMIN, project="acme", number=card_ref,
                depends_on=other, reason=reason, yes=True)


@pytest.mark.parametrize("language", LANGUAGES)
def test_the_reason_at_the_bound_is_written_and_read_whole_by_the_tech_lead(session, language):
    from beeverforge.techlead import sight

    first, second = _cards(session, "Rates: read the table", "Rates: show the table")
    reason = _reason(BOUND, language)

    out = _correct(second, first, reason)

    assert out.ok, out.message
    tracker = build_tracker(session.project)
    ticket = tracker.get_ticket(second)
    assert ticket.waits_decided.because == reason
    assert reason in sight.render_edges([ticket])
    assert any(reason in c.body for c in tracker.comments(f"#{second}"))


def test_a_longer_reason_is_refused_with_both_sizes_and_the_card_is_as_it_was(session):
    first, second = _cards(session, "Rates: read the table", "Rates: show the table")
    before = build_tracker(session.project).get_ticket(second).raw

    out = _correct(second, first, _reason(BOUND + 1, "en"))

    assert not out.ok and str(BOUND + 1) in out.message and str(BOUND) in out.message
    assert build_tracker(session.project).get_ticket(second).raw == before
