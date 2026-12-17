"""A refusal is never said as a failure.

WHAT HAPPENED. A person said yes to queue a card. The start check held it: its text left a question
open, and the question named a file of the project. The person read "I couldn't record that just now,
the problem is on my side, the team has the detail" — the sentence of a write that broke — and asked
for the same thing again. A minute later another card, refused for the same kind of reason, had its
reason shown. What chose between the two was a list of words, read in the reason.

THE RULES.
  1. Whether it was refused or failed is the OUTCOME's to say, never the words of the reason.
  2. A refusal is read: that it is refused, and the question to answer. Only what belongs to an
     exception, and the folders of a path, is left out of it.
  3. A failure stays a failure: its machinery goes to the log.
  4. The reason is in the language of the conversation it is said in, and the reply says once that
     the card did not go in the queue.
  5. The order read back names every card of the queue: the ones that wait, with what they wait for.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.language.pt_pt import to_pt_pt
from beeverforge.product import confirm as confirm_module
from beeverforge.product import contract, engine, queueing
from beeverforge.product.authoring import NOT_REFUSED, NOT_VALID, NOT_WAITING, WriteResult
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_a_person_queues_exactly_the_cards_they_name import _card, _said
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import (  # noqa: F401
    QUEUE,
    _column_order,
    _nothing_staged,
    _staged,
    cards,
    ready,
)

#: The sentence of a write that broke, in the two languages the tests read.
BROKE = ("the problem is on my side", "o problema é do meu lado")
QUESTION = ("Should the list be kept in the file data/lists/items.json of the repository, or in the "
            "database?")
OPEN = f"It cannot start yet: the card needs an answer to: {QUESTION}"


def _yes(project, lang: str = "en"):
    from beeverforge.product.module import ProductModule
    from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import KEY

    return confirm_module.confirm(project, key=KEY, entry=_staged(project), user=ADMIN,
                                  module=ProductModule(project, token="t"), lang=lang)


# ── 1. the card that is not ready ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("reason", [
    OPEN,
    "It cannot start yet: the card needs an answer to: Does the commit of the old branch stay?",
    "It cannot start yet: the card needs an answer to: Which colour does the total take?",
], ids=["a-file", "the-words-of-delivery", "neither"])
def test_THE_CONVERSATION_a_card_held_for_a_question_is_answered_with_the_question(
        deployment, cards, ready, reason):
    queued, one = cards
    ready.refuses[one] = reason
    _said(deployment, f"put #{one} in the queue", f"Ok.\n[[FILA: {one}]]")

    said = str(_yes(deployment))

    assert not any(x in said for x in BROKE), said
    assert f"#{one} did not go in the queue" in said and "needs an answer to" in said, said
    assert said.rstrip().endswith("?") or "database?" in said, said
    assert "data/lists/" not in said, "a folder of the project reached the person"
    assert _column_order(deployment, QUEUE) == queued


def test_the_record_of_the_yes_keeps_the_same_reason(deployment, cards, ready):
    _queued, one = cards
    ready.refuses[one] = OPEN
    _said(deployment, f"put #{one} in the queue", f"Ok.\n[[FILA: {one}]]")

    [row] = _yes(deployment).performed

    assert row["written"] is False and "needs an answer to" in row["said"], row
    assert not any(x in row["said"] for x in BROKE), row


def test_an_exception_inside_a_refusal_is_left_out_and_the_rest_is_read():
    reason = ("It cannot start yet: the card needs to be split by hand into smaller cards (Read it, "
              "Show it): it is too large for one run, and the factory could not split it itself "
              "(fatal: could not read Username for 'https://forge.example').")

    said = confirm_module._client_detail(reason, "en", refused=True)

    assert "split by hand into smaller cards (Read it, Show it)" in said, said
    assert "fatal" not in said and "https" not in said, said


@pytest.mark.parametrize("language, words", [("en", "refused"), ("pt-BR", "recusado")])
def test_a_refusal_that_is_nothing_but_machinery_is_still_said_as_a_refusal(language, words):
    said = confirm_module._client_detail("fatal: repository not found", language, refused=True)

    assert words in said and "fatal" not in said, said
    assert not any(x in said for x in BROKE), said


@pytest.mark.parametrize("outcome, refused", [
    ("not-ready", True), ("needs-person", True), ("unchanged", True), ("started", True),
    ("not-in-backlog", True), ("answered", True), ("waits", True),
    ("not-moved", False), ("unreadable", False), ("unasked", False), ("", False),
])
def test_the_outcome_says_which_one_it_is(deployment, monkeypatch, outcome, refused):
    monkeypatch.setattr(queueing, "_ask", lambda *_a, **_k: {
        "ok": False, "outcome": outcome, "said": f"Not done: {QUESTION}"})

    [card] = queueing.queue_each(deployment, ["7"], by=ADMIN, language="en")

    assert card.refused is refused, card


# ── 2. every other write that answers with a reason ────────────────────────────────────────────

DETAIL = "the second criterion names docs/guide/usage.md, and the repository has no such file"


def _refusal(refusal: str, **more) -> WriteResult:
    return WriteResult(ok=False, refusal=refusal, ref="#7", detail=DETAIL, **more)


SAID = {
    "one write": lambda r: str(confirm_module._refused(r, "en")),
    "several cards": lambda r: confirm_module._each_with_its_reason([r], "en"),
    "the record of a yes": lambda r: confirm_module._card_by_card(
        "x", "order", [r], ["7"], "en").performed[0]["said"],
    "a breakdown": lambda r: confirm_module._breakdown_reply([r], 4, "", "en"),
}


@pytest.mark.parametrize("where", SAID)
def test_a_decision_of_the_module_is_read_and_a_failure_of_it_is_not(where):
    for word in (NOT_VALID, NOT_WAITING):
        said = SAID[where](_refusal(word))
        assert "has no such file" in said and not any(x in said for x in BROKE), said
        assert "docs/guide/" not in said, said

    said = SAID[where](_refusal(NOT_REFUSED))
    assert BROKE[0] in said and "usage.md" not in said, said


def test_a_breakdowns_summary_reads_each_fronts_refusal():
    rows = [_refusal(NOT_VALID, front="Export"), WriteResult(ok=True, ref="#8", front="Import")]

    said = confirm_module._breakdown_reply(rows, 4, "", "en")

    assert "has no such file" in said and BROKE[0] not in said, said


def test_what_a_yes_would_be_refused_for_is_read_before_the_question(deployment):
    module = SimpleNamespace(refused_before=lambda entry: DETAIL)

    said = engine._refused_before(deployment, module, {"kind": "ticket"}, "en")

    assert "has no such file" in said and BROKE[0] not in said, said


@pytest.mark.parametrize("refused", [True, False])
def test_the_first_pass_over_the_code_says_which_one_it_was(refused):
    from beeverforge.product.voice import baseline_done

    said = baseline_done(ok=False, detail=DETAIL, refused=refused, language="en")

    assert ("has no such file" in said) is refused and (BROKE[0] in said) is not refused, said


# ── 3. in the conversation's language ──────────────────────────────────────────────────────────

def test_the_tech_lead_is_asked_in_the_conversations_language(deployment, monkeypatch):
    asked: list[tuple[str, dict]] = []

    async def _perform(name, **said):
        asked.append((name, said))
        return SimpleNamespace(ok=True, message="", data={"ok": True, "outcome": "queued",
                                                          "said": ""})

    monkeypatch.setattr("beeverforge.actions.perform", _perform)
    queueing.put_in_queue(deployment, ["7"], place="after", anchor="3", by=ADMIN,
                          language="pt-PT")

    assert [(n, s.get("language")) for n, s in asked] == [
        ("product_ask_queue", "pt-PT"), ("product_ask_reorder", "pt-PT")], asked


def _door(monkeypatch, *, missing, language: str = "pt-PT") -> str:
    """What the real Tech Lead answers, in `language`, about a card whose door, on a project whose
    records are in English, found `missing`."""
    from beeverforge.runtime import ready as door
    from tests.test_every_sentence_a_person_reads_is_in_the_conversations_language import (
        _asked_to_queue,
    )

    said = contract.sentence(missing, "en")
    verdict = door.Verdict(card="#41", digest="d", ready=False, said=said,
                           missing=tuple(m.as_dict() for m in missing))
    monkeypatch.setattr(door, "latest", lambda project, card: door.Verdict.from_extra(
        verdict.as_extra()))
    return _asked_to_queue(monkeypatch, language=language, door=SimpleNamespace(
        ok=False, could_not_run="", kind="not_ready", said=said))


def test_the_question_a_card_is_held_for_is_asked_in_the_conversations_language(monkeypatch):
    """The project writes its cards in English and the person writes in Portuguese: the sentence is
    theirs, and the question is quoted as the card's reader asked it."""
    open_question = contract.needs_of_its_product_owner(contract.UNCLEAR, "en", question=QUESTION)

    said = _door(monkeypatch, missing=[open_question])

    assert "o cartão precisa de uma resposta a" in said and QUESTION in said, said
    assert "cannot start" not in said and "needs an answer" not in said, said
    assert "está escrito no" not in said, said


