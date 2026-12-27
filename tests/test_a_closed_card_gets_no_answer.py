"""A closed card gets no comment from the Tech Lead, and a first look answers nothing old (#1682).

SEEN ON A DEPLOYMENT: upgraded from a release that answered no comment, its first look read seven
days of them and wrote 157 comments on 63 closed cards in twelve minutes. Turning the project's
rounds off did not stop the answers that waited for their turn.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
import json
import subprocess
from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.adapters.tracker.github import GitHubIssuesTracker
from beeverforge.paths import project_log_dir
from beeverforge.runtime.temporal import card_comments
from beeverforge.runtime.temporal.io import CardComment
from beeverforge.techlead import comment_room, comment_watch, comments
from beeverforge.util.bounded import BoundedDict
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER,
    _tracker,
    deployment,
)
from tests.test_a_persons_comment_starts_its_own_answer import (  # noqa: F401
    _a_worker_that_has_just_started,
    _card,
)


@pytest.fixture(autouse=True)
def _a_line_and_a_cap_of_its_own(monkeypatch):
    monkeypatch.setattr(comments, "_ROOM", comment_room.Room(comments.AT_ONCE))
    monkeypatch.setattr(card_comments, "_RUNNING", BoundedDict(8))


class _GitHub(GitHubIssuesTracker):
    """The GitHub row on a scripted `gh`: one issue, #12, its state and its thread."""

    def __init__(self) -> None:
        super().__init__("acme/app")
        self.state = "OPEN"
        self.thread: list[dict] = []

    def say(self, ref, body, *, author) -> None:
        self.thread.append({"author": {"login": author}, "body": body, "viewerDidAuthor": False,
                            "createdAt": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")})

    def close_ticket(self, ref, reason, *, delivered=True) -> None:
        self.state = "CLOSED"

    def _gh(self, args, timeout=60, *, stdin=None):
        out = ""
        if args[0] == "api":
            out = "https://api.github.com/repos/acme/app/issues/12\n" if self.thread else ""
        elif args[:2] == ["issue", "comment"]:
            self.say("12", stdin, author="beeverforge[bot]")
        elif args[-1] == "comments":
            out = json.dumps({"comments": self.thread})
        else:
            assert args[:2] == ["issue", "view"], args
            out = json.dumps({"number": 12, "title": "A report", "body": "", "labels": [],
                              "author": {"login": ASKER}, "state": self.state, "stateReason": ""})
        return subprocess.CompletedProcess(args, 0, out, "")


@pytest.fixture(params=["local", "github"])
def commented(request, deployment, monkeypatch):
    """A card a person wrote on, on each board: `(project, tracker, card)`."""
    if request.param == "github":
        tracker, card = _GitHub(), "12"
    else:
        tracker, card = _tracker(deployment), _card(deployment)
    monkeypatch.setattr("beeverforge.techlead.conversation.tracker_for", lambda project: tracker)
    tracker.say(card, "Is this next?", author=ASKER)
    return deployment, tracker, card


class _Engine:
    """The engine a look starts its answers on: which comments it was given."""

    def __init__(self) -> None:
        self.started: list[CardComment] = []

    async def start_workflow(self, name, inp, **kw) -> None:
        self.started.append(inp)


def _look(project) -> list[CardComment]:
    """One look of a worker that has just started: the answers it starts."""
    engine = _Engine()
    comment_watch.forget()
    asyncio.run(card_comments._answers_of(engine, project))
    return engine.started


def _written(tracker, card: str) -> list[str]:
    """What the platform wrote on the card."""
    return [c.body for c in tracker.comments(card) if comments.is_a_reply(c.body)]


def _world(project, tracker):
    return comments.live_world(project, tracker, reply=lambda prompt, can: ("Yes, it is next.", ""))


def _worked_out(project, tracker, one: CardComment) -> dict:
    return comments.answer(project, tracker, one.card, one.comment, world=_world(project, tracker))


def _outcomes(project) -> list[str]:
    from beeverforge.memory import store
    from beeverforge.memory.ledger import TL_COMMENT, fold

    return [x.outcome for x in fold(list(store.read(project.name, strict=True)))
            if x.kind == TL_COMMENT]


# ── a closed card ───────────────────────────────────────────────────────────────────────────────

def test_a_comment_on_a_closed_card_starts_no_answer_and_is_not_read_as_waiting_again(commented):
    project, tracker, card = commented
    tracker.close_ticket(card, "done")

    assert _look(project) == []
    assert _outcomes(project) == [comments.CLOSED]
    assert _look(project) == [] and _outcomes(project) == [comments.CLOSED], "recorded once"
    assert _written(tracker, card) == []


def test_a_comment_on_an_open_card_is_answered(commented):
    project, tracker, card = commented

    [one] = _look(project)
    assert comments.acknowledge(project, tracker, card, one.comment) is True
    got = _worked_out(project, tracker, one)
    assert got["state"] == comments.DONE
    assert comments.post_reply(project, tracker, card, one.comment, got["text"], got["outcome"])

    read, answer = _written(tracker, card)
    assert comments.read_mark(one.comment) in read
    assert "Yes, it is next." in answer and comments.answer_mark(one.comment) in answer


def test_a_card_closed_while_its_comment_waits_gets_no_note_and_no_answer(commented):
    project, tracker, card = commented
    [one] = _look(project)
    tracker.close_ticket(card, "done")

    assert comments.acknowledge(project, tracker, card, one.comment) is False
    assert comments.say_it_is_delayed(project, tracker, card, one.comment, 9) is False
    assert _worked_out(project, tracker, one) == {"state": comments.NOTHING}
    comments.give_up(project, tracker, card, one.comment)
    assert _written(tracker, card) == []


@pytest.mark.parametrize("outcome", ["answered", "merge_asked"])
def test_a_card_closed_after_its_answer_was_worked_out_does_not_get_it(commented, outcome):
    project, tracker, card = commented
    [one] = _look(project)
    got = _worked_out(project, tracker, one)
    assert got["state"] == comments.DONE
    tracker.close_ticket(card, "done")

    assert comments.post_reply(project, tracker, card, one.comment, got["text"], outcome) is False
    assert _written(tracker, card) == [] and _outcomes(project) == [comments.CLOSED]


def test_a_merge_authorised_on_a_card_closed_since_is_not_asked_for(commented, monkeypatch):
    project, tracker, card = commented
    [one] = _look(project)
    tracker.close_ticket(card, "done")
    monkeypatch.setattr(comments, "the_authorised_merge",
                        lambda *a: pytest.fail("a merge was looked at on a closed card"))

    assert comments.look_at_the_merge(project, tracker, card, one.comment, 3) == comments.OVER
    assert _written(tracker, card) == []


def test_a_card_whose_state_cannot_be_read_is_read_again_at_the_next_look(commented, monkeypatch):
    project, tracker, card = commented
    with monkeypatch.context() as broken:
        broken.setattr(tracker, "get_ticket", lambda ref: 1 / 0)
        assert _look(project) == [] and _outcomes(project) == []
        assert [r.lstrip("#") for r in comment_watch._PLACES[project.name].owed] == [card]
    assert [one.card.lstrip("#") for one in _look(project)] == [card]


@pytest.mark.parametrize("closed", [False, True])
async def test_the_card_read_promises_an_answer_only_on_an_open_card(deployment, closed):
    from beeverforge.actions import Actor, perform

    tracker, card = _tracker(deployment), _card(deployment)
    if closed:
        tracker.close_ticket(card, "done")
    read = await perform("product_board", by=Actor(id="ana", via="cli"), project="acme", card=card)
    assert read.data["card"]["comments_answered"] is not closed


# ── the first look a deployment takes ───────────────────────────────────────────────────────────

def test_one_look_separates_late_comments_without_searching_the_backlog(deployment, monkeypatch):
    now = datetime(2026, 12, 27, tzinfo=UTC)
    cutoff = now - comments.LOOKBACK
    tracker = _GitHub()
    for body, stamp in [("recent", now.isoformat()), ("unknown", "unreadable"),
                        ("boundary", cutoff.isoformat()), ("same moment", cutoff.isoformat())]:
        tracker.say("12", body, author=ASKER)
        tracker.thread[-1]["createdAt"] = stamp
    for seconds in range(1, 41):
        tracker.say("12", f"late {seconds}", author=ASKER)
        tracker.thread[-1]["createdAt"] = (cutoff - timedelta(seconds=seconds)).isoformat()

    # Count work, independent of machine speed. Searching the late list for each comment
    # compares even the late comments with one another (780 comparisons for 40 of them).
    comparisons = 0
    equal = comments.Pending.__eq__

    def counted(left, right):
        nonlocal comparisons
        comparisons += 1
        return equal(left, right)

    monkeypatch.setattr(comments.Pending, "__eq__", counted)
    look = comment_watch.new(deployment, tracker, now=now)
    assert [p.body for p in look.comments] == ["boundary", "same moment", "recent", "unknown"]
    assert [p.body for p in look.late] == [f"late {i}" for i in range(40, 0, -1)]
    assert comparisons <= len(tracker.thread)


def _never_looked(project) -> None:
    (project_log_dir(project) / comment_watch.FROM_FILE).unlink(missing_ok=True)


def _written_days_ago(project, days: float) -> None:
    from beeverforge.adapters.board_db import connect

    at = (datetime.now(UTC) - timedelta(days=days)).isoformat()
    with connect(write=True) as conn:
        conn.execute("UPDATE comments SET created_at = ? WHERE project = ?", (at, project.name))


@pytest.mark.parametrize("days", [0.1, 2, 5])
def test_a_first_look_answers_nothing_already_written_and_after_a_restart_neither(
        deployment, monkeypatch, days):
    from beeverforge.ops import notice

    told: list = []
    monkeypatch.setattr(notice, "notify", lambda *a, **kw: told.append(kw))
    tracker, still_open, shut = _tracker(deployment), _card(deployment), _card(deployment, "Done")
    for card in (still_open, shut):
        tracker.say(card, "Is this next?", author=ASKER)
    tracker.close_ticket(shut, "done")
    _written_days_ago(deployment, days)
    _never_looked(deployment)

    assert _look(deployment) == [] and _look(deployment) == []
    assert _written(tracker, still_open) == _written(tracker, shut) == [] and told == []

    tracker.say(still_open, "And now?", author=ASKER)
    assert [one.card for one in _look(deployment)] == [still_open], "written after the first look"


def test_a_deployment_that_answered_comments_before_still_finds_what_came_while_it_was_stopped(
        deployment):
    """Upgraded from a release that answered comments and kept no moment: it has looked before."""
    tracker, card = _tracker(deployment), _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    _written_days_ago(deployment, 1)
    _never_looked(deployment)
    comments._remember(deployment.name, comments.Pending(
        card="99", id="a" * 16, author=ASKER, body="", at=""), "answered")

    assert [one.card for one in _look(deployment)] == [card]


# ── the project's rounds turned off ─────────────────────────────────────────────────────────────

@pytest.mark.parametrize("its_turn", [False, True])
async def test_turning_the_rounds_off_ends_an_answer_that_waits(deployment, monkeypatch, its_turn):
    from temporalio.testing import ActivityEnvironment

    from beeverforge.registry import ProjectRegistry

    async def its_try() -> dict:
        return await ActivityEnvironment().run(card_comments.work_out_card_comment, inp)

    tracker, card = _tracker(deployment), _card(deployment)
    tracker.say(card, "Is this next?", author=ASKER)
    [waiting] = comment_watch.new(deployment, tracker).comments
    inp = CardComment(project=deployment.name, card=card, comment=waiting.id)
    monkeypatch.setattr(comments, "live_world",
                        lambda *a, **kw: pytest.fail("an answer was worked out"))
    held = [comments._ROOM.enter("x", f"held{n}") for n in range(comments.AT_ONCE)]
    assert held == [None] * comments.AT_ONCE
    assert (await its_try())["state"] == comments.BUSY
    if its_turn:
        comments._ROOM.leave()

    ProjectRegistry().set_rounds(deployment.name, "off")
    off = ProjectRegistry().get(deployment.name)
    assert await its_try() == {"state": comments.NOTHING}
    assert comments._ROOM._waiting == {}, "it left the line"
    assert comments.acknowledge(off, tracker, card, waiting.id) is False
    assert comments.say_it_is_delayed(off, tracker, card, waiting.id, 9) is False
    assert _written(tracker, card) == []
    assert _outcomes(deployment) == [], "the deployment that runs the rounds may still answer it"
