"""Each project's board, published through the metrics/event sink when it changes (#640).

A dashboard outside the deployment could learn a project's board only by asking the panel, and
every ask is `board_view`: every open ticket and the whole board, read through the tracker's API
beside the running job, on the account's rate budget. The cost grew with how many consumers ask,
not with how often the board changes — and they failed when the deployment was busiest. The board
read model (`api/read_models.BoardRead`) now goes through the sink ONCE, when it changes, by the
rules of `observability/publication.py`:

  · one row per project, key `board`, whose body is the read model and whose hash is
    `publication.content_hash(body)`; a read whose hash equals the last one published publishes
    nothing;
  · "could not be read" is the publication's MARKER (`unreadable`, no rows), never an empty board:
    a board that was read and is empty is published as one, `cards: []`. The row's hash is
    forgotten when the marker lands, so the board that comes back — even the very one that was
    there before — is published again;
  · a sink is given the board only when it says it takes it (`publication.takes`), and then the
    board is not even read for one that does not.

TWO TRIGGERS, ONE READ OF ITS OWN. The poller's pickup read (`scan_todo`) is untouched and does not
become a full board read. A scheduled round (`publish_work_history`) reads the board at most once
per the board row's own `poll_seconds` (`Watchable`), and a card action — anything that goes
through the lifecycle door: a move, a filing, a split, a delivery — reads it once more right after,
whatever the cadence, and publishes only if the hash changed.

A ROW THAT DOES NOT SAY `poll_seconds` HAS NO CADENCE OF ITS OWN (`Watchable`: "nothing that crosses
a network should claim one at all"). A scheduled round reads it on the schedule it runs on (the
work-history one, `fallback_cadence`), so a change made in the vendor's own interface is published;
`publish_round` itself, given no cadence at all, reads after an action only.

A CHANGE MADE DURING A READ IS NOT DROPPED: a round after an action that finds the project's lock
held marks the board dirty, and the holder reads it once more before it lets go.

NEVER RAISES, for a board or a sink: a read that raises is a board that could not be read, a sink
that raises is a publication that did not land, and a round whose reader holds the project's lock
leaves it to the next.
"""

from __future__ import annotations

import fcntl
import logging
import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from beeverforge.adapters.abilities import BOARD
from beeverforge.contracts.project import Project
from beeverforge.observability import publication
from beeverforge.observability.publication import (
    Publication,
    PublishedRow,
    PublishedState,
    RoundResult,
)
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.metrics")

#: The model's name on the sink — what a sink says it `takes`.
MODEL = "board"

#: The row's key: a project has one board.
KEY = "board"

#: How many times a holder reads again for changes made while it read — a bound, never a loop.
_REREADS = 3


#: THE PUBLICATION AFTER AN ACTION RUNS OFF THE ACTION'S PATH, on ONE worker the process makes once
#: and reuses: a transition returns when its own state changes are made, and the board read — a
#: tracker round trip — happens after, never between them. One thread, never one per publish.
_worker_lock = threading.Lock()
_worker: ThreadPoolExecutor | None = None
_waiting: BoundedDict[str, Future] = BoundedDict(1024)


def schedule(project: str, publish: Callable[[], object], *, key: str | None = None,
             event: str = "BOARD_PUBLICATION") -> Future | None:
    """Run `publish` on the process's one publication worker, after the caller has returned.

    A publication for `project` that has not started yet is not queued twice: it will read the board
    as it is when it starts, which is the later content. `key` names another model's queue slot
    around the same one worker (requirements); `event` is the log prefix a failure carries.
    Returns the future, `None` when one is already waiting. NEVER RAISES; what `publish` raises is
    logged."""
    global _worker
    slot = key or project
    with _worker_lock:
        if slot in _waiting:
            return None
        if _worker is None:
            _worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="board-publication")

        def run() -> None:
            with _worker_lock:
                _waiting.pop(slot, None)
            try:
                publish()
            except Exception as exc:  # telemetry never fails the work it describes
                log.warning("BEEVERFORGE_%s project=%s — %s: %s", event, project,
                            type(exc).__name__, str(exc)[:160])

        try:
            future = _worker.submit(run)
        except RuntimeError as exc:  # a process that is ending has no worker to ask
            log.warning("BEEVERFORGE_%s project=%s — %s", event, project, str(exc)[:160])
            return None
        _waiting[slot] = future
        return future


