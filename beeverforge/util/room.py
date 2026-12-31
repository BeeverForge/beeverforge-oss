"""How much of a person's words a prompt has room for, under its one budget (ADR-0056, BOSS-118).

A comment used to be cut at a ceiling of its own (3,000, 1,500, 400 characters), chosen when the
reader was written and never measured, while the prompt it went into was far from the one budget
the design gives it (`orchestrator/context.py::prompt_budget`, 160,000 bytes by default). The words
now take what the rest of the prompt leaves of that budget, and are cut — with the mark each reader
already has — only when it is reached.

A READ OF THE BUDGET THAT FAILS IS NOT THE COMMENT'S FAILURE. `room_left` answers `None` and logs
the cause, and the reader keeps the ceiling it had: the comment is handed as before, and the next
look at it (a retry, or a later comment) reads the budget again. Nothing here writes anything, so
a try repeated is the same try.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

#: The log line of a budget that could not be read, so an operator can find it.
UNREAD = "BEEVERFORGE_ROOM_UNREAD"


def size(text: str) -> int:
    """BYTES, the unit the prompt budget is counted in (`adapters/agent/base.py::_size`)."""
    return len(text.encode("utf-8"))


def room_left(fixed: int, *, what: str, shares: int = 1) -> int | None:
    """The bytes each of `shares` readers of `what` may take of the prompt budget once `fixed`
    bytes of the prompt are spoken for: never below zero. `None` — the reader keeps its own
    ceiling — when no budget bounds the pass (`BEEVERFORGE_PROMPT_BUDGET=off`) or the budget could
    not be read, which is logged with its cause."""
    try:
        from beeverforge.orchestrator.context import prompt_budget

        budget = prompt_budget()
    except Exception as exc:  # noqa: BLE001 — logged with its cause; the reader's own ceiling stands
        log.warning("%s — the prompt budget could not be read for %s (%s); its ceiling of before "
                    "stands", UNREAD, what, str(exc)[:200])
        return None
    if budget is None:
        return None
    return max(budget - max(fixed, 0), 0) // max(shares, 1)


def chars_within(text: str, room: int) -> int:
    """How many leading characters of `text` fit in `room` bytes: all of them when it fits."""
    if size(text) <= room:
        return len(text)
    return len(text.encode("utf-8")[:max(room, 0)].decode("utf-8", errors="ignore"))
