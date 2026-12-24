# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.runtime.temporal import view as tv

BY = Actor(id="rob", display="Rob", via="panel", admin=True)


PR = "https://github.com/acme/app/pull/12"


_COLUMN = {"done": "Done", "in_progress": "In progress", "backlog": "Backlog", "todo": "TO-DO"}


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