def test_what_exists_only_in_the_projects_language_is_said_to_be_on_the_card(monkeypatch):
    own_words = contract.Missing(needed="the table of the rates")
    open_question = contract.needs_of_its_product_owner(contract.UNCLEAR, "en", question=QUESTION)

    said = _door(monkeypatch, missing=[open_question, own_words])

    assert QUESTION in said and "the table of the rates" not in said, said
    assert "O que ainda falta está escrito no #41" in said, said
    assert "the table of the rates" in _door(monkeypatch, missing=[own_words], language="en")


@pytest.mark.parametrize("language, once", [("en", "Not queued"),
                                            ("pt-BR", "Não entrou na fila")])
def test_the_reply_says_once_that_the_card_did_not_go_in_the_queue(deployment, monkeypatch,
                                                                   language, once):
    from beeverforge.product import techlead_asks

    said = techlead_asks._say("board.not-ready", language, reason=OPEN)
    monkeypatch.setattr(queueing, "_ask", lambda *_a, **_k: {
        "ok": False, "outcome": "not-ready", "said": said})

    [card] = queueing.queue_each(deployment, ["7"], by=ADMIN, language=language)

    assert once in said and once not in card.why and card.why.startswith("It cannot"), card


@pytest.mark.parametrize("brazilian, european", [
    ("O time já foi avisado com o detalhe técnico.",
     "A equipa já foi avisada com o detalhe técnico."),
    ("Nada mudou — o time foi avisado e resolve.", "Nada mudou — a equipa foi avisada e resolve."),
    ("O time foi avisado.", "A equipa foi avisada."),
    ("Avisei o time, e o pedido foi registrado.", "Avisei a equipa, e o pedido foi registado."),
])
def test_what_is_said_of_the_team_agrees_with_it_in_portugal(brazilian, european):
    assert to_pt_pt(brazilian) == european


