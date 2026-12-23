"""What the factory asks the product role by itself is answered by the role people talk to (ADR-0061).

THE CHECK. A project's product role had become a continuing session, and three questions nobody
spoke were still put to the other role, cold: what a file nobody described is for, what the record
says about a question of the tech lead's, which open question a decision answers. Two roles
answered for one product, and the one with the memory and the tools was not asked.

The whole way (`engine.consult`, and the two callers that settle something on its answer) on the
real module, with a harness of this test's that holds a session.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import fcntl
import json
import os
import time

import pytest

from beeverforge.contracts.run import AgentRunResult
from beeverforge.knowledge import gather
from beeverforge.memory import transcript
from beeverforge.product import action_sessions, engine, semaphore, stop
from beeverforge.product.conversation import key_for
from beeverforge.product.module import ProductModule
from beeverforge.roles import (
    asked_by_the_factory,
    factory_turn,
    news,
    places,
    recollection,
    running,
)
from tests.a_product_session import git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted, on_a_session

QUESTION = "What is `app.py` for, and which business rules govern a change to it?"


@pytest.fixture
def consult(session, monkeypatch):
    """`(the answer, the harness that gave it)` of one question of the factory's."""
    def ask(*plans, question: str = QUESTION, project=None, harness=None, **given):
        harness = harness or Scripted(*plans)
        project = project or on_a_session(session.project)
        given.setdefault("context", "card #7: Closing pack")
        answer = engine.consult(project, question,
                                module=ProductModule(project, agent=harness), **given)
        return answer, harness

    return ask


# ── who answers, with what ──────────────────────────────────────────────────────────────────────

def test_the_session_answers_it_and_the_classic_role_is_not_asked(consult):
    answer, harness = consult("It closes the month.\nSTANDS ON: REQ-1")
    assert answer.ok and answer.text == "It closes the month."
    [run] = harness.runs
    assert "the factory asks you a question of its own. This is NOT a person" in run.message
    assert QUESTION in run.message and "card #7: Closing pack" in run.message
    assert "ana writes" not in run.message


def test_it_reads_with_the_sessions_tools_and_has_none_that_writes(consult):
    told = []

    def looks(_turn, call) -> str:
        told.append(call("read_requirement", number=1))
        told.append(call("write_cards", cards=[]))
        return "The seed holds."

    _, harness = consult(looks)
    assert harness.runs[0].tools == [tool.name for tool in news.reading_tools()]
    assert not any(t.writes for t in news.reading_tools()) and harness.runs[0].edits is None
    (text, refused), (no, stopped) = told
    assert not refused and "the seed holds" in text
    assert stopped and "There is no tool `write_cards`" in no


def test_it_is_told_what_people_said_and_the_product_remembers(consult, monkeypatch):
    """Its memory is the session's own: searched with the question, as of anybody's message, and as
    a conversation everybody may read."""
    asked = {}
    real = recollection.of_a_message

    def watched(project, **given):
        asked.update(given)
        return real(project, **given)

    monkeypatch.setattr(recollection, "of_a_message", watched)
    monkeypatch.setattr(recollection, "told", lambda *a, **k: recollection.Told(
        text="THE PRODUCT'S MEMORY", handed=recollection.Handed(), bearing="SAID BEFORE"))
    _, harness = consult("It closes the month.")
    assert asked["message"] == QUESTION and asked["user"] == ""
    assert asked["thread"].startswith("factory:")
    assert "THE PRODUCT'S MEMORY" in harness.runs[0].message
    assert "SAID BEFORE" in harness.runs[0].message


def test_a_classic_project_asks_the_classic_role_as_ever(consult, session):
    harness = Scripted(classic="uma resposta")
    answer, _ = consult(project=session.project, harness=harness)
    assert answer.text == "uma resposta" and harness.runs == [] and len(harness.asked) == 1


# ── nobody's conversation ───────────────────────────────────────────────────────────────────────

def test_nothing_of_it_is_recorded_or_kept_and_no_persons_session_is_touched(
        consult, session, monkeypatch):
    said = []
    monkeypatch.setattr(transcript, "record", lambda *a, **k: said.append(k) or "ts")
    project = on_a_session(session.project)
    _, harness = consult("It closes the month.")
    [run] = harness.runs
    assert said == [], "a question nobody spoke was written into a conversation"
    assert not (places.shelf(project) / "conversations").exists()
    assert not run.home.exists() and not run.ground.exists(), "what it was told is kept"


