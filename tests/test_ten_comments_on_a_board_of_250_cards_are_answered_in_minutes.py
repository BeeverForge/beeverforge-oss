"""Ten comments on ten cards of a board of 250 are each answered within five minutes — on a real
engine, by its own clock (`runtime/temporal/card_comments.py`).

The steps themselves are held in `test_a_persons_comment_starts_its_own_answer.py`. Here: the
minute's look, one workflow per comment, its tries and its end.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from beeverforge.techlead import comment_watch, comments
from beeverforge.util.bounded import BoundedDict
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ADMIN,
    ASKER,
    _board,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import (  # noqa: F401
    MET,
    STEPS,
    _a_worker_that_has_just_started,
    _at_a_gate,
    _card,
    _live,
    _merge_gate,
    _replies,
    answered_whole,
)

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def engine():
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    yield env
    await env.shutdown()


async def _the_comments_answered(engine, project, monkeypatch, *, reply, looks: int = 1,
                                 restarted: bool = False, world=None) -> list:
    """`looks` looks at the comments on a real worker, and every answer they started, finished."""
    from temporalio.client import WorkflowExecutionStatus
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal import TASK_QUEUE, card_comments

    live = comments.live_world
    monkeypatch.setattr(comments, "live_world", world or (
        lambda p, t, **kw: live(p, t, reply=lambda prompt, can: (reply(prompt), ""), **kw)))
    async with Worker(engine.client, task_queue=TASK_QUEUE,
                      workflows=[card_comments.CardCommentsWorkflow,
                                 card_comments.CardCommentWorkflow],
                      activities=card_comments.CARD_COMMENT_ACTIVITIES):
        for n in range(looks):
            if restarted and n:
                # A RESTARTED WORKER FORGETS ALL IT HELD, the answers it saw running among it:
                # only the engine's id rule then keeps an answer from being started twice. Kept,
                # the running set alone skipped every comment, since each answer now waits for its
                # turn and is still running at the next look, and the rule could be cut unseen.
                comment_watch.forget()
                monkeypatch.setattr(card_comments, "_STARTED", None)
                monkeypatch.setattr(card_comments, "_RUNNING", BoundedDict(512))
            await engine.client.execute_workflow(
                card_comments.CardCommentsWorkflow.run, id=f"look-{uuid.uuid4()}",
                task_queue=TASK_QUEUE)
        ended = []
        for card in range(1, 400):
            thread = _tracker(project).comments(str(card))
            if thread is None:
                break
            for c in thread:
                if not comments.is_a_reply(c.body):
                    handle = engine.client.get_workflow_handle(
                        f"card-comment-{project.name}-{comments.comment_id(c)}")
                    # THE CLOCK IS MOVED HERE, a step at a time: a result waited for while the
                    # server skips its own clock is cut off
                    for _ in range(2000):
                        told = await handle.describe()
                        if told.status is not WorkflowExecutionStatus.RUNNING:
                            break
                        await engine.sleep(timedelta(seconds=2))
                    ended.append((told, await handle.result()))
    return ended


async def test_ten_comments_on_a_board_of_250_cards_are_each_answered_within_five_minutes(
        engine, deployment, monkeypatch):
    """By the engine's own clock, the answers worked out at once: the time here is the turns'."""
    tracker = _tracker(deployment)
    cards = [_card(deployment, title=f"Card {n}") for n in range(250)]
    for card in cards[::25]:
        tracker.say(card, f"What happens next with {card}?", author=ASKER)
    asked: list[str] = []
    ended = await _the_comments_answered(
        engine, deployment, monkeypatch, looks=3, restarted=True,
        reply=lambda prompt: asked.append(prompt) or "It is next in line.")
    assert [r for _d, r in ended] == ["answered"] * 10 and len(asked) == 10
    assert max(d.close_time - d.start_time for d, _r in ended) < timedelta(minutes=5)
    for card in cards[::25]:
        read, answered = _replies(tracker, card)
        assert "The answer comes here" in read and answered.startswith("It is next in line.")


async def test_a_comment_nobody_can_answer_is_said_on_the_card_and_to_the_operators(
        engine, deployment, monkeypatch):
    from beeverforge.memory import messages

    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    tries: list[str] = []

    def down(prompt):
        tries.append(prompt)
        raise RuntimeError("api.internal.corp:443 refused")

    [(_d, how)] = await _the_comments_answered(engine, deployment, monkeypatch, reply=down)
    assert how == "gave_up" and len(tries) == comments.MAX_ATTEMPTS
    last = _replies(tracker, card)[-1]
    assert last.startswith(f"I could not work out an answer to your comment on #{card}.")
    assert "api.internal.corp" not in last
    assert any("could not answer a person's comment" in m.text
               for m, _closed in messages.asked("acme"))
    comment_watch.forget()
    assert comment_watch.new(deployment, tracker).comments == (), "it would be asked for ever"


async def test_a_post_the_tracker_refused_is_tried_again_and_the_model_is_not(
        engine, deployment, monkeypatch):
    tracker = _tracker(deployment)
    card = _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    asked: list[str] = []
    real, refusals = comments._post, [0]

    def post(project, tracker, ref, text):
        if comments._ANSWERED in text and refusals[0] < 2:
            refusals[0] += 1
            raise ConnectionError("the tracker blinked")
        real(project, tracker, ref, text)

    monkeypatch.setattr(comments, "_post", post)
    [(_d, how)] = await _the_comments_answered(
        engine, deployment, monkeypatch, reply=lambda p: asked.append(p) or "Yes.")
    assert how == "answered" and refusals == [2] and len(asked) == 1
    assert len(_replies(tracker, card)) == 2


async def test_the_merge_a_comment_authorised_waits_for_its_pass_and_is_asked_for_once(
        engine, deployment, monkeypatch):
    """The live case to its end: the pass goes for an hour, the review finds every criterion met,
    and the merge the person authorised is asked for — with no model after the first call."""
    from dataclasses import replace

    from beeverforge.product.module import may_act

    tracker = _tracker(deployment)
    card = _card(deployment)
    _board(deployment).set_column(issue=card, issue_url="", name="In review")
    tracker.say(card, STEPS, author=ADMIN, operator=True)
    assert may_act(deployment, ADMIN)
    seen = _at_a_gate(monkeypatch, _merge_gate(), model='{"change": true, "merge": true}')
    working = {"status": "running", "state": "repairing",
               "action": {"kind": "merge_wait", "auto": False, "working": True}}
    goes = [_merge_gate(), *[working] * 30, _merge_gate(review=MET, adjusts_left=3)]
    live = _live

    def world(project, tracker, **_kw):
        monkeypatch.setattr(comments, "live_world", real)
        try:
            made = live(project, tracker, seen)
        finally:
            monkeypatch.setattr(comments, "live_world", world)
        return replace(made, gate_of=lambda ref: goes.pop(0) if len(goes) > 1 else goes[0])

    real = comments.live_world
    ended = await _the_comments_answered(engine, deployment, monkeypatch, reply=None, world=world)
    assert [how for _d, how in ended] == ["sent_back"]
    assert len(seen.sent) == 1 and len(seen.model) == 1
    assert seen.answered == [("merge", card, ADMIN)]
    read, sent, merged = _replies(tracker, card)
    assert "When that pass ends I merge it" in sent and "I asked for the merge" in merged


def test_a_long_comment_is_read_for_its_orders_as_whole_as_its_pass_is_sent(deployment,
                                                                             monkeypatch):
    """What a comment orders is read from the text its pass is sent with: an order, or the limit
    a person puts on it, written at the end of a long comment is read too."""
    from beeverforge.contracts.project import ADJUST_INSTRUCTION_CHARS

    tracker = _tracker(deployment)
    card = _card(deployment)
    _board(deployment).set_column(issue=card, issue_url="", name="In review")
    last = "Do not merge before the totals were checked by hand."
    long = "Round every total to two decimal places, then show it. " * 120 + last
    assert 2_000 < len(long) <= ADJUST_INSTRUCTION_CHARS
    tracker.say(card, long, author=ADMIN, operator=True)
    seen = _at_a_gate(monkeypatch, _merge_gate(), model='{"change": true, "merge": false}')

    answered_whole(deployment, tracker, world=_live(deployment, tracker, seen))

    [read] = seen.model
    [(_its_card, sent, _by)] = seen.sent
    assert last in read, "the order was read from the start of the comment only"
    assert sent.endswith(last) and len(sent) == len(long), "the pass was not sent the whole comment"