def test_no_platform_sentence_says_the_team_was_told_in_the_masculine():
    """Every Brazilian sentence of the product owner's tables, as Portugal reads it."""
    import re

    from beeverforge.product import voice

    def strings(value):
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            for v in value.values():
                yield from strings(v)
        elif isinstance(value, list | tuple):
            for v in value:
                yield from strings(v)

    every = [s for name, table in vars(voice).items() if name.startswith("_")
             for s in strings(table) if isinstance(table, dict)]
    wrong = [to_pt_pt(s) for s in every
             if re.search(r"equipa (já )?(foi|está|ficou) \w+(ado|ido)\b", to_pt_pt(s))]

    assert len(every) > 200 and wrong == [], wrong


# ── 4. the order read back names every card ────────────────────────────────────────────────────

def test_a_queued_card_that_waits_is_named_with_what_it_waits_for(deployment, cards, ready):
    queued, one = cards
    waits = _card(deployment, "After the first", waits=f"'#{queued[0]}'", column=QUEUE)
    _said(deployment, f"put #{one} first", f"Ok.\n[[FILA: {one}; primeiro]]")

    said = str(_yes(deployment))

    assert all(f"#{n}" in said for n in (one, *queued)), said
    assert f"#{waits} waits for #{queued[0]}" in said, said


@pytest.mark.parametrize("language, words, more", [
    ("en", "#{card} waits for #{dep}", " and 2 more."),
    ("pt-BR", "#{card} espera por #{dep}", " e mais 2.")])
def test_the_cards_that_wait_are_one_clause_bounded_like_every_list(deployment, cards, language,
                                                                    words, more):
    queued, _one = cards
    waiting = [_card(deployment, f"Waits {n}", waits=f"'#{queued[0]}'", column=QUEUE)
               for n in range(queueing.NAMED_MAX + 2)]

    _order, clause = queueing.queue_said(deployment, language).splitlines()

    assert words.format(card=waiting[0], dep=queued[0]) in clause, clause
    assert f"#{waiting[-1]}" not in clause and clause.endswith(more), clause
