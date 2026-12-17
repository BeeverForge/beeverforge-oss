"""An answer to a requirement's open question closes it wherever the person gives it, and the
product owner never offers an agreement the platform will refuse.

THE CHECK (a sandbox project, 2026-12-13). A requirement was drafted in a person's own conversation
with three open questions. They answered the three there; the product owner recorded the answers as a
decision on the requirement — and the questions stayed open. The agreement was then staged for
their yes, and the yes was refused: three questions still open, to be settled first in Needs action.
Only the same three answers, typed again in the needs-action conversation, closed them.

TWO CAUSES. Which questions a decision answers was asked only for a decision taken in the open
needs-action conversation of its requirement; and what refuses an agreement was asked only after
the yes (`ProductModule.accept`) — the first yes itself staged the second one, over the questions
it had just written.

NOW the questions are the DOCUMENT's, read for every decision on the requirement, through every door
that records one — a yes in any conversation, a click, the row, an answer written on a card
(`action_sessions.settles_of`) — and the needs-action conversation follows. And what would refuse the
person's yes is asked before the question is put (`ProductModule.acceptance_refused`), answered with
the questions still open, to be answered right there.
"""

# ruff: noqa: F811
from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from beeverforge.product import action_sessions as sessions
from beeverforge.product import confirm, engine, staging, voice
from beeverforge.product.authoring import WriteResult
from beeverforge.product.corpus import answered_questions, open_questions
from beeverforge.product.role import ProductAnswer, RequirementDraft, read_answer
from tests import test_an_answered_question_leaves_the_open_ones_and_the_gate_gates as gates
from tests.test_an_answered_question_leaves_the_open_ones_and_the_gate_gates import (  # noqa: F401
    ADMIN,
    QUESTIONS,
    docs_base,
    git_bed,
    memory,
    table,
)

MINE = f"person:{ADMIN}"


@pytest.fixture(autouse=True)
def _nothing_staged():
    staging._PENDING.clear()
    yield
    staging._PENDING.clear()


def _decide(project, module, *, conversation=MINE, decision="Euros, monthly; taxes are out.",
            lang="en") -> str:
    """The person's yes to a decision staged in `conversation`, through its real executor."""
    return str(confirm._confirm_decision(
        project, {"kind": "decision", "number": 1, "decision": decision,
                  "conversation": conversation, "channel": ""},
        module=module, user=ADMIN, lang=lang))


def _says(monkeypatch, *settles, **more):
    model = gates._model({"settles": list(settles), **more})
    monkeypatch.setattr(sessions, "ask_the_model", model)
    return model


# ── the check ──────────────────────────────────────────────────────────────────────────────────

def test_THE_CHECK_the_answers_given_in_the_persons_own_conversation_close_the_questions(
        docs_base, monkeypatch):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    key = gates._gate(project)
    _says(monkeypatch, 1, 2, 3, 4)

    said = _decide(project, module)

    text = gates._text(docs_base)
    assert open_questions(text) == [] and len(answered_questions(text)) == 4, text
    assert gates._session(project, key).about["settled_at"], "the needs-action list still asks them"
    assert voice.questions_settled(number=1, language="en") in said, said
    assert module.accept(1, actor=ADMIN).ok, "the requirement still cannot be agreed"


def test_some_of_them_answered_there_leaves_only_the_rest_and_says_the_next_one(
        docs_base, monkeypatch):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    key = gates._gate(project)
    model = _says(monkeypatch, 1, 3)

    said = _decide(project, module)

    assert open_questions(gates._text(docs_base)) == [QUESTIONS[1], QUESTIONS[3]]
    assert f"1. {QUESTIONS[0]}" in model.prompts[0]
    assert QUESTIONS[1] in said and "1 more" in said, said
    item = gates._session(project, key)
    assert not item.about.get("settled_at")
    assert item.about["questions"] == [QUESTIONS[1], QUESTIONS[3]]


