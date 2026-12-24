"""A comment is not given up for the time the worker was stopped (#1470).

The six hours a comment may wait for room were read off the engine's clock, which runs while no
worker does: after 43 hours stopped, the first busy answer gave the comment up, never worked out."""

# ruff: noqa: F811 — `engine` is a fixture, imported by name
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.runtime.temporal import card_comments
from beeverforge.runtime.temporal.io import CardComment
from tests.test_waiting_comments_get_the_room_in_turn import _run, engine  # noqa: F401

pytestmark = pytest.mark.owns_its_engine
MARKER = "comment-room-waited-1"


@pytest.mark.parametrize("stopped_at_the_start", [True, False])
async def test_a_comment_gets_its_turn_after_the_worker_was_stopped_past_the_limit(
        monkeypatch, stopped_at_the_start):
    """The clock passes the limit with no worker — before the comment's first try, or during its
    first pause — and the worker that comes back finds the line busy before it has room."""
    from temporalio import workflow

    stopped = card_comments.ROOM_LIMIT + timedelta(hours=37)
    clock = [datetime(2027, 1, 1, tzinfo=UTC)]
    answers = [{"state": "busy", "ahead": 0}, {"state": "busy", "ahead": 0}, {"state": "done"}]
    pauses: list[timedelta] = []

    async def execute(step, inp, **kw):
        if stopped_at_the_start and len(answers) == 3:
            clock[0] += stopped
        return answers.pop(0)

    async def sleep(pause):
        if not stopped_at_the_start and not pauses:
            clock[0] += stopped
        pauses.append(pause)
        clock[0] += pause

    monkeypatch.setattr(workflow, "now", lambda: clock[0])
    monkeypatch.setattr(workflow, "sleep", sleep)
    monkeypatch.setattr(workflow, "execute_activity", execute)
    monkeypatch.setattr(workflow, "patched", lambda name: True)

    got = await card_comments.CardCommentWorkflow()._worked_out_in_turn(
        CardComment(project="p", card="1", comment="c" * 16))

    assert got == {"state": "done"} and len(pauses) == 2


@pytest.mark.parametrize("old", [True, False])
async def test_a_history_from_before_and_one_from_now_both_replay(engine, monkeypatch, old):
    """The room busy for good, so both ways of counting reach their end: a history recorded without
    the marker replays on this code, and so does one recorded with it."""
    from temporalio import workflow
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    real, execute = workflow.patched, engine.client.execute_workflow
    ids: list[str] = []

    async def remembered(run, inp, **kw):
        ids.append(kw["id"])
        return await execute(run, inp, **kw)

    monkeypatch.setattr(engine.client, "execute_workflow", remembered)
    with monkeypatch.context() as m:
        if old:
            m.setattr(workflow, "patched",
                      lambda name: False if name == MARKER else real(name))
        result, _ = await _run(engine, timedelta(hours=1), busy_tries=0)
    assert result == "gave_up"
    history = await engine.client.get_workflow_handle(ids[0]).fetch_history()
    await Replayer(workflows=[card_comments.CardCommentWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
