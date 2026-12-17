"""The reply never claims an act the platform refused or did not do.

THE CHECK (a sandbox project, 2026-12-13). The product owner answered a question and ended with one
of its own: did they want to know where each card stands in the queue? The person said yes, that
works. The role read that yes as the acceptance of card #31, delivered minutes before, and replied
that the card was as expected and the yes was the acceptance of that delivery, with the act
`[[ACEITE: #31]]`. The platform refused it (no change of #31 waits for them, so there is nothing to
accept) and said so UNDER the claim. The record was right and the reply contradicted it; the
question the yes did answer was left without an answer.

TWO CAUSES. Every act the platform refuses before asking for a yes was answered as "the role's
reply, then why not" (`engine._run_intent`, `_offer_accept`, `_offer_adjust`, `_stage_batch`, …) —
the family of the lost marker (`role._sweep`, `voice.acts_not_done`), whose line also stood beside
the claim. And the role was never told the platform's own rule: a bare yes answers what was asked
LAST of that person (`product/last_asked.py`).

NOW, for every act: the role is told once that the act was not done, and why, and what it had asked
last, and writes its reply again without the claim (`engine._said_again`); the platform's own
sentence says what happened. A second reply that claims it again, or none, is not said at all:
the platform's sentence stands alone. Nothing is asked again when every act was done.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import engine, staging
from beeverforge.product.role import ProductAnswer, read_answer
from tests.test_the_conversation_is_pinned import (  # noqa: F401
    ADMIN,
    OTHER,
    ROOM,
    _Conversation,
    _Module,
    _project,
    _req,
    ledger,
    table,
)

QUESTION = "Quer que eu diga em que posição está cada cartão agora?"
YES = "Sim, isso funciona."
CLAIM = "Entendido: o #31 ficou como esperava, e o seu sim é a aceitação dessa entrega."
REFUSED = "nenhuma mudança do #31 está esperando por você agora, então não há o que aceitar."
POSITIONS = "O #26 é o primeiro da fila, o #27 o segundo e o #28 o terceiro."
PROPOSED = _req(7, "Exportar o extrato", status="proposed")
DROPPED = _req(8, "Enviar por fax", status="dropped")
AGREED = _req(4, "Extrato conciliado", status="accepted")


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging._PENDING.clear()
    yield
    staging._PENDING.clear()


class _Role(_Module):
    """The suite's module, answering from a script: each call takes the next reply, the last one
    again when there is none left. `said_to_it` is what the model was handed, call by call."""

    def __init__(self, project, *replies: str, accepts: bool = False, **kw):
        super().__init__(project, **kw)
        self.script = list(replies)
        self.said_to_it: list[str] = []
        self.accepts = accepts

    def answer(self, question, *, conversation="", elsewhere="", pending="", intake=None, **_kw):
        self.said_to_it.append(f"{question}\n{conversation}\n{elsewhere}")
        reply = self.script.pop(0) if len(self.script) > 1 else self.script[0]
        return reply if isinstance(reply, ProductAnswer) else read_answer(reply)

    def prepare_acceptance(self, number, *, actor, language=None):
        return (SimpleNamespace(ok=True, head="abc", pr_url="u", merges=False, said="")
                if self.accepts else SimpleNamespace(ok=False, said=REFUSED))

    def prepare_adjustment(self, number, *, actor, conversation="", reply="", request="",
                           language=None):
        return SimpleNamespace(ok=False, said="nenhuma passada do #31 pode ser enviada agora.")


def _say(module, text: str = YES, *, user: str = ADMIN):
    return str(_Conversation(_project(), module).say(text, user=user) or "")


# ── the check ──────────────────────────────────────────────────────────────────────────────────

def test_THE_CHECK_a_yes_to_another_question_is_answered_and_claims_no_acceptance(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"A fila é uma lista ordenada. {QUESTION}",
                   f"{CLAIM}\n[[ACEITE: #31]]", POSITIONS)
    talk = _Conversation(_project(), module)
    talk.say("Como funciona a fila?", user=ADMIN)

    said = str(talk.say(YES, user=ADMIN))

    assert CLAIM not in said and "aceitação" not in said, said
    assert POSITIONS in said, "the question the yes answers was left unanswered"
    assert "não há o que aceitar" in said, "what really happened is not said"
    assert len(module.said_to_it) == 3


def test_the_role_is_told_what_was_not_done_why_and_what_it_had_asked_last(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"A fila é uma lista ordenada. {QUESTION}",
                   f"{CLAIM}\n[[ACEITE: #31]]", POSITIONS)
    talk = _Conversation(_project(), module)
    talk.say("Como funciona a fila?", user=ADMIN)
    talk.say(YES, user=ADMIN)

    note = module.said_to_it[-1]

    assert REFUSED[1:] in note and CLAIM in note, note
    # its own line, and not only the history above it
    assert "what you had asked LAST, was:" in note, note
    assert QUESTION in note.split("what you had asked LAST, was:")[1], note


# ── every act, refused before its yes ──────────────────────────────────────────────────────────

NOBODY_MAY = dict(accept_on_behalf=False)
#: Each act with a reply that announces it and the refusal the platform gives it.
REFUSALS = {
    "accept": ("[[ACEITE: #31]]", "não há o que aceitar"),
    "adjust": ("[[AJUSTE: #31]]", "nenhuma passada"),
    "agree": ("[[ACORDO: REQ-0004]]", "acordado"),
    "agree-dropped": ("[[ACORDO: REQ-0008]]", "8"),
    "agree-missing": ("[[ACORDO: REQ-0099]]", "99"),
    "drop": ("[[DESCARTE: REQ-0008; não faz sentido]]", "8"),
    "record": ("[[REGISTRO: REQ-0099; o corte é dia 25]]", "99"),
    "break": ("[[QUEBRAR: REQ-0007]]", "7"),
    "align": ("[[ALINHAR: #31; REQ-0099]]", "99"),
    "close": ("[[FECHAR: #31; " + "x" * 5000 + "]]", "5"),
    "correct": ("[[CORRIGIR: #31; " + "x" * 5000 + "]]", "5"),
    "waits": ("[[ESPERA: #31; #30; " + "x" * 5000 + "]]", "5"),
    "instruct": ("[[INSTRUIR: #31; " + "x " * 3000 + "]]", "5"),
    "file": ("[[ARQUIVAR: nota.md | Nota | interno]]", "nota.md"),
}
ANNOUNCED = "Combinado: já está feito como você pediu."


@pytest.mark.parametrize("act", sorted(REFUSALS))
def test_an_act_refused_before_its_yes_is_never_claimed(act, table, ledger):  # noqa: F811
    marker, why = REFUSALS[act]
    module = _Role(_project(), f"{ANNOUNCED}\n{marker}", "O extrato sai no dia 5.",
                   requirements=[PROPOSED, DROPPED, AGREED])

    said = _say(module, "pode fazer")

    assert ANNOUNCED not in said, said
    assert "O extrato sai no dia 5." in said and why in said.lower(), said
    assert "[[" not in said and module.verbs().count("propose") == 0
    assert staging.find_waiting(ROOM, project=_project()) in (None, (None, None), ("", None))


@pytest.mark.parametrize("act", sorted(REFUSALS))
def test_a_reply_that_claims_it_again_is_not_said_at_all(act, table, ledger):  # noqa: F811
    marker, why = REFUSALS[act]
    module = _Role(_project(), f"{ANNOUNCED}\n{marker}",
                   requirements=[PROPOSED, DROPPED, AGREED])

    said = _say(module, "pode fazer")

    assert ANNOUNCED not in said, said
    assert why in said.lower() and said[0].isupper(), said
    assert len(module.said_to_it) == 2, "the role was asked more than once again"


def test_every_act_a_yes_stages_is_held_to_it():
    """An act added to `role.ACTS` joins the table above, or says here why it has no refusal before
    its yes: a fact and a card's criteria are refused only to somebody nobody may answer for."""
    from beeverforge.product.role import ACTS

    named = {gesture for _m, _p, gesture, _i in ACTS}
    covered = {"agree", "drop", "record", "breakdown", "align", "close", "correct", "retitle",
               "waits", "instruct", "file"}

    assert named - covered == {"fact", "refine"}, named - covered


