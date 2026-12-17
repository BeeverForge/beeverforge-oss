"""Comments that wait for the room get it in turn — one project's flood starves nobody.

SEEN ON A DEPLOYMENT. About a hundred and forty comments of one project waited together for the
four places of a worker's room; each asked again every ten seconds with no order among them, and
gave up after twenty minutes. A comment of another project, promised "in about 5 minutes", asked
at the wrong seconds for twenty minutes, was given up, and its person never heard.

THE RULES:
  * waiting comments are let in by arrival, and between projects in turn (round robin);
  * the ceiling stays what it was: no more than `AT_ONCE` at one time;
  * a comment that waits is told once, on its card, how many answers come first;
  * a room that is merely busy is no give-up for hours, and then it is said like any other.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from beeverforge.runtime.temporal.io import CardComment, CardCommentReply
from beeverforge.techlead import comment_room
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import deployment  # noqa: F401

pytestmark = pytest.mark.owns_its_engine


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def _room(slots: int = 1):
    clock = _Clock()
    return comment_room.Room(slots, clock=clock), clock


def _let_in(room, waiting, clock) -> list[tuple[str, str]]:
    """Everyone waiting asks once, in the order given: who got in."""
    got = []
    for project, comment in waiting:
        clock.now += 1
        if room.enter(project, comment) is None:
            got.append((project, comment))
    return got


def test_one_comment_of_another_project_is_not_behind_all_of_a_floods_ten():
    room, clock = _room()
    flood = [("a", f"a{n}") for n in range(10)]
    assert _let_in(room, flood, clock) == [("a", "a0")]
    assert room.enter("b", "b0") == 1
    room.leave()
    # everyone still waiting asks again: the other project's one comment is next
    got = _let_in(room, [*flood[1:], ("b", "b0")], clock)
    assert got == [("b", "b0")]


def test_waiting_comments_of_one_project_are_let_in_in_arrival_order():
    room, clock = _room()
    _let_in(room, [("a", "a0")], clock)
    for n in (1, 2, 3):
        assert room.enter("a", f"a{n}") is not None
    served = []
    for _ in range(3):
        room.leave()
        # they ask again in the opposite order: arrival decides, not who asked last
        served += _let_in(room, [("a", "a3"), ("a", "a2"), ("a", "a1")], clock)
    assert served == [("a", "a1"), ("a", "a2"), ("a", "a3")]


def test_projects_take_turns_and_the_ceiling_holds():
    room, clock = _room(slots=2)
    waiting = [("a", "a0"), ("a", "a1"), ("a", "a2"), ("b", "b0"), ("b", "b1")]
    assert _let_in(room, waiting, clock) == [("a", "a0"), ("a", "a1")]
    order = []
    for _ in range(3):
        room.leave()
        got = _let_in(room, [w for w in waiting[2:] if w not in order], clock)
        assert len(got) == 1, "one place freed, one comment let in"
        order += got
    assert order == [("b", "b0"), ("a", "a2"), ("b", "b1")]


def test_a_comment_that_stopped_asking_leaves_the_line():
    room, clock = _room()
    assert room.enter("a", "a0") is None
    assert room.enter("b", "gone") == 1
    clock.now += 61
    room.leave()
    assert room.enter("b", "b1") is None, "the one that stopped asking is not ahead of it"


def test_a_busy_worker_says_how_many_come_first_and_asks_no_model(deployment_with_a_comment):
    from beeverforge.techlead import comments

    deployment, tracker, card, one = deployment_with_a_comment
    held = [comments._ROOM.enter("x", f"held{n}") for n in range(comments.AT_ONCE)]
    try:
        assert held == [None] * comments.AT_ONCE
        got = comments.answer(deployment, tracker, card, one.id)
        assert got["state"] == comments.BUSY and got["ahead"] == comments.AT_ONCE
    finally:
        for _ in held:
            comments._ROOM.leave()
        comments._ROOM.leave_the_line(deployment.name, one.id)


@pytest.fixture
def deployment_with_a_comment(deployment):
    from beeverforge.techlead import comment_watch
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ASKER, _tracker
    from tests.test_a_persons_comment_starts_its_own_answer import _card, _only

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    comment_watch.forget()
    yield deployment, tracker, card, _only(comment_watch.new(deployment, tracker))
    comment_watch.forget()


def test_the_delay_is_said_once_on_the_card_and_never_over_an_answer(deployment_with_a_comment):
    from beeverforge.techlead import comments

    deployment, tracker, card, one = deployment_with_a_comment
    assert comments.say_it_is_delayed(deployment, tracker, card, one.id, 3) is True
    assert comments.say_it_is_delayed(deployment, tracker, card, one.id, 9) is False
    said = [c.body for c in tracker.comments(card) if "delayed" in c.body]
    assert len(said) == 1 and "3 answers are ahead" in said[0]
    assert comments.is_a_reply(said[0]), "the platform's own note is never answered as a comment"


# ── the workflow, on a real engine's clock ─────────────────────────────────────────────────────

@pytest.fixture
async def engine():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    yield env
    await env.shutdown()


async def _run(engine, busy_for: timedelta | None, busy_tries: int):
    """One comment's workflow with its steps stood in for: the room is busy `busy_tries` times (or
    for `busy_for` of the engine's clock), then answers. What the steps were asked is returned."""
    from temporalio import activity
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal import TASK_QUEUE, card_comments
    seen = {"tries": 0, "delayed": [], "gave_up": 0, "posted": 0}

    @activity.defn(name="acknowledge_card_comment")
    async def acknowledge(inp: CardComment) -> bool:
        return True

    @activity.defn(name="work_out_card_comment")
    async def work_out(inp: CardComment) -> dict:
        seen["tries"] += 1
        if busy_for is not None or seen["tries"] <= busy_tries:
            return {"state": "busy", "ahead": 7 - min(seen["tries"], 5)}
        return {"state": "done", "text": "Yes.", "outcome": "answered", "merge_at": -1}

    @activity.defn(name="say_card_comment_is_delayed")
    async def delayed(inp: CardComment) -> bool:
        seen["delayed"].append(inp.ahead)
        return True

    @activity.defn(name="give_up_card_comment")
    async def give_up(inp: CardComment) -> None:
        seen["gave_up"] += 1

    @activity.defn(name="post_card_comment_reply")
    async def post(inp: CardCommentReply) -> bool:
        seen["posted"] += 1
        return True

    async with Worker(engine.client, task_queue=TASK_QUEUE,
                      workflows=[card_comments.CardCommentWorkflow],
                      activities=[acknowledge, work_out, delayed, give_up, post]):
        result = await engine.client.execute_workflow(
            card_comments.CardCommentWorkflow.run,
            CardComment(project="p", card="1", comment="c" * 16),
            id=f"c-{uuid.uuid4()}", task_queue=TASK_QUEUE)
    return result, seen


