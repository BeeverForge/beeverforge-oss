"""What moved on before the settle existed is settled, once, by an operator's command (K4).

WHAT HAPPENED. A needs-action conversation settles when what it blocked moves on — at the card's
door, the moment the transition is applied, never on a poll
(`test_a_needs_action_settles_when_what_it_blocked_moved_on.py`). On the first installation that
ran it, one project's Needs action still listed a conversation about a card that had been delivered
and closed six hours earlier: the card moved before the settle existed, it has no transition left
to make, and so its conversation stayed open for ever. Every installation that upgrades with open
needs-action conversations about cards that already moved is in the same place.

THE RULE PINNED HERE. `settle_needs_action_moved_on`, once, after the upgrade: for each OPEN
needs-action conversation about a card, the card's record is read; when a transition that moves a
card on (`action_sessions.MOVED_ON`) was recorded AFTER the conversation was opened, the
conversation is settled the way the door settles it — the same `settled_where`, the same one line.
A card the record holds no such row for is read where it is now: closed or delivered settles it as
that. A conversation about a requirement and no card settles when the requirement is accepted or
dropped now. Everything else is left, and said, with why. A second run settles nothing and says
"nothing to do".
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.lifecycle import CardEvent, transition
from beeverforge.memory import transcript
from beeverforge.product import action_sessions as sessions
from beeverforge.product import shared
from beeverforge.product.key import product_key
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _board,
    _queued,
    _tracker,
    deployment,
)

QUESTION = "Which source package does the card use?"
OPERATOR = actions.Actor(id="cli", via="cli", admin=True)


def _when(hours: float) -> str:
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat(timespec="seconds")


def _backlog_card(project) -> str:
    ref = _tracker(project).create_ticket(title="Write the pricing rules analysis",
                                          body="## Objective\n\nAn analysis\n", requester=ASKER)
    return ref.lstrip("#")


def _ask(project, ref: str, *, asked_at: str) -> str:
    ticket = _tracker(project).get_ticket(ref)
    return sessions.open_session(project, ticket=ticket, to_person=[QUESTION], requester=ASKER,
                                 group=sessions.SOON, trigger="gate", language="en",
                                 asked_at=asked_at)


def _before_the_settle_existed(monkeypatch, project, ref: str, event: CardEvent, **facts):
    """The card moves through its door as it did before K4: nothing settles at the move."""
    with monkeypatch.context() as m:
        m.setattr(sessions, "after_the_card_moved", lambda *_a, **_k: [])
        moved = transition(project, ref, event, by=ADMIN, tracker=_tracker(project),
                           board=_board(project), facts=facts or None)
    assert not moved.refused, moved.refused


def _session(project, thread: str):
    return shared.get(product_key(project), thread)


def _lines(project, thread: str) -> list[str]:
    rows, _ = transcript.rows(project, limit=500)
    return [str(r["extra"]["text"]) for r in sorted(
        (r for r in rows if r.get("ticket") == thread), key=lambda r: r["ts"])]


def _sweep(project):
    return sessions.settle_what_already_moved(project, by="cli")


# ── 1. a card that moved on after it was asked ─────────────────────────────────────────────────

@pytest.mark.parametrize("event, facts, how", [
    (CardEvent.CLOSED, {"delivered": True}, "delivered"),
    (CardEvent.CLOSED, {}, "closed"),
    (CardEvent.PROMOTED, {}, "queued"),
    (CardEvent.EDITED, {"note": "the card was corrected"}, "corrected"),
    (CardEvent.WITHDRAWN, {}, "closed"),
], ids=["delivered", "closed", "queued", "corrected", "withdrawn"])
def test_a_card_that_moved_on_before_the_settle_existed_is_settled_as_the_door_would(
        deployment, monkeypatch, event, facts, how):
    ref = _queued(deployment) if event is not CardEvent.PROMOTED else _backlog_card(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))
    _before_the_settle_existed(monkeypatch, deployment, ref, event, **facts)
    assert not _session(deployment, thread).about.get("settled_at")

    settled, left = _sweep(deployment)

    assert [(s.thread, s.card, s.how) for s in settled] == [(thread, ref, how)] and left == []
    item = _session(deployment, thread)
    assert item.about.get("settled_where") == how
    assert item.about.get("settled_by") == ADMIN, "the record says who moved it"
    assert _lines(deployment, thread)[-1] == sessions._say(  # noqa: SLF001
        f"action.ack.moved.{how}", "en", card=f"#{ref}")
    assert thread not in sessions.open_by_card(deployment).values()


def test_a_second_run_settles_nothing_and_writes_nothing(deployment, monkeypatch):
    ref = _queued(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))
    _before_the_settle_existed(monkeypatch, deployment, ref, CardEvent.CLOSED, delivered=True)
    _sweep(deployment)
    first = _session(deployment, thread).about.get("settled_at")
    lines = _lines(deployment, thread)

    settled, left = _sweep(deployment)

    assert settled == [] and left == []
    assert _session(deployment, thread).about.get("settled_at") == first
    assert _lines(deployment, thread) == lines


# ── 2. what is left, and why ───────────────────────────────────────────────────────────────────

def test_a_card_that_moved_on_only_before_it_was_asked_is_left(deployment, monkeypatch):
    """The record's move is older than the question: the card did not move on SINCE."""
    ref = _backlog_card(deployment)
    _before_the_settle_existed(monkeypatch, deployment, ref, CardEvent.PROMOTED)
    thread = _ask(deployment, ref, asked_at=_when(+24))

    settled, left = _sweep(deployment)

    assert settled == [] and [(s.thread, s.card) for s in left] == [(thread, ref)]
    assert "has not moved on since it was asked" in left[0].why
    assert not _session(deployment, thread).about.get("settled_at")