def drain(timeout: float = 10.0) -> None:
    """Wait (bounded) for what is scheduled to have run — for a test, or a process ending."""
    with _worker_lock:
        worker = _worker
    if worker is None:
        return
    try:
        worker.submit(lambda: None).result(timeout=timeout)
    except Exception as exc:  # a worker that cannot answer in time is said, not raised
        log.warning("BEEVERFORGE_BOARD_PUBLICATION drain — %s", str(exc)[:160])


def cadence_of(board: object) -> int | None:
    """How often the board's own row says it may be re-read, in seconds, or `None` when it does not
    say (`Watchable.poll_seconds`) — the row's answer, never a kind this module matches on."""
    probe = BOARD.ask(board, "poll_seconds")
    if not callable(probe):
        return None
    try:
        every = probe()
    except Exception as exc:  # a row that cannot say has no cadence
        log.warning("a board could not say how often it may be read (%s)", str(exc)[:160])
        return None
    return every if isinstance(every, int) and not isinstance(every, bool) and every > 0 else None


def _publication(project: str, now: datetime, view: object) -> Publication:
    """What one read of the board says: the board, that it has none, or that it was not read."""
    from beeverforge.api.read_models import BoardRead

    unreadable = Publication(project=project, model=MODEL, ts=now.isoformat(), unreadable=True)
    if not isinstance(view, dict):
        return unreadable
    try:
        body = BoardRead.model_validate(view).model_dump(mode="json")
    except Exception as exc:  # a shape nobody can read is a board not read
        log.warning("the board of %s is not the read model's shape (%s)", project, str(exc)[:160])
        return unreadable
    if body.get("board") is False:
        # TICKETS ONLY: a first-class answer, which is no board to publish and not a failed read
        return Publication(project=project, model=MODEL, ts=now.isoformat(),
                           meta={"available": False})
    if body.get("columns") is None and body.get("cards") is None and body.get("why"):
        # A BOARD READ THAT FOUND NO COLUMNS (#689) was read, and has nothing on it: published as
        # an empty board that says why, never as one that could not be read
        body["columns"], body["cards"] = [], []
    if body.get("columns") is None or body.get("cards") is None:
        return unreadable
    return Publication(project=project, model=MODEL, ts=now.isoformat(),
                       rows=[PublishedRow(key=KEY, hash=publication.content_hash(body),
                                          body=body)],
                       meta={"available": True})


def _too_soon(state: PublishedState, now: datetime, every_seconds: int) -> bool:
    try:
        last = datetime.fromisoformat(str(state.data.get("last_read") or ""))
    except ValueError:
        return False
    return (now - last).total_seconds() < every_seconds


def publish_round(project: str, *, read: Callable[[], object], cadence_seconds: int | None,
                  sink: object, state_path: Path, clock: Callable[[], datetime],
                  after_action: bool = False) -> RoundResult:
    """One read of `project`'s board, published when its hash changed.

    `read` answers the board read model as a dict, and anything else (or a raise) for COULD NOT BE
    READ. A scheduled round (`after_action=False`) reads nothing inside `cadence_seconds` of the
    last read, and nothing at all when the row has no cadence (`None`); a round after a card action
    reads whatever the cadence says. NEVER RAISES."""
    if not publication.takes(sink, MODEL):
        return RoundResult(project, said=f"the sink does not take {MODEL}")
    lock = publication.lock_path(state_path)
    dirty = lock.with_name(lock.name + ".dirty")
    try:
        lock.parent.mkdir(parents=True, exist_ok=True)
        with open(lock, "a") as held:
            done: RoundResult | None = None
            if _locked(held):
                done = _hold(held, dirty, True, project, read, cadence_seconds, sink, state_path,
                             clock, after_action)
            elif not after_action:
                return RoundResult(project, said="a previous read of this board is still running")
            else:
                # A CHANGE MADE WHILE A READ IS RUNNING IS NOT DROPPED: the board is marked dirty,
                # and the holder reads it once more before it lets go. Marked BEFORE the second
                # try: if the holder has not released by then, it has not yet looked at the mark.
                dirty.touch()
                if _locked(held):
                    done = _hold(held, dirty, False, project, read, cadence_seconds, sink,
                                 state_path, clock, True)
            for _ in range(_REREADS):
                if not dirty.exists() or not _locked(held):
                    break
                done = _hold(held, dirty, False, project, read, cadence_seconds, sink, state_path,
                             clock, True) or done
            return done or RoundResult(project, said="a read of this board is running; it reads "
                                                     "once more before it ends")
    except Exception as exc:  # telemetry never fails the work it describes
        log.warning("BEEVERFORGE_BOARD_PUBLICATION project=%s — %s: %s", project,
                    type(exc).__name__, str(exc)[:160])
        return RoundResult(project, said="the round failed")


