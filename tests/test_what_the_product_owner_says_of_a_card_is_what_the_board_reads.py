"""What the product owner says of a card's place and state is what the board read for the turn says.

WHAT HAPPENED (a test product, one evening). The product owner said where a queued card was from a
conversation earlier that day, and could not confirm whether it had started; offered to put a card
first that was already first; gave the queue's order from another conversation two minutes stale;
answered "nothing waits for your approval" over a board listing cards ready and not approved; and
wrote "at the end of the queue, after #71" when #71 had left the queue. The board it was handed for
the message said otherwise every time.

THE RULES.
  1. The role reads, beside the board, that the board is now and that what any conversation said of
     a card's place or state was so when it was said.
  2. A reply that places a card in the queue, says a card is in it or not, offers to put the first
     card first, says it cannot tell whether a card started, or says nothing awaits approval,
     where the board read for the turn says otherwise, is not said: the role writes it again with
     the board's facts in front of it; a second one has that sentence replaced by the board's.
  3. Only where the board settles it: no board read, no queue read, a question, a negation, or a
     card the reply's own act puts in the queue, holds nothing.
  4. A QUEUE GIVEN AS A LIST is the board's too (seen the same evening: "the order does not change:
     #28, #27, #32, #47, #50, #70, #77", with #50 out of the queue two minutes before): a list of
     cards said as the queue, or as its order, that holds a card the queue does not, or the cards
     in another order, is held, and the board's queue is said in its place.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import board_claims, engine, known
from beeverforge.product import model as read_model
from beeverforge.product.role import ProductRole, read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM


def _board(*, queue=True, standing=True) -> dict:
    cards = [{"ref": r, "title": f"card {r}", "column": col, "state": "open"} for r, col in (
        ("5", "Todo"), ("7", "Todo"), ("9", "Todo"), ("11", "Backlog"), ("12", "Backlog"),
        ("20", "In progress"), ("71", "Done"))]
    return {
        "board": True, "cards": cards,
        "stage_of": {"Todo": "todo", "Backlog": "backlog", "In progress": "in_progress",
                     "Done": "done"},
        "queue": [{"ref": "5", "position": 1, "held_by": [], "needs_label": []},
                  {"ref": "7", "position": 2, "held_by": [], "needs_label": []},
                  {"ref": "9", "position": None, "held_by": ["5"], "needs_label": []}]
        if queue else None,
        "standing": {"ready": [{"ref": "11", "title": "card 11", "waits": []},
                               {"ref": "12", "title": "card 12", "waits": []}],
                     "not_ready": [], "unchecked": []} if standing else None}


def _module(project=None, **board):
    model = SimpleNamespace(history={"acme": {"board": _board(**board)}},
                            now={"acme": {"states": {"20": {"kind": "running", "column":
                                                            "In progress"}}}})
    ctx = SimpleNamespace(available=True, corpus=SimpleNamespace(requirements=[]), docs_path="",
                          domain=None)
    return SimpleNamespace(project=project, context=lambda: ctx, _product_model=model,
                           record_decisions=lambda *_a, **_k: None)


def _held(text: str, language: str = "en", **board):
    return board_claims.against(_module(**board), read_answer(text), read_answer(text).text,
                                language)


# ── 2. what is held, and the board's sentence ──────────────────────────────────────────────────

@pytest.mark.parametrize("language, text, line", [
    ("en", "#7 is first in the queue.", "#7 is No. 2 in the queue."),
    ("en", "Right now #9 starts next.", "#9 is in the queue without a number yet: it waits for "
                                        "#5."),
    ("en", "#5 is third in the queue.", "#5 is first in the queue."),
    ("pt-BR", "O #7 está em primeiro lugar na fila.", "#7 é o n.º 2 da fila."),
    ("pt-PT", "O #7 está em primeiro lugar na fila.", "#7 é o n.º 2 da fila."),
    ("en", "#11 is already in the queue.", "#11 is not in the queue: it is in Backlog."),
    ("en", "#9 is not in the queue any more.", "#9 is in the queue without a number yet: it "
                                               "waits for #5."),
    ("en", "Do you want me to put #5 first?", "#5 is already first in the queue."),
    ("pt-BR", "Quer que eu coloque o #5 em primeiro?", "#5 já é o primeiro da fila."),
    ("en", "I can't confirm whether #20 has started.", "#20: a job is working on it now."),
    ("pt-BR", "Não consigo confirmar se o #7 já começou.",
     "#7: ainda não começou — #7 é o n.º 2 da fila."),
    ("en", "Nothing is waiting for your approval right now.",
     "2 card(s) are ready and still to be approved: #11, #12."),
    ("pt-BR", "Neste momento não há nada à espera da sua aprovação.",
     "2 cartão(ões) estão prontos e ainda por aprovar: #11, #12."),
])
def test_a_sentence_the_board_says_otherwise_is_held_with_the_boards_own(language, text, line):
    found = _held(text, language)

    assert found is not None, text
    note, said, offends = found
    assert said == line, said
    assert offends(text) and "board" in note and board_claims.PAST_RULE in note, note


def test_a_place_after_a_card_that_left_the_queue_is_held_with_the_queue_as_it_stands():
    """THE PROPOSAL'S SENTENCE: "at the end of the queue, after #71" — #71 had left it."""
    text = "#30 goes at the end of the queue, after #71.\n\n[[FILA: 30]]"

    note, said, offends = _held(text)

    assert said == ("#71 is not in the queue: it is in Done. The queue, as the board reads it "
                    "now: 1. #5, 2. #7."), said
    assert offends("#30 goes at the end of the queue, after #71."), note


