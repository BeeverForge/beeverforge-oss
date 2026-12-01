"""Wherever a job waits and wherever its card is, a person can end it — and no refusal sends them to
an action that refuses in turn.

A job whose pull request was merged outside it held its lane with no way out: `skip`, `discard` and
`stop` each refused it as "delivered", and `stop`'s refusal named `skip`. The card's door judges
where a CARD may go; whether a JOB may be ended is the engine's question, and a card the door would
not move is left where it is while the job ends.

The engine is a double answering the workflow's own queries; `act_job` and `answer_merge_gate` are
the real seams every front end goes through, so what is refused here is what a person is refused.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.runtime.temporal import view as tv

BY = Actor(id="rob", display="Rob", via="panel", admin=True)
PR = "https://github.com/acme/app/pull/12"

#: Where the job waits: parked on a person, running with nothing to answer, at its merge gate.
JOBS = ("parked", "running", "merge")
#: Where its card is: delivered (issue closed by the merge), open in Done, in progress, in the
#: backlog (a person dragged it there), and gone from the tracker.
CARDS = ("closed", "done", "in_progress", "backlog", "removed")
_COLUMN = {"done": "Done", "in_progress": "In progress", "backlog": "Backlog"}
#: Which action ends a job that waits there.
ENDS = {"parked": "skip", "running": "stop", "merge": "discard"}


class _Engine:
    """One job, as the engine answers about it. Records what it was told."""

    def __init__(self, job: str) -> None:
        self.job = job
        self.told: list[tuple[str, tuple]] = []

    def get_workflow_handle(self, _wf_id):
        return _Handle(self)

    @property
    def ended(self) -> bool:
        return any(what == "terminate" or (what == "act_on_impediment" and args[0] == "skip")
                   or (what == "human_merge_gate" and args[0] == "discard")
                   for what, args in self.told)


class _Handle:
    def __init__(self, engine: _Engine) -> None:
        self.engine = engine

    async def query(self, asked):
        name = getattr(asked, "__name__", asked)
        if name == "awaiting_action" and self.engine.job == "parked":
            return {"kind": "impediment", "state": "on_hold", "note": "review-repair 2 broke a gate"}
        if name == "awaiting_merge" and self.engine.job == "merge":
            return {"pr_url": PR, "auto": False, "gate_live": True, "adjusts_left": 2}
        return None

    async def describe(self):
        return SimpleNamespace(status=tv.WorkflowExecutionStatus.RUNNING, raw_description=None)

    async def signal(self, sig, args=()):
        self.engine.told.append((getattr(sig, "__name__", str(sig)), tuple(args)))

    async def terminate(self, reason=""):
        self.engine.told.append(("terminate", (reason,)))


class _Tracker:
    def __init__(self, card: str) -> None:
        self.card = card
        self.moved: list[tuple[str, object]] = []

    def get_ticket(self, ref):
        if self.card == "removed":
            raise KeyError(ref)
        closed = self.card == "closed"
        return SimpleNamespace(state="closed" if closed else "open",
                               state_reason="completed" if closed else "",
                               title="the card", raw="", id=ref, labels=[])

    def set_state(self, ref, state, reason=None, **_kw):
        self.moved.append((ref, state))

    def comment(self, ref, body):
        pass

    def close(self, ref, *a, **k):
        self.moved.append((ref, "closed"))


class _Board:
    def __init__(self, card: str) -> None:
        self.card = card

    def columns(self):
        return {"87": _COLUMN[self.card]} if self.card in _COLUMN else {}

    def set_column(self, *a, **k):
        pass


def _world(monkeypatch, job: str, card: str) -> tuple[_Engine, _Tracker]:
    engine, tracker = _Engine(job), _Tracker(card)
    proj = SimpleNamespace(name="p", language="en")

    async def connected():
        return engine, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (proj, None))
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (proj, tracker, _Board(card), None))
    return engine, tracker


def _do(verb: str):
    row = {"skip": catalog._skip, "stop": catalog._stop, "discard": catalog._discard,
           "resume": catalog._resume}[verb]
    return asyncio.run(row(project="p", issue="87", by=BY))


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("job", JOBS)
def test_the_action_for_where_the_job_waits_ends_it(monkeypatch, job, card):
    engine, tracker = _world(monkeypatch, job, card)
    out = _do(ENDS[job])
    assert out.ok, f"{ENDS[job]} on a {job} job whose card is {card}: {out.message}"
    assert engine.ended, f"{ENDS[job]} answered ok and the engine was not told to end the job"
    if card in ("closed", "done", "removed"):
        assert tracker.moved == [], f"a {card} card was moved by {ENDS[job]}: {tracker.moved}"
    if card == "done":
        assert "delivered, and was left there" in out.message, out.message


#: The actions a refusal may send a person to, and that this test can try.
_TRIED = ("skip", "stop", "discard", "resume")


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("job", JOBS)
@pytest.mark.parametrize("verb", ("skip", "stop", "discard"))
def test_no_refusal_names_an_action_that_refuses_in_turn(monkeypatch, job, card, verb):
    _world(monkeypatch, job, card)
    out = _do(verb)
    if out.ok:
        return
    named = [v for v in re.findall(r"`(\w+)`", out.message) if v in _TRIED and v != verb]
    for other in named:
        _world(monkeypatch, job, card)
        then = _do(other)
        assert then.ok, (f"{verb} on a {job} job whose card is {card} refused naming `{other}`, "
                         f"which refuses too:\n  {out.message}\n  {then.message}")


def test_skip_on_a_running_job_names_stop(monkeypatch):
    """A job that runs is not parked, and the refusal says which action ends it instead."""
    _world(monkeypatch, "running", "done")
    out = _do("skip")
    assert not out.ok and "`stop`" in out.message, out.message
