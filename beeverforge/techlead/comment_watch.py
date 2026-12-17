"""What people wrote on the cards since the last look — read by what was said, never by the board.

THE HOURLY ROUND READ THE BOARD AND STOPPED AT A CAP: thirty cards a round, on a board where a
hundred and fifty had changed. What a person writes is a handful of comments an hour whatever the
board holds, so this asks for exactly that:

  * a row that can name the cards commented on since a moment is asked that
    (`tracker.base.SaysWhatWasCommented`): the platform's own board with one indexed read, GitHub
    with one request for the repository;
  * any other is asked for the cards UPDATED since its own last stamp, in its own spelling
    (`list_tickets(updated_since=…)`, whose contract that is), and a card already seen at that
    stamp is not opened again.

Then the thread of each card named is read — one read per card somebody touched — and what a person
wrote there and nobody answered is returned (`new`).

WHERE IT GOT TO IS KEPT IN THE PROCESS, AND ONLY MOVES WHEN THE CALLER SAYS THE COMMENTS WERE TAKEN
(`taken`): a worker that restarts looks again from `comments.LOOKBACK`, and the ledger, the marks on
the cards and the engine's one-workflow-per-comment keep that from answering anything twice. A card
whose thread could not be read is owed, and read again at the next look: it is never "nobody wrote".
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from beeverforge.techlead import comments
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.techlead.comment_watch")

UNREAD = "BEEVERFORGE_TL_COMMENTS_UNREAD"
#: How far behind the last look each look starts: the tracker's clock is not this one's, and a
#: comment is visible a moment after the time it carries.
OVERLAP = timedelta(minutes=3)
#: The most cards the first look at a hosted board asks for before it asks for all of them.
FIRST_LOOK = 200


@dataclass(frozen=True)
class Place:
    """Where the look at one project's comments got to."""

    #: for a row that names what was commented: the moment to ask from
    since: datetime | None = None
    #: for any other row: its own newest stamp, verbatim, and the cards already opened at one
    stamp: str = ""
    opened: dict[str, str] = field(default_factory=dict)
    #: cards whose comments could not be read or taken: read again whatever the tracker names
    owed: frozenset[str] = frozenset()


@dataclass(frozen=True)
class Look:
    """What one look found: the comments nobody answered, oldest first, the cards whose thread
    could not be read, and where the next look starts once these are taken (`taken`)."""

    comments: tuple[comments.Pending, ...] = ()
    unread: tuple[str, ...] = ()
    then: Place = field(default_factory=Place)


#: Where each project's look got to, in this process.
_PLACES: BoundedDict[str, Place] = BoundedDict(512)


def _since_its_stamp(tracker, place: Place, *, now: datetime) -> tuple[list[str], Place]:
    """The cards of a row that names only what was UPDATED, changed since they were last opened."""
    rows = tracker.list_tickets(state="all", updated_since=place.stamp,
                                limit=0 if place.stamp else FIRST_LOOK)
    oldest = now - comments.LOOKBACK

    def recent(row) -> bool:
        when = comments._when(row.updated_at)
        return when is None or when >= oldest     # a stamp nobody can read is not an old one

    if rows is not None and not place.stamp and len(rows) >= FIRST_LOOK and recent(rows[-1]):
        rows = tracker.list_tickets(state="all")
    if rows is None:
        raise comments.CouldNotTell("the tracker did not say which cards changed")
    changed = [r for r in rows if recent(r)
               and (not r.updated_at or place.opened.get(r.ref) != r.updated_at)]
    newest = next((r.updated_at for r in rows if r.updated_at), place.stamp)
    return ([r.ref for r in changed],
            Place(stamp=newest, opened={r.ref: r.updated_at for r in rows if recent(r)}))


def _named(tracker, place: Place, *, now: datetime) -> tuple[list[str], Place]:
    ask = getattr(tracker, "commented_since", None)
    if not callable(ask):
        return _since_its_stamp(tracker, place, now=now)
    refs = ask((place.since or now - comments.LOOKBACK).isoformat())
    if refs is None:
        raise comments.CouldNotTell("the tracker did not say which cards were commented on")
    return [str(r) for r in refs], Place(since=now - OVERLAP)


def new(project, tracker, *, now: datetime | None = None) -> Look:
    """What people wrote on the cards since the last look that was taken, and nobody answered.

    RAISES when the tracker or the ledger could not be read: the caller says so, and the next look
    asks again from the same place. An unreadable ledger is not an empty one — it would answer
    every comment of the last days again."""
    from dataclasses import replace

    from beeverforge.memory import store as loop_store

    now = now or datetime.now(UTC)
    name = str(getattr(project, "name", "") or "")
    place = _PLACES.get(name) or Place()
    refs, then = _named(tracker, place, now=now)
    said: list[comments.Pending] = []
    unread: list[str] = []
    for card in dict.fromkeys([*sorted(place.owed), *refs]):
        try:
            thread = tracker.comments(card)
        except Exception as exc:  # noqa: BLE001 — that card is owed, and said
            log.info("the thread of %s#%s could not be read (%s)", name, card, str(exc)[:120])
            thread = None
        if thread is None:
            unread.append(card)
            continue
        said += comments.people_said(card, thread, answered=set(), since=now - comments.LOOKBACK)
    if said:
        answered = comments.answered_ids(loop_store.read(name, strict=True))
        said = [p for p in said if p.id not in answered]
    if unread:
        log.warning("%s project=%s — the threads of %s could not be read; they are read again at "
                    "the next look", UNREAD, name, ", ".join(f"#{c}" for c in unread[:10]))
    said.sort(key=lambda p: p.at)
    return Look(comments=tuple(said), unread=tuple(unread),
                then=replace(then, owed=frozenset(unread)))


def taken(project, look: Look, *, left: tuple[str, ...] | list[str] = ()) -> None:
    """Every comment of `look` is somebody's work now, except those of the cards in `left`: the
    next look starts after it, and reads those cards again."""
    from dataclasses import replace

    _PLACES[str(getattr(project, "name", "") or "")] = replace(
        look.then, owed=look.then.owed | frozenset(left))


class Turns:
    """Whose minute it is: at most `per_minute` answers start in one minute, across every project
    of the deployment, and a comment past that gets the next minute with room — never "no"."""

    def __init__(self, per_minute: int = comments.PER_MINUTE) -> None:
        self._per_minute = per_minute
        self._minute, self._used = 0, 0
        self._lock = threading.Lock()

    def take(self, now: datetime) -> int:
        """The minutes to wait for a turn taken now: 0 while this minute has room."""
        minute = int(now.timestamp() // 60)
        with self._lock:
            if self._minute < minute:
                self._minute, self._used = minute, 0
            if self._used >= self._per_minute:
                self._minute, self._used = self._minute + 1, 0
            self._used += 1
            return self._minute - minute

    def give_back(self) -> None:
        """The turn taken last was not needed: somebody is answering that comment already."""
        with self._lock:
            self._used = max(0, self._used - 1)


def forget() -> None:
    """Start from `comments.LOOKBACK` again, as a worker that has just started does (a test)."""
    _PLACES.clear()


__all__ = ["Look", "Place", "Turns", "forget", "new", "taken"]