# ── 4. a queue given as a list ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, text, line", [
    ("pt-BR", "Recusado, então a ordem não muda: #5, #7, #71.",
     "A fila, como o quadro a lê agora: 1. #5, 2. #7. #9 está na fila ainda sem número: espera "
     "por #5."),
    ("en", "The order of the queue: #7, #5, #9.",
     "The queue, as the board reads it now: 1. #5, 2. #7. #9 is in the queue without a number "
     "yet: it waits for #5."),
    ("en", "In the queue, in this order: #5 → #7 → #11.",
     "The queue, as the board reads it now: 1. #5, 2. #7. #9 is in the queue without a number "
     "yet: it waits for #5."),
])
def test_THE_CONVERSATION_a_queue_listed_otherwise_than_the_board_is_held(language, text, line):
    found = _held(text, language)

    assert found is not None, text
    note, said, offends = found
    assert said == line, said
    assert offends(text) and "board" in note, note


@pytest.mark.parametrize("text", [
    "The queue, in order: #5, #7, #9.", "A fila, por ordem: 1. #5, 2. #7, e o #9 espera.",
    "#7, #5 and #9 are in the queue.", "#11, #12 and #20 are next in the backlog's order.",
    "Not in the queue: #11, #12, #71.", "#11, #12 e #71 não estão na fila.",
    "Should the order of the queue be #7, #5, #9?", "The order will be #7, #5, #11.\n\n"
    "[[ORDEM: 7, 5, 11]]", "The queue: #5 and #7.",
])
def test_a_list_the_board_agrees_with_or_that_is_no_queue_holds_nothing(text):
    assert _held(text) is None, text


# ── 3. only where the board settles it ─────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    "#5 is first in the queue.", "#7 is No. 2 in the queue.", "O #7 é o 2.º da fila.",
    "#12 is the first card of requirement 3.", "Is #7 first in the queue?",
    "#7 is not first in the queue.", "#9 is in the queue.", "#11 is not in the queue.",
    "#9 starts after #5 is delivered, in the queue.", "#30 goes after #7 in the queue.",
    "Do you want me to put #7 first?", "I can't confirm whether #99 has started.",
    "Nothing in requirement 3 needs a decision.", "Is anything waiting for your approval?",
    "First, which currency are the totals in?",
])
def test_these_hold_nothing(text):
    assert _held(text) is None, text


def test_a_card_the_replys_own_act_queues_is_the_proposal_not_a_claim():
    assert _held("#11 goes first in the queue.\n\n[[FILA: 11; primeiro]]") is None


@pytest.mark.parametrize("board, text", [
    ({"queue": False}, "#7 is first in the queue."),
    ({"queue": False}, "Do you want me to put #5 first?"),
    ({"standing": False}, "Nothing is waiting for your approval right now."),
])
def test_what_could_not_be_read_settles_nothing(board, text):
    assert _held(text, **board) is None