@pytest.mark.parametrize("marker", ["[[FATO: o corte é dia 25]]", "[[REFINAR: #31]]",
                                    "[[ESPERA: #31; #30; a]]\n[[ESPERA: #32; #30; b]]"])
def test_an_act_nobody_here_may_confirm_is_never_claimed(marker, table, ledger):  # noqa: F811
    project = _project(accept_on_behalf=False)
    module = _Role(project, f"{ANNOUNCED}\n{marker}", "O extrato sai no dia 5.")

    said = str(_Conversation(project, module).say("pode fazer", user=OTHER) or "")

    assert ANNOUNCED not in said and "O extrato sai no dia 5." in said, said


@pytest.mark.parametrize("marker", ["[[PEDIDO]]", "[[FATO: o sistema caiu ontem?]]"])
def test_an_act_that_left_nothing_to_confirm_is_said_and_never_claimed(
        marker, table, ledger):  # noqa: F811
    """The draft was refused, or what was dictated is a question: nothing was prepared, and the
    reply that announced it used to stand with nothing under it."""
    module = _Role(_project(), f"{ANNOUNCED}\n{marker}")

    said = _say(module, "quero exportar o extrato")

    assert ANNOUNCED not in said and "nada foi proposto" in said.lower(), said


def test_an_act_that_left_nothing_to_confirm_has_the_role_answer_again(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"{ANNOUNCED}\n[[PEDIDO]]", "Para quem é o extrato?")

    said = _say(module, "quero exportar o extrato")

    assert ANNOUNCED not in said and "Para quem é o extrato?" in said, said


