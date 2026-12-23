"""The floor, jobs, attention and decisions read models, published through the sink (#641).

The panel's reports used to be read only by asking: on one deployment, in one quiet hour with
nobody on the board page, they were 185 requests, and under load the floor answered 504 after 8 s.
Each of them changes when something HAPPENS — a job starts or ends, a card is parked, a decision is
asked or answered — not every time somebody asks. So each is published through the sink, by the
rules `observability/publication.py` sets for every published read model:

  · WHEN IT CHANGED, AT MOST ONCE PER CADENCE. A round reads a model only when `cadence_seconds`
    have gone by since the last read, and publishes only when its content hash is not the last one
    published, so an unchanged read publishes nothing and a burst of rounds inside one cadence
    reads once. THE CADENCE IS THE BOARD'S (`cadence`): these four have no row of their own, so
    they take the setting the board's row declares (`Watchable.poll_seconds`) — the one number the
    deployment already says how often its surfaces may look again.
  · ONCE AFTER A CORE ACTION THAT CHANGES IT. `changed()` reads at once, inside the cadence, and
    publishes the models whose content changed — the others publish nothing. The floor is the
    exception (`WITHIN_CADENCE`): its box read is the dear one, so it waits for its cadence.
    Callers that ask while a read is already queued share the read that follows them; they do not
    each pay for one.
  · "COULD NOT BE READ" IS THE MARKER, never an empty body: a reader answers `None`, the
    publication says `unreadable`, and what was published before still stands. `[]` and `{}` are
    bodies, read and empty.
  · THE BODY IS THE PANEL'S. Each model is the answer its route gives — one row, `read`, holding
    the floor's object or the list the jobs, attention and decisions routes answer — so a consumer
    of the sink and a reader of the panel see the same fields.
  · A SINK THAT DOES NOT TAKE THE MODEL IS GIVEN NOTHING, and the model is not read for it.
  · EACH MODEL IS READ BY ITS OWN READER ONLY. Publishing the jobs copy does not read the floor
    (whose box read is the dear one) and publishing the floor does not read the jobs.

This module holds the mechanism and no reader: what each model reads is wired where the panel's
routes are (`api/app.py::panel_models_to_publish`), so there is one definition of each body.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.adapters.abilities import BOARD
from beeverforge.observability.publication import (
    Publication,
    PublishedRow,
    PublishedState,
    content_hash,
    publish,
    takes,
)

log = logging.getLogger("beeverforge.metrics")

FLOOR = "floor"
JOBS = "jobs"
ATTENTION = "attention"
DECISIONS = "decisions"
MODELS = (FLOOR, JOBS, ATTENTION, DECISIONS)

#: The project these publications are filed under: each is about the deployment, not one project.
DEPLOYMENT = "*"

#: The key of the model's one row.
ROW = "read"

#: How often these are read when no board says how often it may be re-read (a deployment on hosted
#: boards, or none) — in seconds.
UNWATCHED_SECONDS = 60


#: The models a core action does not force a read of: they are read on the cadence alone. The
#: floor's read goes to every box of every project.
WITHIN_CADENCE = frozenset({FLOOR})


@dataclass(frozen=True)
class PanelModel:
    """One published model: its name and how it is read.

    `read()` answers the body in the panel route's shape, or `None` when it could not be read."""

    name: str
    read: Callable[[], Awaitable[object | None]]


def cadence(boards: Iterable[object]) -> int:
    """The shortest `poll_seconds` any of `boards` declares, or `UNWATCHED_SECONDS` when none does.

    THE ROW'S ANSWER, never a kind: a board that is silent is simply not watched. A number that is
    not a positive integer is not an answer either."""
    found: list[int] = []
    for board in boards:
        ask = BOARD.ask(board, "poll_seconds")
        if not callable(ask):
            continue
        try:
            seconds = ask()
        except Exception as exc:  # a board that cannot say is one that is not watched
            log.warning("a board could not say its poll_seconds (%s)", str(exc)[:160])
            continue
        if isinstance(seconds, int) and not isinstance(seconds, bool) and seconds > 0:
            found.append(seconds)
    return min(found) if found else UNWATCHED_SECONDS