def test_a_person_being_answered_holds_up_no_question_and_two_run_side_by_side(consult, session):
    project = on_a_session(session.project)
    homes = [places.home(project, "person:ana"), places.home(project, "room")]
    for home in homes:
        home.mkdir(parents=True)
    with (homes[0] / "turn.lock").open("w") as one, (homes[1] / "turn.lock").open("w") as two:
        fcntl.flock(one, fcntl.LOCK_EX), fcntl.flock(two, fcntl.LOCK_EX)

        def another(_turn, _call) -> str:
            inner, _ = consult("The inner answer.")
            return f"The outer answer, after: {inner.text}"

        began = time.monotonic()
        answer, harness = consult(another)
    assert answer.text == "The outer answer, after: The inner answer."
    assert time.monotonic() - began < 60 and len(harness.runs) == 1


def test_no_persons_thread_may_carry_the_name_of_one():
    for name in ("factory:question:1", "Factory:x"):
        assert key_for(named=name, own="person:ana") is None


def test_what_a_dead_worker_left_is_swept_and_nothing_else(consult, session):
    project = on_a_session(session.project)
    old = factory_turn.Place.new(project, "question").home
    lately = factory_turn.Place.new(project, "breakdown:7").home
    lead = places.role_home(project, "techlead:acme")
    long_ago = time.time() - factory_turn.LEFT_BEHIND_S - 60
    for home in (old, lately, lead):
        home.mkdir(parents=True)
    for home in (old, lead):
        os.utime(home, (long_ago, long_ago))
    consult("It closes the month.")
    assert (old.exists(), lately.exists(), lead.exists()) == (False, True, True)


@pytest.mark.parametrize("handed", [False, True])
def test_only_a_module_it_built_itself_is_released(session, monkeypatch, handed):
    let_go = []
    monkeypatch.setattr(engine, "release", let_go.append)
    monkeypatch.setattr("beeverforge.adapters.agent.build_product",
                        lambda project: Scripted("It closes the month."))
    project = on_a_session(session.project)
    module = ProductModule(project, via="api") if handed else None
    assert engine.consult(project, QUESTION, module=module).ok
    assert len(let_go) == (0 if handed else 1)


# ── what the answer stands on ───────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("last, requirements, concepts, code, established", [
    ("STANDS ON: REQ-1", [1], [], [], True),
    ("**STANDS ON:** REQ-0001; src/acme/app.py", [1], [], ["src/acme/app.py"], True),
    ("STANDS ON: REQ-99", [99], [], [], False),
    ("STANDS ON: docs/.okf/concepts/closing.md", [], ["docs/.okf/concepts/closing.md"], [], False),
    ("STANDS ON: nothing", [], [], [], False),
    ("", [], [], [], False),
])
def test_it_is_established_only_by_what_checks_out(consult, last, requirements, concepts, code,
                                                   established):
    answer, _ = consult(f"It closes the month.\n\n{last}")
    assert answer.text == "It closes the month.", "the line for the platform is read by a person"
    reading = answer.reading
    assert (reading.requirements, reading.concepts, reading.code) == (requirements, concepts, code)
    assert gather.established(answer) is established


def test_a_line_that_names_its_sources_and_says_nothing_is_no_answer(consult):
    answer, _ = consult("STANDS ON: REQ-1")
    assert not answer.ok and not gather.established(answer)


# ── when it cannot be answered, the caller asks a person ────────────────────────────────────────

def test_a_harness_that_cannot_hold_a_session_is_refused_by_name_never_answered_by_less(
        consult, caplog):
    class OneCall:
        name = "other"

        def ask(self, **_k):
            raise AssertionError("the classic role was asked")

    answer, _ = consult(harness=OneCall())
    assert not answer.ok and "product.conversation" in answer.error and "other" in answer.error
    assert "BEEVERFORGE_ROLE_SESSION_UNAVAILABLE" in caplog.text


