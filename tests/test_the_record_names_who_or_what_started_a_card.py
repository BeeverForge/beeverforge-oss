"""The card's record names who, or what, put a card in the queue and started it.

SEEN ON A DEPLOYMENT: a chain of cards, each waiting for the one before, started as it should, and
the record named the Tech Lead for every one of them, "via product". It did not name the person
who queued them, nor the rule that started each one once the card before it was delivered. Asked
who started a card, the product owner could only name the Tech Lead.

THE RULE:
  * a card the Tech Lead queues because a person asked is recorded in that person's name, through
    the Tech Lead (`catalog._tech_lead_actor`). That holds for an ask in the product owner's
    conversation and for one in a comment on the card. The Tech Lead's own move stays its own;
  * a card's start is recorded by what started it (`started.started_by`): the platform's start
    rule once the cards it waited for were delivered, naming them; else the person who queued it;
    else the factory.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio

from beeverforge.actions.base import Actor
from beeverforge.lifecycle import started
from beeverforge.runtime import authorised, card_state, endings
from beeverforge.techlead import comments
from tests.test_a_card_starts_when_what_it_waits_for_is_delivered import (
    _authorised,
    _delivered,
    _filed,
)
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    _board,
    _queued,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import answered_whole
from tests.test_every_act_a_comment_causes_asks_one_rule import (  # noqa: F401
    told_to_run_it_again,
)

THROUGH = ", through the Tech Lead"


def _rows(project, ref: str, event: str) -> list:
    history = endings.history_of(project, ref)
    return [r for r in getattr(history, "rows", ()) if r.event == event]


# ── who queued it ──────────────────────────────────────────────────────────────────────────────

def test_a_card_queued_at_a_persons_ask_is_recorded_in_their_name(deployment):
    from beeverforge.actions.catalog import _LiveWorld

    ref = _filed(deployment, "The list")
    world = _LiveWorld(deployment, _tracker(deployment), _board(deployment),
                       Actor(id=ADMIN, display=ADMIN, via="product"))

    moved, why = asyncio.run(world.move_to_todo(ref))

    assert moved, why
    found = authorised.standing(deployment, ref)
    assert found is not None and found.by == f"{ADMIN}{THROUGH} (via product)", found


def test_the_tech_leads_own_move_stays_its_own():
    from beeverforge.actions.catalog import _tech_lead_actor

    own = _tech_lead_actor(Actor(id="techlead", display="the Tech Lead", via="techlead"))
    assert str(own) == "the Tech Lead (via techlead)"
    assert own.admin and own.id == "techlead"
    asked = _tech_lead_actor(Actor(id="ana-7", display="Ana", via="product"))
    assert str(asked) == f"Ana{THROUGH} (via product)"
    assert asked.admin and asked.id == "techlead", "the person's credential is never lent"


def test_a_comments_order_to_queue_reaches_the_tech_lead_in_its_writers_name(
        deployment, monkeypatch, told_to_run_it_again):
    import beeverforge.product.techlead_asks as asks

    ref = _queued(deployment)
    _refined(deployment, ref)
    tracker = _tracker(deployment)
    tracker.say(ref, "Use the spreadsheet in the shared folder and run it again.", author=ADMIN)
    asked: list[str] = []

    async def fake_ask(world, card, *, by):
        asked.append(str(world.by.id))
        return {"ok": True, "said": "Queued."}

    monkeypatch.setattr(asks, "ask_queue", fake_ask)
    monkeypatch.setattr(card_state, "running_jobs", lambda: [])
    world = comments.live_world(deployment, tracker, reply=lambda prompt, can: ("unused", ""))
    [out] = answered_whole(deployment, tracker, world=world)

    assert out["outcome"] == "queued", out
    assert asked == [ADMIN], "the move is recorded in the Tech Lead's name, not the writer's"


# ── what started it ────────────────────────────────────────────────────────────────────────────

def test_a_card_that_waited_starts_by_the_start_rule_naming_what_was_delivered(deployment):
    first = _filed(deployment, "The list")
    second = _filed(deployment, "The filter", first)
    _authorised(deployment, first, second)
    _delivered(deployment, first)

    assert started.record_start(deployment, second, tracker=_tracker(deployment))

    [row] = _rows(deployment, second, "picked_up")
    assert row.by == f"the start rule, once #{first}, which it waited for, was delivered", row.by


def test_a_card_a_person_queued_starts_in_their_name(deployment):
    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)
    queued_by = authorised.standing(deployment, ref).by

    assert started.record_start(deployment, ref, tracker=_tracker(deployment))

    [row] = _rows(deployment, ref, "picked_up")
    assert row.by == queued_by and ADMIN in row.by, row.by


def test_a_card_whose_wait_is_not_delivered_is_never_said_started_by_the_rule(deployment):
    """Started another way — an operator's word while the card before it is still open — it is not
    the start rule that started it."""
    first, second = _filed(deployment, "The list"), _filed(deployment, "The filter")
    third = _filed(deployment, "The export", first, second)
    _authorised(deployment, first, third)
    _delivered(deployment, first)

    assert started.record_start(deployment, third, tracker=_tracker(deployment))

    [row] = _rows(deployment, third, "picked_up")
    assert "start rule" not in row.by and ADMIN in row.by, row.by


def test_a_card_that_waited_for_two_names_both(deployment):
    first, second = _filed(deployment, "The list"), _filed(deployment, "The filter")
    third = _filed(deployment, "The export", first, second)
    _authorised(deployment, first, second, third)
    _delivered(deployment, first)
    _delivered(deployment, second)

    assert started.record_start(deployment, third, tracker=_tracker(deployment))

    [row] = _rows(deployment, third, "picked_up")
    assert row.by == (f"the start rule, once #{first}, #{second}, which it waited for, were "
                      f"delivered"), row.by


def test_a_card_nobody_queued_starts_by_the_factory(deployment):
    ref = _filed(deployment, "The list")

    assert started.record_start(deployment, ref, tracker=_tracker(deployment))

    [row] = _rows(deployment, ref, "picked_up")
    assert row.by == started.BY == "the factory"


def test_the_question_a_start_settles_is_settled_by_who_started_it(deployment):
    """A START SETTLES THE CARD'S OPEN QUESTIONS IN THE SAME NAME ITS RECORD GIVES IT: the needs-
    action conversation said "settled by the factory" for a card a person had queued."""
    from beeverforge.product import action_sessions as sessions
    from beeverforge.product import shared
    from beeverforge.product.key import product_key
    from beeverforge.runtime.temporal import activities

    ref = _filed(deployment, "The list")
    _authorised(deployment, ref)
    queued_by = authorised.standing(deployment, ref).by
    ticket = _tracker(deployment).get_ticket(ref)
    thread = sessions.open_session(deployment, ticket=ticket, to_person=["Which file?"],
                                   requester=ADMIN, group=sessions.SOON, trigger="gate",
                                   language="en")

    assert activities._a_job_started(deployment, ref) == [thread]  # noqa: SLF001

    about = shared.get(product_key(deployment), thread).about
    [row] = _rows(deployment, ref, "picked_up")
    assert about.get("settled_by") == row.by == queued_by, (about.get("settled_by"), row.by)
