"""What a person adds to a notice the role raised goes under that notice, in one notice the operators
answer once, and no second one is opened (#1276).

SEEN IN USE. "Ask the operators to apply the correction directly, under the existing notice, with my
explicit approval ... Do not create a duplicate incident." The role could only answer that the one
way it had to the operators was the notice it had already raised, and that it could not add to it.
"""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.memory import messages
from beeverforge.ops import notice
from tests.a_product_session import ROOM, Session, git_bed, session  # noqa: F401
from tests.test_the_product_role_orders_checks_reopens_and_asks_others import _cards

ADDED = ("approval of the person to correct what the card waits for; and: does the engine follow "
         "the parts of a split card by itself, and is only what is shown wrong, or also what is "
         "built?")
SAID = ("Yes. Ask the operators to correct it directly, under the existing notice, with my "
        "explicit approval. Do not open a second notice.")


@pytest.fixture(autouse=True)
def _no_notice_filed_by_another_test():
    notice._reset_for_tests()
    yield
    notice._reset_for_tests()


def _raised(session: Session, card: str = "4") -> str:
    return notice.notify(session.project, seen="#4 still says it waits for #2, which was split",
                         words="why does #4 not move?", card=card, conversation=ROOM,
                         by=notice.PRODUCT).id


def _notices(session: Session) -> list:
    return [p for p in messages.pending(session.project.name) if p.token.startswith(notice.TOKEN)]


def test_what_they_add_goes_under_the_notice_and_no_second_one_is_opened(session):
    raised = _raised(session)
    session.wrote(SAID)
    desk = session.desk()
    text, refused = session.call(desk, "ask_others", who="operators", what=ADDED,
                                 notice_id=raised)
    assert not refused and f"Added to {raised}" in text, text
    [one] = _notices(session)
    assert notice.id_of(one.token) == raised
    assert "split card" in one.text and "explicit approval" in one.text and "#4" in one.text
    assert [(a.act, a.on, a.written) for a in desk.acts()] == [("report", raised, True)]


def test_a_notice_that_is_not_open_is_not_added_to_and_nothing_is_sent(session):
    raised = _raised(session)
    [one] = _notices(session)
    assert messages.answer(session.project.name, token=one.token, answer=notice.RESOLVED,
                           by="ops")
    session.wrote(SAID)
    text, refused = session.call(session.desk(), "ask_others", who="operators", what=ADDED,
                                 notice_id=raised)
    assert refused and "Nothing was sent" in text, text
    assert _notices(session) == []


def test_what_they_say_of_a_matter_already_raised_goes_under_it_though_no_id_was_given(session):
    [card] = _cards(session, "One")
    raised = _raised(session, card)
    session.wrote(SAID)
    text, refused = session.call(session.desk(), "ask_others", who="operators", what=ADDED,
                                 card=card)
    assert not refused and raised in text, text
    [one] = _notices(session)
    assert "explicit approval" in one.text and "split card" in one.text


def test_a_matter_the_operators_have_answered_is_not_said_to_be_sent(session):
    [card] = _cards(session, "One")
    raised = _raised(session, card)
    [one] = _notices(session)
    messages.answer(session.project.name, token=one.token, answer=notice.RESOLVED, by="ops")
    session.wrote(SAID)
    desk = session.desk()
    text, refused = session.call(desk, "ask_others", who="operators", what=ADDED, card=card)
    assert refused and "Nothing was sent" in text and raised in text, text
    assert desk.acts() == []


def test_a_notice_another_role_raised_is_not_added_to(session):
    raised = notice.notify(session.project, seen="the run of #4 stopped twice", card="4",
                           words="", conversation=ROOM, by=notice.TECH_LEAD).id
    [before] = _notices(session)
    session.wrote(SAID)
    text, refused = session.call(session.desk(), "ask_others", who="operators", what=ADDED,
                                 notice_id=raised)
    assert refused and "Nothing was sent" in text, text
    assert [x.text for x in _notices(session)] == [before.text]
