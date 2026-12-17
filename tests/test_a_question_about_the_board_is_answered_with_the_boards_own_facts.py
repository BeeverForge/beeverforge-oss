"""A question about the queue, a card's place or state, or what awaits approval is answered with the
board's own facts, whatever the reply said around them.

WHAT HAPPENED (a test product, one evening). Asked what still needed their approval, the product
owner listed the seven open questions of a requirement and none of the seven cards ready and
waiting for that approval, which the board it was handed listed. The only check of such a reply
matched a sentence that says nothing awaits approval; a reply that leaves the cards out says no
such sentence, and went out as it was.

THE RULES.
  1. A person's question about what awaits their approval, the queue, or where a card is or whether
     it started — read narrowly, in either language — gets the board's facts under the reply, in
     the platform's own sentences: the cards ready and still to be approved, the queue in the order
     it starts, the card's place or state.
  2. Only a question, and only what the board read for the turn settles: a request, a remark, an
     unread queue or an unchecked backlog adds nothing.
  3. A fact the reply already says in the platform's words is not said twice.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import board_claims, engine
from beeverforge.product.role import read_answer
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM
from tests.test_what_the_product_owner_says_of_a_card_is_what_the_board_reads import _module

QUEUE_EN = "The queue, as the board reads it now: 1. #5, 2. #7."
HELD_EN = "#9 is in the queue without a number yet: it waits for #5."
QUEUE_PT = "A fila, como o quadro a lê agora: 1. #5, 2. #7."
HELD_PT = "#9 está na fila ainda sem número: espera por #5."
AWAITING_EN = "2 card(s) are ready and still to be approved: #11, #12."
AWAITING_PT = "2 cartão(ões) estão prontos e ainda por aprovar: #11, #12."


# ── 1. which question, and the board's facts ──────────────────────────────────────────────────

@pytest.mark.parametrize("language, asked, facts", [
    ("pt-BR", "O que ainda precisa da minha aprovação?", [AWAITING_PT, QUEUE_PT, HELD_PT]),
    ("pt-PT", "Há alguma coisa à espera da minha aprovação?", [AWAITING_PT, QUEUE_PT, HELD_PT]),
    ("en", "What is still waiting for my approval?", [AWAITING_EN, QUEUE_EN, HELD_EN]),
    ("en", "anything left for me to approve", [AWAITING_EN, QUEUE_EN, HELD_EN]),
    ("en", "What's in the queue?", [QUEUE_EN, HELD_EN]),
    ("pt-BR", "Qual é a ordem da fila agora?", [QUEUE_PT, HELD_PT]),
    ("en", "What starts next?", [QUEUE_EN, HELD_EN]),
    ("en", "Where is #7?", ["#7 is No. 2 in the queue.", QUEUE_EN, HELD_EN]),
    ("pt-BR", "Em que lugar está o #5?", ["#5 é o primeiro da fila.", QUEUE_PT, HELD_PT]),
    ("en", "Is #71 in the queue?", ["#71 is not in the queue: it is in Done.", QUEUE_EN,
                                    HELD_EN]),
    ("en", "Is #99 in the queue?", [QUEUE_EN, HELD_EN]),           # #99 is on no board read
    ("en", "Has #20 started?", ["#20: a job is working on it now."]),
    ("pt-BR", "O #11 já começou?", ["#11: ainda não começou."]),
    ("en", "Did #7 start yet?", ["#7: it has not started — #7 is No. 2 in the queue.", QUEUE_EN,
                                 HELD_EN]),
])
def test_a_question_about_the_board_gets_its_facts(language, asked, facts):
    assert board_claims.facts(_module(), asked, language) == facts


@pytest.mark.parametrize("asked", [
    "Put #7 first in the queue.", "Can you put #11 in the queue?", "Põe o #28 em primeiro lugar.",
    "Approve #11.", "Pode aprovar o #11?", "Thanks, that is clear.",
    "Write a card for the export of the statements.", "Where do the exported files go?",
    "O que achas do requisito 3?", "Where is the export button?",
])
def test_anything_else_gets_nothing(asked):
    assert board_claims.facts(_module(), asked, "en") == [], asked


@pytest.mark.parametrize("board, asked", [
    ({"queue": False}, "What's in the queue?"),
    ({"queue": False}, "Where is #7?"),
    ({"standing": False}, "What is still waiting for my approval?"),
])
def test_what_could_not_be_read_adds_nothing(board, asked):
    assert board_claims.facts(_module(**board), asked, "en") == []


def test_every_card_awaiting_approval_is_named_however_many():
    """NO "AND 2 MORE" (seen on a live check): asked what awaits their approval, a person was
    told ten cards were ready, eight by name "and 2 more", with no way to see the two. The answer
    names every one, then the queue already authorised, in its order."""
    module = _module()
    board = module._product_model.history["acme"]["board"]
    refs = [str(n) for n in range(30, 42)]
    board["cards"] += [{"ref": r, "title": f"card {r}", "column": "Backlog", "state": "open"}
                       for r in refs]
    board["standing"]["ready"] = [{"ref": r, "title": f"card {r}", "waits": []} for r in refs]

    facts = board_claims.facts(module, "What is still waiting for my approval?", "en")

    assert facts[0] == ("12 card(s) are ready and still to be approved: "
                        + ", ".join(f"#{r}" for r in refs) + ".")
    assert "more" not in facts[0]
    assert facts[1:] == [QUEUE_EN, HELD_EN]


def test_nothing_awaiting_is_said_as_nothing_awaiting():
    module = _module()
    for history in module._product_model.history.values():
        history["board"]["standing"]["ready"] = []

    assert board_claims.facts(module, "O que precisa da minha aprovação?", "pt-BR") == [
        "Nenhum cartão está pronto e ainda por aprovar.", QUEUE_PT, HELD_PT]


def test_a_turn_with_no_board_read_adds_nothing():
    from types import SimpleNamespace

    assert board_claims.facts(SimpleNamespace(project=None), "What's in the queue?", "en") == []


# ── 1 and 3. the reply ─────────────────────────────────────────────────────────────────────────

def _exchange(project, asked: str, language: str):
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=asked), module=_module(project))
    ex.lang = language
    ex.ask_again = lambda note: None
    return ex


def test_THE_CONVERSATION_the_cards_awaiting_approval_are_said_under_a_reply_that_left_them_out(
        deployment):
    """The reply named the requirement's open questions, and none of the cards."""
    ex = _exchange(deployment, "O que ainda precisa da minha aprovação?", "pt-BR")
    said = ("O requisito 3 ainda tem 7 perguntas em aberto. A primeira: quantos dias sem uso "
            "contam como muito tempo?")

    reply = str(engine._the_reply(ex, read_answer(said)))

    assert reply == f"{said}\n\n{AWAITING_PT}\n{QUEUE_PT}\n{HELD_PT}", reply


def test_a_fact_the_reply_already_says_is_not_said_twice(deployment):
    ex = _exchange(deployment, "What's in the queue?", "en")

    reply = str(engine._the_reply(ex, read_answer(f"Here it is.\n\n{QUEUE_EN}")))

    assert reply == f"Here it is.\n\n{QUEUE_EN}\n\n{HELD_EN}", reply


def test_a_reply_to_anything_else_is_said_as_it_was(deployment):
    ex = _exchange(deployment, "Thanks, that is clear.", "en")

    assert str(engine._the_reply(ex, read_answer("You are welcome."))) == "You are welcome."
