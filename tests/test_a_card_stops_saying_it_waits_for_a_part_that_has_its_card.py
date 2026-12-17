"""A card stops saying it builds on a part "not filed yet" when that part has a card, open or closed.

SEEN ON A DEPLOYMENT: three cards, closed and delivered for days, still ended with "This card builds
on '…', a part of the same requirement that is not filed yet. Do not start it before that one is."
The part had had cards for days. Only a card that was still waiting was ever settled
(`unfiled_waits.settle` looks at open cards), so the sentence of a card that had been built outlived
its wait for ever, and whoever read the closed card read something false.

What these pin, through the real plan over a board and the card's own write: every card that carries
the sentence, closed and open alike, is brought up to date when the part has a card — the sentence
names the card, and is gone when the requirement is out of force; it is written once, a few at a
time in a round, and recorded on the card as the platform's with why; and a closed card stays closed.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import waiting
from beeverforge.product import unfiled_waits
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.triage import Ticket as BoardCard
from tests.test_a_breakdown_ends_with_every_card_on_the_board import _Live
from tests.test_a_wait_in_words_for_a_part_follows_the_requirement_that_replaced_it import (  # noqa: F401
    _a_door_of_this_tests,
)

REQ = 15
PART = "Receive the live updates of a request from the assignment on"


def _corpus(status: str = "accepted") -> Corpus:
    return Corpus(requirements=[Requirement(number=REQ, slug="r", path="requirements/15.md",
                                            status=status)])


def _card(number: str, title: str, *, on: str = "", state: str = "open",
          column: str = "Backlog") -> BoardCard:
    body = (f"## Objective\n\n{title}\n\n## Acceptance criteria\n\n- [ ] it can be seen\n\n"
            f"## Source\n\nExecutes **REQ-{REQ:04d}**\n") + waiting.section(on)
    return BoardCard(number=number, title=title, body=body, column=column, state=state)


@pytest.fixture
def platform(monkeypatch):
    """The platform's round over a board a test keeps, and what its door was asked."""
    from beeverforge import lifecycle
    from beeverforge.product import board as product_board
    from beeverforge.techlead import conversation

    seen = SimpleNamespace(moves=[], corpus=_corpus(), outcomes={})

    def over(*cards: BoardCard) -> _Live:
        live = _Live(*cards)
        live.project = SimpleNamespace(name="acme", language="en",
                                       forge=SimpleNamespace(repo="a/b", kind="github"))

        def door(project, ref, event, *, by, why="", facts, act=None, **_kw):
            seen.moves.append((ref, event.value, by, why))
            answer = act() if act is not None else None
            return SimpleNamespace(refused="", answer=answer, unread=False)

        monkeypatch.setattr(lifecycle, "transition", door)
        monkeypatch.setattr(product_board, "read_board", lambda p, **_k: live.read())
        monkeypatch.setattr(product_board, "stages_for", lambda p, t: {
            "Backlog": "backlog", "In progress": "in_progress", "Done": "done"})
        monkeypatch.setattr(conversation, "tracker_for", lambda p: live)
        monkeypatch.setattr(unfiled_waits, "_requirements_of",
                            lambda p: unfiled_waits.known_to(seen.corpus))
        monkeypatch.setattr("beeverforge.product.unfiled.outcomes", lambda p: seen.outcomes)
        return live

    seen.over = over
    return seen


def _says(live: _Live, number: str) -> str:
    return live.cards[number].body


def _round(live: _Live) -> list:
    return unfiled_waits.amend_by_the_platform(live.project)


def test_a_closed_card_and_an_open_one_say_the_card_the_part_has_now(platform):
    live = platform.over(
        _card("57", "Show the live queue", on=PART, state="closed", column="Done"),
        _card("58", "Show the live request", on=PART, column="In progress"),
        _card("70", PART))

    done = _round(live)

    assert sorted(one.card for one in done) == ["#57", "#58"]
    for number in ("57", "58"):
        assert "is filed as #70" in _says(live, number) and PART in _says(live, number)
        assert "not filed yet" not in _says(live, number) and waiting.title_in(_says(live, number)) == ""
        assert "## Objective" in _says(live, number) and "## Source" in _says(live, number)


