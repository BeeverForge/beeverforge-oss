"""A card asked first that cannot start is not proposed first: nothing is staged for it, and the
reply says where it is and why it has no number.

WHAT HAPPENED (a test product). "Put #28 first" was asked when #28 already headed the queue's
column but had no start number: it was awaiting refinement. A proposal was staged, and the reply
did not say where #28 was. "First" was judged only among the cards with a number, so #28 was not
"already first"; and what keeps a card from starting was asked only of cards not in the queue yet,
so its reason was never said. A yes would have changed nothing: a card a start door turns away is
numbered by nobody.

THE RULES.
  1. A card asked first that will not start as it is (a start door turns it away, or it is in a
     circle of waits) is not proposed: the reply says it is in the queue with no number, and why,
     in the person's language. The other cards asked go as before.
  2. A card already at the head of the queue's column is already first, whatever its number: no
     proposal, and the reply says why it has no number when it has none.
"""
# ruff: noqa: F811 — `deployment`, `cards` and `ready` are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

from beeverforge.product import queueing
from beeverforge.runtime.pickup_order import Place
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
from tests.test_whether_a_card_can_start_is_one_answer import QUESTION, _refuse


def test_THE_CONVERSATION_a_card_heading_the_queue_that_cannot_start_stages_nothing(
        deployment, cards, ready):
    queued, _other = cards
    _refuse(deployment, queued[0])

    reply = _asked(deployment, "Put it first", f"Ok.\n[[FILA: #{queued[0]}; primeiro]]")

    assert _staged(deployment) is None, "a yes would change nothing"
    assert (f"#{queued[0]} cannot be numbered first: it is in the queue with no number, because "
            "it will not start as it is") in reply, reply
    assert QUESTION in reply, "why it has no number"


def test_a_card_further_down_that_cannot_start_is_not_proposed_and_the_others_go(
        deployment, cards, ready):
    queued, _other = cards
    _refuse(deployment, queued[2])

    reply = _asked(deployment, "Both first", f"Ok.\n[[FILA: #{queued[2]}, #{queued[3]}; primeiro]]")

    assert _staged(deployment)["numbers"] == [queued[3]]
    assert f"#{queued[2]} cannot be numbered first" in reply, reply


def test_a_card_that_cannot_start_may_still_be_moved_elsewhere(deployment, cards, ready):
    queued, _other = cards
    _refuse(deployment, queued[0])

    _asked(deployment, "To the end", f"Ok.\n[[FILA: #{queued[0]}; no fim]]")

    assert _staged(deployment)["numbers"] == [queued[0]], "the column's order is the board's"


def _module_over(monkeypatch, column, places):
    monkeypatch.setattr(queueing, "where", lambda module, refs: {
        r: (r, queueing.QUEUE, "TO-DO") for r in refs})
    monkeypatch.setattr(queueing, "_read_queue", lambda project: SimpleNamespace(column=column))
    monkeypatch.setattr(queueing, "_queue", lambda project, found=None: list(places.items()))
    return SimpleNamespace(project=SimpleNamespace(name="acme"))


def test_a_card_heading_the_column_is_already_first_whatever_its_number(monkeypatch):
    module = _module_over(monkeypatch, ["28", "5"], {
        "5": Place(ref="5", position=1), "28": Place(ref="28", position=None, held_by=("5",))})

    assert queueing.already_there(module, ["28"], queueing.FIRST, "") == "already.first"
    assert queueing.already_there(module, ["5"], queueing.FIRST, "") == "already.first"
    assert queueing.already_there(module, ["5", "28"], queueing.FIRST, "") == ""


def test_the_reply_says_why_a_card_already_first_has_no_number(monkeypatch):
    module = _module_over(monkeypatch, ["28", "5"], {
        "5": Place(ref="5", position=1), "28": Place(ref="28", position=None, held_by=("5",))})
    monkeypatch.setattr(queueing, "out_of_the_queue", lambda module, numbers, language: (
        numbers, []))

    moves, said = queueing.prepare(module, [{"numbers": "#28", "place": "first"}], "pt-BR")

    assert moves == []
    assert said == ["#28 já é o primeiro da fila, então nada muda.",
                    "#28 está na fila e ainda não começa: espera por #5."], said


def test_a_card_in_a_circle_cannot_be_numbered_first(monkeypatch):
    module = _module_over(monkeypatch, ["5", "28", "29"], {
        "5": Place(ref="5", position=1),
        "28": Place(ref="28", position=None, held_by=("29",), circle=("#28", "#29", "#28")),
        "29": Place(ref="29", position=None, held_by=("28",), circle=("#29", "#28", "#29"))})
    monkeypatch.setattr(queueing, "out_of_the_queue", lambda module, numbers, language: (
        numbers, []))

    moves, said = queueing.prepare(module, [{"numbers": "#28", "place": "first"}], "en")

    assert moves == [] and said[0].startswith("#28 cannot be numbered first"), said
    assert "#29" in said[0], said


def test_it_is_said_in_the_persons_language():
    assert queueing.say("first.cannot", "pt-BR", card="#28", why="x") == (
        "#28 não pode ser o primeiro: está na fila sem número, porque não começa como está — x. "
        "Nada muda")
