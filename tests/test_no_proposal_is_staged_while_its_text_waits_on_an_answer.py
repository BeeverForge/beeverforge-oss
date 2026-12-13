"""No proposal is staged while what it would write waits on an answer (#670).

WHAT WAS MEASURED (journey 0 against 0.6.0-rc.1, #640, C-02). The owner asked for a CSV export in
the client's currency. The role named both conflicts and wrote "Preciso de duas respostas suas
antes de fechar o texto: 1. «Moeda do cliente» é sempre real …? 2. O filtro … vale só para a
exportação ou também para a lista?" — and under it, in the same message, the platform staged a
proposal with a yes button that had already chosen both answers for the person: the filter for
the export only, values "na moeda do cliente da reserva". It happened three times in one sitting.

THE SIGNAL, AND WHY IT IS THE DRAFTER'S. The role's prose is a model's sentence, and reading "I need
answers first" out of it would be a word list over a sentence, which ADR-0028 refused for a yes.
The drafter already writes, in a field, what it could not determine (`questions`, kept in the
requirement as open questions). It now writes apart what it CANNOT WRITE WITHOUT
(`RequirementDraft.ask_first`): a question whose answer would change `must_be_true`. The platform
reads the field, never the prose — any entry and nothing is staged — as the card's loop already
holds a card whose judge has a question (#383).

THE RULE THIS FILE HOLDS, swept over every drafter a turn reaches — the requirement, the requested
card, the defect:
  1. a drafter that says its text waits on an answer stages nothing, and the person is asked;
     what was already on the table for them stays there;
  2. ONE question the draft waits on reaches the person at a time, in their language: the first
     still unanswered, a line counting those behind it, unless the reply already asks one;
     "show it" lists them all. Read per question off the field, never by a scan of
     the prose for a question mark (review of #721);
  3. a requirement staged with questions still open says, under it, that they can be answered
     after the text;
  4. the drafter is told what `ask_first` is for, and its answer is read.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

import beeverforge.product.channel as pc
from beeverforge.contracts import AgentRunResult
from beeverforge.product.role import _DRAFT_SCHEMA, ProductAnswer, ProductRole, RequirementDraft
from beeverforge.product.voice import asked_first, card_needs, still_open
from tests.test_a_card_is_drafted_and_judged_before_the_yes import GOOD, _judge_says, _World
from tests.test_a_card_is_drafted_and_judged_before_the_yes import (  # noqa: F401
    _clean as _clean,  # the fixture, reused
)
from tests.test_a_redraft_is_written_from_the_conversation_and_the_draft_it_replaces import (
    ADJUSTED,
    ASKED,
    CARD,
    CONVERSATION,
)
from tests.test_confirmation_by_click import ADMIN, KEY, _project
from tests.the_chat_turn import chat_turn

QUESTIONS = ["A moeda do cliente é sempre real, ou há clientes em outras moedas?",
             "O filtro por período vale só para a exportação ou também para a lista?"]
ASKING = ("Preciso de duas respostas suas antes de fechar o texto:\n1. " + QUESTIONS[0] + "\n2. "
          + QUESTIONS[1])
WRITTEN = RequirementDraft(title="Exportar as reservas em CSV pela tela de reservas",
                           must_be_true=["um botão baixa um CSV com as reservas do período"])
WAITS = WRITTEN.model_copy(update={"ask_first": QUESTIONS})


class _Asking(_World):
    """The card loop of `_World`, a requirement drafter beside it, and the role's reply scripted."""

    def __init__(self, gesture: dict, *, reply: str = ASKING, drafts=(WAITS,), judge=None):
        super().__init__(CARD, CARD, CARD, CARD, judge=judge)
        self.gesture, self.reply, self.drafts = gesture, reply, list(drafts)

    def answer(self, question, **_):
        return SimpleNamespace(**{"ok": True, "decisions": [], "gesture": "", "violates": None,
                                  "is_ticket": False, "is_defect": False, "is_request": False,
                                  "ticket_title": "", "text": self.reply, **self.gesture})

    def draft(self, request, **_):
        return ProductAnswer(ok=True, draft=self.drafts.pop(0))