def test_a_closed_card_stays_closed_and_unmoved(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    _round(live)

    assert live.cards["57"].state == "closed" and live.cards["57"].column == "Done"
    [(ref, event, _by, _why)] = platform.moves
    assert (ref, event) == ("#57", "amended"), "the closed card was written through a move"


def test_the_change_is_recorded_as_the_platforms_with_why(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    _round(live)

    [(_ref, _event, by, why)] = platform.moves
    assert by == "the platform" and PART in why and "#70" in why


def test_a_second_round_changes_nothing(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    _round(live)
    writes, moves = list(live.writes), list(platform.moves)

    assert _round(live) == []
    assert live.writes == writes and platform.moves == moves


def test_a_part_with_two_cards_is_never_guessed_between(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART), _card("71", PART))

    assert _round(live) == [] and live.writes == []
    assert waiting.title_in(_says(live, "57")) == PART


def test_a_part_nobody_has_a_card_for_keeps_its_sentence(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"))

    assert _round(live) == [] and live.writes == []


def test_the_card_a_breakdown_says_covers_the_part_is_the_one_named(platform):
    platform.outcomes = {REQ: [{"front": PART, "outcome": "covered", "ref": "#9",
                                "criterion": "x"}]}
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("9", "Assignment notices"))

    _round(live)
    assert "is filed as #9" in _says(live, "57")


def test_the_sentence_goes_when_the_requirement_goes_out_of_force(platform):
    platform.corpus = _corpus("superseded")
    live = platform.over(
        _card("57", "Show the live queue", on=PART, state="closed", column="Done"),
        _card("58", "Show the live request", on=PART, column="In progress"))

    done = _round(live)

    assert sorted(one.card for one in done) == ["#57", "#58"]
    for number in ("57", "58"):
        assert waiting.title_in(_says(live, number)) == "" and "not filed" not in _says(live, number)
        assert "is filed as" not in _says(live, number)
        assert "## Objective" in _says(live, number)
    [(_, _, _, why), *_] = platform.moves
    assert "out of force" in why


def test_one_round_rewrites_a_bounded_number_of_cards(platform):
    cards = [_card(str(100 + i), f"Card {i}", on=PART, state="closed", column="Done")
             for i in range(unfiled_waits.AMENDED_PER_ROUND + 5)]
    live = platform.over(*cards, _card("70", PART))

    assert len(_round(live)) == unfiled_waits.AMENDED_PER_ROUND
    assert len(_round(live)) == 5 and _round(live) == []


def test_a_card_that_changed_meanwhile_is_left_as_it_is(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    found = unfiled_waits.stale(list(live.cards.values()), known=unfiled_waits.known_to(
        platform.corpus), covered={}, stages={"Done": "done"})
    live.cards["57"] = live.cards["57"].model_copy(update={"body": waiting.without(
        live.cards["57"].body)})

    assert unfiled_waits.amend(live.project, found, tracker=live) == [] and live.writes == []


def test_the_hourly_round_brings_closed_cards_up_to_date(platform):
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))

    unfiled_waits.settle_by_the_platform(live.project)

    assert "is filed as #70" in _says(live, "57")


def test_a_card_in_the_queue_is_left_to_the_settle_that_writes_its_wait(platform):
    live = platform.over(_card("58", "Show the live request", on=PART), _card("70", PART))

    assert _round(live) == [] and live.writes == []
    assert waiting.title_in(_says(live, "58")) == PART


def test_a_breakdown_that_gives_the_part_its_card_brings_the_closed_cards_up_to_date(platform):
    from beeverforge.product.module import _the_sentences_are_amended

    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    module = SimpleNamespace(project=live.project, _read_board=lambda **_k: live.read(),
                             context=lambda: SimpleNamespace(available=True,
                                                             corpus=platform.corpus))

    _the_sentences_are_amended(module, list(live.cards.values()), tracker=live, board=None)

    assert "is filed as #70" in _says(live, "57")


def test_the_breakdowns_own_settling_of_waits_does_it_too(platform):
    from beeverforge.product.module import _the_waiting_are_settled

    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"), _card("70", PART))
    module = SimpleNamespace(project=live.project, _read_board=lambda **_k: live.read(),
                             context=lambda: SimpleNamespace(available=True,
                                                             corpus=platform.corpus))

    _the_waiting_are_settled(module, SimpleNamespace(number=REQ, path=""),
                             list(live.cards.values()), [], [], [], [], tracker=live, board=None)

    assert "is filed as #70" in _says(live, "57")


def test_a_sentence_brought_up_to_date_lifts_no_ending_of_the_card():
    """The row it leaves in the card's record says nothing about whether its last run delivered: an
    ending the card stopped at is still its latest word."""
    from beeverforge.lifecycle.record import History, Row
    from beeverforge.runtime import endings

    said = endings.stamp(endings.REFINEMENT, "x", "d1", at="2026-12-08T10:00:00+00:00")

    def row(seq, event, facts):
        return Row(card="67", seq=seq, event_id=f"e{seq}", event=event, by="the job", facts=facts,
                   ts="2026-12-08T10:00:00+00:00")

    history = History(rows=(row(1, "refused", {endings.ENDED: said}), row(2, "amended", {})))
    assert [e.outcome for e in endings.streak(history)] == [said["outcome"]]


def test_a_sentence_may_be_brought_up_to_date_wherever_the_card_is_but_where_it_is_gone():
    from beeverforge.lifecycle.table import MOVES_NOTHING, CardEvent, State, allowed

    assert CardEvent.AMENDED in MOVES_NOTHING
    for state in State:
        refusal = allowed(state, CardEvent.AMENDED, open_card=state not in (
            State.DELIVERED, State.CLOSED, State.REMOVED))
        assert (refusal is None) is (state is not State.REMOVED), state


def _withdrawn(number: str, title: str) -> BoardCard:
    return _card(number, title).model_copy(update={"state": "closed", "state_reason": "not_planned",
                                                   "column": "Done"})


def test_a_card_closed_as_not_done_is_never_the_card_a_part_is_filed_as(platform):
    """The record of filed parts still names a card that was closed as given up: the sentence says
    the open card that carries the part, never the withdrawn one."""
    platform.outcomes = {REQ: [{"front": PART, "outcome": "filed", "ref": "#9", "criterion": "x"}]}
    live = platform.over(
        _card("57", "Show the live queue", on=PART, state="closed", column="Done"),
        _withdrawn("9", PART), _card("70", PART))

    _round(live)

    assert "is filed as #70" in _says(live, "57") and "#9" not in _says(live, "57")


def test_a_part_whose_only_filed_card_was_closed_as_not_done_keeps_its_sentence(platform):
    platform.outcomes = {REQ: [{"front": PART, "outcome": "filed", "ref": "#9", "criterion": "x"}]}
    live = platform.over(
        _card("57", "Show the live queue", on=PART, state="closed", column="Done"),
        _withdrawn("9", PART))

    assert _round(live) == [] and live.writes == []
    assert waiting.title_in(_says(live, "57")) == PART


def test_a_card_closed_as_done_is_still_the_card_a_part_is_filed_as(platform):
    platform.outcomes = {REQ: [{"front": PART, "outcome": "filed", "ref": "#9", "criterion": "x"}]}
    live = platform.over(
        _card("57", "Show the live queue", on=PART, state="closed", column="Done"),
        _card("9", PART).model_copy(update={"state": "closed", "state_reason": "completed",
                                            "column": "Done"}))

    _round(live)

    assert "is filed as #9" in _says(live, "57")


def test_a_requirement_the_corpus_does_not_hold_yet_is_never_out_of_force(platform):
    """A requirement a few seconds old is not in the corpus the round read: that is "cannot say",
    and the sentence stays."""
    platform.corpus = Corpus(requirements=[])
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"))

    assert _round(live) == [] and live.writes == []
    assert waiting.title_in(_says(live, "57")) == PART


def test_a_requirement_the_corpus_records_as_dropped_is_out_of_force(platform):
    platform.corpus = _corpus("dropped")
    live = platform.over(_card("57", "Show the live queue", on=PART, state="closed",
                               column="Done"))

    [one] = _round(live)

    assert "out of force" in one.why and waiting.title_in(_says(live, "57")) == ""