def test_a_requirement_whose_needs_action_conversation_is_gone_is_closed_all_the_same(
        docs_base, monkeypatch):
    """The questions are the document's: no conversation has to exist for one to be answered."""
    project = gates._project()
    module = gates._fresh(project, docs_base)
    _says(monkeypatch, 1, 2, 3, 4)

    said = _decide(project, module)

    assert open_questions(gates._text(docs_base)) == []
    assert voice.questions_settled(number=1, language="en") in said, said


def test_a_decision_that_answers_none_is_recorded_and_claims_none(docs_base, monkeypatch, caplog):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    gates._gate(project)
    _says(monkeypatch)

    with caplog.at_level(logging.INFO, logger="beeverforge"):
        said = _decide(project, module, decision="Reminders go out on day 3.")

    assert "Reminders go out on day 3." in gates._text(docs_base)
    assert open_questions(gates._text(docs_base)) == QUESTIONS
    assert "settled" not in said and "Next question" not in said, said


def test_a_requirement_with_nothing_open_asks_no_model(docs_base, monkeypatch):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    assert module.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS).ok
    model = _says(monkeypatch, 1)

    _decide(project, module, decision="One thing more.")

    assert model.prompts == []


def test_a_document_that_cannot_be_read_settles_nothing_and_the_decision_stands(monkeypatch):
    def _down(**_k):
        raise OSError("the repository did not answer")

    assert sessions.settles_of(gates._project(), SimpleNamespace(context=_down), 1, "Euros.") == (
        [], {})


def test_the_next_question_is_said_in_the_persons_language(docs_base, monkeypatch):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    _says(monkeypatch, 1, spoken=["Que moeda?", "Todos os meses?", "Quem dispensa?", "E o IVA?"])

    said = _decide(project, module, lang="pt-PT")

    assert "Todos os meses?" in said and QUESTIONS[1] not in said, said


# ── every other door that records one ──────────────────────────────────────────────────────────