#: drafter → the role's gesture, and how that drafter says its text waits on an answer
WAITING = {
    "requirement": lambda: _Asking({"is_request": True}),
    "card": lambda: _Asking({"is_ticket": True, "ticket_title": CARD["title"]},
                            judge=lambda p: _judge_says(2, ask=QUESTIONS[0])),
    "defect": lambda: _Asking({"is_defect": True}, judge=lambda p: _judge_says(2, ask=QUESTIONS[0])),
}


@pytest.fixture
def conversation(monkeypatch):
    from beeverforge.memory import transcript

    monkeypatch.setattr(transcript, "render", lambda *a, **k: CONVERSATION)


def _waiting():
    return pc.find_waiting(KEY, KEY, person=ADMIN, project=_project())[1]


# ── 1. nothing staged, the person asked ────────────────────────────────────────────────────────

@pytest.mark.parametrize("drafter", sorted(WAITING))
def test_a_drafter_whose_text_waits_on_an_answer_stages_nothing_and_asks(drafter, conversation):
    said = str(chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY, module=WAITING[drafter]()))

    assert _waiting() is None, _waiting()
    assert QUESTIONS[0] in said, said


def test_TODAYS_RUN_the_requirement_is_not_proposed_under_the_questions_it_needs(conversation):
    said = str(chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY,
                         module=_Asking({"is_request": True})))

    assert _waiting() is None
    assert said == f"{ASKING}\n\n" + asked_first(questions=[], language="pt-BR"), said


def test_what_was_on_the_table_stays_when_its_redraft_waits_on_an_answer(conversation):
    world = _Asking({"is_request": True}, reply="Certo.", drafts=(WRITTEN, WAITS))
    world.confirmed = lambda reply, *, proposal: "neither"
    chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY, module=world)
    staged = _waiting()

    chat_turn(_project(), text=ADJUSTED, user=ADMIN, thread=KEY, module=world)

    assert _waiting() is not None and _waiting()["answer"].draft == staged["answer"].draft


# ── 2. the questions, listed when the reply did not ask them ───────────────────────────────────

def test_one_question_is_asked_when_the_reply_did_not_ask_them(conversation):
    said = str(chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY,
                         module=_Asking({"is_request": True}, reply="Certo, entendi o pedido.")))

    assert said.endswith(asked_first(questions=QUESTIONS, language="pt-BR")), said
    assert QUESTIONS[0] in said and QUESTIONS[1] not in said
    assert "(e mais 1 depois desta)" in said


#: What the role may write above a draft that waits on an answer: asking nothing, asking something
#: else, asking one of the drafter's questions — in its own case, spacing and punctuation — or all.
REPLIES = {
    "asks nothing": "Certo, entendi o pedido.",
    "asks something else": "Entendi o pedido. Posso seguir?",
    "quotes another question": ('Entendi. (O requisito 2 pergunta "a moeda e sempre o real?" — vou '
                                "conferir.)"),
    "asks one of them": "Preciso saber: " + QUESTIONS[0],
    "asks one, in its own case and spacing": ("preciso saber:  "
                                              + QUESTIONS[1].upper().rstrip("?") + "."),
    "asks all of them": ASKING,
}


def _flat(text: str) -> str:
    return " ".join(text.casefold().split())


@pytest.mark.parametrize("reply", sorted(REPLIES))
def test_REVIEW_OF_721_every_question_the_draft_waits_on_reaches_the_person_once(reply,
                                                                               conversation):
    """Read off the FIELD, per question: a reply that asked something else, or one of the two, left
    the person with none of the questions the hold waits on, and the hold looped. The person is
    shown at least one, and none twice: the first, unless the reply already asks one."""
    said = str(chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY,
                         module=_Asking({"is_request": True}, reply=REPLIES[reply])))

    assert _waiting() is None
    shown = [_flat(said).count(_flat(q).rstrip("?")) for q in QUESTIONS]
    assert max(shown) == 1 and sum(shown) == (2 if reply == "asks all of them" else 1), (
        reply, shown, said)


