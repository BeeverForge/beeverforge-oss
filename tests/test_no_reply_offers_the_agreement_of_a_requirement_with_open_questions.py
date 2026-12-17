"""No reply offers the agreement of a requirement whose questions are still open.

WHAT HAPPENED. A requirement was written with six questions open. The product owner named two of them
and asked: "do you want to agree it as it stands, or settle those two questions first?" The person
said it was agreed, and the platform refused: six questions were open. The role had nothing in front
of it that said so: the index it reads said `proposed`, like any other text.

THE RULES.
  1. What the role reads says how many questions each requirement leaves open, the first of them, and
     that it is not agreed while one is open. Read from the document.
  2. A reply that offers the agreement anyway is not said: the role writes it again, told how many
     are open and which is the first; one that offers it again has that sentence replaced by the
     platform's, with the count and the first question.
  3. The platform's own sentence over a requirement just written follows the same rule.
"""
# ruff: noqa: F811 — `deployment` and friends are fixtures, imported by name

from __future__ import annotations

import re
from types import SimpleNamespace

import pytest

from beeverforge.product import acts, engine, known, voice
from beeverforge.product import model as read_model
from beeverforge.product.corpus import ACCEPTED, DROPPED, OBSERVED, Corpus, Requirement
from beeverforge.product.role import ProductRole, read_answer, requirement_index
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    deployment,
)
from tests.test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after import ROOM

QUESTIONS = ["Which columns go in the file?", "Do the archived rows go in it?",
             "Do the filters of the screen apply?", "What is the file called?",
             "Who may export?", "Which date format?"]


def _req(number: int = 3, *, questions=tuple(QUESTIONS), status: str = "proposed", **more):
    body = "## Statement\n\nA button exports the list.\n"
    if questions:
        body += "\n## Open questions\n\n" + "\n".join(f"- {q}" for q in questions) + "\n"
    return Requirement(number=number, slug="export", path=f"requirements/{number:04d}-export.md",
                       title="Export the list", status=status, body=body, **more)


def _module(project, *reqs):
    ctx = SimpleNamespace(available=True, corpus=Corpus(requirements=list(reqs)), docs_path="",
                          domain=None)
    return SimpleNamespace(project=project, context=lambda: ctx,
                           record_decisions=lambda *_a, **_k: None)


def _exchange(project, *again: str, text: str = "yes", module=None, conversation: str = ""):
    said = iter(again)
    ex = engine.Exchange(project, engine.Message(project=ROOM, conversation="c1", speaker=ADMIN,
                                                 text=text), module=module or _module(
                                                     project, _req()))
    ex.conversation = conversation
    notes: list[str] = []
    ex.ask_again = lambda note: (notes.append(note), read_answer(next(said)))[1]
    return ex, notes


# ── 1. the conversation ────────────────────────────────────────────────────────────────────────

OFFERED = {
    "en": "Requirement 3 is written, and the questions about the columns and the archived rows "
          "are still open. Do you want to agree it as it stands, or settle those two questions "
          "first?",
    "pt-BR": "O requisito 3 já está escrito, e as perguntas sobre as colunas e as linhas "
             "arquivadas continuam sem resposta. Quer dá-lo como acordado tal como está, ou "
             "prefere primeiro decidir essas duas perguntas?"}


@pytest.mark.parametrize("language", OFFERED)
def test_THE_CONVERSATION_a_reply_that_offers_it_is_written_again_from_the_record(
        deployment, language):
    right = "Requirement 3 has 6 questions open. Which columns go in the file?"
    ex, notes = _exchange(deployment, right)
    ex.lang = language

    reply = str(engine._the_reply(ex, read_answer(OFFERED[language])))

    assert reply == right, reply
    assert len(notes) == 1 and "REQ-0003" in notes[0] and "6 questions" in notes[0], notes
    assert QUESTIONS[0] in notes[0] and "NOT SENT" in notes[0], notes