def test_a_draft_that_came_to_nothing_is_not_drafted_a_second_time(
        table, ledger):  # noqa: F811
    """The person waits for a draft, and the same conversation gives the same one."""
    module = _Role(_project(), f"{ANNOUNCED}\n[[PEDIDO]]", f"{ANNOUNCED} Agora sim.\n[[PEDIDO]]")

    said = _say(module, "quero exportar o extrato")

    assert len(module.asked("draft")) == 1 and len(module.said_to_it) == 2
    assert ANNOUNCED not in said and "nada foi proposto" in said.lower(), said


def test_a_draft_of_an_item_of_the_plan_laid_out_in_the_same_reply_is_linked_to_it(
        table, ledger):  # noqa: F811
    from beeverforge.product.role import RequirementDraft

    draft = RequirementDraft(title="Exportar em PDF", must_be_true=["o extrato sai em PDF"])
    module = _Role(_project(), "Em duas partes; começo pela primeira.\n[[PLANO: Exportar em PDF | "
                               "Enviar por e-mail]]\n[[PEDIDO]]\n[[ITEM_DO_PLANO: 1]]",
                   drafted=ProductAnswer(ok=True, draft=draft))

    _say(module, "quero exportar o extrato e enviá-lo")

    waiting = staging.pending_for(staging.key_for(ROOM, ADMIN), project=_project())
    assert waiting and waiting.get("plan_conversation") == ROOM, waiting


def test_a_batch_whose_cards_all_fell_out_is_never_claimed(table, ledger):  # noqa: F811
    long = "x" * 5000
    module = _Role(_project(), f"{ANNOUNCED}\n[[ESPERA: #31; #30; {long}]]\n"
                               f"[[ESPERA: #32; #30; {long}]]", "O extrato sai no dia 5.")

    said = _say(module, "pode fazer")

    assert ANNOUNCED not in said and "#31" in said and "#32" in said, said


# ── an act no reader could take ────────────────────────────────────────────────────────────────

def test_an_act_written_wrong_is_written_again_and_proposed(table, ledger):  # noqa: F811
    """The role gets the one chance to write it right; what it then proposes is asked as ever."""
    module = _Role(_project(), f"{ANNOUNCED}\n[[FATO:]]",
                   "Anoto então o corte no dia 25.\n[[FATO: o corte é dia 25]]")

    said = _say(module, "anota que o corte é dia 25")

    assert ANNOUNCED not in said and "Uma coisa acima não aconteceu" not in said, said
    waiting = staging.pending_for(staging.key_for(ROOM, ADMIN), project=_project())
    assert waiting and waiting["kind"] == "fact" and "dia 25" in waiting["body"]


def test_an_act_written_wrong_twice_is_said_as_not_done_and_not_claimed(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"{ANNOUNCED}\n[[FATO:]]")

    said = _say(module, "anota que o corte é dia 25")

    assert ANNOUNCED not in said, said
    assert "guardar" in said and "não foi proposto, registrado nem enviado" in said, said
    assert "acima" not in said, "the line points at a claim that is no longer there"


@pytest.mark.parametrize("marker", ["[[PLANO:]]", "[[DECISAO:]]"])
def test_the_roles_own_bookkeeping_lost_twice_keeps_the_answer_with_its_line(
        marker, table, ledger):  # noqa: F811
    """A plan or a decision line is the role's note about its own reply: the reply is the answer
    the person asked for, and it stands, with the line that says the note was not kept."""
    module = _Role(_project(), f"O extrato sai no dia 5.\n{marker}")

    said = _say(module, "quando sai o extrato?")

    assert "O extrato sai no dia 5." in said and "não aconteceu" in said, said