# ── 3. a draft staged with questions open ──────────────────────────────────────────────────────

def test_a_staged_requirement_says_what_it_leaves_open_can_be_answered_after_it(conversation):
    open_ = WRITTEN.model_copy(update={"questions": ["Qual o nome do arquivo?"]})

    said = chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY,
                     module=_Asking({"is_request": True}, reply="Certo.", drafts=(open_,)))

    assert _waiting() is not None
    # THE SHORT PROPOSAL COUNTS WHAT IS OPEN; the whole of it, questions included, is one word
    # away (`mostrar tudo`) and in the structured reply (ADR-0047, amended 2026-12-09)
    assert "1 pergunta em aberto" in str(getattr(said, "text", said))
    whole = str(chat_turn(_project(), text="mostrar tudo", user=ADMIN, thread=KEY,
                          module=_Asking({}, reply="")))
    assert whole.endswith(still_open(questions=["Qual o nome do arquivo?"], language="pt-BR"))


def test_a_staged_requirement_with_nothing_open_says_nothing_of_it(conversation):
    said = chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY,
                     module=_Asking({"is_request": True}, reply="Certo.", drafts=(WRITTEN,)))

    assert _waiting() is not None
    assert "Fica em aberto" not in str(getattr(said, "text", said))


# ── 4. the drafter is told, and its answer read ────────────────────────────────────────────────

class _Harness:
    name = "recording"

    def __init__(self, said: str) -> None:
        self.said, self.prompts = said, []

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.said)


def test_the_drafter_is_told_what_ask_first_is_for_and_its_answer_is_read():
    from beeverforge.adapters.sandbox.base import Workspace

    harness = _Harness(WAITS.model_dump_json())
    answer = ProductRole(harness).draft(
        sandbox=SimpleNamespace(run=lambda **k: (0, "")),
        workspace=Workspace(path="/tmp", branch="main", base_branch="main"), request=ASKED)

    assert '"ask_first": [str]' in _DRAFT_SCHEMA
    assert "`ask_first` IS FOR WHAT YOU CANNOT WRITE WITHOUT" in harness.prompts[0]
    assert answer.draft.ask_first == QUESTIONS


def test_a_card_that_waits_on_an_answer_asks_the_judges_question(conversation):
    """The card's loop held this before #670 (#383); it is in the sweep so the family stays one."""
    said = str(chat_turn(_project(), text=ASKED, user=ADMIN, thread=KEY, module=WAITING["card"]()))

    assert card_needs(ask=QUESTIONS[0], language="pt-BR") in said
    assert GOOD["title"] not in said


# ── 5. ONE question, in the person's language (the defect of the real-model run) ───────────────

THREE = ["What should 'waiting' count from: the last state change, or the last action?",
         "Who is told when it passes the limit?", "Does it apply to closed requests too?"]
THREE_SPOKEN = ["Desde quando deve contar a espera: da última mudança de estado ou da última "
                "ação?", "Quem é avisado quando passa o limite?",
                "Aplica-se também aos pedidos fechados?"]


def _portugal():
    return _project().model_copy(update={"language": "en", "portuguese": "pt-PT"})


def _three(spoken=THREE_SPOKEN, ask=THREE):
    return WRITTEN.model_copy(update={"ask_first": list(ask), "ask_first_spoken": list(spoken)})


PEDIDO = "Preciso que o sistema avise a equipa quando um pedido ficar à espera mais de cinco dias."
RESPOSTA = "Quero que a equipa seja avisada quando um pedido ficar parado mais de cinco dias."


def _turn(draft, text=PEDIDO, project=None):
    return str(chat_turn(project or _portugal(), text=text, user=ADMIN, thread=KEY,
                         module=_Asking({"is_request": True}, reply="Certo.", drafts=(draft,))))


