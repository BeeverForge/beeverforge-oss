# ruff: noqa: F811,F401
"""Five promises of the product owner's tools, each with one fixed test. No model is called: what
the role would choose is written in the test."""
from __future__ import annotations

import pytest

from beeverforge.product.module import _bar_lines
from beeverforge.product.queueing import places_told
from beeverforge.roles import news, waiting
from beeverforge.roles import session as role_session
from tests.a_scripted_session import Scripted
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    ROOM,
    call,
    existing,
    git_bed,
    session,
    world,
)
from tests.test_the_product_roles_tools_refuse_before_they_write import TERMS

EVENT = news.Facts(asked="Suggest titles", kind="event")


def _tells(world, monkeypatch, harness, event: str = "ev-1"):
    monkeypatch.setattr(role_session, "_agent_of", lambda _module: harness)
    return news.write(world.project, conversation=ROOM, event_id=event, facts=EVENT)


def test_a_turn_that_ends_with_nothing_to_tell_sends_no_message(world, monkeypatch):
    def nothing(_turn, tool):
        assert not tool("tell_nothing")[1]
        return "nothing"

    assert _tells(world, monkeypatch, Scripted(nothing)) == ""
    assert _tells(world, monkeypatch, Scripted("It is ready."), "ev-2") == "It is ready."


def test_what_somebody_asked_for_and_waits_for_is_not_the_roles_to_leave_unsaid(
        world, monkeypatch):
    free, owed = Scripted("It is ready."), Scripted("It is ready.")
    _tells(world, monkeypatch, free)
    assert "tell_nothing" in free.runs[0].tools and "tell_nothing" in free.runs[0].message
    monkeypatch.setattr(role_session, "_agent_of", lambda _module: owed)
    assert news.write(world.project, conversation=ROOM, event_id="ev-2", facts=news.Facts(
        asked="The adjustment was made", kind="event", owed=True)) == "It is ready."
    assert "tell_nothing" not in owed.runs[0].tools
    assert "tell_nothing" not in owed.runs[0].message
    assert "The adjustment was made" in owed.runs[0].message


def test_a_message_asked_for_again_after_a_restart_is_asked_for_whole(world, monkeypatch):
    first, again = Scripted("It is ready."), Scripted("It is ready.")
    _tells(world, monkeypatch, first)
    assert "You were asked to tell this before" not in first.runs[0].message
    assert _tells(world, monkeypatch, again) == "It is ready."
    assert "You were asked to tell this before" in again.runs[0].message


@pytest.mark.parametrize("asked", [(0, 1, 2), (2, 0, 1)])
def test_cards_queued_together_start_in_the_order_asked_and_that_is_the_place_told(world, asked):
    """They enter the queue side by side: an empty queue kept them as each one happened to land."""
    refs = existing(world, queued=False, n=3)
    wanted = [refs[i] for i in asked]
    world.session.wrote("queue them in this order")
    text, refused = call(world, world.session.desk(turn="q"), "start_work", cards=wanted)
    assert not refused, text
    assert places_told(world.project) == {ref: f"place {n} of 3"
                                          for n, ref in enumerate(wanted, start=1)}


def test_what_a_person_noted_among_the_criteria_stays_when_the_list_is_written_again():
    section = ("## Acceptance criteria\n\nMeasured on the client's own data.\n\n- [x] It is fast\n"
               "- [ ] It is blue\n\nAsk before changing these.")
    again = _bar_lines(section, ["It is fast", "It is green"], box="[ ]")
    assert again.splitlines()[0] == "Measured on the client's own data."
    assert again.rstrip().endswith("Ask before changing these.")
    assert "- [x] It is fast" in again and "- [ ] It is green" in again and "blue" not in again


def test_a_yes_and_another_order_in_one_message_are_both_done(world):
    one, two = existing(world, queued=False)
    desk = world.session.desk(turn="p")
    world.session.wrote(f"take #{one} off, will you?")
    text, refused = call(world, desk, "propose_requirement", **TERMS)
    assert not refused, text
    after, done = world.session.yes(desk, f"yes, and put #{two} in the queue")
    assert done["outcome"] == "done", done
    text, refused = call(world, after, "start_work", cards=[two])
    assert not refused, text
    assert not waiting.waiting(world.project, ADMIN, ROOM)
    assert {str(t.number).lstrip("#"): t.column for t in world.session.board()}[two] != "Backlog"