def test_the_row_that_records_a_decision_closes_what_it_answers(docs_base, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    project = gates._project()
    module = gates._fresh(project, docs_base)
    key = gates._gate(project)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    _says(monkeypatch, 1, 2, 3, 4)

    out = asyncio.run(catalog._product_record_decision(
        project="books", number="1", decision="All four, as discussed.", yes=True,
        by=Actor(id=ADMIN, via="panel")))

    assert out.ok, out.message
    assert open_questions(gates._text(docs_base)) == []
    assert gates._session(project, key).about["settled_at"]


def test_somebody_who_may_not_decide_closes_nothing_and_asks_no_model(docs_base, monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor

    project = gates._project()
    module = gates._fresh(project, docs_base)
    gates._gate(project)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    model = _says(monkeypatch, 1, 2, 3, 4)

    out = asyncio.run(catalog._product_record_decision(
        project="books", number="1", decision="All four.", yes=True,
        by=Actor(id="somebody-else", via="panel")))

    assert not out.ok and model.prompts == []
    assert open_questions(gates._text(docs_base)) == QUESTIONS


def test_an_answer_written_on_a_card_of_the_requirement_closes_what_it_answers(
        docs_base, monkeypatch):
    from beeverforge.product import module as module_
    from beeverforge.runtime.temporal import asks

    project = gates._project()
    module = gates._fresh(project, docs_base)
    key = gates._gate(project)
    monkeypatch.setattr(module_, "ProductModule", lambda project, **_k: module)
    monkeypatch.setattr(asks, "write_the_answer_on_the_card", lambda *a, **k: True)
    _says(monkeypatch, 2)

    applied = asks.apply_the_answer_on_the_card(
        project, SimpleNamespace(), "41", question="How often are they charged?", requirement="1",
        answer="Every month.", who="ana", lang="en")

    assert applied.recorded
    assert open_questions(gates._text(docs_base)) == [q for q in QUESTIONS if q != QUESTIONS[1]]
    assert QUESTIONS[1] not in gates._session(project, key).about["questions"]


def test_the_answer_of_the_needs_action_conversation_keeps_what_its_own_call_named(
        docs_base, monkeypatch):
    """The call that composed the answer already said which questions it settles: no second one."""
    from beeverforge.product import module as module_
    from beeverforge.runtime.temporal import asks

    project = gates._project()
    module = gates._fresh(project, docs_base)
    monkeypatch.setattr(module_, "ProductModule", lambda project, **_k: module)
    model = _says(monkeypatch, 1, 2, 3, 4)

    asks.apply_the_answer_on_the_card(
        project, SimpleNamespace(), "", question=QUESTIONS[0], requirement="1",
        answer="Euros.", who=ADMIN, lang="en", settles=[QUESTIONS[0]])

    assert model.prompts == [] and open_questions(gates._text(docs_base)) == QUESTIONS[1:]


def test_an_answer_staged_by_the_previous_release_still_closes_its_question(
        docs_base, monkeypatch):
    """An entry staged before it carried which questions it settles: asked now, never read as
    "none"."""
    from beeverforge.product import module as module_

    project = gates._project()
    module = gates._fresh(project, docs_base)
    key = gates._gate(project)
    monkeypatch.setattr(module_, "ProductModule", lambda project, **_k: module)
    monkeypatch.setattr(module, "_tracker", lambda: SimpleNamespace(), raising=False)
    _says(monkeypatch, 1)

    given = sessions.give_answer(project, module, {"thread": key, "text": "Euros."}, by=ADMIN)

    assert given.ok, given.detail
    assert open_questions(gates._text(docs_base)) == QUESTIONS[1:]
    assert QUESTIONS[1] in given.ack


def test_an_acceptance_an_admin_forces_asks_no_model_which_questions_it_answers(
        docs_base, monkeypatch):
    project = gates._project()
    module = gates._fresh(project, docs_base)
    gates._gate(project)
    model = _says(monkeypatch, 1, 2, 3, 4)

    assert module.accept(1, actor=ADMIN, force=True).ok

    assert model.prompts == [] and open_questions(gates._text(docs_base)) == QUESTIONS


# ── no agreement is offered that would be refused ──────────────────────────────────────────────

class _Asked:
    """The real module of `gates`, with the role's answers scripted."""

    def __init__(self, module, *replies):
        self._module, self.replies, self.told = module, list(replies), []

    def __getattr__(self, name):
        return getattr(self._module, name)

    def answer(self, question, *, conversation="", elsewhere="", **_kw):
        self.told.append(f"{question}\n{conversation}\n{elsewhere}")
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply if isinstance(reply, ProductAnswer) else read_answer(reply)


def _turn(project, module, text):
    replies = engine.turn(project, engine.Message(
        project=project.name, conversation=MINE, speaker=ADMIN, text=text), module=module)
    return replies[-1]


def test_an_agreement_is_not_offered_while_questions_are_open_and_each_is_named(
        docs_base, monkeypatch):
    project = gates._project()
    module = _Asked(gates._fresh(project, docs_base),
                    "Good, I will put it forward as agreed.\n[[ACORDO: REQ-0001]]",
                    "Thank you for that.")
    gates._gate(project)

    reply = _turn(project, module, "It is agreed: I accept requirement 1.")

    assert reply.options is None, "an agreement the platform refuses was offered for a yes"
    assert staging.pending_for(staging.key_for(MINE, ADMIN), project=project) is None
    for question in QUESTIONS:
        assert question in reply.text, reply.text
    assert "put it forward as agreed" not in reply.text, reply.text
    assert "Needs action" not in reply.text, "the person is sent elsewhere to answer"


def test_it_is_offered_once_the_last_question_is_answered(docs_base, monkeypatch):
    project = gates._project()
    real = gates._fresh(project, docs_base)
    gates._gate(project)
    assert real.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS).ok

    reply = _turn(project, _Asked(real, "Then it is agreed.\n[[ACORDO: REQ-0001]]"),
                  "I accept requirement 1.")

    assert reply.options is not None and "requirement 1" in reply.text, reply.text


def test_it_is_not_offered_to_somebody_whose_yes_the_platform_refuses(docs_base):
    """Another admin's requirement, on a product that keeps the second yes for the requester."""
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project

    project = Project(name="books", repo_path="/t", language="en", product=ProductConfig(
        docs_repo=gates.DOCS, admins=[ADMIN, "other-admin"]))
    real = gates._fresh(project, docs_base)
    real.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)
    context = real.context

    def asked_by_another(**kw):
        ctx = context(**kw)
        ctx.corpus.by_number(1).asked_by = "other-admin"
        return ctx

    real.context = asked_by_another
    refused = real.accept(1, actor=ADMIN)
    assert not refused.ok, "the platform takes that yes, so there is nothing to hold back"

    reply = _turn(project, _Asked(real, "Then it is agreed.\n[[ACORDO: REQ-0001]]", "Noted."),
                  "I accept requirement 1.")

    assert reply.options is None and refused.detail.rstrip(".") in reply.text, reply.text


