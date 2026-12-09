"""A proposal tells what it relies on, or reverses, in one line of the person's language.

THE RUN (a real model, the hosted factory). The message that proposes a requirement was a title and
three bullets, and then the platform appended the dependency block: a header, and one bullet per
related requirement, each a long ENGLISH paragraph (the record's language), about 350 words in all,
to a Portuguese speaker. The explanations are the record's: they belong in the structured
`proposal` and in "show it", whole. The chat gets one line.

THE RULE. The chat is a short dialogue in the person's language; the document is whole, one step
away. Nothing here cuts the document: it only says in the chat what the document says at length.
"""
from __future__ import annotations

import re

import pytest

import beeverforge.product.channel as pc
from beeverforge.product import engine, voice
from beeverforge.product.role import (
    _DRAFT_SCHEMA,
    REQUEST_WHEN,
    STAGED_AFTER_YOUR_REPLY,
    Conflict,
    ProductAnswer,
    ProductRole,
    RequirementDraft,
)
from tests.test_a_staged_draft_shows_every_criterion import _NoModelIsAsked, _the_project_speaking
from tests.the_chat_turn import chat_turn

LONG_9 = ("REQ-0009 records every assignment, reassignment, unassignment and start of triage, with "
          "who did it and when, so that the history of a ticket can always be reconstructed. It "
          "relies on REQ-0009's history and live updates to show the current owner in the list.")
LONG_14 = ("REQ-0014 defines the notification a person receives when a ticket is assigned to them, "
           "by e-mail and in the panel. The new requirement reads that notification's recipient "
           "and must not change when or how it is sent, which REQ-0014 decided earlier.")
LEAD = ("Entendi: queres que o responsável de um pedido possa ser trocado sem perder o histórico. "
        "Fica por decidir se a troca avisa a pessoa anterior.")
CRITERIA = ["The owner of a ticket can be changed from the ticket page",
            "Every change of owner is recorded with who did it and when",
            "The previous owner is shown in the history",
            "A change of owner is refused for a closed ticket"]
SUMMARY = ["Troca o responsável de um pedido a partir da página do pedido",
           "Cada troca fica registada, com quem e quando",
           "Um pedido fechado não pode mudar de responsável"]


def _words(text: str) -> int:
    return len(re.findall(r"\S+", text))


def _staged(conflicts, spoken="pt-PT", recorded="en"):
    draft = RequirementDraft(title="Reassign a ticket", must_be_true=list(CRITERIA),
                             summary=list(SUMMARY), conflicts=list(conflicts))
    project = _the_project_speaking(spoken, recorded)
    module = _NoModelIsAsked(draft=ProductAnswer(ok=True, text=LEAD, is_request=True, draft=draft))
    reply = engine.offer_draft(project, request="x", user="U1", thread="t1", module=module,
                               preamble=LEAD + "\n\n")
    module.armed = True
    return project, module, reply


TWO_RELATED = [
    Conflict(requirement=9, kind="depends_on", explanation=LONG_9,
             gist="usa o histórico de atribuições"),
    Conflict(requirement=14, kind="narrows", explanation=LONG_14,
             gist="usa o aviso de atribuição"),
]


def test_the_whole_proposal_message_for_the_realistic_case_is_150_words_or_fewer():
    """A Portuguese speaker, an English record, four criteria, two related requirements."""
    _p, _m, reply = _staged(TWO_RELATED)

    assert _words(reply.text) <= 150, f"{_words(reply.text)} words:\n{reply.text}"
    assert "REQ-0009" not in reply.text and "relies on" not in reply.text, reply.text
    assert "requisitos 9 e 14" in reply.text and "sem os alterar" in reply.text, reply.text
    assert reply.text.count("⚠️") == 0, "a tie that changes nothing is not a warning"
    assert not re.search(r"\b(the|and|relies|records)\b", reply.text.replace(
        "Reassign a ticket", "")), reply.text


def test_it_is_told_before_the_yes_that_it_depends_on_a_decided_requirement():
    _p, _m, reply = _staged(TWO_RELATED[:1])

    assert "requisito 9" in reply.text
    assert reply.text.index("requisito 9") < reply.text.index("*sim*")


@pytest.mark.parametrize("lang", ["pt-BR", "pt-PT", "en"])
def test_the_line_is_in_the_persons_language(lang):
    _p, _m, reply = _staged(TWO_RELATED, spoken=lang)

    if lang == "en":
        assert "ties in with requirements 9 and 14" in reply.text, reply.text
    else:
        assert "Liga-se aos requisitos 9 e 14" in reply.text, reply.text


