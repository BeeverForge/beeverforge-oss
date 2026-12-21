"""A card waits for a lane, behind another card for an overlap or because every lane is busy, and
the wait ends — written on the card's record (`held_behind` and `hold_lifted`, #1323, #1304).

The queue holds a card whose predicted paths or areas meet another card's (`runtime/overlap.py`),
and leaves a card waiting when every place in the lane is taken (`runtime/lanes.py`). The board says
the wait in the lane's own sentence; THE RECORD says it for whoever reads the card's story later:
its cause (`overlap` or `lane_full`), the card it waited behind and, for an overlap, the paths that
held it, once when the wait began and once when it ended — never once per scan, so a card that
waits for an hour leaves two rows and not sixty. A serial path's wait is written here too, with the
path as its one path.

Through the card's door (`transition`), so each row is kept like every other. NEVER RAISES, AND
NEVER CHANGES WHAT THE QUEUE DECIDED: a row the door could not write is said in the log by name, and
the hold stands.
"""

from __future__ import annotations

import logging

log = logging.getLogger("beeverforge.lifecycle.serial_hold")

BY = "the factory"
#: What the lift is recorded with: the card is held no more, and why that is true.
LIFTED_WHY = "the card it waited behind no longer holds the path with it"


def _latest(project, card: str, tracker):
    """The newest `held_behind` or `hold_lifted` row of `card`, None when it has neither. RAISES
    when the record cannot be read: an unread history is not an empty one."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.lifecycle import record
    from beeverforge.lifecycle.ports import Ports
    from beeverforge.lifecycle.table import CardEvent

    ports = Ports(project, tracker=tracker, board=None, columns={})
    history = record.read(ports.sink(), ports.name, canonical_ref(card))
    ours = {CardEvent.HELD_BEHIND.value, CardEvent.HOLD_LIFTED.value}
    return next((r for r in reversed(history.rows) if r.event in ours), None)


def _write(project, card: str, event, *, why: str, facts: dict, tracker) -> bool:
    from beeverforge.lifecycle.card import transition

    moved = transition(project, str(card), event, by=BY, why=why, facts={**facts, "note": ""},
                       tracker=tracker, board=None, columns={}, publish=False)
    if moved.refused:
        log.warning("BEEVERFORGE_SERIAL_HOLD_UNRECORDED project=%s card=%s event=%s — %s",
                    getattr(project, "name", "?"), card, event.value, moved.refused[:160])
        return False
    return moved.recorded


#: The causes a wait's record names: an overlap of predicted paths or areas, or a full lane.
OVERLAP = "overlap"
LANE_FULL = "lane_full"

#: The facts that say which wait it is. `detail` is not among them for a read that failed: what a
#: forge answered changes from one scan to the next (a timeout, then a 502) while the wait is one.
_THE_WAIT = ("behind", "cause", "area", "path", "reason", "unread", "lane_idle")


def _facts(hold, paths=(), prediction: dict | None = None, *, lane_idle: bool = True,
           cause: str = OVERLAP) -> dict:
    from beeverforge.areas import UNKNOWN
    from beeverforge.runtime.overlap import SERIAL, SERIAL_KINDS, UNREAD

    area = str(getattr(hold, "area", "") or "")
    detail = str(getattr(hold, "detail", "") or "")
    if area == SERIAL:
        path = detail
    elif area in SERIAL_KINDS or area in (UNKNOWN, UNREAD):
        path = ""
    else:
        path = area
    held = list(dict.fromkeys(str(p) for p in paths if str(p)))
    if not held and path:
        held = [path]
    facts = {"behind": str(hold.behind), "cause": cause, "area": area, "path": path,
             "reason": str(getattr(hold, "cause", "") or ""),
             "unread": str(getattr(hold, "unread", "") or ""),
             "detail": detail, "paths": held, "lane_idle": bool(lane_idle)}
    if prediction:
        facts.update(prediction)
    return facts


def _record_the_wait(project, card: str, facts: dict, *, why: str, tracker) -> bool:
    from beeverforge.lifecycle.table import CardEvent

    try:
        last = _latest(project, card, tracker)
        if (last is not None and last.event == CardEvent.HELD_BEHIND.value
                and all(last.facts.get(k, "") == facts[k] for k in _THE_WAIT)):
            return True
        return _write(project, card, CardEvent.HELD_BEHIND, why=why, facts=facts, tracker=tracker)
    except Exception as exc:
        log.warning("BEEVERFORGE_SERIAL_HOLD_UNRECORDED project=%s card=%s — %s",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return False


def record_held(project, card: str, hold, *, said: str = "", tracker=None, paths=(),
                prediction: dict | None = None, lane_idle: bool = True) -> bool:
    """Record that `card` waits behind `hold.behind` on an overlap, and say whether it is on the
    record. A wait already recorded as the same one is not recorded again. The facts name the
    cause (`overlap`), the card it waits behind and the paths that held it (`behind`, `paths`,
    `path`), the kind of hold (`area`), which read failed or why the list was refused (`reason`),
    the path, the entry or what the failing read answered (`detail`), whether the lane was left
    idle by the wait (`lane_idle`), and the card's prediction when the caller holds it
    (`predicted`)."""
    facts = _facts(hold, paths=paths, prediction=prediction, lane_idle=lane_idle)
    return _record_the_wait(project, card, facts, why=said, tracker=tracker)


def record_lane_full(project, card: str, behind: str, *, said: str = "", tracker=None) -> bool:
    """Record that `card` waits because every lane is busy (`held_behind` with cause
    `lane_full`), once while it waits, behind the first card ahead (`behind`)."""
    facts = {"behind": str(behind), "cause": LANE_FULL, "area": "", "path": "",
             "reason": "", "unread": "", "detail": "", "paths": [], "lane_idle": False}
    return _record_the_wait(project, card, facts, why=said, tracker=tracker)


def record_lifted(project, card: str, *, tracker=None, cause: str | None = None) -> bool:
    """Record that the wait of `card` ended, naming the card and what it waited on — only when
    its latest row is a wait of `cause` (either cause when None), so a card never waited is not
    "let go" and a lift is written once."""
    from beeverforge.lifecycle.table import CardEvent
    from beeverforge.runtime import overlap

    try:
        last = _latest(project, card, tracker)
        if last is None or last.event != CardEvent.HELD_BEHIND.value:
            return False
        actual = str(last.facts.get("cause") or "")
        # before this release a serial wait named its kind (`serial`, `serial_unread`,
        # `serial_refused`); it is an overlap wait now, and its lift is written so it cannot run
        # open
        if actual in overlap.SERIAL_KINDS:
            actual = OVERLAP
        if cause is not None and actual and actual != cause:
            return False
        facts = {k: last.facts.get(k, "") for k in (*_THE_WAIT, "detail", "paths", "predicted",
                                                    "predicted_kind", "predicted_paths")}
        return _write(project, card, CardEvent.HOLD_LIFTED, why=LIFTED_WHY, facts=facts,
                      tracker=tracker)
    except Exception as exc:
        log.warning("BEEVERFORGE_SERIAL_HOLD_UNRECORDED project=%s card=%s — %s",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return False