class PanelPublisher:
    """Publishes the panel's models: on a cadence (`round`), and after a core action (`changed`).

    `sink` is asked for each time, so a deployment that changes its sink is not published to the
    old one. State is one file per model in `state_dir` (`PublishedState`)."""

    def __init__(self, models: Sequence[PanelModel], *, sink: Callable[[], object],
                 state_dir: Path | Callable[[], Path], clock: Callable[[], datetime],
                 cadence_seconds: Callable[[], int]) -> None:
        self.models = {m.name: m for m in models}
        self.sink = sink
        #: a path, or how to find it: asked once per round, never remembered for the process
        self.state_dir = state_dir
        self.clock = clock
        self.cadence_seconds = cadence_seconds
        #: reads STARTED, per model — what lets a call that queued behind one know it was served
        self._started = {name: 0 for name in self.models}
        #: the publications scheduled after an action and not yet done: the publisher's own, so
        #: nothing at module level grows with the actions a process performs
        self.tasks: set[asyncio.Task] = set()
        #: the cadence the last call looked up, so a caller that waits for the next round does not
        #: look it up a second time
        self.last_cadence = UNWATCHED_SECONDS
        self._locks: dict[tuple[str, int], asyncio.Lock] = {}

    async def round(self, *, only: str | None = None) -> dict[str, str]:
        """Each model whose cadence has run out, read and published if it changed."""
        return await self._each(only, force=False)

    async def changed(self, *, only: str | None = None) -> dict[str, str]:
        """Each model but the floor, read now whatever the cadence, and published if it changed:
        what a core action calls once it has changed the deployment. THE FLOOR STAYS INSIDE ITS
        CADENCE (`WITHIN_CADENCE`): its box read is the dear one, and an action does not pay it."""
        return await self._each(only, force=True)

    async def _each(self, only: str | None, *, force: bool) -> dict[str, str]:
        names = [only] if only else list(self.models)
        sink = self.sink()
        # ONCE PER CALL, for every model: saying it reads the registry, so it is not asked per model
        every = self.last_cadence = self.cadence_seconds()
        state_dir = Path(self.state_dir() if callable(self.state_dir) else self.state_dir)
        said: dict[str, str] = {}
        # WHEN IT WAS ASKED, for every model at once: a read that starts after this point is one
        # this call can share, whichever model this call reaches it by
        asked = {name: self._started[name] for name in names if name in self._started}
        for name in names:
            if name not in self.models:
                continue
            # ASKED BEFORE ANYTHING IS READ: a sink that says no costs the model nothing
            if not takes(sink, name):
                said[name] = "the sink does not take it"
                continue
            async with self._lock(name):
                said[name] = await self._one(
                    self.models[name], sink, force=force and name not in WITHIN_CADENCE,
                    seen=asked[name], every=every, state_dir=state_dir)
        return said

    def _lock(self, name: str) -> asyncio.Lock:
        loop = id(asyncio.get_running_loop())
        return self._locks.setdefault((name, loop), asyncio.Lock())

    async def _one(self, model: PanelModel, sink: object, *, force: bool, seen: int, every: int,
                   state_dir: Path) -> str:
        state = PublishedState(state_dir / f"{model.name}.json")
        now = self.clock()
        now = now if now.tzinfo else now.replace(tzinfo=UTC)
        if self._started[model.name] > seen:
            return "read since it was asked for"
        if not force and self._inside_cadence(state, now, every):
            return "read inside this cadence already"

        self._started[model.name] += 1
        try:
            body = await model.read()
        except Exception as exc:  # a read that raises is a read that could not be made
            log.warning("BEEVERFORGE_PANEL_MODEL_UNREAD %s (%s)", model.name, str(exc)[:160])
            body = None

        unreadable = body is None
        rows = [] if unreadable else state.changed([PublishedRow(
            key=ROW, hash=content_hash(body), body=body)])
        pub = Publication(project=DEPLOYMENT, model=model.name, ts=now.isoformat(), rows=rows,
                          unreadable=unreadable)
        something = bool(rows) or state.header_changed(pub)
        if something and not publish(sink, pub, state):
            # NOT SAVED: it is read and offered again next round, whatever the cadence says
            return "the sink did not take the publication"
        state.data["last_round"] = now.isoformat()
        state.save()
        if unreadable:
            return "could not be read; published that it could not" if something \
                else "still could not be read"
        return "published" if something else "nothing changed"

    @staticmethod
    def _inside_cadence(state: PublishedState, now: datetime, every: int) -> bool:
        if every <= 0:
            return False
        try:
            last = datetime.fromisoformat(str(state.data.get("last_round") or ""))
        except ValueError:
            return False
        return (now - last).total_seconds() < every
