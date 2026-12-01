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
from beeverforge.contracts import JobState
from beeverforge.runtime.temporal import view as tv

BY = Actor(id="rob", display="Rob", via="panel", admin=True)
PR = "https://github.com/acme/app/pull/12"

#: Where the job waits: parked on a person, running with nothing to answer, at its merge gate.
JOBS = ("parked", "question", "running", "merge")
#: Where its card is: delivered (issue closed by the merge), open in Done, in progress, in the
#: backlog or back in TO-DO (a person dragged it there), and gone from the tracker.
CARDS = ("closed", "done", "in_progress", "backlog", "todo", "removed")
_COLUMN = {"done": "Done", "in_progress": "In progress", "backlog": "Backlog", "todo": "TO-DO"}
#: Which action ends a job that waits there.
ENDS = {"parked": "skip", "question": "skip", "running": "stop", "merge": "discard"}
#: A park in the merge watch asking a question of a pull request that went to people, which also
#: hears `adjust` (#746): what `resume` must answer, and what its refusal of a wrong one names.
_QUESTION = {"kind": "impediment", "state": "blocked", "note": "'required review' needs a person",
             "decision": {"question": "what now?", "options": [{"key": "resume"}, {"key": "skip"}]},
             "hears_adjust": True, "pr_url": PR, "adjust_passes": 2, "adjusts_left": 1}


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
        if name == "awaiting_action" and self.engine.job == "question":
            return dict(_QUESTION)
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
    def __init__(self, card: str, tracker: _Tracker) -> None:
        self.card, self.tracker = card, tracker

    def columns(self):
        return {"87": _COLUMN[self.card]} if self.card in _COLUMN else {}

    def add_item(self, **_k):
        pass

    def set_column(self, *, issue, name="", **_k):
        self.tracker.moved.append((issue, name))
        return True

    def set_status(self, *, issue, state, **_k):
        self.tracker.moved.append((issue, state))
        return True


def _world(monkeypatch, job: str, card: str) -> tuple[_Engine, _Tracker]:
    _WORLD.update(job=job)
    engine, tracker = _Engine(job), _Tracker(card)
    proj = SimpleNamespace(name="p", language="en")

    async def connected():
        return engine, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (proj, None))
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (proj, tracker, _Board(card, tracker), None))
    return engine, tracker


def _do(verb: str, *, choice: str = "resume"):
    """`verb` as a person sends it. `resume` answers the park's question when it asks one — with
    `choice`, the first option unless a test says otherwise — and `adjust` carries their words."""
    kw = {"skip": {}, "stop": {}, "discard": {}, "merge": {}, "resume": {"choice": choice},
          "adjust": {"instruction": "put the button on the right"}}[verb]
    row = {"skip": catalog._skip, "stop": catalog._stop, "discard": catalog._discard,
           "resume": catalog._resume, "merge": catalog._merge, "adjust": catalog._adjust}[verb]
    if verb == "resume" and not _the_question_is_asked():
        kw = {}
    return asyncio.run(row(project="p", issue="87", by=BY, **kw))


def _the_question_is_asked() -> bool:
    return _WORLD.get("job") == "question"


_WORLD: dict[str, str] = {}


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("job", JOBS)
def test_the_action_for_where_the_job_waits_ends_it(monkeypatch, job, card):
    engine, tracker = _world(monkeypatch, job, card)
    journalled: list[str] = []
    monkeypatch.setattr(catalog, "_journal_the_stop",
                        lambda project, issue, **_k: journalled.append(issue))
    out = _do(ENDS[job])
    assert out.ok, f"{ENDS[job]} on a {job} job whose card is {card}: {out.message}"
    assert engine.ended, f"{ENDS[job]} answered ok and the engine was not told to end the job"
    if card in ("closed", "done", "removed"):
        assert tracker.moved == [], f"a {card} card was moved by {ENDS[job]}: {tracker.moved}"
    if card == "done":
        assert "delivered, and was left there" in out.message, out.message
    if job == "running":
        # A TERMINATED WORKFLOW NEVER WRITES ITS OWN ENDING (#413): the stop writes it, on every way
        assert journalled == ["87"], f"a stopped job's journal does not say so: {journalled}"
    if job == "merge" and card in ("closed", "done"):
        # ITS PULL REQUEST MAY BE THE ONE THAT MERGED (review of #834): no close is claimed
        assert "closed without merging" not in out.message, out.message
    if card == "todo":
        # LEFT IN TO-DO, the poller would pick it up again as a new job (review of #834): the door
        # moves it, to the backlog its row says, as for a card under the job
        assert ("87", JobState.SKIPPED) in tracker.moved, (
            f"{ENDS[job]} left a card in TO-DO, where it is picked up again: {tracker.moved}")
        assert "left there" not in out.message, out.message


