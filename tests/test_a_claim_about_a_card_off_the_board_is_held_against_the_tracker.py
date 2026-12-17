"""What a reply says of a card the turn's board does not hold is held against the tracker.

WHAT HAPPENED (a test product, a Portuguese conversation). The product owner said "#26 … continua
em Backlog", and #26 was closed and delivered. The board read for the turn holds the open cards
only, so a claim about a closed card had nothing to be held against, and went out as written.

THE RULES.
  1. A sentence that says a card the board does not hold is in a column, in the queue, first or
     numbered in it, still open or not started, is held against the tracker before the reply goes
     out: a card closed is said closed — delivered, or not — in the platform's words, the same
     correction as for a card on the board (`known.Against`).
  2. A card the tracker could not be read for, or a sentence that says nothing of where it is,
     holds nothing: nothing is said on what could not be read.
  3. A card on the board said to be in a column it is not in is held too.
  4. Asked where such a card is, the board's facts say it closed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import board_claims
from beeverforge.product.role import read_answer
from tests.test_what_the_product_owner_says_of_a_card_is_what_the_board_reads import _module

CLOSED = {"26": "completed", "27": "not_planned", "28": ""}


class _Tracker:
    def __init__(self) -> None:
        self.asked: list[str] = []

    def get_ticket(self, ref: str):
        self.asked.append(ref)
        number = ref.lstrip("#")
        if number not in CLOSED:
            raise LookupError(f"{ref} could not be read")
        return SimpleNamespace(id=ref, state="closed", state_reason=CLOSED[number])


def _with_tracker(tracker=None):
    module = _module()
    tracker = tracker or _Tracker()
    module._tracker = lambda: tracker
    return module, tracker


def _held(text: str, language: str = "en", module=None):
    module = module or _with_tracker()[0]
    return board_claims.against(module, read_answer(text), read_answer(text).text, language)


@pytest.mark.parametrize("language, text, line", [
    ("pt-BR", "O #26 continua em Backlog.", "#26 está fechado: foi entregue."),
    ("pt-PT", "O #26 ainda está no backlog, à espera.", "#26 está fechado: foi entregue."),
    ("en", "#26 is still in the backlog.", "#26 is closed: it was delivered."),
    ("en", "#26 is first in the queue.", "#26 is closed: it was delivered."),
    ("en", "#26 is still in the queue.", "#26 is closed: it was delivered."),
    ("en", "#26 hasn't started yet.", "#26 is closed: it was delivered."),
    ("en", "#27 is in the backlog.", "#27 is closed, without being delivered."),
    ("pt-BR", "O #27 continua em Backlog.", "#27 está fechado, sem ter sido entregue."),
    ("en", "#28 is still in the backlog.", "#28 is closed."),
])
def test_THE_CONVERSATION_a_closed_card_said_to_be_open_is_said_closed(language, text, line):
    found = _held(text, language)

    assert found is not None, text
    note, said, offends = found
    assert said == line, said
    assert offends(text) and "closed" in note, note


@pytest.mark.parametrize("text", [
    "#26 was delivered last week.", "#26 is closed.", "#26 is not in the queue.",
    "Is #26 still in the backlog?", "#99 is still in the backlog.",
])
def test_what_says_nothing_of_where_it_is_or_could_not_be_read_holds_nothing(text):
    assert _held(text) is None, text


def test_a_module_with_no_tracker_holds_nothing():
    assert _held("#26 is still in the backlog.", module=_module()) is None


def test_the_tracker_is_asked_only_of_a_card_the_board_does_not_hold():
    module, tracker = _with_tracker()

    _held("#5 is first in the queue. #11 is in the backlog. #26 is in the backlog.", module=module)

    assert tracker.asked == ["#26"]


@pytest.mark.parametrize("language, text, line", [
    ("pt-BR", "O #5 continua em Backlog.", "#5 é o primeiro da fila."),
    ("en", "#20 is still in the backlog.", "#20: a job is working on it now."),
])
def test_a_card_on_the_board_said_to_be_in_another_column_is_held(language, text, line):
    found = _held(text, language)

    assert found is not None and found[1] == line, found


@pytest.mark.parametrize("text", ["#11 is still in the backlog.", "O #11 continua em Backlog.",
                                  "#20 is in progress."])
def test_a_card_said_to_be_where_it_is_holds_nothing(text):
    assert _held(text, "pt-BR") is None


@pytest.mark.parametrize("text", ["#11 is in progress.", "O #11 está em andamento."])
def test_a_backlog_card_said_to_be_in_progress_is_held(text):
    assert _held(text) is not None


def test_asked_where_a_closed_card_is_the_boards_facts_say_it_closed():
    module, _tracker = _with_tracker()

    assert board_claims.facts(module, "Onde está o #26?", "pt-BR") == [
        "#26 está fechado: foi entregue."]
