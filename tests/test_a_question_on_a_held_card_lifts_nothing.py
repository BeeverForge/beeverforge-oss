"""A question on a held card is answered and the card stays held — at the start door and in the one
reading of its state alike. An instruction from somebody who may lifts it.

SEEN ON A LIVE CHECK: a product admin asked on a held card "which card is this one waiting for,
exactly?". The Tech Lead answered that the question changed nothing on the card and that the card
stayed where it was. Right after, the start door no longer held the card, and its state was said
to be `ended` instead of awaiting refinement. The door lifted a hold for any comment whose author
may lift it, question or not.

THE RULE, held here: the order reader of the Tech Lead's answer tells a question from an
instruction (`techlead.comments.Orders`). What it read as an instruction is written on the card's
record (`endings.read_as_an_instruction`) before anything is asked of a door. The start door and the
card's state lift a hold on that reading, from somebody who may, and never on the comment's raw
words: the judgement stays the same wherever it is asked. A comment the Tech Lead has not answered
yet lifts nothing yet.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state, endings
from beeverforge.techlead import comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _queued,
    _refined,
    _tracker,
    deployment,
)
from tests.test_a_cards_state_is_the_one_reading_never_a_stale_marker import _readings
from tests.test_a_persons_comment_starts_its_own_answer import (  # noqa: F401
    _a_worker_that_has_just_started,
    answered_whole,
)

QUESTION = "Question: which card is this one waiting for, exactly?"
INSTRUCTION = "The spreadsheet is in the shared folder now; use the 2026 price list and run it again."
EVERY_READING = ("card_state", "start reading", "every card", "the start door")


@pytest.fixture
def held(deployment):
    """A card whose run found it needs refinement, back in the backlog with its finding."""
    ref = _queued(deployment)
    _refined(deployment, ref)
    return ref


@pytest.fixture
def the_order_reader(monkeypatch):
    """The one small call that tells an order from a question, answering `says`; and the queue,
    asked of the start doors as the live Tech Lead asks it — every door the card meets."""
    from beeverforge.adapters.agent import registry
    from beeverforge.contracts.run import AgentRunResult

    reader = SimpleNamespace(says='{"go_on": false}', asked=0)

    def ask(*, sandbox, workspace, prompt, phase):
        reader.asked += 1
        return AgentRunResult(ok=True, summary=reader.says)

    monkeypatch.setattr(registry, "build_asker",
                        lambda project, role="techlead": SimpleNamespace(name="stub", ask=ask))
    return reader


def _answered(project, words: str = "Your question changes nothing on the card.") -> list[dict]:
    tracker = _tracker(project)
    return answered_whole(project, tracker, world=comments.live_world(
        project, tracker, reply=lambda prompt, can: (words, "")))


def test_THE_CHECK_an_admins_question_leaves_the_card_held_for_every_reading(
        deployment, held, the_order_reader):
    _tracker(deployment).say(held, QUESTION, author=ADMIN)
    [out] = _answered(deployment)

    assert out["outcome"] == "answered" and the_order_reader.asked == 1, out
    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, True)
    assert card_state.of(deployment, held).kind == card_state.AWAITING_REFINEMENT


def test_a_comment_nobody_has_answered_yet_lifts_nothing_yet(deployment, held):
    """The door may read the comment before the Tech Lead has: the hold waits for the reading."""
    _tracker(deployment).say(held, INSTRUCTION, author=ADMIN)

    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, True)


def test_an_admins_instruction_read_as_one_lifts_it_for_every_reading(
        deployment, held, the_order_reader, monkeypatch):
    from beeverforge.runtime import startable

    _tracker(deployment).say(held, INSTRUCTION, author=ADMIN)
    the_order_reader.says = '{"go_on": true}'
    doors: list[bool] = []
    import beeverforge.product.techlead_asks as asks

    async def the_door_asked(world, card, *, by):
        ticket = _tracker(deployment).get_ticket(card)
        doors.append(not startable.turned_away(deployment, {card: ticket}))
        return {"ok": True, "said": "Queued."}

    monkeypatch.setattr(asks, "ask_queue", the_door_asked)
    [out] = _answered(deployment)

    assert out["outcome"] == "queued", out
    assert doors == [True], "the queue was asked before the reading was on the card"
    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, False)
    assert card_state.of(deployment, held).kind == card_state.ENDED


def test_the_reading_is_recorded_once_for_its_comment(deployment, held):
    from beeverforge.techlead.comments import comment_id

    tracker = _tracker(deployment)
    tracker.say(held, INSTRUCTION, author=ASKER)
    [said] = [c for c in tracker.comments(held) if c.body == INSTRUCTION]
    for _ in range(2):
        assert endings.read_as_an_instruction(deployment, held, comment=comment_id(said),
                                              author=ASKER, at=said.created_at, by=ASKER,
                                              tracker=tracker)

    rows = [r for r in endings.history_of(deployment, held).rows if r.event == "instructed"]
    assert len(rows) == 1 and rows[0].facts[endings.INSTRUCTION]["comment"] == comment_id(said)
    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, False)


def test_a_reading_of_another_comment_lifts_nothing(deployment, held):
    """The reading names the comment, its words included: a question beside an instruction read
    as one is still a question, and the instruction's reading lifts by the instruction alone."""
    from beeverforge.techlead.comments import comment_id

    tracker = _tracker(deployment)
    tracker.say(held, QUESTION, author=ADMIN)
    assert endings.read_as_an_instruction(deployment, held, comment=comment_id(SimpleNamespace(
        author=ADMIN, created_at="2026-12-15T09:00:00+00:00", body=INSTRUCTION)), author=ADMIN,
        at="2026-12-15T09:00:00+00:00", by=ADMIN, tracker=tracker)

    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, True)


def test_a_reading_that_could_not_be_written_is_answered_again_never_said_as_lifted(
        deployment, held, the_order_reader, monkeypatch):
    _tracker(deployment).say(held, INSTRUCTION, author=ADMIN)
    the_order_reader.says = '{"go_on": true}'
    monkeypatch.setattr(endings, "read_as_an_instruction", lambda *a, **k: False)
    asked: list[str] = []
    import beeverforge.product.techlead_asks as asks

    async def ask_queue(world, card, *, by):
        asked.append(card)
        return {"ok": True, "said": "Queued."}

    monkeypatch.setattr(asks, "ask_queue", ask_queue)
    [out] = _answered(deployment)

    assert out["state"] == comments.AGAIN and asked == [], out
    assert _readings(deployment, held) == dict.fromkeys(EVERY_READING, True)
