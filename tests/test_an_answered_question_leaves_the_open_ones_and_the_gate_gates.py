"""An answered question stops being open, and a requirement with open questions is not accepted.

FOUND ON A REAL-MODEL RUN (2026-12-09). A person described a need; the PO proposed REQ-0001 with 4
open questions and a needs-action conversation of group `gate` opened ("REQ-0001 cannot be
accepted until this is settled"). The person answered two of the questions, the PO staged a
decision, the person said yes — and then:

  1. THE QUESTIONS STAYED OPEN: `product_requirement(1).questions` still listed all four, and the
     gate session stayed unsettled with all four in its `question`;
  2. THE GATE DID NOT GATE: an admin called `product_accept` and it was accepted — the session said
     "cannot be accepted until this is settled" about something the platform then accepted.

WHAT IS PROVEN HERE, on a real bare git repository as the context repository and a real registry
of conversations:

  · a decision recorded with the questions it settles moves exactly those out of `## Open
    questions` into `## Answered questions`, with a pointer to the register, in ONE commit with the
    decision row; the corpus's own parser reads both;
  · the model call that composes the answer says WHICH questions it settles, by index — never by
    text — and an index that names nothing is ignored;
  · when the last question is answered the gate session is settled with the closing line; while
    some remain the next one is said, and the session lists only what is left;
  · `accept` refuses while an unsettled gate session holds open questions — a typed refusal that
    points at the session's thread — and `force` accepts, records it in the register and settles
    the session as "accepted with questions open";
  · `product_requirement` says `can_accept` and `why_not` (`why` is the requirement's own), for the Accept button.
"""

# ruff: noqa: F811
from __future__ import annotations

import json
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product import action_sessions as sessions
from beeverforge.product import authoring, shared, voice
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import answered_questions, load_corpus, open_questions
from beeverforge.product.key import product_key
from beeverforge.product.loader import ProductContext
from beeverforge.product.role import RequirementDraft
from tests.test_the_semaphore_on_work import (  # noqa: F401 — the autouse fixture
    ADMIN,
    DOCS,
    _git,
    _module,
    table,
)
from tests.the_git_bed import a_bare_origin, git_bed  # noqa: F401 — the fixture


def _project() -> Project:
    return Project(name="books", repo_path="/t", language="en",
                   product=ProductConfig(docs_repo=DOCS, admins=[ADMIN], accept_on_behalf=True))


QUESTIONS = ["Which currency are the fees charged in?", "Are the fees charged monthly?",
             "Who may waive a fee?", "Does the fee include taxes?"]


@pytest.fixture
def docs_base(tmp_path, git_bed) -> Path:
    """A bare context repository holding one requirement, with its four open questions."""
    src = tmp_path / "src"
    (src / "requirements").mkdir(parents=True)
    (src / "requirements" / "0001-late-fees.md").write_text(authoring.render_requirement(
        RequirementDraft(title="Late fees", must_be_true=["a late payment is charged"],
                         questions=QUESTIONS), number=1), encoding="utf-8")
    return a_bare_origin(git_bed, src, tmp_path / "bed")


@pytest.fixture(autouse=True)
def memory(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)


def _fresh(project, base: Path):
    """A module that reads the base as it is NOW, every time its context is asked for."""
    module = _module(project, base)

    def context(*, refresh=False):
        checkout = base.parent / f"read-{len(list(base.parent.glob('read-*')))}"
        _git("clone", "-q", str(base), str(checkout))
        return ProductContext(link=ProductLink(active=True, docs_repo=project.product.docs_repo,
                                               kind="ok"),
                              corpus=load_corpus(checkout / "requirements"),
                              requirements_dir="requirements")

    module.context = context
    return module


def _text(base: Path) -> str:
    return _git("show", "main:requirements/0001-late-fees.md", cwd=base)


def _gate(project, language="en") -> str:
    return sessions.open_requirement_session(project, number=1, title="Late fees",
                                             questions=QUESTIONS, requester=ADMIN,
                                             language=language)


def _session(project, key):
    return shared.get(product_key(project), key)