class _Writes(_Asked):
    """…and its first yes: the requirement written, its card opened."""

    cards = ("#41",)

    def propose(self, answer, **_kw):
        return WriteResult(ok=True, number=1, merged=True, url="https://forge.example/pull/5")

    def open_cards_for(self, number, *, actor, **_kw):
        return [WriteResult(ok=True, ref=c) for c in self.cards]


def _first_yes(project, module, *, lang="en"):
    entry = {"kind": "draft", "answer": ProductAnswer(ok=True, draft=RequirementDraft(
        title="Late fees", must_be_true=["a late payment is charged"], questions=QUESTIONS)),
        "asked_by": ADMIN, "conversation": MINE, "channel": ""}
    return str(confirm._confirm_draft(project, entry, module=module, user=ADMIN, lang=lang)), entry


@pytest.mark.parametrize("repo_path", ["/t", ""], ids=["with-its-code", "before-its-code"])
def test_the_first_yes_asks_for_no_agreement_while_its_questions_are_open(docs_base, repo_path):
    project = gates._project().model_copy(update={"repo_path": repo_path})
    gates._gate(project)

    said, entry = _first_yes(project, _Writes(gates._fresh(project, docs_base)))

    assert "next" not in entry, "an agreement the platform refuses is the next thing asked"
    assert "Do you confirm this is what the product promises?" not in said, said
    assert "say yes and requirement" not in said, said
    assert "#41" in said or not repo_path
    for question in QUESTIONS:
        assert question in said, said


def test_the_first_yes_still_asks_for_it_when_nothing_is_open(docs_base):
    project = gates._project()
    real = gates._fresh(project, docs_base)
    real.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)

    said, entry = _first_yes(project, _Writes(real))

    assert entry["next"]["kind"] == "accept"
    assert "Do you confirm this is what the product promises?" in said, said


def test_a_check_that_fails_costs_nothing_and_is_in_the_log(caplog):
    """The requirement is written when the first yes asks this: a failure here never costs it."""
    def fails(number, *, actor):
        raise OSError("the repository did not answer")

    assert sessions.why_not_agreed_yet(SimpleNamespace(acceptance_refused=fails), 1,
                                       actor=ADMIN) == ""
    assert "BEEVERFORGE_AGREEMENT_NOT_CHECKED" in caplog.text
    assert sessions.why_not_agreed_yet(SimpleNamespace(), 1, actor=ADMIN) == ""


