"""The plans an earlier version recorded per conversation, in `plans.json` of the project's memory
directory: their titles came from the conversations, so forgetting or moving one reaches them.

Nothing writes a new one. Read from disk every time and replaced whole under its own lock
(ADR-0051).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

log = logging.getLogger("beeverforge.product.plans")

PLANS_FILE = "plans.json"
#: How long a write waits for another process's write of the same file — milliseconds of work,
#: so ten seconds means something is stuck (`case._STORE_WAIT_SECONDS`).
_STORE_WAIT_SECONDS = 10.0


def _name(project) -> str:
    return str(getattr(project, "name", "") or "")


def _path(project) -> Path | None:
    try:
        from beeverforge.paths import project_memory_dir
        return project_memory_dir(project) / PLANS_FILE
    except Exception:  # a project shape with no home on disk has no plans
        log.info("no memory directory for %s — its plans are not read", _name(project),
                 exc_info=True)
        return None


def _read(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [dict(one) for one in raw.get("plans", [])]
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        log.info("could not read the plans at %s (%s)", path, exc)
        return []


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
        kept = [p for p in plans if p.get("conversation") != conversation]
        if len(kept) == len(plans):
            return 0
        replace_atomically(path, json.dumps({"plans": kept}, ensure_ascii=False))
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
            if one.get("conversation") == old:
                one["conversation"] = new
                moved += 1
        if moved:
            replace_atomically(path, json.dumps({"plans": plans}, ensure_ascii=False))
    return moved


__all__ = ["PLANS_FILE", "forget_conversation", "forget_project", "move_conversation"]
