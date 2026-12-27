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

THE FIRST LOOK A DEPLOYMENT EVER TAKES AT A PROJECT STARTS AT ITS OWN MOMENT (`_answered_from`), and
that moment is kept on disk. SEEN ON A DEPLOYMENT (#1682): upgraded from a release that answered no
comment, it read seven days of old ones on its first look and wrote 157 comments on 63 closed cards
in twelve minutes. Nothing written before that moment is ever answered, after a restart either.

A COMMENT ON A CLOSED CARD IS PASSED OVER (`Look.closed`): nobody waits for an answer there.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from beeverforge.adapters.abilities import TRACKER
from beeverforge.techlead import comments
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.techlead.comment_watch")

UNREAD = "BEEVERFORGE_TL_COMMENTS_UNREAD"
#: How far behind the last look each look starts: the tracker's clock is not this one's, and a
#: comment is visible a moment after the time it carries.
OVERLAP = timedelta(minutes=3)
#: The most cards the first look at a hosted board asks for before it asks for all of them.
FIRST_LOOK = 200
#: The file that keeps the moment a project's comments are answered from, in its journal directory
#: (`paths.project_log_dir`), which outlives the worker.
FROM_FILE = "comments-from"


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
    #: …and the ones already too old to be answered when they were first seen
    late: tuple[comments.Pending, ...] = ()
    #: the ones on a card that is closed: not answered, and recorded so (`comments.pass_over`)
    closed: tuple[comments.Pending, ...] = ()


#: Where each project's look got to, in this process.
_PLACES: BoundedDict[str, Place] = BoundedDict(512)
#: The moment each project's comments are answered from, as this process read or wrote it.
_FROM: BoundedDict[str, datetime] = BoundedDict(512)


def _answered_from(project, name: str, *, now: datetime) -> datetime:
    """The moment from which this deployment answers what people write on a project's cards: `now`
    at the first look it ever takes, and the same one at every look after it, whatever restarts.

    A DEPLOYMENT THAT ANSWERED COMMENTS BEFORE THE MOMENT WAS KEPT has them in its ledger: it has
    looked before, and goes on answering what came while its worker was stopped. RAISES when the
    file is there and cannot be read, or the ledger cannot be: neither is "never looked"."""
    from beeverforge.memory import store as loop_store
    from beeverforge.paths import project_log_dir
    from beeverforge.util.filelock import replace_atomically

    begins = _FROM.get(name)
    if begins is not None:
        return begins
    path = project_log_dir(project) / FROM_FILE
    try:
        begins = comments._when(path.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        begins = None
    if begins is None:
        looked = comments.answered_ids(loop_store.read(name, strict=True))
        # to the second, as a tracker stamps a comment: one written in this very second counts
        begins = now - comments.LATE if looked else now.replace(microsecond=0)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            replace_atomically(path, begins.isoformat())
        except OSError as exc:
            log.warning("BEEVERFORGE_TL_COMMENTS_FROM_NOT_KEPT project=%s (%s) — comments are "
                        "answered from %s until this worker restarts, and from the restart after",
                        name, str(exc)[:160], begins.isoformat())
    _FROM[name] = begins
    return begins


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


def _named(tracker, place: Place, *, now: datetime, since: datetime) -> tuple[list[str], Place]:
    ask = TRACKER.ask(tracker, "commented_since")
    if not callable(ask):
        return _since_its_stamp(tracker, place, now=now)
    # THE FIRST LOOK ASKS FURTHER BACK, for what came while nobody looked (`Look.late`)
    refs = ask((place.since or since).isoformat())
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
    since = max(now - comments.LATE, _answered_from(project, name, now=now))
    refs, then = _named(tracker, place, now=now, since=since)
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
        said += comments.people_said(card, thread, answered=set(), since=since)
    if said:
        answered = comments.answered_ids(loop_store.read(name, strict=True))
        said = [p for p in said if p.id not in answered]
    # ONE READ MORE PER CARD SOMEBODY WAITS ON, and none for the others: is it still open
    shut: dict[str, bool] = {}
    for card in dict.fromkeys(p.card for p in said):
        try:
            shut[card] = comments.is_closed(tracker, card)
        except Exception as exc:  # noqa: BLE001 — not known to be open: that card is owed, and said
            log.info("whether %s#%s is closed could not be read (%s)", name, card, str(exc)[:120])
            unread.append(card)
    closed = tuple(p for p in said if shut.get(p.card) is True)
    said = [p for p in said if shut.get(p.card) is False]
    if unread:
        log.warning("%s project=%s — the threads of %s could not be read; they are read again at "
                    "the next look", UNREAD, name, ", ".join(f"#{c}" for c in unread[:10]))
    said.sort(key=lambda p: p.at)
    # Classify each comment once. Searching the late list again took 239,800 equality
    # comparisons for 800 pending comments when half were late.
    cutoff = now - comments.LOOKBACK
    waiting: list[comments.Pending] = []
    late: list[comments.Pending] = []
    for pending in said:
        at = comments._when(pending.at)
        if at is not None and at < cutoff:
            late.append(pending)
        else:
            waiting.append(pending)
    return Look(comments=tuple(waiting), unread=tuple(unread), late=tuple(late), closed=closed,
                then=replace(then, owed=frozenset(unread)))


def taken(project, look: Look, *, left: tuple[str, ...] | list[str] = ()) -> None:
    """Every comment of `look` is somebody's work now, except those of the cards in `left`: the
    next look starts after it, and reads those cards again."""
    from dataclasses import replace

    _PLACES[str(getattr(project, "name", "") or "")] = replace(
        look.then, owed=look.then.owed | frozenset(left))


def forget() -> None:
    """Start from `comments.LOOKBACK` again, as a worker that has just started does (a test)."""
    _PLACES.clear()
    _FROM.clear()


__all__ = ["Look", "Place", "forget", "new", "taken"]