async def test_a_comment_that_waits_is_told_once_how_many_come_first_and_is_then_answered(engine):
    result, seen = await _run(engine, None, busy_tries=30)
    assert result == "answered" and seen["posted"] == 1 and seen["gave_up"] == 0
    assert seen["delayed"] == [6], "told once, with the count of the first look"


async def test_a_room_that_stays_busy_for_twenty_minutes_is_no_give_up(engine):
    from beeverforge.runtime.temporal import card_comments

    # more than the old twenty minutes of ten-second tries
    result, seen = await _run(engine, None, busy_tries=card_comments.ROOM_TRIES + 50)
    assert result == "answered" and seen["gave_up"] == 0 and seen["tries"] > card_comments.ROOM_TRIES


async def test_a_room_busy_for_good_is_given_up_in_the_end_and_said(engine):
    result, seen = await _run(engine, timedelta(hours=1), busy_tries=0)
    assert result == "gave_up" and seen["gave_up"] == 1 and len(seen["delayed"]) == 1


def test_the_same_comment_is_one_workflow_whatever_the_number_of_looks():
    """The id is the comment's own, never the look's: a comment seen at every look is one."""
    import inspect

    from beeverforge.runtime.temporal import card_comments

    source = inspect.getsource(card_comments._answers_of)
    assert 'id=f"card-comment-{name}-{one.id}"' in source
    assert "ALLOW_DUPLICATE_FAILED_ONLY" in source


# ── a burst of comments on one project ─────────────────────────────────────────────────────────