#: The actions a refusal may send a person to, and that this test can try — the gate's own verbs
#: included (review of #834).
_TRIED = ("skip", "stop", "discard", "resume", "merge", "adjust")


def _named(out, verb: str) -> list[str]:
    return [v for v in dict.fromkeys(re.findall(r"`(\w+)`", out.message))
            if v in _TRIED and v != verb]


def _walk(monkeypatch, job: str, card: str, verb: str, out, seen: tuple[str, ...]) -> None:
    """Every action a refusal names succeeds — followed through every refusal on the way, however
    deep, so a chain that only ends in a refusal, or comes back on itself, fails by name."""
    for other in _named(out, verb):
        assert other not in seen, f"refusals send a person round in a circle: {seen + (other,)}"
        _world(monkeypatch, job, card)
        then = _do(other)
        assert then.ok, (f"on a {job} job whose card is {card}, {' → '.join(seen)} refused naming "
                         f"`{other}`, which refuses too:\n  {out.message}\n  {then.message}")
        _walk(monkeypatch, job, card, other, then, seen + (other,))


@pytest.mark.parametrize("card", CARDS)
@pytest.mark.parametrize("job", JOBS)
@pytest.mark.parametrize("verb", ("skip", "stop", "discard", "merge", "adjust", "resume"))
def test_no_refusal_names_an_action_that_refuses_in_turn(monkeypatch, job, card, verb):
    _world(monkeypatch, job, card)
    out = _do(verb)
    if not out.ok:
        _walk(monkeypatch, job, card, verb, out, (verb,))


@pytest.mark.parametrize("card", CARDS)
def test_a_wrong_answer_to_a_parks_question_names_what_works(monkeypatch, card):
    """`view.NotThisParksAnswer` (#746): the park IS waiting, on a question this choice does not
    answer — and every action its refusal names works."""
    _world(monkeypatch, "question", card)
    out = _do("resume", choice="ship-it")
    assert not out.ok and "is not one of this park's options" in out.message, out.message
    assert _named(out, "resume"), f"the refusal names no action that works: {out.message}"
    _walk(monkeypatch, "question", card, "resume", out, ("resume",))


def test_skip_on_a_running_job_names_stop(monkeypatch):
    """A job that runs is not parked, and the refusal says which action ends it instead."""
    _world(monkeypatch, "running", "done")
    out = _do("skip")
    assert not out.ok and "`stop`" in out.message, out.message


def test_only_the_places_766_is_about_end_a_job_without_the_door():
    """Delivered, closed, off the tracker, the backlog, TO-DO (moved out of the queue after) — and
    nowhere else (review of #834): a card the table refuses in any other place is refused as it
    was, with the door's own sentence, rather than left there under a job that ended."""
    from beeverforge.lifecycle import CardEvent, State
    from beeverforge.lifecycle.ports import Seen

    for place in (State.DELIVERED, State.BACKLOG, State.TODO):
        assert catalog._the_door_does_not_take(Seen(state=place), CardEvent.SKIPPED), place
    assert catalog._the_door_does_not_take(Seen(state=State.CLOSED, open=False), CardEvent.SKIPPED)
    for held in (State.MERGED, State.STAGED):
        assert not catalog._the_door_does_not_take(Seen(state=held), CardEvent.STOPPED), held
        assert not catalog._the_door_does_not_take(Seen(state=held), CardEvent.SKIPPED), held
