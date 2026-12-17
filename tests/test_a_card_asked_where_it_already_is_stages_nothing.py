"""A card a person asks to put where it already is in the queue stages nothing, and the reply says
where it is.

WHAT HAPPENED (a test product, one evening). "Put #28 first" was asked when #28 was already first in
the queue, and a proposal was staged: a yes that would change nothing, asked for as if it would. A
card already queued was dropped from a proposal only when no place was asked for it.

THE RULES.
  1. Cards already where the person asks — first, at the end, right before or right after another
     card, in the order asked — are no proposal: nothing is staged, and the reply says where they
     are in the board's words.
  2. Anything else is proposed as before: a card queued elsewhere is moved, a card in the backlog
     is queued, and a queue that could not be read stages what was asked.
"""
# ruff: noqa: F811 — `deployment`, `cards` and `ready` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import queueing
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    _asked,
    _nothing_staged,
    _staged,
    cards,
    ready,
)


def _refs(*numbers) -> str:
    return ", ".join(f"#{n}" for n in numbers)


# ── 1. already there ───────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("which, place, said", [
    ((0,), "primeiro", "{c} is already first in the queue, so nothing changes."),
    ((0, 1), "primeiro", "{c} are already first in the queue, in that order, so nothing "
                         "changes."),
    ((3,), "no fim", "{c} is already at the end of the queue, so nothing changes."),
    ((1,), "depois de {0}", "{c} is already right after {a} in the queue, so nothing changes."),
    ((1,), "antes de {2}", "{c} is already right before {a} in the queue, so nothing changes."),
], ids=["first", "first-two", "at-the-end", "after", "before"])
def test_THE_CONVERSATION_a_card_asked_where_it_already_is_stages_nothing_and_says_where(
        deployment, cards, ready, which, place, said):
    queued, _other = cards
    numbers = [queued[i] for i in which]
    where = place.format(*queued)
    anchor = where.split()[-1] if where.split()[0] in ("depois", "antes") else ""

    reply = _asked(deployment, "Put it there", f"Ok.\n[[FILA: {_refs(*numbers)}; {where}]]")

    assert _staged(deployment) is None, "a proposal that changes nothing was staged"
    assert said.format(c=_refs(*numbers), a=f"#{anchor}") in reply, reply
    assert ready.asked == []


# ── 2. anything else is proposed as before ─────────────────────────────────────────────────────

@pytest.mark.parametrize("which, place", [
    ((3,), "primeiro"), ((1, 0), "primeiro"), ((0,), "no fim"), ((2,), "depois de {0}"),
    ((0,), "antes de {2}")])
def test_a_card_asked_somewhere_else_is_proposed(deployment, cards, ready, which, place):
    queued, _other = cards
    numbers = [queued[i] for i in which]

    _asked(deployment, "Move it", f"Ok.\n[[FILA: {_refs(*numbers)}; {place.format(*queued)}]]")

    entry = _staged(deployment)
    assert entry is not None and entry["numbers"] == numbers, entry


def test_a_card_in_the_backlog_asked_first_beside_the_first_is_proposed(deployment, cards, ready):
    queued, other = cards

    _asked(deployment, "Both first", f"Ok.\n[[FILA: {_refs(queued[0], other)}; primeiro]]")

    assert _staged(deployment)["numbers"] == [queued[0], other]


def test_a_queue_that_could_not_be_read_stages_what_was_asked(deployment, cards, ready,
                                                               monkeypatch):
    queued, _other = cards
    monkeypatch.setattr(queueing, "_read_queue", lambda project: None)

    _asked(deployment, "First", f"Ok.\n[[FILA: {queued[0]}; primeiro]]")

    assert _staged(deployment)["numbers"] == [queued[0]]


def test_it_is_said_in_the_persons_language():
    assert queueing.say("already.first", "pt-BR", cards="#28") == (
        "#28 já é o primeiro da fila, então nada muda")
    assert queueing.say("already.after.many", "pt-BR", cards="#3, #4", anchor="#2") == (
        "#3, #4 já estão logo depois do #2 na fila, nesta ordem, então nada muda")
