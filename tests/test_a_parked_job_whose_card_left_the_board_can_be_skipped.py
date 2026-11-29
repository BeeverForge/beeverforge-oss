"""A job parked on a person whose card is no longer on the board can be ended by `skip`.

The card's door refuses a skip of a card that is not on the board, and `stop` refuses a job that is
waiting — so an orphaned park held the project's slot for ever and no row of the catalogue could
end it. `skip`'s own catalogue row says it is for exactly that job.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts import JobState

BY = Actor(id="rob", display="Rob", via="panel", admin=True)


class _Tracker:
    def __init__(self, card: str) -> None:
        self.card = card
        self.states: list[tuple[str, object]] = []
        self.comments: list[tuple[str, str]] = []

    def get_ticket(self, ref):
        if self.card == "removed":
            raise KeyError(ref)
        closed = self.card in ("closed", "completed")
        # "completed" is GitHub's default close, what a person closing a card by hand gets
        return SimpleNamespace(state="closed" if closed else "open",
                               state_reason="completed" if self.card == "completed" else "",
                               title="the parked one", raw="", id=ref, labels=[])

    def set_state(self, ref, state, reason=None, **_kw):
        self.states.append((ref, state))

    def comment(self, ref, body):
        self.comments.append((ref, body))


@pytest.fixture
def world(monkeypatch):
    signalled: list[tuple] = []

    async def act_job(client, project, issue, *, action, choice=""):
        signalled.append((project, issue, action))

    async def connected():
        return object(), None

    from beeverforge.runtime.temporal import view as tv

    monkeypatch.setattr(tv, "act_job", act_job)
    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (SimpleNamespace(name="p"), None))

    def build(card: str):
        tracker = _Tracker(card)
        monkeypatch.setattr(catalog, "_board_pair",
                            lambda name: (SimpleNamespace(name="p"), tracker, None, None))
        return tracker, signalled

    return build


def _skip():
    return asyncio.run(catalog._skip(project="p", issue="87", by=BY))


@pytest.mark.parametrize("card", ["removed", "closed", "completed"])
def test_a_card_that_left_the_board_is_skipped_and_nothing_is_moved_on_it(world, card):
    tracker, signalled = world(card)
    out = _skip()
    assert out.ok, out.message
    assert signalled == [("p", "87", "skip")]
    assert tracker.states == [] and tracker.comments == []
    assert "not on the board" in out.message and "nothing was moved" in out.message.lower()


def test_a_card_on_the_board_is_skipped_through_the_door(world):
    tracker, signalled = world("open")
    out = _skip()
    assert out.ok, out.message
    assert signalled == [("p", "87", "skip")]
    assert tracker.states == [("87", JobState.SKIPPED)]
    assert len(tracker.comments) == 1


def test_a_card_that_cannot_be_read_is_not_taken_for_one_that_left(world, monkeypatch):
    tracker, signalled = world("open")

    def unreadable(ref):
        raise RuntimeError("the tracker is down")

    tracker.get_ticket = unreadable
    out = _skip()
    assert not out.ok and signalled == []


def test_the_signal_still_refuses_a_job_that_is_not_parked(world, monkeypatch):
    from beeverforge.runtime.temporal import view as tv

    world("removed")

    async def not_parked(*a, **k):
        raise RuntimeError("not awaiting")

    monkeypatch.setattr(tv, "act_job", not_parked)
    out = _skip()
    assert not out.ok and out.code == actions.CONFLICT


def test_stop_still_refuses_a_waiting_job_whose_card_is_on_the_board(world, monkeypatch):
    from beeverforge.runtime.temporal.view import WorkflowExecutionStatus

    world("open")
    terminated: list[str] = []

    class Handle:
        async def describe(self):
            return SimpleNamespace(status=WorkflowExecutionStatus.RUNNING)

        async def query(self, name):
            return {"pr_url": "x"} if name == "awaiting_merge" else None

        async def terminate(self, reason=""):
            terminated.append(reason)

    class Client:
        def get_workflow_handle(self, _id):
            return Handle()

    async def connected():
        return Client(), None

    monkeypatch.setattr(catalog, "_connected", connected)
    out = asyncio.run(catalog._stop(by=BY, project="p", issue="87"))
    assert not out.ok and out.code == actions.CONFLICT and terminated == []


def test_after_a_move_to_the_local_board_the_card_it_does_not_hold_is_skipped(world, monkeypatch,
                                                                              tmp_path):
    """The case the issue reports: the project moved to the local board while a job was parked on
    a GitHub card the local board never held. The real local tracker answers it as absent."""
    from beeverforge.adapters.tracker.local import LocalTracker

    _tracker, signalled = world("open")
    local = LocalTracker("p", db_path=tmp_path / "board.db")
    monkeypatch.setattr(catalog, "_board_pair",
                        lambda name: (SimpleNamespace(name="p"), local, None, None))
    issue = "BeeverForge/openfactory-core#776"

    out = asyncio.run(catalog._skip(project="p", issue=issue, by=BY))

    assert out.ok, out.message
    assert signalled == [("p", issue, "skip")]
    assert "not on the board" in out.message
