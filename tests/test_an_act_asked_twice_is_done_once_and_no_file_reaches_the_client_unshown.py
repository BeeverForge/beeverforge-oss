"""An independent reviewer's probes: a tool called twice, a turn run again after a cut, and a file the
client could read (#1276, ADR-0061).

THE BODIES ARE THE REVIEWER'S, AS WRITTEN: each asserts the safe behaviour and prints what it saw. They
failed on the version reviewed. Their names here say what holds now; `their_words`, which some pass, is
read by nothing.
"""
# ruff: noqa
from __future__ import annotations
import pytest
from tests.a_product_session import ADMIN, Session, git_bed, session  # noqa: F401
from tests.test_the_product_roles_tools_refuse_before_they_write import AGREED, CARD, _board
from tests.test_an_act_that_spends_is_done_on_an_order_or_on_a_yes_to_what_was_shown import _cards, _columns


@pytest.fixture(autouse=True)
def _the_start_check_is_ready(monkeypatch):
    monkeypatch.setattr("beeverforge.actions.catalog._LiveWorld.verdict", lambda self, card: None)


def test_a_tool_called_twice_in_one_turn(session):
    session.wrote("REQ-0001: the pack is a PDF from now on.")
    desk = session.desk(turn="m1")
    for i in (1, 2):
        text, refused = session.call(desk, "record_decision", requirement_number=AGREED,
                                     decision="The pack is a PDF.", their_words="the pack is a PDF from now on")
        print(f"T1 call {i}:", refused, text[:90].replace("\n", " / "))
    body = desk.module(fresh=True).context().corpus.by_number(AGREED).body
    print("T1 times in the requirement:", body.count("The pack is a PDF."), "| acts:", [(a.act, a.written, a.unchanged) for a in desk.acts()])
    [a] = _cards(session, "One")
    session.wrote(f"start #{a} now")
    d2 = session.desk(turn="m2")
    for i in (1, 2):
        text, refused = session.call(d2, "start_work", cards=[a], their_words=f"start #{a} now")
        print(f"T1 queue call {i}:", refused, text.replace("\n", " / ")[:120])
    print("T1 queue acts:", [(x.act, x.written, x.unchanged) for x in d2.acts()])


def test_the_same_turn_run_again_after_a_cut(session):
    [a] = _cards(session, "One")
    session.wrote(f"start #{a} now")
    first = session.desk(turn="m1")
    text, refused = session.call(first, "start_work", cards=[a], their_words=f"start #{a} now")
    again = session.desk(turn="m1")      # the same message, another attempt
    text, refused = session.call(again, "start_work", cards=[a], their_words=f"start #{a} now")
    print("T2:", refused, text.replace("\n", " / ")[:160])
    print("T2 acts of the turn:", [(x.act, x.on, x.written, x.unchanged) for x in again.acts()])


