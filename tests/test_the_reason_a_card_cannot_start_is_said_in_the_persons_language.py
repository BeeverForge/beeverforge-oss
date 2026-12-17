"""Why a card cannot start is said from its kind, in the person's language — never a record's words
of another language inside it.

WHAT HAPPENED (a test product, a Portuguese conversation). Asked where a card was, the board's facts
said: "#28 está na fila ainda sem número: awaiting refinement with the product owner since
2026-12-14: “It cannot start yet…”". The queue's reading of why a card a start door turns away has
no number is computed once, in the operators' English, with the record's own words quoted; every
reader then filled its own sentence with that clause — the board's facts, the queue read back
after a yes, the board page — whatever language the person speaks.

THE RULES.
  1. The reason is said from its KIND (awaiting refinement, refused by the start check, a question
     its text leaves open) in the person's language, from the platform's own sentences; what the
     record says in free words (the builder's reason, the check's sentence, its question) is quoted
     only when its words say it is the person's language. What the check recorded as data is said
     in theirs; the rest is said to be written on the card.
  2. The reason travels with the queue as what it was said FROM (`startable.Turned`), so every
     reader says it again in its reader's language: the board's facts, the yes read back, the
     board page.
  3. With no reader's language (the operators' and the role's English), it is said as before.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import board_claims, contract, queueing
from beeverforge.runtime import endings, pickup_order, startable
from tests.test_what_the_product_owner_says_of_a_card_is_what_the_board_reads import (
    _board,
    _module,
)

REASON = "It cannot start yet: the export format is not written on the card."
WHEN = "2026-12-14T10:00:00+00:00"
AWAITING_EN = f"awaiting refinement with the product owner since 2026-12-14: “{REASON}”"
AWAITING_PT = "aguardando refinamento com o PO desde 2026-12-14"


def _ending(reason: str = REASON) -> endings.Ending:
    return endings.Ending(outcome="refinement-ended", reason=reason, at=WHEN, digest="d")


def _turned(reason: str = REASON) -> startable.Turned:
    """What the queue's reading carries for a card awaiting refinement: said with no reader's
    language, as the operators read it."""
    found = startable.judge("28", startable.Reading(awaiting={"28": _ending(reason)}))
    return startable.Turned(found.turned_away)


# ── 1. from its kind ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, said", [
    ("pt-BR", AWAITING_PT), ("pt-PT", AWAITING_PT), ("en", AWAITING_EN), (None, AWAITING_EN)])
def test_awaiting_refinement_is_said_from_its_kind_and_the_record_quoted_only_in_its_language(
        language, said):
    found = startable.judge("28", startable.Reading(awaiting={"28": _ending()}), language=language)

    assert found.said() == said


def test_a_record_in_the_persons_language_is_quoted():
    reason = "O formato de exportação não está escrito no cartão."
    found = startable.judge("28", startable.Reading(awaiting={"28": _ending(reason)}),
                            language="pt-BR")

    assert found.said() == f"{AWAITING_PT}: “{reason}”"


def _verdict(**over):
    return SimpleNamespace(**{"missing": (), "at": WHEN, "said": REASON, **over})


@pytest.mark.parametrize("language, said", [
    ("pt-BR", "a checagem de início recusou o cartão em 2026-12-14, e o texto dele não mudou desde "
              "então: o que ainda falta está escrito no cartão"),
    ("en", "the start check refused it on 2026-12-14, and its text has not changed since: "
           + REASON.rstrip(".")),
])
def test_a_refusal_in_words_of_another_language_is_said_to_be_on_the_card(language, said):
    assert startable._refusal_said(_verdict(), language).said == said


def test_a_question_the_check_asked_is_quoted_only_in_its_language():
    question = "Which currency are the monthly totals in?"
    asked = contract.Missing(needed=f"an answer to: {question}", kind=contract.UNCLEAR,
                             what=(("question", question),))
    verdict = _verdict(missing=(asked.as_dict(),))

    pt = startable._refusal_said(verdict, "pt-BR")
    en = startable._refusal_said(verdict, "en")

    assert pt.kind == en.kind == startable.QUESTION
    assert question not in pt.said and "2026-12-14" in pt.said and "cartão" in pt.said, pt.said
    assert question in en.said


# ── 2. it travels, and every reader says it again ─────────────────────────────────────────────────

def test_the_reason_travels_as_what_it_was_said_from():
    turned = _turned()

    assert str(turned) == AWAITING_EN, "the operators' sentence is the one it was"
    assert turned.said_in("pt-BR") == AWAITING_PT
    again = startable.Turned.of(turned.data())
    assert str(again) == AWAITING_EN and again.said_in("pt-BR") == AWAITING_PT


def test_the_queue_keeps_what_it_was_said_from():
    places = pickup_order.places(["28", "5"], {"28": None, "5": None},
                                 turned_away={"28": _turned()})

    assert places["28"].position is None and places["5"].position == 1
    assert places["28"].turned_away == AWAITING_EN
    assert startable.said_again(places["28"], "pt-BR") == AWAITING_PT


def test_the_product_owners_reading_of_the_queue_carries_it():
    from beeverforge.product.model import _queue_of

    place = pickup_order.places(["28"], {"28": None}, turned_away={"28": _turned()})["28"]
    found = SimpleNamespace(cards=[SimpleNamespace(id="#28", title="Export")],
                            place=lambda ref: place, unread=())

    [card] = _queue_of(None, SimpleNamespace(gaps=[]), found)

    assert card["turned_away"] == AWAITING_EN
    assert startable.Turned.of(card["turned_why"]).said_in("pt-BR") == AWAITING_PT


def _with_28_awaiting(turned=None) -> SimpleNamespace:
    module = _module()
    board = _board()
    turned = turned if turned is not None else _turned()
    board["queue"].append({"ref": "28", "position": None, "held_by": [], "needs_label": [],
                           "turned_away": str(turned), "turned_why": turned.data()})
    board["cards"].append({"ref": "28", "title": "card 28", "column": "Todo", "state": "open"})
    module._product_model.history["acme"]["board"] = board
    return module


def test_THE_CONVERSATION_the_boards_facts_say_why_in_portuguese():
    facts = board_claims.facts(_with_28_awaiting(), "Onde está o #28?", "pt-BR")

    assert facts[0] == f"#28 está na fila ainda sem número: {AWAITING_PT}.", facts
    assert "awaiting" not in " ".join(facts) and REASON not in " ".join(facts)


def test_the_boards_facts_say_it_whole_in_english():
    facts = board_claims.facts(_with_28_awaiting(), "Where is #28?", "en")

    assert facts[0] == f"#28 is in the queue without a number yet: {AWAITING_EN}.", facts


def test_a_reason_read_with_nothing_to_say_it_again_from_is_said_only_in_its_language():
    module = _with_28_awaiting()
    del module._product_model.history["acme"]["board"]["queue"][-1]["turned_why"]

    [said, *_] = board_claims.facts(module, "Onde está o #28?", "pt-BR")

    assert "awaiting" not in said and said.startswith("#28 está na fila ainda sem número: "), said


def test_the_queue_read_back_after_a_yes_says_it_in_the_persons_language(monkeypatch):
    places = pickup_order.places(["5", "28"], {"5": None, "28": None},
                                 turned_away={"28": _turned()})
    monkeypatch.setattr(queueing, "_read_queue",
                        lambda project: SimpleNamespace(column=["5", "28"]))
    monkeypatch.setattr(queueing, "_queue", lambda project, found: list(places.items()))

    about = queueing.queue_said(None, "pt-BR", about=["28"])
    others = queueing.queue_said(None, "pt-BR")

    for said in (about, others):
        assert AWAITING_PT in said and "awaiting" not in said and REASON not in said, said
    assert AWAITING_EN in queueing.queue_said(None, "en", about=["28"])


def test_the_tech_leads_question_quotes_the_checks_reason_only_in_its_language():
    from beeverforge.product.techlead_asks import questions_for

    verdict = SimpleNamespace(kinds=(), about=(), reason=REASON)
    card = SimpleNamespace(id="#28")

    [pt] = questions_for(verdict, card, "pt-BR")
    [en] = questions_for(verdict, card, "en")

    assert REASON not in pt and "#28" in pt, pt
    assert REASON in en
