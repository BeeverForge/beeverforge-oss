"""A comment is acknowledged once even when its acknowledgement is queued.

SEEN ON A DEPLOYMENT (#1469): a person wrote two comments on one card within seconds, and the card
got four "I read your comment" replies. The forge refused the first post for its rate limit, so the
post was queued in the project's deferred-write file and was not on the card. The mark on the card
could not tell the second caller that the comment was acknowledged, and it posted again.

THE RULE: a comment whose acknowledgement is queued, or already on the card, is not acknowledged
again, by any caller of this process or another.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import threading

from beeverforge.adapters.rate_limit import RateLimited
from beeverforge.factory import deferring_tracker
from beeverforge.techlead import comment_watch, comments
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import _card, _only


def _replies(tracker, card: str) -> list[str]:
    return [c.body for c in tracker.comments(card) if comments.is_a_reply(c.body)]


def test_a_comment_is_acknowledged_once_when_its_post_is_queued(deployment, monkeypatch):
    comment_watch.forget()
    try:
        tracker = _tracker(deployment)
        card = _card(deployment)
        tracker.say(card, "Pode começar o cartão, por favor.", author=ASKER)
        one = _only(comment_watch.new(deployment, tracker))

        # the forge refuses every write for its rate limit, the first post included: it is queued
        limited = {"on": True}
        real_comment = tracker.comment

        def comment(ref, body):
            if limited["on"]:
                raise RateLimited("rate limit", reset_at=0.0)
            return real_comment(ref, body)

        monkeypatch.setattr(tracker, "comment", comment)

        # the same comment is acknowledged twice, one after the other: the first call's claim is
        # let go before the second starts, so only the queue can tell the second call it is done
        assert comments.acknowledge(deployment, tracker, card, one.id) is True
        assert comments.acknowledge(deployment, tracker, card, one.id) is False, "said twice"

        # the forge is back: the queue is drained, and the card has the one acknowledgement
        limited["on"] = False
        deferring_tracker(deployment, tracker).flush()
        replies = _replies(tracker, card)
        assert len(replies) == 1, replies
        assert comments.read_mark(one.id) in replies[0]
    finally:
        comment_watch.forget()


def test_two_processes_that_acknowledge_a_comment_at_the_same_time_write_one_reply(
        deployment, monkeypatch):
    """Two processes share no claim, so it is taken out here: only the lock on disk is between
    them. The first is held inside its post until the second has started."""
    comment_watch.forget()
    try:
        tracker = _tracker(deployment)
        card = _card(deployment)
        tracker.say(card, "Pode começar o cartão, por favor.", author=ASKER)
        one = _only(comment_watch.new(deployment, tracker))
        monkeypatch.setattr(comments, "_claim_to_tell", lambda key: True)
        posting, second_read = threading.Event(), threading.Event()
        real_post, real_find = comments._post, comments._find

        def find(*a):
            if posting.is_set():
                second_read.set()
            return real_find(*a)

        def post(*a):
            posting.set()
            second_read.wait(0.5)       # without the lock, the other reads the thread here
            real_post(*a)

        monkeypatch.setattr(comments, "_find", find)
        monkeypatch.setattr(comments, "_post", post)
        said: list[bool] = []

        def tell():
            said.append(comments.acknowledge(deployment, tracker, card, one.id))

        first, second = threading.Thread(target=tell), threading.Thread(target=tell)
        first.start()
        assert posting.wait(10)
        second.start()
        first.join(20)
        second.join(20)

        assert sorted(said) == [False, True] and len(_replies(tracker, card)) == 1
    finally:
        comment_watch.forget()
