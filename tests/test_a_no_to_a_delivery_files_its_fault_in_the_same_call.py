"""A "no" to "did it work?" closes the delivery's question as not working and files the fault, on ONE
yes, as the classic path takes the same message for the report (#1276).

SEEN IN REHEARSAL. Asked whether a delivery worked, the person wrote "n, a sala Minho aparece como
acessivel e tem degraus". The session could not close the question: the platform's own words read
nothing in a short "n", and the judge the classic path asks for such a reply was never asked. When
it could close it, the fault was left for a second call that often never came.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.memory import store
from beeverforge.memory.ledger import ACCEPTANCE, fold
from beeverforge.product.module import ProductModule
from beeverforge.product.speaker import sealed
from beeverforge.roles import open_questions
from tests.a_product_session import ADMIN, OUTSIDER, Session, git_bed, session  # noqa: F401
from tests.test_a_session_answers_what_the_platform_asked import _asked_whether_it_works
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board

PORTUGUESE = "n, a sala Minho aparece como acessivel e tem degraus"
READ = "não funcionou: a sala Minho tem degraus"


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


@pytest.fixture(autouse=True)
def _no_judge(monkeypatch):
    """No model reads whether it worked: the classic path's judge fails the test if it is asked."""
    def judge(self, text, *, conversation=None):
        raise AssertionError(f"a model was asked whether it worked: {text}")

    monkeypatch.setattr(ProductModule, "_judge_acceptance", judge)


def _delivered(session: Session, *, requester: str = ADMIN) -> str:
    text, refused = session.call(session.desk(turn="card"), "write_cards", cards=[CARD],
                                 fault=True, requirement_number=AGREED)
    assert not refused, text
    card = str(_board(session)[-1].number)
    _asked_whether_it_works(session, str(AGREED), issues=card, requester=sealed(requester))
    return card


def _answer(session: Session, message: str, *, person: str = ADMIN):
    session.wrote(message, person=person)
    desk = session.desk(turn="m1", person=person)
    [asked] = [x for x in open_questions.open_now(desk).items if x.kind == "delivery"]
    return (*session.call(desk, "answer_open_question", id=asked.id, answer="no"), desk)


def _filed(session: Session, before: set[str], card: str, acts) -> None:
    [row] = [x for x in fold(store.read(session.project.name)) if x.kind == ACCEPTANCE]
    assert not row.waiting and row.outcome == "did-not-work"
    [fault] = [t for t in _board(session) if str(t.number) not in before]
    assert "Minho" in fault.body and f"#{card}" in fault.body, fault.body
    assert [(a.act, a.on, a.written) for a in acts] == [
        ("acceptance", "REQ-0001", True), ("defect", f"#{fault.number}", True)]


FILES = ("The same yes files the problem", "O mesmo sim abre o cartão do problema")
















