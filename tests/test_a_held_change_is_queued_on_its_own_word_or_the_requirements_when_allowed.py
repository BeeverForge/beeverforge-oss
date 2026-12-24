# ruff: noqa: F811,F401
"""person.md U1/U2, delta reading 6 of 0b19ad254: what a change kept behind a requirement's
breakdown (`breaking.wait_behind`) is started with, and what the end of that breakdown tells the
role of it. Queued when ITS OWN order said so, or the requirement's did; the requirement's word
does not count when it was taken back, for a card already there, nor for somebody who may not
queue (permission stops in the act). The note to the role says only that it was accepted and needs
no yes, and nothing for a requirement out of force. Nothing here reads what a person wrote."""
import time

import pytest

from beeverforge.product import breaking
from beeverforge.product.board import forget_board
from beeverforge.product.module import ProductModule
from beeverforge.roles import outbox
from tests.test_the_tech_lead_writes_the_cards_of_a_session_project import (  # noqa: F401
    ADMIN,
    AGREED,
    ORDER,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    call,
    card,
    git_bed,
    handed,
    session,
    world,
    writes,
)

BID = lambda w: outbox.breakdown_id(w.project, AGREED)  # noqa: E731


@pytest.fixture
def running(handed, monkeypatch):
    now = {"on": True}
    monkeypatch.setattr(breaking, "running_now", lambda p, n: now["on"] and n == AGREED)
    handed.now = now
    return handed


def breakdown(w, build):
    outbox.begin_anew(w.project, {"kind": outbox.BREAKDOWN, "id": BID(w), "number": AGREED,
                                  "build": build, "actor": ADMIN, "conversation": ROOM})


def change(w, turn, person=ADMIN, conversation=ROOM, **more):
    w.session.wrote("change it", person=person, conversation=conversation)
    d = w.session.desk(turn=turn, person=person, conversation=conversation)
    text, refused = call(w, d, "hand_to_the_tech_lead", what_they_said="add the bottles rule",
                         requirement_number=AGREED, **more)
    assert not refused and "ACCEPTED" in text, text


def ends(w):
    outbox.move(w.project, BID(w), outbox.ENDED, why="told")
    return breaking.release_waiting(w.project, AGREED, True)


def a_card(w, title="Closing: extra total"):
    made = ProductModule(w.project, via="api").file_ticket(
        title=title, described="x", reported_by=ADMIN,
        card="## Source\n\nREQ-0001\n\n## Objective\n\nx\n\n## Acceptance criteria\n\n- [ ] y\n")
    forget_board()
    return str(made.ref).lstrip("#")


def test_a_change_ordered_queued_stays_queued_when_its_requirement_was_not(running):
    breakdown(running, build=False)
    change(running, "h1", build=True)
    ends(running)
    assert running.orders[0]["build"] is True


def test_a_change_of_somebody_who_may_not_queue_is_not_queued_on_anothers_word(running, monkeypatch):
    from beeverforge.roles import product_tools as pt
    monkeypatch.setattr(pt, "_a_delivery_that_did_not_work", lambda desk, n: ("#9", True))
    monkeypatch.setattr(pt, "_not_the_fault_already_filed", lambda desk, n: None)
    breakdown(running, build=True)
    change(running, "h1", person="bruno", conversation="person:bruno", fault=True)
    ends(running)
    order = running.orders[0]
    running.product.plans.append("ready")
    _run_order(running, writes(card("Closing: fault")), order=order, actor="bruno")
    assert order["build"] is False


def test_a_card_taken_out_of_the_queue_is_not_put_back_by_a_change_to_it(running):
    ref = a_card(running)
    breakdown(running, build=True)
    d = running.session.desk(turn="q")
    running.session.wrote("queue it")
    call(running, d, "start_work", cards=[ref])
    running.session.wrote("take it out of the queue")
    call(running, running.session.desk(turn="u"), "unqueue", cards=[ref])
    change(running, "h1", card=ref)
    note = breaking.held_note(running.project, AGREED) if hasattr(breaking, "held_note") else ""
    ends(running)
    running.product.plans.append("ready")

    def corrects(_t, c):
        c("look", do="card", number=ref)
        c("correct_card", objective="new objective")
        return "Done."
    _run_order(running, corrects, order=running.orders[0])
    after = [(t.number, t.column) for t in running.session.board()]
    assert after[0][1] == "Backlog"
    assert "own card" not in note


