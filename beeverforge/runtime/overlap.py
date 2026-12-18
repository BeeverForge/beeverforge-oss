"""A card waits while a running card touches the same areas (#1163, part b of #1162).

With a lane above one, the queue took the next card in board order even when it would change the
files a card already running is changing, and the two collided at merge. The areas a card is
expected to touch are recorded on it (`areas.py`); here a card whose areas share one with a card
that RUNS — or is parked with its pull request open: its job holds the lane until the merge
(ADR-0007) — is held, and the next card that does not overlap starts in the free place.

THE RULES, each one a decision about a guess:
  - a card with `unknown` areas overlaps EVERYTHING, both ways: it never starts beside another
    card and no card starts beside it;
  - a card whose areas could not be READ (None) is held too, with a sentence that says so: no card
    is started on a guess, and none is parked for it;
  - a card that starts in this scan holds the cards after it that overlap it, as a running one does;
  - a card never goes before a card it `depends_on` that is held: it is dropped with it.

Pure: nothing here reads a board or an engine. The scan hands in the order it already made
(`pickup_priority` applied, so an urgent card that overlaps waits like any other) and the areas.
Only the HOLD is here; its sentence is `lanes.said_overlaps`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from beeverforge.areas import UNKNOWN

__all__ = ["UNREAD", "Hold", "decide", "is_on"]

#: What stands for the area of a card whose areas could not be read.
UNREAD = "unread"


class Hold(NamedTuple):
    """Why a card waits: the card it waits behind and the area they share — an area's name, or
    `unknown` (one of them has none) or `unread` (one of them could not be read). For `unread`,
    `unread` names WHICH card could not be read — the one ahead, or the waiting card itself — so
    its sentence says which; "" otherwise."""
    behind: str
    area: str
    unread: str = ""


def is_on(project, lane: int) -> bool:
    """Whether `project` holds a card for an overlap: when its lane is more than one — with one
    lane a card never starts beside another, so there is nothing to hold — and its `hold_overlap`
    does not say no (unset is on)."""
    return int(lane) > 1 and getattr(project, "hold_overlap", None) is not False


def _shared(mine: Sequence[str] | None, theirs: Sequence[str] | None) -> str:
    """The area two cards share, "" when they share none."""
    if mine is None or theirs is None:
        return UNREAD
    if UNKNOWN in mine or UNKNOWN in theirs or not mine or not theirs:
        return UNKNOWN
    for area in mine:
        if area in theirs:
            return area
    return ""


def _bare(ref: object) -> str:
    return str(ref).strip().lstrip("#")


def decide(order: Sequence[str], running: Sequence[str],
           areas: Mapping[str, Sequence[str] | None], *,
           depends_on: Mapping[str, Sequence[str]] | None = None
           ) -> tuple[list[str], dict[str, Hold]]:
    """`(kept, held)`: of `order`, the cards that start in this scan, in order, and for each card
    held for an overlap the `Hold` that says behind which card and in which area.

    `running` are the cards whose jobs hold a place; `areas` is each card's areas, None for a card
    whose areas could not be read. A card with nothing ahead of it has nothing to overlap, so a
    card that cannot be read is held only when something is ahead of it. A card dropped for what it
    `depends_on` is neither kept nor in `held`: its own wait says why.

    EVERY RUNNING CARD IS AHEAD OF EVERY CARD IN `order`, wherever it sits in the queue. A card
    whose job runs can still be in the column — it stays there until its job moves it, and a person
    can drag a parked card back — and it can sit BEHIND a card that overlaps it. Taken as a
    candidate, it was checked only against the cards before it, so the earlier card started beside
    it in the same area and the running card was "held" behind it (review of #1163, F1). A
    running card in `order` is skipped: it is neither kept nor held, and the lane's cut leaves it
    out too."""
    ahead = [str(r) for r in running if r not in (None, "")]
    runs = {_bare(r) for r in ahead}
    waits_on = {_bare(k): {_bare(d) for d in v} for k, v in (depends_on or {}).items()}
    kept: list[str] = []
    held: dict[str, Hold] = {}
    dropped: set[str] = set()
    for ref in order:
        if _bare(ref) in runs:
            continue
        if waits_on.get(_bare(ref), set()) & ({_bare(h) for h in held} | dropped):
            dropped.add(_bare(ref))
            continue
        hold = None
        for other in ahead:
            area = _shared(areas.get(ref), areas.get(other))
            if area:
                hold = Hold(behind=other, area=area,
                            unread="" if area != UNREAD else
                            str(ref) if areas.get(ref) is None else other)
                break
        if hold is None:
            kept.append(ref)
            ahead.append(ref)
        else:
            held[ref] = hold
    return kept, held