def test_the_same_words_that_now_close_a_question_are_written(docs_base):
    """Two proposals staged at one moment in two conversations, the first one saved: the product's
    semaphore answers "already recorded" to the second for the same words. Once the question they
    answer is known, they close it."""
    from beeverforge.product import semaphore

    project = gates._project()
    module = gates._fresh(project, docs_base)
    seen = semaphore.sequence(project)
    assert module.record_decision(1, decision="Euros.", actor=ADMIN, seen=seen).ok
    twin = module.record_decision(1, decision="Euros.", actor=ADMIN, seen=seen)
    assert twin.existed, "the twin is not compared, so this test holds nothing"

    module.record_decision(1, decision="Euros.", actor=ADMIN, seen=seen, settles=QUESTIONS[:1])

    assert open_questions(gates._text(docs_base)) == QUESTIONS[1:]


#: …and the one place that records a decision over open questions on purpose: the line that says an
#: admin accepted with them open — and the factory's question about a file, which is about no
#: requirement.
OVER_THE_QUESTIONS = {("beeverforge/product/module.py", "_forced_with_questions_open"),
                      ("beeverforge/runtime/temporal/activities.py", "_do_card_question_sweep")}


@pytest.mark.whole_tree
def test_every_door_that_records_a_decision_says_which_questions_it_answers():
    """THE CLASS: a door added later that records an answer and leaves its question open."""
    import ast
    from pathlib import Path

    from tests.the_tree_read_once import parsed

    missing = []
    for path in sorted(Path("beeverforge").rglob("*.py")):
        if "def record_decision" in path.read_text(encoding="utf-8") and path.name != "module.py":
            continue   # the writer itself (`authoring.py`)
        for fn in ast.walk(parsed(path)):
            if not isinstance(fn, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and getattr(
                n.func, "attr", "") in ("record_decision", "record_answer")]
            if calls and (str(path), fn.name) not in OVER_THE_QUESTIONS and (
                    "settles_of" not in ast.dump(fn)):
                missing.append(f"{path}:{fn.lineno} {fn.name}")
    assert missing == []


def test_somebody_an_admins_yes_answers_for_is_not_refused_the_question(docs_base):
    """Their own yes would not count; what they ask for waits for an admin's, as before."""
    project = gates._project().model_copy(update={"product": gates._project().product.model_copy(
        update={"accept_on_behalf": False, "admins": [ADMIN]})})
    module = gates._fresh(project, docs_base)
    module.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)
    context = module.context

    def asked_by_the_admin(**kw):
        ctx = context(**kw)
        ctx.corpus.by_number(1).asked_by = ADMIN
        return ctx

    module.context = asked_by_the_admin

    assert module.acceptance_refused(1, actor="client") is None
    assert not module.accept(1, actor="client").ok, "…and the yes itself is an admin's"


def test_what_refuses_the_offer_is_what_refuses_the_yes(docs_base):
    """One rule, asked twice: never an offer held back that the yes would have passed."""
    project = gates._project()
    module = gates._fresh(project, docs_base)
    assert module.acceptance_refused(1, actor=ADMIN) is None, "no conversation holds it open"
    gates._gate(project)

    held, refused = module.acceptance_refused(1, actor=ADMIN), module.accept(1, actor=ADMIN)

    assert held is not None and not refused.ok
    assert (held.refusal, held.thread) == (refused.refusal, refused.thread)
    assert module.acceptance_refused(99, actor=ADMIN) is None, "not found is the yes's own answer"


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_sentence_lists_the_questions_in_each_language(language):
    one = voice.questions_before_agreeing(number=7, questions=["Que moeda?"], language=language)
    two = voice.questions_before_agreeing(number=7, questions=["Que moeda?", "Quando?"],
                                          language=language)

    assert "7" in one and "Que moeda?" in one and "Quando?" in two and one != two
    assert "{" not in one + two
    said = {voice.questions_before_agreeing(number=7, questions=["x"], language=lang)
            for lang in ("en", "pt-BR")}
    assert len(said) == 2


def test_the_role_is_told_an_agreement_waits_for_the_open_questions():
    from beeverforge.product import acts

    text = " ".join(acts.procedure("agree").split())

    assert "OPEN QUESTIONS" in text and "[[REGISTRO" in text