@pytest.mark.parametrize("language, line", [
    ("en", f"Requirement 3 cannot be agreed yet: 6 questions are still open. The first: "
           f"{QUESTIONS[0]}"),
    # the questions are recorded in English: a Portuguese sentence does not quote them
    ("pt-BR", "O requisito 3 ainda não pode ser acordado: 6 perguntas continuam em aberto. "
              "Pergunte quais são e eu digo cada uma.")])
def test_a_reply_that_offers_it_twice_has_that_sentence_replaced_by_the_platforms(
        deployment, language, line):
    ex, notes = _exchange(deployment, OFFERED[language])
    ex.lang = language

    reply = str(engine._the_reply(ex, read_answer(OFFERED[language])))

    assert len(notes) == 1 and reply.endswith(line), reply
    assert reply.count("?") == line.count("?"), f"the offer is still in it: {reply}"
    assert reply.startswith(OFFERED[language].split(". ")[0]), reply


def test_one_question_open_is_said_as_one():
    said = voice.agreement_waits(number=3, count=1, first="Who may export?", language="en")

    assert said == ("Requirement 3 cannot be agreed yet: one question is still open: "
                    "Who may export?")


# ── 2. which replies offer it ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("text", [
    *OFFERED.values(),
    "Shall I mark it as agreed?", "Can we consider requirement 3 agreed?",
    "Do you accept the requirement as it is?", "When you tell me it is agreed, it counts.",
    "Posso marcar o requisito 3 como acordado?", "Quer aceitar o requisito 3 assim?",
    "Está acordado?", "Quando me disser que está acordado, vira promessa.",
    "Basta dizer que está acordado.", "Quer dá-lo como aceite?"])
def test_these_offer_the_agreement(text):
    assert known.offers_the_agreement(text), text


@pytest.mark.parametrize("text", [
    "Requirement 3 cannot be agreed yet. Which columns go in the file?",
    "Before it can be agreed, which columns go in the file?",
    "Que colunas entram no ficheiro, para o requisito poder ser acordado?",
    "O requisito 3 ainda não pode ser acordado: faltam 6 perguntas. Que colunas entram?",
    "It was agreed in March. Which columns go in the file?",
    "Do you agree with showing the newest first?", "Está de acordo com guardar noventa dias?",
    "Which currencies are accepted?", "Aceita a entrega do #31?", "Quem pode exportar?"])
def test_these_do_not(text):
    assert not known.offers_the_agreement(text), text


@pytest.mark.parametrize("req", [
    _req(questions=()), _req(status=ACCEPTED), _req(status=DROPPED), _req(superseded_by=4)],
    ids=["nothing-open", "agreed", "dropped", "superseded"])
def test_a_requirement_with_nothing_to_hold_its_agreement_is_offered_freely(deployment, req):
    ex, notes = _exchange(deployment, module=_module(deployment, req))

    assert str(engine._the_reply(ex, read_answer(OFFERED["en"]))) == OFFERED["en"]
    assert notes == []


@pytest.mark.parametrize("text, conversation, held", [
    ("is REQ-0003 done?", "", True),
    ("is it done?", "[product owner] I wrote requirement 2.\n[person] and requirement 3?", True),
    ("is it done?", "[product owner] I wrote requirement 3.\n[person] and requirement 2?", False),
    ("is it done?", "", False)],
    ids=["the-message", "named-last", "another-named-last", "none-named"])
def test_the_requirement_is_the_one_named_last_where_the_reply_names_none(
        deployment, text, conversation, held):
    ex, notes = _exchange(deployment, "It has 6 questions open.", text=text,
                          conversation=conversation,
                          module=_module(deployment, _req(), _req(2, questions=())))

    engine._the_reply(ex, read_answer("It is written. Shall I mark it as agreed?"))

    assert bool(notes) is held, notes


def test_a_person_who_says_it_is_agreed_meets_the_platforms_refusal_and_no_second_one(deployment):
    """The act itself is held where it always was (`why_not_agreed_yet`), not by the sentence."""
    answer = read_answer("Shall I mark it as agreed?\n[[ACORDO: REQ-0003]]")

    ex, _notes = _exchange(deployment)

    assert known.against_the_record(ex.module, answer, asked="requirement 3 is agreed",
                                    conversation="", language="en") == []