@pytest.mark.parametrize("ran, why", [
    (AgentRunResult(ok=False, summary="usage limit reached", raw_output="",
                    pause_reason="rate_limit"), "usage limit reached"),
    (AgentRunResult(ok=True, summary="", raw_output=""), "no answer"),
])
def test_a_session_that_fails_says_why_and_is_no_answer(consult, caplog, ran, why):
    answer, harness = consult(lambda _turn, _call: ran)
    assert not answer.ok and why in answer.error and answer.text == ""
    assert "BEEVERFORGE_ROLE_FACTORY_QUESTION_UNANSWERED" in caplog.text
    assert not harness.runs[0].home.exists()


def test_documents_that_cannot_be_read_are_said_and_nobody_is_asked(session):
    from types import SimpleNamespace

    harness = Scripted("never")
    module = SimpleNamespace(project=on_a_session(session.project), _agent=harness,
                             context=lambda: SimpleNamespace(available=False, reason="no docs"))
    answer = engine.consult(module.project, QUESTION, module=module)
    assert (answer.ok, answer.error, harness.runs) == (False, "no docs", [])




# ── the bound, the Stop and the lock ────────────────────────────────────────────────────────────

def test_it_has_the_time_its_callers_count_for_it_and_less_when_the_activity_has_less(
        consult, monkeypatch):
    _, harness = consult("It closes the month.")
    assert harness.runs[0].seconds == asked_by_the_factory.SECONDS == 12 * 60
    monkeypatch.setattr(running, "left_of_the_activity", lambda: 100.0)
    _, harness = consult("It closes the month.")
    assert harness.runs[0].seconds == 100 - running.MARGIN_S


def test_a_persons_stop_ends_it(consult):
    halt = stop.TurnStop()

    def stopped(_turn, _call) -> str:
        halt.request("ana")
        return "too late"

    with stop.holding(halt), pytest.raises(stop.TurnStopped):
        consult(stopped)


def test_it_is_never_asked_while_the_products_lock_is_held(consult, monkeypatch):
    def held(phase):
        raise semaphore.ModelUnderSemaphore(phase)

    monkeypatch.setattr(semaphore, "refuse_a_model_here", held)
    with pytest.raises(semaphore.ModelUnderSemaphore):
        consult("never")


# ── the callers that settle something on it ─────────────────────────────────────────────────────

def test_the_tech_leads_question_is_settled_from_the_record_by_the_session(session, monkeypatch):
    """`asks.ask_first`, before a person is asked: the session quotes the record, and the card goes
    on with no person asked."""
    from beeverforge.knowledge import ask
    from beeverforge.runtime.temporal import asks
    from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board

    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)
    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[CARD],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    harness = Scripted('The criterion says "the seed holds" (REQ-0001).\nSTANDS ON: REQ-1')
    monkeypatch.setattr("beeverforge.adapters.agent.build_product", lambda project: harness)
    project = on_a_session(session.project)
    tracker = session.desk().module(fresh=True)._tracker()
    ref = str(_board(session)[-1].number)
    got = asks.ask_first(project, tracker, tracker.get_ticket(ref), ["What must hold?"],
                         trigger=ask.MATERIAL, lang="en", repo="acme",
                         now=lambda: session.tick().isoformat(), group="gate", park=False)
    assert got.outcome == asks.ANSWERED and (got.answered, got.asked) == (1, 0)
    assert len(harness.runs) == 1 and "What must hold?" in harness.runs[0].message


def test_which_open_question_a_decision_answers_is_read_by_the_session(session):
    harness = Scripted('{"settles": [2]}\nSTANDS ON: REQ-1')
    project = on_a_session(session.project)
    settled, _spoken = action_sessions.which_it_settles(
        project, ProductModule(project, agent=harness), number=1, decision="It is a PDF.",
        questions=["Who may close?", "Which format?"], person_language="en",
        record_language="en")
    assert settled == ["Which format?"] and len(harness.runs) == 1


def test_a_form_the_question_asks_for_comes_back_as_it_was_asked(consult):
    """The line of sources is taken off, so a program that reads the whole answer still can."""
    answer, harness = consult('{"settled": false}\n\nSTANDS ON: nothing',
                              question="Reply with ONLY a JSON object.")
    assert json.loads(answer.text) == {"settled": False}
    assert "in the form it asks for" in harness.runs[0].message
