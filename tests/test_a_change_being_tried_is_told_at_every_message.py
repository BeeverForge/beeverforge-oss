"""A change built and waiting for whoever asked for it to look at it is told to the session with every
message, wherever it is written, as the other open questions are (#1276).

SEEN IN REHEARSAL. With a change waiting to be tried, two messages written in Portuguese ("that is
exactly it, it is great" and "it is still not right, the number shows but the 'ext.' before it is
missing") reached a session that was not told there was a change to try: it was read only when the
role looked at the whole board. The classic role is handed it with every message.
"""
# ruff: noqa: F811 — `session`, `git_bed` and `says` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.roles import open_questions
from tests.a_product_session import Session, git_bed, session  # noqa: F401
from tests.test_an_answer_in_a_question_conversation_reaches_the_card_on_a_session_project import (
    says,  # noqa: F401
)
from tests.test_the_product_role_orders_checks_reopens_and_asks_others import _cards, _jobs

PRIVATE = "private:0a1b2c3d"


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


@pytest.fixture
def a_change_to_try(session: Session, monkeypatch) -> str:
    from beeverforge.product import briefing

    [ref] = _cards(session, "Find a room: show the room's phone extension")
    _jobs(monkeypatch, {"issue": ref, "title": "Find a room: show the room's phone extension"})
    monkeypatch.setattr(briefing, "held_at", lambda row: "merge")
    return ref


def test_the_change_is_open_at_every_message_and_not_only_when_the_board_is_read(
        session, a_change_to_try):
    [one] = [x for x in open_questions.open_now(session.desk(conversation=PRIVATE)).items
             if x.kind == "change"]
    assert f"#{a_change_to_try}" in one.asked and "send_on" in one.does


@pytest.mark.parametrize("message", ["é isso mesmo, ta otimo",
                                     "ainda n ta bem, aparece o numero mas falta o 'ext.' antes"])
def test_the_session_is_told_the_change_with_the_message_that_answers_it(session, says,
                                                                         a_change_to_try, message):
    says(message, PRIVATE)
    told = says.harness.conversed[0]
    assert f"#{a_change_to_try}" in told and "is built and waits to be looked at" in told, told


def test_a_person_who_may_not_send_it_back_is_not_told_it(session, a_change_to_try):
    assert [x for x in open_questions.open_now(session.desk(person="bruno")).items
            if x.kind == "change"] == []
