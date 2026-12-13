"""The plan the role lays out in a conversation, kept as a durable object (#485).

THE PLAN LIVED ONLY AS PROSE. Asked to plan an increment, the role listed seven requirements to
write; after the first was written, agreed and broken down, it was told to "go on to the next
requirement" and answered that requirement 1 was the only one on record — "Plan complete". Each
turn's prompt is rebuilt from what the engine hands the role, and nothing it handed was the
role's own plan: "the next requirement" could only be read off the corpus. This module is that
plan: per conversation, its items in order, each with its state —

    to write  →  written (as REQ-n)  →  agreed  →  broken down

— which only ever moves forward, and only from a write that happened (the confirm executors),
never from the role's prose (ADR-0021).

NOT A CASE. A case (`case.py`) is one intake and expires after a day; a plan spans many intakes
and requirements, and must not expire with any of them.

ONE FILE, READ FROM DISK EVERY TIME. `plans.json` in the project's memory directory, re-read and
replaced whole under its own lock (ADR-0051): the worker and the panel both write it, and there is
no copy in this process to go stale or to reset between tests. Every failure to read or write is
logged and costs the reply nothing.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field

log = logging.getLogger("beeverforge.product.plans")

TO_WRITE = "to_write"
WRITTEN = "written"
AGREED = "agreed"
BROKEN_DOWN = "broken_down"
#: The states in the only order they move in: an item is never moved back.
STATES = (TO_WRITE, WRITTEN, AGREED, BROKEN_DOWN)

PLANS_FILE = "plans.json"
#: How long a write waits for another process's write of the same file — milliseconds of work,
#: so ten seconds means something is stuck (`case._STORE_WAIT_SECONDS`).
_STORE_WAIT_SECONDS = 10.0
#: The bounds of one plan: a title is a requirement's name, and a plan is an increment's.
_TITLE_MAX = 200
_ITEMS_MAX = 30
#: How many plans one project keeps — the oldest updated goes first.
_PLANS_MAX = 200
#: How many items the prompt block lists in full before it names the rest by count (ADR-0056).
_BLOCK_ITEMS = 20
#: A leading "1.", "2)", "-" or "*" the role numbered its items with.
_NUMBERING = re.compile(r"^\s*(?:\d{1,3}\s*[.)\-:]\s*|[-*•]\s*)")


class PlanItem(BaseModel):
    """One requirement the plan says to write.

    `id` is the item's identity, `position` only where it stands now: a restated plan renumbers
    its items, and an item keeps its id through every restatement that keeps its title. A staged
    draft names the item it writes by its id (`engine._plan_link`), so an item the role inserts
    ahead of it before the yes arrives never takes the write (#485)."""

    id: int = 0
    position: int
    title: str
    state: str = TO_WRITE
    requirement: int | None = None


class Plan(BaseModel):
    """The requirements the role said it would write in one conversation, in order."""

    conversation: str
    laid_out_by: str = ""
    laid_out_ts: float = 0.0
    updated_ts: float = 0.0
    #: The id the next new item gets — only ever counts up, so an id an item dropped from the plan
    #: held is never given to another one.
    next_id: int = 1
    items: list[PlanItem] = Field(default_factory=list)


def _name(project) -> str:
    return str(getattr(project, "name", "") or "")


def _path(project) -> Path | None:
    try:
        from beeverforge.paths import project_memory_dir
        return project_memory_dir(project) / PLANS_FILE
    except Exception:  # a project shape with no home on disk records no plan
        log.info("no memory directory for %s — its plans are not recorded", _name(project),
                 exc_info=True)
        return None


def _read(path: Path) -> list[Plan]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [Plan.model_validate(one) for one in raw.get("plans", [])]
    except (OSError, ValueError) as exc:
        log.info("could not read the plans at %s (%s)", path, exc)
        return []


def _all(project) -> list[Plan]:
    path = _path(project)
    return [] if path is None else _read(path)


def _change(project, change: Callable[[list[Plan]], bool]) -> None:
    """`change` applied to the plans on disk NOW, under the file's own lock, and the whole file
    replaced when it says it changed something. Never raises: a plan is bookkeeping about the
    conversation, never the reply."""
    from beeverforge.util.filelock import Waited, lock_beside, replace_atomically

    path = _path(project)
    if path is None:
        return
    try:
        with lock_beside(path).held(timeout=_STORE_WAIT_SECONDS):
            plans = _read(path)
            if not change(plans):
                return
            plans.sort(key=lambda p: -p.updated_ts)
            replace_atomically(path, json.dumps(
                {"plans": [p.model_dump() for p in plans[:_PLANS_MAX]]}, ensure_ascii=False))
        # A WRITE OF THE RUNNING TURN'S (#1016): the plans are the only record of the plans
        from beeverforge.product import stop

        stop.wrote()
    except Waited as exc:
        log.warning("could not save the plans of %s — another process held the store past %ss "
                    "(%s)", _name(project), _STORE_WAIT_SECONDS, exc)
    except OSError as exc:
        log.info("could not save the plans of %s (%s)", _name(project), exc)


def clean_title(title: str) -> str:
    """An item's title as the plan keeps it: its numbering cut, its spacing folded, bounded."""
    return " ".join(_NUMBERING.sub("", str(title or "")).split())[:_TITLE_MAX]


def _same(title: str) -> str:
    return " ".join(str(title or "").casefold().split())


def _find(plans: list[Plan], conversation: str) -> Plan | None:
    return next((p for p in plans if p.conversation == conversation), None)


def _restated(was: PlanItem | None, position: int, title: str, fresh: list[int]) -> PlanItem:
    """Item `position` of a plan laid out again: what it `was` — its id, state and requirement —
    when the old plan had its title, else a new item with the next id `fresh` holds."""
    if was is None:
        fresh[0] += 1
        return PlanItem(id=fresh[0] - 1, position=position, title=title)
    return PlanItem(id=was.id, position=position, title=title, state=was.state,
                    requirement=was.requirement)


def record(project, conversation: str, titles: list[str], *, by: str = "",
           now: float | None = None) -> None:
    """The plan the role laid out in `conversation`, recorded — or the one it replaces, changed.

    A RESTATED PLAN KEEPS WHAT HAPPENED. Every new item whose title matches an old one, case and
    spacing aside, keeps its id, its state and its requirement; a new title gets a new id. A plan
    identical to the recorded one changes nothing, so a role that restates its plan never resets
    it."""
    now = time.time() if now is None else now
    cleaned = [t for t in (clean_title(t) for t in titles or []) if t][:_ITEMS_MAX]
    if not cleaned or not conversation:
        return

    def lay_out(plans: list[Plan]) -> bool:
        old = _find(plans, conversation)
        kept = {_same(i.title): i for i in (old.items if old else [])}
        fresh = [old.next_id if old else 1]
        items = [_restated(kept.pop(_same(title), None), n, title, fresh)
                 for n, title in enumerate(cleaned, start=1)]
        if old is not None and old.items == items:
            return False
        if old is not None:
            plans.remove(old)
        plans.append(Plan(conversation=conversation,
                          laid_out_by=old.laid_out_by if old else str(by or ""),
                          laid_out_ts=old.laid_out_ts if old else now,
                          updated_ts=now, next_id=fresh[0], items=items))
        return True

    _change(project, lay_out)


def current(project, conversation: str) -> Plan | None:
    """The plan recorded for `conversation`, read from disk, or None."""
    return _find(_all(project), str(conversation or "")) if conversation else None


def _forward(item: PlanItem, state: str, number: int | None = None) -> bool:
    """`item` moved forward to `state`; False, and left as it is, for a state that is not ahead."""
    if state not in STATES or STATES.index(state) <= STATES.index(item.state):
        return False
    item.state = state
    if number is not None:
        item.requirement = number
    return True


def mark_written(project, conversation: str, item_id: int, number: int, *,
                 now: float | None = None) -> None:
    """The item of the conversation's plan whose id is `item_id`, written as REQ-`number` — and
    nothing marked, logged, when the plan was restated without it since the draft was staged."""
    now = time.time() if now is None else now

    def written(plans: list[Plan]) -> bool:
        plan = _find(plans, conversation)
        item = next((i for i in (plan.items if plan else []) if i.id == item_id), None)
        if plan is None or item is None:
            log.info("BEEVERFORGE_PRODUCT_PLAN_ITEM_GONE project=%s item=%s requirement=%s — the "
                     "plan no longer has the item this draft wrote; nothing is marked",
                     _name(project), item_id, number)
            return False
        if not _forward(item, WRITTEN, int(number)):
            return False
        plan.updated_ts = now
        return True

    _change(project, written)


def advance_requirement(project, number: int, state: str, *, now: float | None = None) -> None:
    """Every plan item of the project written as REQ-`number`, moved forward to `state`."""
    now = time.time() if now is None else now

    def advanced(plans: list[Plan]) -> bool:
        moved = False
        for plan in plans:
            for item in plan.items:
                if item.requirement == int(number) and _forward(item, state):
                    plan.updated_ts = now
                    moved = True
        return moved

    _change(project, advanced)


def forget_project(project) -> int:
    """Every plan of `project` forgotten, and how many went (#485, `beeverforge project forget`).
    RAISES when the store cannot be locked or deleted: "0 plans" from a file nobody could delete
    reads exactly like a project with none, and its requirement titles came from the
    conversations a deletion request is about.

    Nothing in any process holds a copy — every read goes to disk — so deleting the file is the
    whole of forgetting it."""
    from beeverforge.util.filelock import lock_beside

    path = _path(project)
    if path is None or not path.is_file():
        return 0
    with lock_beside(path).held(timeout=_STORE_WAIT_SECONDS):
        gone = len(_read(path))
        path.unlink(missing_ok=True)
    log.warning("BEEVERFORGE_PRODUCT_PLANS_FORGOTTEN project=%s plans=%d", _name(project), gone)
    return gone


def forget_conversation(project, conversation: str) -> int:
    """The plan of `conversation` forgotten, and how many went — 0 or 1 (#485). Its titles came
    from that conversation, so deleting the conversation deletes them (`sessions.delete`). RAISES
    when the store cannot be locked or replaced, as `forget_project` does: a deletion that did not
    run is never reported as done."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    path = _path(project)
    if path is None or not path.is_file() or not conversation:
        return 0
    with lock_beside(path).held(timeout=_STORE_WAIT_SECONDS):
        plans = _read(path)
        kept = [p for p in plans if p.conversation != conversation]
        if len(kept) == len(plans):
            return 0
        replace_atomically(path, json.dumps({"plans": [p.model_dump() for p in kept]},
                                            ensure_ascii=False))
    log.warning("BEEVERFORGE_PRODUCT_PLAN_FORGOTTEN project=%s", _name(project))
    return len(plans) - len(kept)


def move_conversation(project, old: str, new: str) -> int:
    """The plan of conversation `old` now belongs to `new` — how many moved, 0 or 1. A private
    conversation shared with the project takes its plan with it (#1023). RAISES like
    `forget_conversation`: a move that did not run is never reported as done."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    path = _path(project)
    if path is None or not path.is_file() or not old or not new:
        return 0
    with lock_beside(path).held(timeout=_STORE_WAIT_SECONDS):
        plans = _read(path)
        moved = 0
        for one in plans:
            if one.conversation == old:
                one.conversation = new
                moved += 1
        if moved:
            replace_atomically(path, json.dumps({"plans": [p.model_dump() for p in plans]},
                                                ensure_ascii=False))
    return moved


def next_unwritten(plan: Plan | None) -> PlanItem | None:
    """The first item, in plan order, still to write — None when every one is written."""
    return next((i for i in (plan.items if plan else []) if i.state == TO_WRITE), None)


def remaining(plan: Plan | None) -> int:
    """How many items of `plan` are still to write."""
    return sum(1 for i in (plan.items if plan else []) if i.state == TO_WRITE)


def to_write_at(plan: Plan | None, position: int | None) -> PlanItem | None:
    """Item `position` of `plan` while it is still to write — None for any other."""
    return next((i for i in (plan.items if plan else [])
                 if i.position == position and i.state == TO_WRITE), None)


def _state_said(item: PlanItem) -> str:
    if item.state == TO_WRITE:
        return "to write"
    written = f"written as REQ-{item.requirement:04d}" if item.requirement else "written"
    return {WRITTEN: written, AGREED: f"{written}, agreed",
            BROKEN_DOWN: f"{written}, agreed and broken down"}.get(item.state, item.state)


def block(plan: Plan | None) -> str:
    """The prompt block: the plan the role laid out in this conversation, its items' states, what
    "the next requirement" means, and how many items are still to write — "" for no plan."""
    if plan is None or not plan.items:
        return ""
    total, left = len(plan.items), remaining(plan)
    lines = ["## The plan you laid out in this conversation (recorded)",
             "The requirements you said you would write here, in order, with what became of each:"]
    lines += [f"{i.position}. {i.title} — {_state_said(i)}" for i in plan.items[:_BLOCK_ITEMS]]
    if total > _BLOCK_ITEMS:
        lines.append(f"(items {_BLOCK_ITEMS + 1} to {total} are not listed here)")
    following = next_unwritten(plan)
    if following is None:
        lines += ["", f"Every item of this plan is written ({total} of {total}): the plan is "
                      "fully written."]
        return "\n".join(lines)
    lines += ["",
              f"{left} of {total} items still to write.",
              f"\"The next requirement\" means item {following.position}: {following.title} — "
              "the next item of this plan still to write, NOT the next requirement already on "
              "record. When asked for it, draft it: end your reply with [[PEDIDO]] and "
              f"[[ITEM_DO_PLANO: {following.position}]].",
              "The plan is NOT complete: never say the plan is complete, finished or done while "
              "any item is still to write."]
    return "\n".join(lines)


__all__ = [
    "AGREED",
    "BROKEN_DOWN",
    "PLANS_FILE",
    "STATES",
    "TO_WRITE",
    "WRITTEN",
    "Plan",
    "PlanItem",
    "advance_requirement",
    "block",
    "clean_title",
    "current",
    "forget_conversation",
    "forget_project",
    "mark_written",
    "next_unwritten",
    "record",
    "remaining",
    "to_write_at",
]
