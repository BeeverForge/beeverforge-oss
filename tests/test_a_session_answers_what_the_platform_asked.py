"""What the platform asked a person and is still open is told to the session at every message, and is
answered by its id through the act its button performs (#1276, ADR-0061).

SEEN IN USE. The classic path reads each record a question is kept in before its role is asked
anything. A session was handed the message and none of the records: the person answered, was thanked,
and the question stayed open.

  1. each kind of question is told, by id, and its answer lands where it belongs;
  2. the refusals are the door's own, and leave the question as it was;
  3. a question the role asked is kept like the platform's;
  4. a record that could not be read is never "nothing is open".
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.product import action_sessions, staging
from beeverforge.roles import open_questions
from tests.a_product_session import ADMIN, OUTSIDER, ROOM, Session, git_bed, session  # noqa: F401
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    ANSWER,
    a_question_about,
)
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def _later(session: Session) -> None:
    """The person writes after the platform asked: what it recorded is stamped with the clock of the
    machine, and this bed's clock is its own."""
    session.clock = datetime.now(UTC) + timedelta(minutes=1)


def _open(session: Session, kind: str = "", **where) -> list[open_questions.Open]:
    found = open_questions.open_now(session.desk(**where))
    assert found.unread == []
    return [x for x in found.items if not kind or x.kind == kind]


def _answer(session: Session, one: open_questions.Open, answer: str, _words: str = "", *,
            turn: str = "answers", **where):
    desk = session.desk(turn=turn, **where)
    return (*session.call(desk, "answer_open_question", id=one.id, answer=answer), desk)


def _a_card(session: Session, title: str = "Closing pack: collect the lines") -> str:
    text, refused = session.call(session.desk(turn=f"card {title}"), "write_cards", fault=True,
                                 cards=[{**CARD, "title": title}], requirement_number=AGREED)
    assert not refused, text
    return next(str(t.number) for t in _board(session) if t.title == title)


def _a_close_staged(session: Session, *, by: str = ADMIN, where: str = ROOM,
                    title: str = "Closing pack: collect the lines", card: str = "") -> str:
    """A proposal staged for a yes outside any session, as the classic role and the platform do."""
    card = card or _a_card(session, title)
    staging.remember(staging.key_for(where, by),
                     {"kind": "close", "number": card, "reason": "not wanted any more",
                      "channel": where, "asked_by": by}, lang="en", project=session.project,
                     person=by)
    _later(session)
    return card


# ── 1. each kind ────────────────────────────────────────────────────────────────────────────────















def _asks_them(session: Session, text: str, conversation: str) -> None:
    """A line of the platform's in `conversation`, in its own record."""
    from beeverforge.memory import transcript
    from beeverforge.product import last_asked

    assert transcript.record(session.project, thread=conversation, role="agent", text=text,
                             message_id=f"said-{len(session.rows)}", asks=last_asked.SAID,
                             at=session.tick().isoformat())






def _asked_whether_it_works(session: Session, subject: str, **context) -> None:
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, open_loop
    from beeverforge.product.followup import OWNER

    row = open_loop(ACCEPTANCE, subject, owner=OWNER, ts=session.tick().isoformat(), about=ROOM,
                    context={"asked_by": ADMIN, "conversation": ROOM, **context})
    assert loop_store.write(session.project.name, [row])




def _held_by_the_factory(session: Session, ref: str) -> None:
    from beeverforge.adapters.board import build_board
    from beeverforge.product.board import forget_board

    assert build_board(session.project).set_column(issue=ref, issue_url="", name="In progress")
    forget_board()






def test_a_release_is_refused_to_whoever_may_not_release_and_stays_open(session):
    _asked_whether_it_works(session, "release-7", release_issue="7", run="r1")
    [one] = _open(session, "release", person=OUTSIDER)
    session.wrote("funcionou", person=OUTSIDER)
    text, refused, desk = _answer(session, one, "yes", "funcionou", person=OUTSIDER)
    assert refused and "Nothing was done" in text
    assert desk.acts() == [] and len(_open(session, "release")) == 1


# ── 2. the refusals ─────────────────────────────────────────────────────────────────────────────

def test_only_the_person_asked_is_told_the_tech_leads_question_and_may_answer_it(session):
    _, conversation = a_question_about(session)
    _later(session)
    [one] = _open(session, "question", conversation=conversation)
    assert _open(session, "question", conversation=conversation, person=OUTSIDER) == []
    session.wrote(ANSWER, person=OUTSIDER, conversation=conversation)
    text, refused, _ = _answer(session, one, ANSWER, ANSWER, conversation=conversation,
                               person=OUTSIDER)
    assert refused and "is not theirs" in text
    assert action_sessions.is_open(session.project, conversation)
















# ── 3. a question the role asked ────────────────────────────────────────────────────────────────



def test_a_question_that_could_not_be_kept_is_said(session, monkeypatch):
    from beeverforge.product.module import ProductModule

    monkeypatch.setattr(ProductModule, "record_decisions", lambda self, labels, **k: 0)
    text, refused = session.call(session.desk(), "keep_question", question="Who signs the pack?")
    assert refused and "could not be kept" in text


# ── 4. what could not be read ───────────────────────────────────────────────────────────────────



def test_with_nothing_open_the_session_is_told_so(session):
    assert open_questions.told(open_questions.open_now(session.desk())) == (
        "No open question for them.")


def test_a_card_checked_by_hand_starts_on_the_word_of_who_asked_for_it(session):
    """The check a person makes themselves is asked once, by the card's own record, and a typed
    answer reaches it: a no leaves the card held."""
    from beeverforge.product import readiness

    text, refused = session.call(session.desk(turn="card"), "write_cards", fault=True, cards=[
        {**CARD, "criteria": [{"must": "the pack reads well in print", "proof": "manual"}]}],
        requirement_number=AGREED)
    assert not refused, text
    [ref] = [str(t.number) for t in _board(session) if t.title == CARD["title"]]

    def held() -> bool:
        return bool(readiness.awaits_acceptance(
            session.desk().module(fresh=True)._tracker().get_ticket(ref)))

    def question() -> open_questions.Open:
        found = open_questions.open_now(session.desk(), later=True)
        return next(x for x in found.items if x.kind == "by_hand" and x.about[0] == ref)

    assert held()
    _later(session)
    _answer(session, question(), "no")
    assert held()
    session.wrote("yes, I check it myself")
    _answer(session, question(), "yes", turn="says yes")
    assert not held()


def test_an_answer_settles_the_delivery_it_names_whatever_else_they_wrote(session):
    """They were asked about two deliveries and answered one, naming the other in the same words:
    the other was closed with the answer, and they were told theirs was not waiting any more."""
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import ACCEPTANCE, fold

    _asked_whether_it_works(session, "1", issues="11")
    _asked_whether_it_works(session, "2", issues="12")
    session.wrote("funcionou. o requisito 2 ainda não vi")
    [first] = [x for x in _open(session, "delivery") if x.about[0] == "1"]

    text, refused, _ = _answer(session, first, "yes")

    assert not refused, text
    rows = {x.subject: x for x in fold(loop_store.read(session.project.name))
            if x.kind == ACCEPTANCE}
    assert (rows["1"].waiting, rows["1"].outcome) == (False, "worked"), text
    assert rows["2"].waiting, "nobody answered it"