def test_a_turn_with_no_board_read_holds_nothing():
    module = SimpleNamespace(project=None)

    assert board_claims.against(module, read_answer("#7 is first in the queue."),
                                "#7 is first in the queue.", "en") is None


# ── 2. the reply ───────────────────────────────────────────────────────────────────────────────

#: What "where is #7?" has said under the reply, in the board's words.
WHERE_7 = ("#7 is No. 2 in the queue.\nThe queue, as the board reads it now: 1. #5, 2. #7.\n"
           "#9 is in the queue without a number yet: it waits for #5.")

def _exchange(project, *again: str, language: str = "en", asked: str = "where is #7?"):
    said = iter(again)
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=asked), module=_module(project))
    ex.lang = language
    notes: list[str] = []
    ex.ask_again = lambda note: (notes.append(note), read_answer(next(said)))[1]
    return ex, notes


def test_THE_CONVERSATION_a_place_said_from_an_earlier_message_is_written_again_from_the_board(
        deployment):
    right = "#7 is No. 2 in the queue, behind #5."
    ex, notes = _exchange(deployment, right)

    reply = str(engine._the_reply(ex, read_answer(
        "As I said this morning, #7 is first in the queue.")))

    # …and what was asked of the board is said in its words under it (`board_claims.facts`)
    assert reply == f"{right}\n\n{WHERE_7}", reply
    assert len(notes) == 1 and "NOT SENT" in notes[0] and "#7 is No. 2 in the queue" in notes[0]


def test_said_again_it_is_replaced_by_the_boards_sentence(deployment):
    wrong = "The queue is moving. #7 is first in the queue."
    ex, notes = _exchange(deployment, wrong)

    reply = str(engine._the_reply(ex, read_answer(wrong)))

    assert len(notes) == 1, notes
    assert reply == ("The queue is moving.\n\n#7 is No. 2 in the queue.\n\n"
                     + WHERE_7.partition("\n")[2]), reply


def test_nothing_awaits_said_twice_becomes_the_cards_that_do(deployment):
    wrong = "Nada espera a sua aprovação."
    ex, _notes = _exchange(deployment, wrong, language="pt-BR",
                           asked="O que espera a minha aprovação?")

    reply = str(engine._the_reply(ex, read_answer(wrong)))

    assert reply == ("2 cartão(ões) estão prontos e ainda por aprovar: #11, #12.\n\n"
                     "A fila, como o quadro a lê agora: 1. #5, 2. #7.\n"
                     "#9 está na fila ainda sem número: espera por #5."), reply


def test_THE_CONVERSATION_a_stale_queue_said_after_a_no_twice_becomes_the_boards(deployment):
    """The person said no to a proposal; the reply gave the queue as it had been."""
    wrong = "Recusado. A ordem não muda: #5, #7, #71."
    ex, notes = _exchange(deployment, wrong, language="pt-BR", asked="não")

    reply = str(engine._the_reply(ex, read_answer(wrong)))

    assert len(notes) == 1 and "#5, #7, #71 given as the queue" in notes[0], notes
    assert reply == ("Recusado.\n\nA fila, como o quadro a lê agora: 1. #5, 2. #7. #9 está na "
                     "fila ainda sem número: espera por #5."), reply


def test_the_record_holds_it_with_the_other_facts_it_knows(deployment):
    held = known.against_the_record(_module(deployment), read_answer("#7 is first in the queue."),
                                    asked="", conversation="", language="en")

    assert [a.line for a in held] == ["#7 is No. 2 in the queue."]


# ── 1. what the role reads ─────────────────────────────────────────────────────────────────────

def test_the_role_reads_beside_the_board_that_the_conversation_is_the_past():
    class _Agent:
        name = "fake"

    role = ProductRole(_Agent(), board={7: "Todo"}, titles={7: "Export"})
    role.mounted = {"facts": "/facts"}

    assert board_claims.PAST_RULE in role._board_section()
    pointer = " ".join(role._board_pointer())
    assert "what is so NOW — what any conversation said of a card was so when it was said" \
        in pointer, pointer
    assert "WHEN it was said" in board_claims.PAST_RULE


def test_the_board_file_says_it_whole():
    model = read_model.ProductModel(key="acme", members=[])

    assert board_claims.PAST_RULE in read_model._render_board(model, read_model.Names(()))