def test_a_move_that_does_not_move_the_card_on_leaves_it(deployment, monkeypatch):
    ref = _queued(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))
    _before_the_settle_existed(monkeypatch, deployment, ref, CardEvent.REORDERED)

    settled, left = _sweep(deployment)

    assert settled == [] and [s.thread for s in left] == [thread]
    assert not _session(deployment, thread).about.get("settled_at")


def test_a_card_that_did_not_move_is_left_with_where_it_is(deployment):
    ref = _backlog_card(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))

    settled, left = _sweep(deployment)

    assert settled == [] and [(s.thread, s.card) for s in left] == [(thread, ref)]
    assert "has not moved on since it was asked" in left[0].why


def test_a_record_that_cannot_be_read_leaves_it_and_says_so(deployment, monkeypatch, caplog):
    ref = _queued(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))
    _tracker(deployment).close_ticket(ref, "", delivered=True)

    def _gone(*_a, **_k):
        raise OSError("the store is gone")

    monkeypatch.setattr("beeverforge.lifecycle.record.read", _gone)

    settled, left = _sweep(deployment)

    assert settled == [] and [s.thread for s in left] == [thread]
    assert "could not be read" in left[0].why
    assert not _session(deployment, thread).about.get("settled_at")
    assert any("BEEVERFORGE_NEEDS_ACTION_UNREAD" in r.getMessage() for r in caplog.records)


# ── 3. the record holds no row: where the card is now ──────────────────────────────────────────

@pytest.mark.parametrize("delivered, how", [(True, "delivered"), (False, "closed")],
                         ids=["delivered", "closed"])
def test_a_card_closed_with_no_row_in_its_record_is_settled_from_where_it_is(
        deployment, delivered, how):
    ref = _queued(deployment)
    thread = _ask(deployment, ref, asked_at=_when(-1))
    _tracker(deployment).close_ticket(ref, "", delivered=delivered)

    settled, left = _sweep(deployment)

    assert [(s.thread, s.how) for s in settled] == [(thread, how)] and left == []
    item = _session(deployment, thread)
    assert item.about.get("settled_where") == how
    assert f"#{ref}" in _lines(deployment, thread)[-1]


# ── 4. a requirement and no card ───────────────────────────────────────────────────────────────

def _about_a_requirement(project, number: int = 12) -> str:
    return sessions.open_session(project, ticket=None, requirement=number,
                                 to_person=["Which currency?"], requester=ASKER,
                                 group=sessions.NOW, language="en", title="Pricing")


