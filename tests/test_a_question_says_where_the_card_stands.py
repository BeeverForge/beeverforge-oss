# ruff: noqa: F811,F401
"""When the Tech Lead answers an order with a question, the person is told where the card the order
is about STANDS, and never that it is out of the queue because nothing was written.

SEEN IN A REHEARSAL (2026-12-23): two people gave opposite orders seconds apart. The second got a
question, and with it "it is not in the queue and only goes in when you say so", with the card in
the queue, saying the first one's value: the factory could build what she was being asked about.
"""

import pytest

from beeverforge.product import existing_cards
from beeverforge.product.authoring import WriteResult
from beeverforge.roles import news, prepared
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import ProductBreakdownInput
from tests.test_a_change_on_a_requirement_reaches_the_cards_it_already_has import (
    ADMIN,
    CHANGE,
    ROOM,
    _run_order,
    _the_start_check_is_ready,
    card,
    existing,
    git_bed,
    hand,
    handed,
    session,
    world,
)

ASKS = "How many days ahead: 5 or 6?"


@pytest.fixture
def told(monkeypatch):
    """The turn the product role is given, as it reads it."""
    given = []
    monkeypatch.setattr(news, "write", lambda project, *, conversation, event_id, facts: (
        given.append(news.said_to_it(facts, now="now")), "told.")[1])
    return given


def _asks(_turn, call):
    assert not call("no_card_for", because="two people want two things", question=ASKS,
                    proposed="5")[1]
    return "Done."


def test_a_card_in_the_queue_is_told_in_the_queue_with_the_question(world, told):
    [ref] = existing(world, n=1)
    world.lead.plans.append(_asks)
    _run_order(world, order={**CHANGE, "requirement": 0, "card": ref})
    [said] = told
    assert ASKS in said
    assert f"#{ref} is in the queue, place 1 of 1" in said
    assert "nothing was written for this yet, and nothing went into the queue or out of it" in said
    assert "until they say so" not in said and "when they say so" not in said
    assert "wrote nothing yet: a decision of theirs comes first" in said
    assert "is written, by the tech lead" not in said, "nothing is"


def test_an_order_about_a_requirement_tells_where_each_of_its_cards_stands(world, told):
    first, second = existing(world, n=2)
    world.lead.plans.append(_asks)
    _run_order(world, order=CHANGE)
    [said] = told
    assert f"#{first} is in the queue" in said and f"#{second} is in the queue" in said


def test_a_card_that_is_not_in_the_queue_is_told_so(world, told):
    [ref] = existing(world, n=1, queued=False)
    world.lead.plans.append(_asks)
    _run_order(world, order={**CHANGE, "requirement": 0, "card": ref})
    assert "not in the queue" in told[0]


def _the_breakdown_ends(world, results, *, build: bool) -> None:
    activities._the_work_is_told(world.project, ProductBreakdownInput(
        project="acme", number=1, actor=ADMIN, conversation=ROOM, build=build, language="en"),
        results, prepared.Queued(), False, "")


def test_the_work_of_a_requirement_tells_where_the_cards_it_had_stand(world, told):
    [ref] = existing(world, n=1)
    _the_breakdown_ends(world, [WriteResult(ok=False, front="x", because="two answers",
                                            question=ASKS, proposed="5")], build=True)
    assert f"#{ref} is in the queue" in told[0] and "ready for it yet" not in told[0]
    _the_breakdown_ends(world, [WriteResult(ok=True, ref=f"#{ref}", existed=True, front="x")],
                        build=True)
    assert "a card of it is in the queue already, and goes on there" in told[1]
    assert "nothing was put in the queue" not in told[1]


def test_what_could_not_be_read_is_said_as_not_read(world, told, monkeypatch):
    [ref] = existing(world, n=1)
    monkeypatch.setattr(prepared, "where_they_stand", lambda *_a: "")
    world.lead.plans.append(_asks)
    _run_order(world, order={**CHANGE, "requirement": 0, "card": ref})
    assert "whether a card of it is in it already was not read" in told[0]


def test_the_cards_of_an_order_that_cannot_be_read_are_none(world, monkeypatch):
    def down(*_a):
        raise RuntimeError("the board is away")

    monkeypatch.setattr(existing_cards, "of_the_requirement", down)
    assert existing_cards.it_is_about(world.project, {"requirement": 1}) == []
    assert existing_cards.it_is_about(world.project, {"card": "7"}) == ["7"]
    assert existing_cards.it_is_about(world.project, {}) == []


def test_what_was_written_and_not_queued_waits_for_their_word():
    said = prepared._started_fact(prepared.Queued(), False, 2, False, "")
    assert said == "what was written goes in the queue when they say so."