# ── nothing that was done is asked again, and nothing the reply did is lost ─────────────────────

def test_an_act_that_is_staged_is_said_once_and_costs_no_second_call(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"{CLAIM}\n[[ACEITE: #31]]", accepts=True)

    said = _say(module)

    assert CLAIM in said and len(module.said_to_it) == 1


def test_a_plain_answer_costs_no_second_call(table, ledger):  # noqa: F811
    module = _Role(_project(), POSITIONS)

    assert _say(module) == POSITIONS and len(module.said_to_it) == 1


def test_a_second_reply_that_proposes_another_act_is_staged(table, ledger):  # noqa: F811
    module = _Role(_project(), f"{ANNOUNCED}\n[[ACORDO: REQ-0099]]",
                   "Era o requisito 7.\n[[ACORDO: REQ-0007]]",
                   requirements=[PROPOSED, AGREED])

    said = _say(module, "aceito o requisito")

    waiting = staging.pending_for(staging.key_for(ROOM, ADMIN), project=_project())
    assert waiting and waiting["number"] == 7
    assert ANNOUNCED not in said and "Era o requisito 7." in said and "99" in said, said


def test_a_role_that_cannot_answer_again_leaves_the_platforms_sentence(
        table, ledger):  # noqa: F811
    module = _Role(_project(), f"{CLAIM}\n[[ACEITE: #31]]",
                   ProductAnswer(ok=False, error="the harness did not answer"))

    said = _say(module)

    assert said.lower().strip(" .") == REFUSED.lower().strip(" ."), said


def test_a_role_that_raises_when_asked_again_leaves_the_platforms_sentence(
        table, ledger, monkeypatch):  # noqa: F811
    module = _Role(_project(), f"{CLAIM}\n[[ACEITE: #31]]")
    first = module.answer

    def once(question, **kw):
        module.answer = _raises
        return first(question, **kw)

    def _raises(question, **kw):
        raise OSError("the harness did not answer")

    module.answer = once

    assert "não há o que aceitar" in _say(module).lower()


def test_a_decision_asked_in_a_reply_nobody_read_is_not_kept(table, ledger):  # noqa: F811
    module = _Role(_project(), f"{CLAIM} PDF ou CSV?\n[[ACEITE: #31]]\n[[DECISAO: PDF ou CSV?]]",
                   "Prefere mensal ou semanal?\n[[DECISAO: mensal ou semanal?]]")

    _say(module)

    asked = [x for kw in module.asked("record_decisions") for x in kw["labels"]]
    assert asked == ["mensal ou semanal?"], asked


def test_the_operators_told_by_a_reply_that_was_replaced_are_still_said_and_told_once(
        table, ledger, monkeypatch, tmp_path):  # noqa: F811
    from beeverforge.ops import notice

    told: list[str] = []
    monkeypatch.setattr(notice, "notify", lambda project, **kw: told.append(kw["seen"]) or
                        SimpleNamespace(id="N-1a", said="Avisei quem opera a fábrica (aviso N-1a)."))
    module = _Role(_project(),
                   f"{CLAIM}\n[[AVISO_OPERADORES: the pipeline rejects pushes]]\n[[ACEITE: #31]]",
                   f"{POSITIONS}\n[[AVISO_OPERADORES: the pipeline rejects pushes]]")

    said = _say(module)

    assert told == ["the pipeline rejects pushes"]
    assert said.count("N-1a") == 1 and POSITIONS in said and CLAIM not in said, said


# ── the role is told the platform's rule ───────────────────────────────────────────────────────

def test_the_prompt_says_a_bare_yes_answers_what_was_asked_last():
    from beeverforge.product import acts

    for text in (acts.grammar("facts"), acts.procedure("accept"), acts.procedure("agree")):
        assert "answers what you asked LAST" in " ".join(text.split()), text[:200]


def test_the_last_line_asked_of_a_person_is_read_with_its_words(table, ledger):  # noqa: F811
    from beeverforge.product import last_asked

    module = _Role(_project(), f"A fila é uma lista ordenada. {QUESTION}")
    _say(module, "Como funciona a fila?")

    asked = last_asked.of(_project(), ROOM, speaker=ADMIN)

    assert asked.kind == last_asked.SAID and QUESTION in asked.text


def test_a_refusal_is_one_kind_of_sentence_with_what_it_says_alone():
    said = engine.undone("Combinado.\n\n", "nada foi feito.")

    assert str(said) == "Combinado.\n\nnada foi feito." and said.alone == "nada foi feito."