def test_a_corpus_that_cannot_be_read_holds_nothing_back(deployment):
    def _fails():
        raise OSError("the documents are out of reach")

    ex, notes = _exchange(deployment, module=SimpleNamespace(
        project=deployment, context=_fails, record_decisions=lambda *_a, **_k: None))

    assert str(engine._the_reply(ex, read_answer(OFFERED["en"]))) == OFFERED["en"]
    assert notes == []


# ── 3. what the role reads ─────────────────────────────────────────────────────────────────────

def test_the_index_says_how_many_are_open_and_that_it_is_not_agreed_yet():
    index = requirement_index(Corpus(requirements=[
        _req(), _req(4, questions=()), _req(5, status=ACCEPTED), _req(6, status=OBSERVED)]))

    row = next(x for x in index.splitlines() if x.startswith("| REQ-0003"))
    assert "proposed, 6 questions open" in row, row
    assert "| proposed |" in next(x for x in index.splitlines() if x.startswith("| REQ-0004"))
    assert "| accepted |" in next(x for x in index.splitlines() if x.startswith("| REQ-0005"))
    assert "observed, 6 questions open" in index, index


def test_the_prompt_of_an_answer_says_the_first_of_them_and_never_to_offer_the_agreement():
    many = [_req(n) for n in range(3, 3 + known.NAMED_OPEN + 2)]
    role = ProductRole(None, corpus=Corpus(requirements=many))

    lines = "\n".join(role._requirements_pointer(None))

    assert re.search(r"REQ-0003 — 6 questions open; the first: “Which columns", lines), lines
    assert "never offer its agreement" in lines and "how many" in lines, lines
    assert lines.count("the first: “") == known.NAMED_OPEN and "2 more" in lines, lines
    plain = ProductRole(None, corpus=Corpus(requirements=[_req(4, questions=())]))
    assert "never offer its agreement" not in "\n".join(plain._requirements_pointer(None))


def test_the_roles_file_of_the_requirements_says_it_too():
    made = read_model.ProductModel(key="acme", members=["acme"])
    rows = read_model._requirements(Corpus(requirements=[_req()]), made)

    assert rows[0]["open_questions"] == 6, rows
    made.requirements = rows
    text = read_model._render_requirements(made, read_model.Names(()))
    assert "proposed, 6 questions open" in text, text


def test_the_act_says_never_to_offer_it():
    said = acts.procedure("agree")

    assert "never offer its agreement" in said and "how many" in said, said


# ── 4. the platform's own sentence ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language, offer, opens", [
    ("en", "When you tell me it is agreed", "6 questions are still open"),
    ("pt-BR", "Quando você me disser que está acordado", "6 perguntas continuam em aberto")])
def test_a_requirement_written_with_questions_open_is_not_offered_for_agreement(
        language, offer, opens):
    free = voice.written_up(title="Export", url="u", number=3, language=language)
    held = voice.written_up(title="Export", url="u", number=3, language=language,
                            questions=list(QUESTIONS))

    assert offer in free and offer not in held, held
    assert opens in held and QUESTIONS[1] not in held, held
    # the questions are recorded in English: quoted to the person who reads English alone
    assert (QUESTIONS[0] in held) is (language == "en"), held
    assert not known.offers_the_agreement(held), held


def test_the_yes_that_writes_it_hands_over_its_questions(deployment):
    from beeverforge.product import confirm as confirm_module
    from beeverforge.product.authoring import WriteResult
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    answer = ProductAnswer(ok=True, draft=RequirementDraft(
        title="Export", must_be_true=["A button exports the list."], questions=list(QUESTIONS)))
    module = SimpleNamespace(project=deployment, _via="api", propose=lambda *_a, **_k: WriteResult(
        ok=True, number=3, merged=True, url="u"))

    said = str(confirm_module._confirm_draft(
        deployment, {"kind": "draft", "answer": answer, "document": True}, module=module,
        user=ADMIN, lang="en"))

    assert "6 questions are still open" in said and QUESTIONS[0] in said, said