def _lines(project, key):
    from beeverforge.memory import transcript

    rows, _ = transcript.rows(project, limit=100)
    return sorted((r for r in rows if r.get("ticket") == key), key=lambda r: r["ts"])


# ── 1. an answered question is no longer open ──────────────────────────────────────────────────

def test_a_decision_moves_the_questions_it_settles_to_the_answered_section(docs_base):
    project = _project()
    module = _fresh(project, docs_base)

    done = module.record_decision(1, decision="Fees are charged in euros, monthly.",
                                  actor=ADMIN, settles=[QUESTIONS[0], QUESTIONS[1]])

    assert done.ok, done.detail
    text = _text(docs_base)
    assert open_questions(text) == QUESTIONS[2:]
    answered = answered_questions(text)
    assert [a.split(" — ")[0] for a in answered] == QUESTIONS[:2]
    assert all("decision register" in a for a in answered), answered
    assert "Fees are charged in euros, monthly." in text, "the decision row is in the same commit"
    log = _git("log", "--format=%s", "main", cwd=docs_base).splitlines()
    assert len(log) == 2, "the seed and ONE commit: the decision and the questions together"


def test_the_last_answered_question_leaves_no_open_questions_section(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    assert module.record_decision(1, decision="All of it, in euros.", actor=ADMIN,
                                  settles=QUESTIONS).ok
    text = _text(docs_base)
    assert open_questions(text) == [] and len(answered_questions(text)) == 4
    assert "## Open questions" not in text


def test_a_decision_that_settles_nothing_leaves_the_questions_as_they_were(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    assert module.record_decision(1, decision="Reminders go out on day 3.", actor=ADMIN).ok
    assert open_questions(_text(docs_base)) == QUESTIONS


def test_a_question_that_is_not_open_is_not_moved(docs_base, caplog):
    project = _project()
    module = _fresh(project, docs_base)
    with caplog.at_level(logging.WARNING):
        assert module.record_decision(1, decision="Euros.", actor=ADMIN,
                                      settles=["A question nobody asked?"]).ok
    assert open_questions(_text(docs_base)) == QUESTIONS and answered_questions(
        _text(docs_base)) == []
    assert "BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED" in caplog.text, (
        "a question the decision settles that is not open is said, never dropped quietly")


def test_the_requirement_view_reads_the_answered_questions_too(docs_base):
    from beeverforge.product import requirement_view

    project = _project()
    module = _fresh(project, docs_base)
    module.record_decision(1, decision="Euros.", actor=ADMIN, settles=[QUESTIONS[0]])
    req = module.context().corpus.by_number(1)
    one = requirement_view.read(req, tickets=[], stages={}, documents=[], gaps=[])
    assert one["questions"] == QUESTIONS[1:]
    assert len(one["answered_questions"]) == 1 and QUESTIONS[0] in one["answered_questions"][0]


# ── 2. the model says WHICH questions it settles, by index ─────────────────────────────────────

def _model(reply):
    seen = []

    def ask(project, module, prompt):
        seen.append(prompt)
        return json.dumps(reply)

    ask.prompts = seen
    return ask


def test_the_composed_answer_names_the_questions_it_settles_by_index(monkeypatch):
    model = _model({"settled": True, "record": "Euros, monthly.", "person": "Euros, por mês.",
                    "settles": [1, 2]})
    monkeypatch.setattr(sessions, "ask_the_model", model)
    got = sessions.compose_answer(
        _project(), None, question=" / ".join(QUESTIONS), dialogue="", latest="Euros, monthly.",
        record_language="en", person_language="pt-PT", questions=QUESTIONS)
    assert got["settles"] == QUESTIONS[:2]
    assert "1. Which currency" in model.prompts[0] and "4. Does the fee" in model.prompts[0]


@pytest.mark.parametrize("settles", [[], [0], [9], ["Which currency"], [True], None, "1"])
def test_an_index_that_names_no_question_settles_nothing(monkeypatch, caplog, settles):
    monkeypatch.setattr(sessions, "ask_the_model", _model(
        {"settled": True, "record": "Euros.", "person": "Euros.", "settles": settles}))
    with caplog.at_level(logging.WARNING):
        got = sessions.compose_answer(
            _project(), None, question="q", dialogue="", latest="Euros.", record_language="en",
            person_language="en", questions=QUESTIONS)
    assert got["settles"] == []
    # AN ENTRY THAT NAMES NO QUESTION IS SAID; an answer that names none at all is a plain answer
    named_something = settles not in ([], None)
    assert ("BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED" in caplog.text) == named_something, settles


def test_a_decision_in_the_conversation_asks_the_model_which_questions_it_settles(
        docs_base, monkeypatch):
    from beeverforge.product import confirm

    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    model = _model({"settles": [1, 2]})
    monkeypatch.setattr(sessions, "ask_the_model", model)

    said = confirm._confirm_decision(
        project, {"kind": "decision", "number": 1, "decision": "Euros, charged monthly.",
                  "conversation": key, "channel": ""},
        module=module, user=ADMIN, lang="en")

    assert open_questions(_text(docs_base)) == QUESTIONS[2:], said
    assert "1. Which currency" in model.prompts[0]
    assert "Next question on REQ-0001" in said and QUESTIONS[2] in said
    assert "1 more" in said
    assert not _session(project, key).about.get("settled_at")
    assert _session(project, key).about["question"] == " / ".join(QUESTIONS[2:])


def test_a_decision_in_another_conversation_answers_the_questions_all_the_same(docs_base,
                                                                              monkeypatch):
    """CHANGED ON PURPOSE (2026-12-13): it asked nothing and moved nothing, so answers given in the
    person's own conversation had to be given again in this one
    (`test_an_open_question_is_closed_wherever_it_is_answered.py`)."""
    from beeverforge.product import confirm

    project = _project()
    module = _fresh(project, docs_base)
    _gate(project)
    model = _model({"settles": [1]})
    monkeypatch.setattr(sessions, "ask_the_model", model)
    confirm._confirm_decision(project, {"kind": "decision", "number": 1, "decision": "Euros.",
                                        "conversation": "some-chat", "channel": ""},
                              module=module, user=ADMIN, lang="en")
    assert len(model.prompts) == 1 and open_questions(_text(docs_base)) == QUESTIONS[1:]


def test_a_model_that_cannot_be_asked_records_the_decision_and_says_so_in_the_log(
        docs_base, monkeypatch, caplog):
    from beeverforge.product import confirm

    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)

    def away(*_a):
        raise RuntimeError("away")

    monkeypatch.setattr(sessions, "ask_the_model", away)
    said = confirm._confirm_decision(
        project, {"kind": "decision", "number": 1, "decision": "Euros.", "conversation": key,
                  "channel": ""}, module=module, user=ADMIN, lang="en")
    assert "Euros." in _text(docs_base) and open_questions(_text(docs_base)) == QUESTIONS
    assert "BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED" in caplog.text and said


def test_the_answer_for_the_tech_lead_marks_the_questions_it_settles(docs_base, monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    module._tracker = lambda: SimpleNamespace()
    monkeypatch.setattr("beeverforge.product.module.ProductModule",
                        lambda *_a, **_k: module)
    entry = {"thread": key, "card": "", "text": "Euros, monthly.", "shown": "Euros, monthly.",
             "settles": QUESTIONS[:2]}

    given = sessions.give_answer(project, module, entry, by=ADMIN)

    assert given.ok, given.detail
    assert open_questions(_text(docs_base)) == QUESTIONS[2:]
    assert not _session(project, key).about.get("settled_at"), "two questions are still open"
    assert QUESTIONS[2] in given.ack


# ── 3. the session is settled when nothing is left ─────────────────────────────────────────────

def test_the_last_answer_settles_the_gate_session_with_the_closing_line(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    module.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)

    said = sessions.after_an_answer(project, module, 1, language="en")

    assert said == "All questions on REQ-0001 are settled; it can be accepted."
    about = _session(project, key).about
    assert about["settled_at"] and about["settled_where"] == "conversation"
    assert not about.get("question")
    assert _lines(project, key)[-1]["extra"]["text"] == said


def test_while_questions_remain_the_session_lists_only_those(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    module.record_decision(1, decision="Euros.", actor=ADMIN, settles=QUESTIONS[:3])

    said = sessions.after_an_answer(project, module, 1, language="en")

    assert said.startswith("Next question on REQ-0001:") and QUESTIONS[3] in said
    assert "more" not in said, "one left: nothing waits behind it"
    about = _session(project, key).about
    assert about["question"] == QUESTIONS[3] and not about.get("settled_at")


def test_a_decision_in_the_conversation_that_settles_nothing_is_recorded_and_said_in_the_log(
        docs_base, monkeypatch, caplog):
    from beeverforge.product import confirm

    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    monkeypatch.setattr(sessions, "ask_the_model", _model({"settles": []}))

    # an ordinary line since 2026-12-13: every decision on the requirement is asked about, and most
    # answer no question
    with caplog.at_level(logging.INFO, logger="beeverforge"):
        confirm._confirm_decision(
            project, {"kind": "decision", "number": 1, "decision": "Reminders on day 3.",
                      "conversation": key, "channel": ""},
            module=module, user=ADMIN, lang="en")

    text = _text(docs_base)
    assert "Reminders on day 3." in text, "the decision is still recorded"
    assert open_questions(text) == QUESTIONS, "and it changes no question"
    assert "BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED" in caplog.text
    assert not _session(project, key).about.get("settled_at")


#: EVERY SENTENCE OF THE GATE, in the three languages a reader of it may have
_GATE_SENTENCES = ("_QUESTIONS_OPEN", "_QUESTIONS_SETTLED", "_NEXT_QUESTION", "_ASKED_FIRST_MORE",
                   "_ACCEPTED_FORCED", "_FORCED_CLOSING", "_FORCED_NOT_RECORDED")


@pytest.mark.parametrize("name", _GATE_SENTENCES)
def test_every_sentence_of_the_gate_has_its_three_languages(name):
    assert {"en", "pt-BR", "pt-PT"} <= set(getattr(voice, name)), name


def test_the_next_question_is_said_in_the_persons_language(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    _gate(project)
    module.record_decision(1, decision="Euros.", actor=ADMIN, settles=QUESTIONS[:1])
    said = sessions.after_an_answer(project, module, 1, language="pt-PT",
                                    spoken={QUESTIONS[1]: "As taxas são cobradas por mês?"})
    assert "Próxima pergunta do REQ-0001" in said and "As taxas são cobradas por mês?" in said
    assert "mais 2 depois desta" in said


@pytest.mark.parametrize("language,closing", [
    ("en", "All questions on REQ-0001 are settled; it can be accepted."),
    ("pt-BR", "Todas as perguntas do REQ-0001 estão resolvidas; ele já pode ser aceito."),
    ("pt-PT", "Todas as perguntas do REQ-0001 estão resolvidas; já pode ser aceite."),
])
def test_the_closing_line_in_each_language(language, closing):
    assert voice.questions_settled(number=1, language=language) == closing


# ── 4. the gate gates ──────────────────────────────────────────────────────────────────────────

def test_accept_refuses_while_the_gate_session_holds_open_questions(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)

    refused = module.accept(1, actor=ADMIN)

    assert not refused.ok and refused.refusal == "questions_open"
    assert refused.detail == ("REQ-0001 still has 4 open questions; settle them in Needs Business Review "
                              "first.")
    assert refused.thread == key
    assert "Status:** accepted" not in _text(docs_base), "nothing was written"


@pytest.mark.parametrize("language,said", [
    ("en", "REQ-0001 still has 2 open questions; settle them in Needs Business Review first."),
    ("pt-BR", "O REQ-0001 ainda tem 2 perguntas em aberto; resolva-as primeiro em "
              "*Needs Business Review*."),
    ("pt-PT", "O REQ-0001 ainda tem 2 perguntas em aberto; resolva-as primeiro em "
              "*Needs Business Review*."),
])
def test_the_refusal_is_said_in_the_persons_language(language, said):
    assert voice.questions_still_open(number=1, count=2, language=language) == said


def test_one_open_question_is_said_in_the_singular():
    assert voice.questions_still_open(number=1, count=1, language="en") == (
        "REQ-0001 still has 1 open question; settle it in Needs Business Review first.")


def test_accept_goes_through_once_the_questions_are_settled(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    module.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)
    sessions.after_an_answer(project, module, 1, language="en")

    assert module.accept(1, actor=ADMIN).ok
    assert "Status:** accepted" in _text(docs_base)
    assert _session(project, key).about["settled_where"] == "conversation"


def test_accept_with_no_gate_session_is_not_blocked(docs_base):
    project = _project()
    assert _fresh(project, docs_base).accept(1, actor=ADMIN).ok


def test_force_accepts_records_it_in_the_register_and_settles_the_session(docs_base):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)

    done = module.accept(1, actor=ADMIN, force=True)

    assert done.ok, done.detail
    text = _text(docs_base)
    assert "Status:** accepted" in text
    assert "Accepted with 4 questions still open" in text, "in the decision register"
    about = _session(project, key).about
    assert about["settled_at"] and about["settled_where"] == "forced"
    assert "accepted with questions open" in _lines(project, key)[-1]["extra"]["text"]
    assert open_questions(text) == QUESTIONS, "the questions are not pretended answered"


# ── 5. the action layer and the panel ──────────────────────────────────────────────────────────

def _by():
    return Actor(id=ADMIN, via="panel", conversation=ADMIN, scopes=frozenset({"product"}),
                 admin=True)


async def test_product_accept_refuses_with_the_session_s_thread(docs_base, monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))

    out = await actions.perform("product_accept", by=_by(), project="books", number="1", yes=True)

    assert not out.ok and out.code == actions.CONFLICT
    assert out.data["refusal"] == "questions_open" and out.data["thread"] == key
    assert "still has 4 open questions" in out.message


async def test_product_accept_takes_force_as_a_parameter(docs_base, monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    _gate(project)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    monkeypatch.setattr(catalog, "_with_the_work_filed",
                        lambda accepted, **_k: _async(accepted))

    out = await actions.perform("product_accept", by=_by(), project="books", number="1",
                                yes=True, force="yes")

    assert out.ok, out.message
    assert "Status:** accepted" in _text(docs_base)


async def _async(value):
    return value


async def test_product_requirement_says_why_the_accept_button_is_disabled(docs_base,
                                                                         monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    key = _gate(project)
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    monkeypatch.setattr(catalog, "_the_whole_board", lambda proj: _async((None, {})))
    monkeypatch.setattr("beeverforge.product.documents_view.documents_citing",
                        lambda proj, n: ([], []))

    out = await actions.perform("product_requirement", by=_by(), project="books", number="1")

    assert out.ok and out.data["can_accept"] is False
    assert out.data["why_not"] == "REQ-0001 still has 4 open questions; settle them in Needs Business Review first."
    assert out.data["gate_thread"] == key

    module.record_decision(1, decision="All of it.", actor=ADMIN, settles=QUESTIONS)
    sessions.after_an_answer(project, module, 1, language="en")
    again = await actions.perform("product_requirement", by=_by(), project="books", number="1")
    assert again.data["can_accept"] is True and again.data["why_not"] == ""
    assert again.data["questions"] == [] and len(again.data["answered_questions"]) == 4


# ── 6. the panel's button says why for a requirement that is agreed or no longer in force ──────

async def test_an_accepted_requirement_says_it_is_already_agreed_and_cannot_be_accepted(
        docs_base, monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    assert module.accept(1, actor=ADMIN, force=True).ok
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    monkeypatch.setattr(catalog, "_the_whole_board", lambda proj: _async((None, {})))
    monkeypatch.setattr("beeverforge.product.documents_view.documents_citing",
                        lambda proj, n: ([], []))

    out = await actions.perform("product_requirement", by=_by(), project="books", number="1")

    assert out.ok and out.data["can_accept"] is False
    assert out.data["why_not"] == voice.engine_said("already_agreed", language="en", number=1)
    assert out.data["why_not"] and out.data["gate_thread"] == ""


async def test_a_dropped_requirement_says_it_is_no_longer_in_force_and_cannot_be_accepted(
        docs_base, monkeypatch):
    project = _project()
    module = _fresh(project, docs_base)
    assert module.drop(1, actor=ADMIN, reason="no longer wanted").ok
    monkeypatch.setattr(catalog, "_product_module", lambda name, **_k: (module, project, None))
    monkeypatch.setattr(catalog, "_the_whole_board", lambda proj: _async((None, {})))
    monkeypatch.setattr("beeverforge.product.documents_view.documents_citing",
                        lambda proj, n: ([], []))

    out = await actions.perform("product_requirement", by=_by(), project="books", number="1")

    assert out.ok and out.data["can_accept"] is False
    assert out.data["why_not"] == voice.engine_said("accept_dropped", language="en", number=1)
    assert out.data["why_not"]


# ── 7. the chat's second yes is held by the gate as the panel's click is ───────────────────────

def test_the_chats_second_yes_on_a_requirement_with_open_questions_says_so_and_writes_nothing(
        docs_base):
    from beeverforge.product import confirm

    project = _project()
    module = _fresh(project, docs_base)
    _gate(project)

    said = confirm._confirm_accept(project, {"kind": "accept", "number": 1}, module=module,
                                   user=ADMIN, lang="en")

    assert "still has 4 open questions" in said
    assert "Status:** accepted" not in _text(docs_base)


# ── 8. a gate that cannot be advanced is said and does not undo the answer ────────────────────

def test_a_registry_that_cannot_be_written_after_an_answer_is_logged_and_the_next_one_said(
        docs_base, monkeypatch, caplog):
    project = _project()
    module = _fresh(project, docs_base)
    _gate(project)
    module.record_decision(1, decision="Euros.", actor=ADMIN, settles=QUESTIONS[:1])

    def refuse(*_a, **_k):
        raise OSError("registry locked")

    monkeypatch.setattr(shared, "update_action", refuse)
    with caplog.at_level("WARNING"):
        said = sessions.after_an_answer(project, module, 1, language="en")

    # the document says what is left, so the person is told (2026-12-13; it said nothing)
    assert QUESTIONS[1] in said
    assert "BEEVERFORGE_GATE_NOT_ADVANCED" in caplog.text


# ── 9. a requirement that is ALREADY accepted is not told it "can be accepted" ────────────────
# FOUND ON THE FACTORY (2026-12-10): REQ-0001 was accepted, a question was added to it afterwards,
# and the answer was acknowledged with "It can be accepted once nothing is left open". The status is
# read WHEN THE ANSWER IS GIVEN (`give_answer`): no code path opens the gate session of a
# requirement that is accepted - a proposal is written as proposed - so there is no flag at the
# opening, and the opening line of a session is the one it always was.

def _accepted_with_a_question(docs_base, monkeypatch, *, language="en"):
    project = _project()
    module = _fresh(project, docs_base)
    assert module.accept(1, actor=ADMIN).ok
    key = _gate(project, language=language)
    module._tracker = lambda: SimpleNamespace()
    monkeypatch.setattr("beeverforge.product.module.ProductModule", lambda *_a, **_k: module)
    return project, module, key


@pytest.mark.parametrize("language, ack, forbidden", [
    ("en", "Thank you. I recorded your answer as a decision on REQ-0001. It stays accepted.",
     "can be accepted"),
    ("pt-BR", "Obrigado. Registrei a sua resposta como decisão em REQ-0001. Ele continua aceito.",
     "pode ser aceito"),
    ("pt-PT", "Obrigado. Registei a sua resposta como decisão em REQ-0001. Continua aceite.",
     "pode ser aceite")])
def test_the_answer_on_an_accepted_requirement_says_it_stays_accepted(
        docs_base, monkeypatch, language, ack, forbidden):
    project, module, key = _accepted_with_a_question(docs_base, monkeypatch, language=language)
    project.language = language
    entry = {"thread": key, "card": "", "text": "Euros.", "shown": "Euros.", "settles": []}

    given = sessions.give_answer(project, module, entry, by=ADMIN)

    assert given.ok, given.detail
    assert given.ack.startswith(ack) and forbidden not in given.ack


@pytest.mark.parametrize("language, ack", [
    ("en", "Thank you. I recorded your answer as a decision on REQ-0001. "
           "It can be accepted once nothing is left open."),
    ("pt-PT", "Obrigado. Registei a sua resposta como decisão em REQ-0001. Pode ser aceite "
              "quando nada mais estiver em aberto.")])
def test_a_requirement_not_yet_accepted_is_still_told_it_can_be_accepted(
        docs_base, monkeypatch, language, ack):
    project = _project()
    project.language = language
    module = _fresh(project, docs_base)
    key = _gate(project, language=language)
    module._tracker = lambda: SimpleNamespace()
    monkeypatch.setattr("beeverforge.product.module.ProductModule", lambda *_a, **_k: module)
    entry = {"thread": key, "card": "", "text": "Euros.", "shown": "Euros.", "settles": []}

    given = sessions.give_answer(project, module, entry, by=ADMIN)

    assert given.ack.startswith(ack)


def test_a_requirement_that_cannot_be_read_is_not_said_to_be_accepted(monkeypatch, caplog):
    def unreadable():
        raise OSError("the checkout is gone")

    module = SimpleNamespace(context=unreadable)
    with caplog.at_level("WARNING"):
        assert sessions._is_accepted(module, "1") is False  # noqa: SLF001
    assert "could not read the status of REQ-1" in caplog.text
    assert "BEEVERFORGE_REQUIREMENT_STATUS_UNREAD" in caplog.text


def test_a_requirement_that_is_not_found_is_not_said_to_be_accepted_and_the_log_says_so(caplog):
    module = SimpleNamespace(context=lambda: SimpleNamespace(
        corpus=SimpleNamespace(by_number=lambda _n: None)))
    with caplog.at_level("WARNING"):
        assert sessions._is_accepted(module, "7") is False  # noqa: SLF001
    assert "BEEVERFORGE_REQUIREMENT_STATUS_UNREAD" in caplog.text and "REQ-7" in caplog.text


@pytest.mark.parametrize("language, closing, forbidden", [
    ("en", "All questions on REQ-0001 are settled; it stays accepted.", "can be accepted"),
    ("pt-BR", "Todas as perguntas do REQ-0001 estão resolvidas; ele continua aceito.",
     "pode ser aceito"),
    ("pt-PT", "Todas as perguntas do REQ-0001 estão resolvidas; continua aceite.",
     "pode ser aceite")])
def test_the_answer_that_settles_the_last_question_of_an_accepted_requirement_says_it_stays_accepted(
        docs_base, monkeypatch, language, closing, forbidden):
    """The issue's own case (third review of #1104): the answer settles the LAST open question of a
    requirement that is accepted, and the whole reply, the acknowledgement and the closing line,
    says it stays accepted."""
    project, module, key = _accepted_with_a_question(docs_base, monkeypatch, language=language)
    project.language = language
    entry = {"thread": key, "card": "", "text": "Euros, monthly, the admin, no.",
             "shown": "Euros, monthly, the admin, no.", "settles": list(QUESTIONS)}

    given = sessions.give_answer(project, module, entry, by=ADMIN)

    assert given.ok, given.detail
    assert closing in given.ack and forbidden not in given.ack, given.ack
    assert _session(project, key).about["settled_at"], "the last answer settles the session"


def test_the_gate_conversation_of_a_requirement_opens_with_the_one_line_it_always_had():
    """No `requirement-accepted` opening exists: nothing opens a gate on an accepted requirement
    (`after_a_proposal` is for a requirement just written, as proposed), and a sentence nothing
    selects is a sentence nobody keeps in step."""
    from beeverforge.techlead import voice as techlead

    assert "action.blocks.requirement-accepted" not in techlead.NARRATION
    assert "action.ack.requirement-accepted" in techlead.NARRATION
    import inspect

    assert "accepted" not in inspect.signature(sessions.open_session).parameters
    assert "accepted" not in inspect.signature(sessions.open_requirement_session).parameters