def _locked(held) -> bool:
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _take_dirty(dirty: Path) -> bool:
    try:
        dirty.unlink()
        return True
    except FileNotFoundError:
        return False


def _hold(held, dirty: Path, first: bool, project: str, read: Callable[[], object],
          cadence_seconds: int | None, sink: object, state_path: Path,
          clock: Callable[[], datetime], after_action: bool) -> RoundResult | None:
    """Run with the lock held, then once more for each mark left while it ran (at most
    `_REREADS`), and release. `first` is the caller's own round; otherwise only marks are read."""
    done = None
    try:
        if first:
            done = _round(project, read, cadence_seconds, sink, state_path, clock, after_action)
        for _ in range(_REREADS):
            if not _take_dirty(dirty):
                break
            done = _round(project, read, cadence_seconds, sink, state_path, clock, True)
    finally:
        fcntl.flock(held, fcntl.LOCK_UN)
    return done


def _round(project: str, read: Callable[[], object], cadence_seconds: int | None, sink: object,
           state_path: Path, clock: Callable[[], datetime],
           after_action: bool) -> RoundResult:
    state = PublishedState(state_path)
    now = clock()
    if not after_action:
        if cadence_seconds is None:
            return RoundResult(project, said="this board has no cadence; read after an action only")
        if _too_soon(state, now, cadence_seconds):
            return RoundResult(project, said="read inside this cadence already")
    try:
        view = read()
    except Exception as exc:  # a read that raised has not read: say so
        log.warning("BEEVERFORGE_BOARD_UNREAD project=%s — %s: %s", project, type(exc).__name__,
                    str(exc)[:160])
        view = None
    pub = _publication(project, now, view)
    something = bool(state.changed(pub.rows)) or state.header_changed(pub)
    pub = pub.model_copy(update={"rows": state.changed(pub.rows)})
    if something and not publication.publish(sink, pub, state):
        return RoundResult(project, said="the sink did not take the publication")
    if something and not pub.rows:
        # What was published is now the marker (or "no board"): the board that comes back is
        # offered again, though its hash is the one last published before it
        state.hashes.pop(KEY, None)
    state.data["last_read"] = now.isoformat()
    state.save()
    said = ("could not be read; published that it could not" if pub.unreadable else
            "changed; published") if something else "nothing changed"
    return RoundResult(project, pages=1, published=len(pub.rows) if something else 0, said=said)


def publish_project(project: Project, *, after_action: bool = False, sink: object | None = None,
                    clock: Callable[[], datetime] | None = None,
                    fallback_cadence: int | None = None) -> RoundResult:
    """`project`'s board, read through the ports and published — the composition the scheduled
    round and the lifecycle door share. The sink is asked FIRST: a deployment whose sink does not
    take the board builds nothing and reads nothing. `fallback_cadence` is the schedule a board row
    that does not say `poll_seconds` is read on by a scheduled round. NEVER RAISES."""
    name = str(getattr(project, "name", "") or "")
    try:
        from datetime import UTC

        from beeverforge.observability.registry import deployment_metrics_sink

        sink = deployment_metrics_sink() if sink is None else sink
        if not publication.takes(sink, MODEL):
            return RoundResult(name, said=f"the sink does not take {MODEL}")
        from beeverforge.adapters.board import build_board
        from beeverforge.api.app import board_view
        from beeverforge.credentials import deployment_tracker_token, tracker_token_for
        from beeverforge.paths import project_memory_dir

        try:
            token = tracker_token_for(project) or deployment_tracker_token(project)
        except Exception as exc:  # a row that needs none builds without one (`Ports._token`)
            log.info("no tracker credential resolved for %s (%s)", name, str(exc)[:160])
            token = None
        board = build_board(project, token=token)

        def read() -> object:
            # A DEPLOYMENT ON TICKETS ALONE is a first-class answer, which needs no tracker read
            # (and so no credential) to give
            return board_view(name) if board is not None else {"project": name, "board": False}

        return publish_round(
            name, read=read, cadence_seconds=cadence_of(board) or fallback_cadence, sink=sink,
            state_path=project_memory_dir(project) / "board.json",
            clock=clock or (lambda: datetime.now(UTC)), after_action=after_action)
    except Exception as exc:  # telemetry never fails the work it describes
        log.warning("BEEVERFORGE_BOARD_PUBLICATION project=%s — %s: %s", name, type(exc).__name__,
                    str(exc)[:160])
        return RoundResult(name, said="the round failed")