@pytest.mark.parametrize("now", ["accepted", "dropped"])
def test_a_requirement_accepted_or_dropped_now_settles_its_conversation(deployment, monkeypatch,
                                                                       now):
    thread = _about_a_requirement(deployment)
    monkeypatch.setattr(sessions, "_requirement_now",
                        lambda _project, number, *, module=None: (now, "") if number == "12"
                        else ("", "not asked"))

    settled, left = _sweep(deployment)

    assert [(s.thread, s.requirement, s.how) for s in settled] == [
        (thread, "12", f"requirement-{now}")] and left == []
    assert _session(deployment, thread).about.get("settled_where") == f"requirement-{now}"
    assert "REQ-0012" in _lines(deployment, thread)[-1]


def test_a_requirement_still_proposed_is_left_with_why(deployment, monkeypatch):
    thread = _about_a_requirement(deployment)
    monkeypatch.setattr(sessions, "_requirement_now",
                        lambda _project, number, *, module=None: ("", "REQ-0012 is proposed"))

    settled, left = _sweep(deployment)

    assert settled == [] and [(s.thread, s.why) for s in left] == [
        (thread, "REQ-0012 is proposed")]


@pytest.mark.parametrize("status, now", [
    ("accepted", "accepted"), ("dropped", "dropped"), ("proposed", ""), ("superseded", "")])
def test_the_requirement_is_read_as_the_module_reads_it(status, now):
    module = SimpleNamespace(context=lambda: SimpleNamespace(corpus=SimpleNamespace(
        by_number=lambda n: SimpleNamespace(status=status) if n == 12 else None)))

    how, why = sessions._requirement_now(None, "12", module=module)  # noqa: SLF001

    assert how == now
    assert (why == "") is bool(now), why
    assert sessions._requirement_now(None, "13", module=module)[0] == ""  # noqa: SLF001


# ── 5. the operator's command ──────────────────────────────────────────────────────────────────

def test_the_command_lists_what_it_settled_and_what_it_left_and_then_nothing(
        deployment, monkeypatch):
    moved = _queued(deployment)
    moved_thread = _ask(deployment, moved, asked_at=_when(-1))
    _before_the_settle_existed(monkeypatch, deployment, moved, CardEvent.CLOSED, delivered=True)
    still = _backlog_card(deployment)
    _ask(deployment, still, asked_at=_when(-1))

    first = asyncio.run(actions.perform("settle_needs_action_moved_on", by=OPERATOR))

    assert first.ok, first.message
    assert [(s["project"], s["card"], s["how"]) for s in first.data["settled"]] == [
        ("acme", moved, "delivered")]
    assert [(s["project"], s["card"]) for s in first.data["left"]] == [("acme", still)]
    assert f"acme #{moved}: settled — delivered" in first.message
    assert f"acme #{still}: left open — " in first.message
    assert _session(deployment, moved_thread).about.get("settled_where") == "delivered"

    again = asyncio.run(actions.perform("settle_needs_action_moved_on", by=OPERATOR,
                                        project="acme"))

    assert again.ok and again.data["settled"] == []
    assert again.message.startswith("Nothing to do"), again.message


def test_a_product_whose_registry_cannot_be_read_is_never_nothing_to_do(deployment, monkeypatch):
    from beeverforge.product import shared

    _ask(deployment, _queued(deployment), asked_at=_when(-1))

    def _broken(_product):
        raise OSError("the registry is gone")

    monkeypatch.setattr(shared, "listed", _broken)

    got = asyncio.run(actions.perform("settle_needs_action_moved_on", by=OPERATOR))

    assert not got.ok and got.code == "unavailable", got
    assert "Could not read 1 product" in got.message and "Nothing to do" not in got.message


def test_a_requirement_of_a_product_that_cannot_be_read_is_unread_not_missing():
    from types import SimpleNamespace

    module = SimpleNamespace(context=lambda **_k: SimpleNamespace(available=False,
                                                                  corpus=SimpleNamespace(
                                                                      by_number=lambda n: None)))
    with pytest.raises(RuntimeError, match="could not be read"):
        sessions._requirement_now(None, "13", module=module)  # noqa: SLF001


def test_the_command_refuses_a_project_nobody_registered(deployment):
    got = asyncio.run(actions.perform("settle_needs_action_moved_on", by=OPERATOR,
                                      project="nowhere"))

    assert not got.ok and got.code == "not_found" and "'nowhere'" in got.message, got