async def test_a_burst_past_the_projects_cap_waits_on_its_cards_and_is_never_dropped(
        engine, deployment, monkeypatch):
    import os

    import yaml
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.service import RPCError
    from temporalio.worker import Worker

    from beeverforge.memory import messages
    from beeverforge.runtime.temporal import TASK_QUEUE, card_comments
    from beeverforge.techlead import comment_watch, comments
    from beeverforge.util.bounded import BoundedDict
    from tests.test_a_card_that_stopped_unchanged_is_not_started_again import ASKER, _tracker
    from tests.test_a_persons_comment_starts_its_own_answer import _card

    path = os.environ["BEEVERFORGE_REGISTRY"]
    raw = yaml.safe_load(open(path))
    raw["projects"]["acme"]["comments_waiting_cap"] = 3      # the operator's setting
    yaml.safe_dump(raw, open(path, "w"))
    tracker = _tracker(deployment)
    for n in range(8):
        tracker.say(_card(deployment, title=f"Card {n}"), "What is next?", author=ASKER)
    monkeypatch.setattr(card_comments, "_STARTED", None)
    monkeypatch.setattr(card_comments, "_RUNNING", BoundedDict(8))
    monkeypatch.setattr(card_comments, "_HELD_TOLD", BoundedDict(8))
    comment_watch.forget()
    live = comments.live_world
    monkeypatch.setattr(comments, "live_world", lambda p, t, **kw: live(
        p, t, reply=lambda prompt, can: ("Next.", ""), **kw))
    ids = [f"card-comment-{deployment.name}-{comments.comment_id(c)}"
           for card in range(1, 40) for c in (tracker.comments(str(card)) or [])]
    assert len(ids) == 8

    async def started() -> list[str]:
        out = []
        for ident in ids:
            try:
                await engine.client.get_workflow_handle(ident).describe()
            except RPCError:
                continue
            out.append(ident)
        return out

    async with Worker(engine.client, task_queue=TASK_QUEUE,
                      workflows=[card_comments.CardCommentsWorkflow,
                                 card_comments.CardCommentWorkflow],
                      activities=card_comments.CARD_COMMENT_ACTIVITIES):
        await engine.client.execute_workflow(
            card_comments.CardCommentsWorkflow.run, id=f"look-{uuid.uuid4()}",
            task_queue=TASK_QUEUE)
        assert len(await started()) == 3, "the cap is the room one project can take"
        assert len(comment_watch._PLACES[deployment.name].owed) == 5, "the rest is read again"
        # THE FIVE HELD ARE TOLD AT ONCE THAT THEY WERE READ, not when their turn to start comes
        # (seen on a deployment: above the cap a person heard nothing for up to 84 seconds) —
        # and the last of them with how many answers are ahead of it: the four held before it at
        # the least, and the three being answered if they have not ended yet
        held = [c.body for card in range(4, 9) for c in tracker.comments(str(card))
                if "beeverforge:comment-read " in c.body]
        assert len(held) == 5, "a comment held by the cap was left in silence"
        assert any(f"{n} answers are ahead of yours" in held[-1] for n in (4, 5, 6, 7)), held[-1]
        assert "beeverforge:comment-delayed " in held[-1], "told once: the delay's own mark"
        for _ in range(12):
            for ident in await started():
                handle = engine.client.get_workflow_handle(ident)
                while (await handle.describe()).status is WorkflowExecutionStatus.RUNNING:
                    await engine.sleep(timedelta(seconds=30))
            await engine.client.execute_workflow(
                card_comments.CardCommentsWorkflow.run, id=f"look-{uuid.uuid4()}",
                task_queue=TASK_QUEUE)
            if len(await started()) == 8:
                break
        assert len(await started()) == 8, "every comment of the burst was answered in the end"
        for ident in ids:
            handle = engine.client.get_workflow_handle(ident)
            while (await handle.describe()).status is WorkflowExecutionStatus.RUNNING:
                await engine.sleep(timedelta(seconds=30))
    told = [m for m, _closed in messages.asked(deployment.name) if "None is dropped" in m.text]
    assert len(told) == 1, "the burst is said once"
    # nothing dropped, nothing twice: every comment was told once that it was read — the held
    # ones by the look, never again by their own workflow — and answered once
    for card in range(1, 9):
        bodies = [c.body for c in tracker.comments(str(card))]
        assert sum("beeverforge:comment-read " in b for b in bodies) == 1, card
        assert sum("beeverforge:comment-answered " in b for b in bodies) == 1, card