def test_leave_it_said_while_the_end_is_told_does_not_queue_the_change(running):
    breakdown(running, build=True)
    change(running, "h1")
    running.session.wrote("leave it, do not build it")
    d = running.session.desk(turn="tb")
    call(running, d, "take_back", ids=[BID(running)])
    ends(running)
    assert [o["build"] for o in running.orders] == [False]


def test_the_hourly_round_starts_a_late_change_with_the_requirements_word(running):
    breakdown(running, build=True)
    ends(running)                       # the end released before the row landed
    change(running, "h1")
    running.now["on"] = False
    outbox.pump(running.project, now=time.time() + outbox.OWED_AFTER + 1)
    assert [o["build"] for o in running.orders] == [True]


def test_whoever_asked_hears_that_the_work_could_not_be_started_twice(running, monkeypatch):
    """It was let go and said to the factory's operators alone: whoever asked heard nothing, and
    only their word starts it again."""
    from beeverforge.product import door
    from beeverforge.roles import prepared

    told, lead = [], []

    async def announce(project, **k):
        told.append(k)

    monkeypatch.setattr(door, "announce", announce)
    monkeypatch.setattr(prepared, "tell_the_tech_lead",
                        lambda project, **k: lead.append(k["what"]) or True)
    breakdown(running, build=True)
    running.now["on"] = False
    monkeypatch.setattr(outbox, "start", lambda project, row: "failed")
    late = time.time() + outbox.OWED_AFTER + 1
    assert outbox.pump(running.project, now=late) == []
    [one] = told
    assert one["conversation"] == ROOM and "REQ-0001" in one["text"]
    assert "ask me to prepare it again" in one["text"] and "operators" not in one["text"]
    assert len(lead) == 1
    assert outbox.pump(running.project, now=late) == [] and len(told) == 1


@pytest.mark.parametrize("how", [outbox.LET_GO, "waits"])
def test_nobody_is_asked_to_start_again_what_asking_would_not_start(running, monkeypatch, how):
    """Its requirement was taken back, or the product has no code yet: that is not a failure."""
    from beeverforge.roles import prepared

    told = []
    monkeypatch.setattr(prepared, "never_began", lambda project, row: told.append(row["id"]))
    breakdown(running, build=True)
    running.now["on"] = False
    monkeypatch.setattr(outbox, "start", lambda project, row: how)
    assert outbox.pump(running.project, now=time.time() + outbox.OWED_AFTER + 1) == []
    assert told == []
    [row] = [r for r in outbox.rows(running.project) if r["kind"] == outbox.BREAKDOWN]
    assert row["state"] == outbox.LET_GO and "engine" not in row["why"]


def test_the_note_of_a_change_from_another_conversation_does_not_say_here(running):
    running.session.project.product.admins.append("bruno")
    breakdown(running, build=True)
    change(running, "h1", person="bruno", conversation="person:bruno")
    note = breaking.held_note(running.project, AGREED)
    assert "here" not in note


@pytest.mark.parametrize("withdrawn", [False, True])
def test_what_the_end_tells_the_role_and_nothing_for_a_withdrawn_requirement(running, monkeypatch, withdrawn):
    """The real activity's telling; the note goes to the role (`news.write`), not to the room."""
    from beeverforge.roles import news
    given = []
    monkeypatch.setattr(news, "write", lambda p, *, conversation, event_id, facts: (
        given.append(facts.needs), "")[1])
    breakdown(running, build=False)
    change(running, "h1")

    def lead(_t, c):
        c("write_cards", cards=[card()])
        return "Done."
    if withdrawn:
        from beeverforge.runtime.temporal import activities
        tell = activities._the_work_is_told

        def told(*a, **k):
            running.session.wrote("this requirement is off")
            call(running, running.session.desk(turn="w"), "withdraw_requirement", number=AGREED,
                 why="not wanted")
            return tell(*a, **k)
        monkeypatch.setattr(activities, "_the_work_is_told", told)
    running.run(lead, run_id="r1")
    assert not running.told, "the note goes to the role, never to the room"
    assert given and ("more change" in given[0]) is not withdrawn
