"""A card waits while a running card touches the same areas (#1163, part b of #1162).

With a lane above one, the queue took the next card in board order even when it would change the
files a card already running is changing, and the two collided at merge. The areas a card is
expected to touch are recorded on it (`areas.py`); here a card whose areas share one with a card
that holds a place in the lane is held, and the next card that does not overlap starts in the free
place. A card that waits for a person holds no place (ADR-0065) and holds no other for its areas:
two changes of the same lines are met when the second one merges, by the rebase.

THE RULES, each one a decision about a guess:
  - a card with `unknown` areas overlaps EVERYTHING, both ways: it never starts beside another
    card and no card starts beside it;
  - a card whose areas could not be READ (None) is held too, with a sentence that says so: no card
    is started on a guess, and none is parked for it;
  - a card that starts in this scan holds the cards after it that overlap it, as a running one does;
  - a card never goes before a card it `depends_on` that is held: it is dropped with it;
  - two cards whose changes are in two REPOSITORIES of the product share nothing, whatever their
    areas are called and however little is known of them (#1288): no file is in both;
    never run together, whatever their areas. It is checked BEFORE the areas, so the sentence
    names the path. A card whose serial reading failed (None) holds a card that touches a serial
    path, with the cause; a serial list the manifest refused holds every card with one ahead.

Pure: nothing here reads a board or an engine. The scan hands in the order it already made
(`pickup_priority` applied, so an urgent card that overlaps waits like any other) and the areas.
Only the HOLD is here; its sentence is `lanes.said_overlaps`.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import NamedTuple

from beeverforge.areas import UNKNOWN, Prediction

__all__ = ["SERIAL", "SERIAL_KINDS", "SERIAL_REFUSED", "SERIAL_UNREAD", "UNREAD", "UNREAD_CAUSES",
           "Hold", "decide", "is_on"]

#: What stands for the area of a card whose areas could not be read.
UNREAD = "unread"
#: What stands for the area of a hold that is a serial path (#1323): `Hold.detail` is the glob.
SERIAL = "serial"
#: …of a hold because what a card touches could not be read: `cause` says which read (one of
#: `UNREAD_CAUSES`), `unread` the card, `detail` what the failing read answered (for the record).
SERIAL_UNREAD = "serial_unread"
#: …of a hold because the manifest's serial paths are refused: `cause` is a cause of
#: `areas.SERIAL_REFUSED`, `detail` the entry refused.
SERIAL_REFUSED = "serial_refused"
#: Which read failed, for a `SERIAL_UNREAD` hold: the card on the board, the forge's answer about
#: the card's pull request, or the files of that pull request ("" when not known).
UNREAD_CAUSES = ("card", "forge", "files")
#: The holds that are the serial paths', not the areas'.
SERIAL_KINDS = (SERIAL, SERIAL_UNREAD, SERIAL_REFUSED)


class Hold(NamedTuple):
    """Why a card waits: the card it waits behind and the area or path they share — an area's name,
    a repository path (`path=True`, #1304), or `unknown` (one of them has none) or `unread` (one of
    them could not be read). `unread` names WHICH card's read failed — the one ahead, or the
    waiting card itself — for an `unread` hold and for an `unknown` one with a `cause` (its
    prediction could not be read), so its sentence says which; "" otherwise. For a serial hold
    (`SERIAL_KINDS`, #1323) `area` is the kind; `detail` is the serial path, what a failing read
    answered, or the entry the manifest's list was refused for; and `cause` is which read failed or
    why the list was refused — a word each reader says in its own language, never a sentence in
    one (review F3). `hot` is the hot paths (#1304 part c) both cards were taken to touch when
    this hold was made, for the board's count behind each; empty when none."""
    behind: str
    area: str
    unread: str = ""
    detail: str = ""
    cause: str = ""
    path: bool = False
    hot: tuple[str, ...] = ()


def is_on(project, lane: int) -> bool:
    """Whether `project` holds a card for an overlap: when its lane is more than one, and its
    `hold_overlap` does not say no (unset is on). The hold compares a new card with the cards that
    hold a place in a lane, and with one lane only one card does. A card may still be built there
    while the pull request of the card before it waits for a person: that one holds no place
    (ADR-0065), and a card that must wait for its merge says so itself (`depends_on`)."""
    return int(lane) > 1 and getattr(project, "hold_overlap", None) is not False


def _as_prediction(value) -> Prediction:
    """A value the hold reads as a prediction: a `Prediction` as it is, `None` as a card whose
    areas could not be read (#1163), else #1163's list of area names — `unknown` or empty is
    unknown."""
    if isinstance(value, Prediction):
        return value
    if value is None:
        return Prediction("unread")
    values = tuple(str(v) for v in value)
    if UNKNOWN in values or not values:
        return Prediction("unknown", values)
    return Prediction("areas", values)


def _is_a_directory(path: str) -> bool:
    return str(path).endswith("/")


_FOLDERS_OF_OWN_FILES = frozenset({"changes", "tests"})


def _a_directory_meets(a: str, b: str) -> bool:
    """Two directory predictions meet when they name the same directory, or one is under the
    other — except the release notes' folder and a bare tests folder, where each card writes files
    of its own: two cards naming only those do not meet (a file named in them still does)."""
    one, other = a.strip("/"), b.strip("/")
    if one == other and one in _FOLDERS_OF_OWN_FILES:
        return False
    return one == other or one.startswith(other + "/") or other.startswith(one + "/")


def _a_path_meets(a: str, b: str) -> bool:
    """Whether two predicted paths meet (#1304): a directory only with another directory (the same
    one, or one under the other), never with a file beneath it; two other paths when equal, or when
    either is a glob and some path falls under both."""
    a, b = str(a), str(b)
    if _is_a_directory(a) or _is_a_directory(b):
        return _is_a_directory(a) and _is_a_directory(b) and _a_directory_meets(a, b)
    if any(ch in a or ch in b for ch in "*?["):
        from beeverforge.orchestrator.validation import globs_overlap

        return globs_overlap(a.rstrip("/"), b.rstrip("/"))
    return a.strip("/") == b.strip("/")


def shared_paths(mine, theirs) -> list[str]:
    """The predicted paths of two cards that meet, for a wait's lifecycle record (#1304): each
    matching path of either side, once, in the order it was predicted. An area is recorded as its
    name; an unknown or unread prediction names no path."""
    one, other = _as_prediction(mine), _as_prediction(theirs)
    if one.kind == "unread" or other.kind == "unread":
        return []
    if one.kind == "unknown" or other.kind == "unknown":
        return []
    if not one.values or not other.values:
        return []
    if ((one.kind == "areas" and UNKNOWN in one.values)
            or (other.kind == "areas" and UNKNOWN in other.values)):
        return []
    if one.kind == "paths" and other.kind == "paths":
        found = [p for p in one.values if any(_a_path_meets(p, q) for q in other.values)]
        found += [q for q in other.values if any(_a_path_meets(p, q) for p in one.values)]
        return list(dict.fromkeys(found))
    if one.kind == "areas" and other.kind == "areas":
        return list(dict.fromkeys(a for a in one.values if a in other.values))
    if one.kind == "areas":
        return list(dict.fromkeys(
            _area_of(p) for p in other.values if _area_of(p) in one.values))
    return list(dict.fromkeys(
        p for p in one.values if _area_of(p) in other.values))


def _shared(mine: Prediction, theirs: Prediction) -> tuple[str, str, str]:
    """`(what two cards share, cause, detail)`, or `("", "", "")` when they share none (#1304).

    An `unknown` prediction (or no prediction) overlaps everything, and a failed read is `unread`
    (the waiting card's own, or the other's) with the cause the sentence names. An area is compared
    with an area, and with a path widened to its area — the path's top-level directory, `area_of`
    with no map; paths are compared by `_a_path_meets`."""
    if mine.kind == "none" or theirs.kind == "none":
        return "", "", ""
    if mine.kind == "unread" or theirs.kind == "unread":
        which = mine if mine.kind == "unread" else theirs
        return UNREAD, which.cause, which.detail
    if mine.kind == "unknown" or theirs.kind == "unknown":
        which = theirs if theirs.cause else mine
        return UNKNOWN, which.cause, which.detail
    if not mine.values or not theirs.values:
        return UNKNOWN, "", ""
    if ((mine.kind == "areas" and UNKNOWN in mine.values)
            or (theirs.kind == "areas" and UNKNOWN in theirs.values)):
        return UNKNOWN, "", ""
    if mine.kind == "areas" and theirs.kind == "areas":
        for area in mine.values:
            if area in theirs.values:
                return area, "", ""
        return "", "", ""
    if mine.kind == "paths" and theirs.kind == "paths":
        for path in mine.values:
            if any(_a_path_meets(path, other) for other in theirs.values):
                return path, "", ""
        return "", "", ""
    if mine.kind == "areas":
        for path in theirs.values:
            area = _area_of(path)
            if area in mine.values:
                return area, "", ""
        return "", "", ""
    for path in mine.values:
        area = _area_of(path)
        if area in theirs.values:
            return area, "", ""
    return "", "", ""


def _area_of(path: str) -> str:
    from beeverforge.areas import area_of

    return area_of(path, None)


def _serial_hold(ref: str, other: str, serials: Mapping[str, Sequence[str] | None],
                 cause: Mapping[str, Sequence[str]]) -> Hold | None:
    """The hold between `ref` and the card `other` ahead of it on a serial path, or None."""
    mine, theirs = serials.get(ref, []), serials.get(other, [])
    if mine is not None and theirs is not None:
        both = next((g for g in mine if g in theirs), "")
        return Hold(behind=other, area=SERIAL, detail=both) if both else None
    if mine is not None and not mine:
        return None            # it touches no serial path: what the other touches cannot meet it
    unread = ref if mine is None else other
    why, answered = (list(cause.get(unread) or ()) + ["", ""])[:2]
    return Hold(behind=other, area=SERIAL_UNREAD, unread=unread, cause=str(why),
                detail=str(answered))


def _bare(ref: object) -> str:
    return str(ref).strip().lstrip("#")


def _apart(repositories: Mapping[str, str] | None, ref: str, other: str) -> bool:
    """Whether the two cards are known to be in two repositories."""
    known = repositories or {}
    mine, theirs = known.get(ref) or "", known.get(other) or ""
    return bool(mine and theirs) and mine.casefold() != theirs.casefold()


def decide(order: Sequence[str], running: Sequence[str],
           areas: Mapping[str, Sequence[str] | None], *,
           depends_on: Mapping[str, Sequence[str]] | None = None,
           repositories: Mapping[str, str] | None = None,
           serials: Mapping[str, Sequence[str] | None] | None = None,
           serial_cause: Mapping[str, Sequence[str]] | None = None,
           serial_refused: Sequence[str] | None = None
           ) -> tuple[list[str], dict[str, Hold]]:
    """`(kept, held)`: of `order`, the cards that start in this scan, in order, and for each card
    held for an overlap the `Hold` that says behind which card and in which area.

    `running` are the cards whose jobs hold a place; `areas` is each card's prediction — a
    `areas.Prediction` (#1304: paths, areas, or unknown/unread), or a list of area names as #1163
    read it, or None for a card whose areas could not be read. A card with nothing ahead of it has
    nothing to overlap, so a card that cannot be read is held only when something is ahead of it. A
    card dropped for what it `depends_on` is neither kept nor in `held`: its own wait says why.
    `repositories` names the repository each card's change is in; a card it does not name is taken
    to be in any of them.

    EVERY RUNNING CARD IS AHEAD OF EVERY CARD IN `order`, wherever it sits in the queue. A card
    whose job runs can still be in the column — it stays there until its job moves it, and a person
    can drag a parked card back — and it can sit BEHIND a card that overlaps it. Taken as a
    candidate, it was checked only against the cards before it, so the earlier card started beside
    it in the same area and the running card was "held" behind it (review of #1163, F1). A
    running card in `order` is skipped: it is neither kept nor held, and the lane's cut leaves it
    out too.

    `serials` is each card's serial paths it touches (None: could not be read) — None for the
    whole argument is a project with no serial paths, and the decision is #1163's exactly;
    `serial_cause` is, for a card whose could not be read, `(which read, what it answered)`;
    `serial_refused` is `[cause, entry]` of a manifest whose serial list was refused."""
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
        # THE SERIAL PATHS FIRST, against every card ahead: the sentence names the path
        for other in ahead:
            if _apart(repositories, ref, other):
                continue
            if serial_refused:
                hold = Hold(behind=other, area=SERIAL_REFUSED, cause=str(serial_refused[0]),
                            detail=str(serial_refused[1]) if len(serial_refused) > 1 else "")
            elif serials is not None:
                hold = _serial_hold(ref, other, serials, serial_cause or {})
            if hold is not None:
                break
        mine = _as_prediction(areas.get(ref))
        for other in ahead if hold is None else ():
            if _apart(repositories, ref, other):
                continue
            theirs = _as_prediction(areas.get(other))
            area, cause, detail = _shared(mine, theirs)
            if area:
                if area == UNREAD:
                    who = str(ref) if mine.kind == "unread" else other
                elif area == UNKNOWN and cause:
                    who = other if theirs.cause else str(ref)
                else:
                    who = ""
                hold = Hold(behind=other, area=area, unread=who, detail=detail, cause=cause,
                            path=mine.kind == "paths" and theirs.kind == "paths")
                break
        if hold is None:
            kept.append(ref)
            ahead.append(ref)
        else:
            held[ref] = hold
    return kept, held