def test_a_pt_PT_conversation_on_an_english_record_gets_one_question_in_portuguese(conversation):
    said = _turn(_three(THREE_SPOKEN[:1], THREE[:1]))

    assert THREE_SPOKEN[0] in said and THREE[0] not in said, said
    assert "você" not in said.casefold() and "mostro-lho" in said, said
    assert "depois desta" not in said and "Preciso de saber:" in said


def test_with_three_pending_exactly_one_is_shown_and_the_rest_counted(conversation):
    said = _turn(_three())

    assert THREE_SPOKEN[0] in said
    assert THREE_SPOKEN[1] not in said and THREE_SPOKEN[2] not in said
    assert said.count("(e mais 2 depois desta)") == 1, said
    assert "1. " not in said


def test_after_the_answer_the_next_question_is_the_one_shown(conversation):
    first = _turn(_three())
    again = _turn(_three(THREE_SPOKEN[1:], THREE[1:]), text=RESPOSTA)

    assert THREE_SPOKEN[0] in first and THREE_SPOKEN[1] in again
    assert THREE_SPOKEN[0] not in again and "(e mais 1 depois desta)" in again


def test_show_it_lists_every_pending_question(conversation):
    _turn(_three())

    whole = str(chat_turn(_portugal(), text="mostrar tudo", user=ADMIN, thread=KEY,
                          module=_Asking({}, reply="")))

    for n, question in enumerate(THREE_SPOKEN, 1):
        assert f"{n}. {question}" in whole, whole
    assert "você" not in whole.casefold()


def test_a_draft_without_spoken_questions_asks_in_the_records_words(conversation):
    said = _turn(_three([], THREE))

    assert THREE[0] in said and "(e mais 2 depois desta)" in said


def test_the_drafter_is_asked_for_the_questions_in_the_persons_language():
    from beeverforge.adapters.sandbox.base import Workspace

    assert '"ask_first_spoken": [str]' in _DRAFT_SCHEMA
    harness = _Harness(_three().model_dump_json())
    answer = ProductRole(harness, spoken="pt-PT").draft(
        sandbox=SimpleNamespace(run=lambda **k: (0, "")),
        workspace=Workspace(path="/tmp", branch="main", base_branch="main"), request=PEDIDO)

    assert "Write `summary`, `ask_first_spoken`" in harness.prompts[0]
    assert answer.draft.ask_first_spoken == THREE_SPOKEN


# ── 5. in a room, what a draft waits on is its writer's ────────────────────────────────────────

OTHER = "U2"


def _room():
    """Portugal's, with a second admin: two people who write to the role in one room."""
    project = _portugal()
    cfg = project.product.model_copy(update={"admins": [ADMIN, OTHER]})
    return project.model_copy(update={"product": cfg})


def _as(user, draft, text=PEDIDO):
    return str(chat_turn(_room(), text=text, user=user, thread=KEY,
                         module=_Asking({"is_request": True}, reply="Certo.", drafts=(draft,))))


def _show_all(user):
    return str(chat_turn(_room(), text="mostrar tudo", user=user, thread=KEY,
                         module=_Asking({}, reply="")))


def test_show_it_in_a_room_lists_the_asker_s_questions_and_never_somebody_elses(conversation):
    _as(ADMIN, _three())

    other_list = _show_all(OTHER)

    assert not any(q in other_list for q in THREE_SPOKEN), other_list
    mine = _show_all(ADMIN)
    assert all(q in mine for q in THREE_SPOKEN), mine


def test_a_second_persons_draft_does_not_erase_the_first_persons_questions(conversation):
    _as(ADMIN, _three())
    other = ["Quem recebe o aviso quando o pedido fica parado?"]
    _as(OTHER, _three(other, other), text=RESPOSTA)

    mine = _show_all(ADMIN)
    theirs = _show_all(OTHER)

    assert all(q in mine for q in THREE_SPOKEN), mine
    assert other[0] in theirs and not any(q in theirs for q in THREE_SPOKEN), theirs