def test_one_requirement_is_said_in_the_singular():
    _p, _m, reply = _staged(TWO_RELATED[:1])

    assert "Liga-se ao requisito 9, sem o alterar." in reply.text, reply.text


def test_a_requirement_that_would_be_reversed_gets_its_own_short_sentence_with_a_warning():
    reversed_ = Conflict(requirement=14, kind="contradicts", explanation=LONG_14,
                         gist="deixa de avisar por e-mail a pessoa anterior")
    _p, _m, reply = _staged([TWO_RELATED[0], reversed_])

    assert "⚠️" in reply.text and "Antes de confirmar" in reply.text, reply.text
    assert "requisito 14 — deixa de avisar por e-mail a pessoa anterior" in reply.text, reply.text
    assert "Liga-se ao requisito 9, sem o alterar." in reply.text, reply.text
    assert "REQ-0014" not in reply.text, "the record's paragraph stays in the record"
    assert reply.text.index("⚠️") < reply.text.index("*sim*")
    assert _words(reply.text) <= 150, _words(reply.text)


def test_without_a_gist_a_contradiction_is_told_in_the_platforms_own_words_not_the_records():
    old = Conflict(requirement=14, kind="contradicts", explanation=LONG_14)
    _p, _m, reply = _staged([old])

    assert "requisito 14" in reply.text and "vai contra" in reply.text, reply.text
    assert "REQ-0014" not in reply.text, reply.text


def test_a_conflict_that_names_no_requirement_is_still_said_without_the_record_text():
    vague = Conflict(requirement=None, kind="depends_on", explanation=LONG_9)
    _p, _m, reply = _staged([vague])

    assert "Liga-se a algo que já foi decidido, sem o alterar." in reply.text, reply.text
    assert "REQ-0009" not in reply.text


def test_the_header_and_every_relation_sentence_are_in_every_language_the_frame_speaks():
    for table in (voice._RELATED, voice._RELATED_UNNAMED, voice._REVERSED):
        assert set(table) >= set(voice._CONFIRM), (table, "a language has no words for it")
    assert set(voice._REVERSED["en"]) == set(voice._REVERSED["pt-BR"]) == {"contradicts",
                                                                          "duplicates"}


def test_the_structured_reply_carries_every_relation_whole_in_the_records_words():
    _p, _m, reply = _staged(TWO_RELATED)

    assert [r.model_dump() for r in reply.proposal.relations] == [
        {"number": 9, "kind": "depends_on", "text": LONG_9},
        {"number": 14, "kind": "narrows", "text": LONG_14}]
    assert [r["number"] for r in reply.model_dump(mode="json")["proposal"]["relations"]] == [9, 14]


def test_show_it_still_returns_everything_with_the_full_relation_texts():
    project, module, _first = _staged(TWO_RELATED)

    shown = chat_turn(project, text="mostrar tudo", user="U1", thread="t1", module=module)

    assert LONG_9 in shown and LONG_14 in shown, shown
    for criterion in CRITERIA:
        assert criterion in shown
    assert pc.pending_for("t1", project=project) is not None


def test_the_yes_records_exactly_the_staged_document_with_its_whole_explanations():
    project, module, _first = _staged(TWO_RELATED)
    chat_turn(project, text="sim", user="U1", thread="t1", module=module)

    [(answer, _who)] = module.proposed
    assert answer.draft.must_be_true == CRITERIA
    assert [c.explanation for c in answer.draft.conflicts] == [LONG_9, LONG_14]


def test_the_drafter_is_asked_for_a_gist_in_the_spoken_language_beside_the_full_text():
    assert '"gist": str' in _DRAFT_SCHEMA
    role = ProductRole.__new__(ProductRole)
    role.spoken, role.language = "pt-PT", "en"
    said = role._summary_is_spoken()
    assert "`gist`" in said and "`summary`" in said, said
    assert Conflict().gist == "", "a draft written before the gist existed still parses"


def test_the_lead_before_a_proposal_is_told_to_be_at_most_two_sentences():
    for text in (STAGED_AFTER_YOUR_REPLY, REQUEST_WHEN):
        assert "at most two sentences" in text, text
    assert "summary" in STAGED_AFTER_YOUR_REPLY, "the lead must not repeat what the summary says"
