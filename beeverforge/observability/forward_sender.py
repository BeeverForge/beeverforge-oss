"""Sends the rows `forwarding.py` builds to an external collector (#507). Off unless
`BEEVERFORGE_FORWARD_ENDPOINT` names one.

A TAP ON THE METRICS AXIS, NOT A SECOND SINK. The deployment's sink stays the store it declares;
`tap` watches the rows that store accepts and keeps each forwarded payload in a small SQLite
outbox. A background thread posts the outbox, so a job pays for one local insert and never for the
collector. Only `forwarding.forward_row`'s output is ever written to the outbox, so a title or a
`why` is neither on the wire nor in this file.

    POST <endpoint>    Authorization: Bearer <BEEVERFORGE_FORWARD_TOKEN>
    {"version": 1, "rows": [{"id": "<32 hex>", "row": {…the allowlisted fields…}}, …]}

AT LEAST ONCE. A row leaves the outbox only on a 2xx, and keeps its `id` across retries and
processes, so a collector drops a repeat by it. The outbox is bounded: at the bound the oldest rows
are dropped, and the count is kept, logged and reported by `doctor`.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from beeverforge.observability.forwarding import forward_row
from beeverforge.observability.otel import checked_endpoint, post_json
from beeverforge.util.private_file import create_private
from beeverforge.util.sqlite_wal import open_wal

log = logging.getLogger("beeverforge.metrics")

ENDPOINT_ENV = "BEEVERFORGE_FORWARD_ENDPOINT"
TOKEN_VARIABLE = "BEEVERFORGE_FORWARD_TOKEN"
OUTBOX_ENV = "BEEVERFORGE_FORWARD_OUTBOX"
MAX_ROWS_ENV = "BEEVERFORGE_FORWARD_MAX_ROWS"

WIRE_VERSION = 1
DEFAULT_MAX_ROWS = 10_000
BATCH_ROWS = 100
TIMEOUT_SECONDS = 5.0
#: How long an idle sender waits for a new row before it looks again (another process may write).
IDLE_SECONDS = 30.0
RETRY_FIRST_SECONDS = 5.0
RETRY_MAX_SECONDS = 300.0
#: The longest an insert waits on a locked outbox: the recording path must not stall behind it.
_LOCK_SECONDS = 1.0

_SCHEMA = """
CREATE TABLE IF NOT EXISTS outbox (
    seq  INTEGER PRIMARY KEY AUTOINCREMENT,
    id   TEXT NOT NULL UNIQUE,
    row  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lost (n INTEGER NOT NULL);
"""


def enabled() -> bool:
    return bool((os.environ.get(ENDPOINT_ENV) or "").strip())


def outbox_path() -> Path:
    """`BEEVERFORGE_FORWARD_OUTBOX`, else a file beside the metrics store: on a compose install
    that is the state volume, so what waits survives a restart."""
    said = (os.environ.get(OUTBOX_ENV) or "").strip()
    if said:
        return Path(said)
    from beeverforge.observability.registry import metrics_db_path

    return Path(metrics_db_path()).with_name("beeverforge-forward.db")


def max_rows() -> int:
    said = (os.environ.get(MAX_ROWS_ENV) or "").strip()
    if not said:
        return DEFAULT_MAX_ROWS
    if said.isdecimal() and int(said) > 0:
        return int(said)
    log.warning("%s is not a positive whole number; %d is used", MAX_ROWS_ENV, DEFAULT_MAX_ROWS)
    return DEFAULT_MAX_ROWS


def _target() -> tuple[str, str]:
    """`(endpoint, token)`, or ValueError naming the setting that is wrong — never its value."""
    from beeverforge.adapters.credential_store import registry as credential_store

    endpoint = checked_endpoint(ENDPOINT_ENV, (os.environ.get(ENDPOINT_ENV) or "").strip())
    found = credential_store.lookup(TOKEN_VARIABLE, quiet=True)
    if found.refused:
        raise ValueError(f"{TOKEN_VARIABLE} is refused by the credential store")
    token = (found.value or "").strip()
    if not token:
        raise ValueError(f"{TOKEN_VARIABLE} is not set: it is the collector's bearer credential")
    if not (token.isascii() and token.isprintable()):
        raise ValueError(f"{TOKEN_VARIABLE} holds a value no HTTP header can carry")
    return endpoint, token


@contextmanager
def _outbox() -> Iterator[sqlite3.Connection]:
    path = outbox_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    create_private(path, what="forwarding outbox",
                   remedy=f"remove the link, or point {OUTBOX_ENV} at a regular file")
    conn = sqlite3.connect(path, timeout=_LOCK_SECONDS)
    try:
        open_wal(conn, lambda c: c.executescript(_SCHEMA), seconds=_LOCK_SECONDS)
        with conn:
            yield conn
    finally:
        conn.close()


def enqueue(rec: Any, *, key: str) -> None:
    """Keep `rec`'s forwarded payload, if it has one, under an id made of the row's own key.
    NEVER RAISES: telemetry is additive."""
    try:
        payload = forward_row(rec)
        if payload is None:
            return
        seed = "\0".join((str(payload.get("project")), str(payload.get("kind")), key,
                          str(payload.get("ts"))))
        row_id = hashlib.sha256(seed.encode("utf-8", "backslashreplace")).hexdigest()[:32]
        bound = max_rows()
        with _outbox() as conn:
            conn.execute("INSERT OR IGNORE INTO outbox (id, row) VALUES (?, ?)",
                         (row_id, json.dumps(payload, default=str)))
            over = conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0] - bound
            if over > 0:
                conn.execute("DELETE FROM outbox WHERE seq IN"
                             " (SELECT seq FROM outbox ORDER BY seq LIMIT ?)", (over,))
                if not conn.execute("UPDATE lost SET n = n + ?", (over,)).rowcount:
                    conn.execute("INSERT INTO lost (n) VALUES (?)", (over,))
                total = conn.execute("SELECT n FROM lost").fetchone()[0]
                log.warning("BEEVERFORGE_FORWARD_ROWS_DROPPED dropped=%d total=%d — the outbox "
                            "holds at most %d rows (%s); the oldest were dropped", over, total,
                            bound, MAX_ROWS_ENV)
    except Exception as exc:  # noqa: BLE001 — never fail the work for telemetry
        log.warning("a row was not kept for forwarding (%s)", type(exc).__name__)
        return
    start()


def tap(sink: Any) -> Any:
    """`sink` itself, its two writes watched while forwarding is on. THE SAME OBJECT, not a
    wrapper: every capability is asked of a sink with `isinstance` (`KeyedSink` and the rest), and
    a wrapper would have to claim each of them by hand. A row is kept once the store took it."""
    if not enabled() or getattr(sink, "_forwarding_tapped", False):
        return sink
    record = getattr(sink, "record", None)
    keyed = getattr(sink, "record_if_absent", None)

    def watched(rec):
        landed = record(rec)
        if landed:
            enqueue(rec, key=f"{rec.ticket}#{rec.role or rec.kind}")
        return landed

    def watched_keyed(rec, *, key):
        landed = keyed(rec, key=key)
        if landed:
            enqueue(rec, key=key)
        return landed

    try:
        if record is not None:
            sink.record = watched
        if keyed is not None:
            sink.record_if_absent = watched_keyed
        sink._forwarding_tapped = True
    except AttributeError:
        log.warning("the metrics sink %s takes no tap, so none of its rows are forwarded",
                    type(sink).__name__)
    return sink


def _post(rows: list[dict]) -> str:
    """Post one batch. `""` when the collector took it, else why not — a status or an exception's
    class, NEVER an exception's text, which can quote the header that carried the credential."""
    try:
        endpoint, token = _target()
    except ValueError as exc:
        return str(exc)
    try:
        post_json(endpoint, {"version": WIRE_VERSION, "rows": rows},
                  {"Authorization": f"Bearer {token}"}, TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001
        status = str(exc) if type(exc).__name__ == "OtelExportError" else type(exc).__name__
        return f"the collector did not take it ({status})"
    return ""


#: The rows already said to be set aside, so one is said once by a process and not at every batch.
_set_aside: set[str] = set()


def _next_batch() -> list[tuple[str, Any]]:
    """The oldest rows that can be read, decoded. ONE THAT CANNOT IS SET ASIDE WHERE IT IS: passed
    over and said, never deleted here, so it holds back none of the rows behind it."""
    batch: list[tuple[str, Any]] = []
    with _outbox() as conn:
        for row_id, raw in conn.execute("SELECT id, CAST(row AS BLOB) FROM outbox ORDER BY seq"):
            try:
                batch.append((row_id, json.loads(raw)))
            except (ValueError, RecursionError) as exc:
                if row_id not in _set_aside:
                    _set_aside.add(row_id)
                    log.warning("BEEVERFORGE_FORWARD_ROW_SET_ASIDE id=%s — a row of the outbox "
                                "could not be decoded (%s): it stays there, unsent", row_id,
                                type(exc).__name__)
            if len(batch) >= BATCH_ROWS:
                break
    return batch


def send_batch(post: Callable[[list[dict]], str] | None = None) -> tuple[int, str]:
    """Send the oldest batch: `(rows the collector took, why it took none)`."""
    if not enabled() or not outbox_path().exists():
        return 0, ""
    try:
        waiting = _next_batch()
        if not waiting:
            return 0, ""
        why = (post or _post)([{"id": i, "row": row} for i, row in waiting])
        if why:
            return 0, why
        with _outbox() as conn:
            conn.executemany("DELETE FROM outbox WHERE id = ?", [(i,) for i, _ in waiting])
        return len(waiting), ""
    except Exception as exc:  # noqa: BLE001 — a broken outbox is said, never raised
        return 0, f"the outbox could not be used ({type(exc).__name__})"


class Sender:
    """The loop, one step at a time: `step` sends what waits and says how long to sleep."""

    def __init__(self, post: Callable[[list[dict]], str] | None = None) -> None:
        self.post = post
        self.retry = 0.0
        self.wake = threading.Event()
        self.stopped = threading.Event()

    def step(self) -> float:
        while not self.stopped.is_set():
            sent, why = send_batch(self.post)
            if why:
                self.retry = min(self.retry * 2 or RETRY_FIRST_SECONDS, RETRY_MAX_SECONDS)
                log.warning("forwarding failed: %s; the rows wait and are sent again in %ds",
                            why, int(self.retry))
                return self.retry
            if sent < BATCH_ROWS:
                break
        self.retry = 0.0
        return IDLE_SECONDS

    def run(self) -> None:
        while not self.stopped.is_set():
            self.wake.clear()
            delay = self.step()
            # WHILE IT BACKS OFF, A NEW ROW DOES NOT CUT THE WAIT: a busy floor would otherwise
            # call a collector that is down once per row
            (self.stopped if self.retry else self.wake).wait(delay)


_lock = threading.Lock()
_running: tuple[Sender, threading.Thread] | None = None


def start() -> None:
    """This process's sender, started once while forwarding is on, and woken otherwise."""
    global _running
    if not enabled():
        return
    with _lock:
        if _running is None or not _running[1].is_alive():
            sender = Sender()
            thread = threading.Thread(target=sender.run, name="telemetry-forwarder", daemon=True)
            thread.start()
            _running = (sender, thread)
        _running[0].wake.set()


def stop() -> None:
    global _running
    with _lock:
        if _running is not None:
            _running[0].stopped.set()
            _running[0].wake.set()
            _running = None


def flush() -> None:
    """One try at what waits, for a command that exits when its job is done: the background
    sender dies with the process. Bounded by one request's timeout per batch; a failure stops it."""
    if enabled():
        stop()
        Sender().step()


def doctor_line() -> tuple[bool, str, str]:
    """Whether it is on, whether the collector answers, and what waits or was lost. ALWAYS A PASS:
    forwarding never holds a job, so its trouble is in the sentence and not in the verdict."""
    waiting, lost = 0, 0
    try:
        if outbox_path().exists():
            with _outbox() as conn:
                waiting = conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]
                lost = (conn.execute("SELECT SUM(n) FROM lost").fetchone()[0]) or 0
        counts = f"{waiting} row(s) wait, {lost} lost at the outbox's bound"
    except Exception as exc:  # noqa: BLE001
        counts = f"the outbox could not be read ({type(exc).__name__})"
    if not enabled():
        left = f"; {counts}" if waiting or lost else ""
        return True, f"telemetry forwarding is off ({ENDPOINT_ENV} is unset){left}", ""
    # an empty batch asks the collector the same question a send does, credential included
    why = _post([])
    state = f"NOT sending: {why}" if why else "the collector answers"
    from beeverforge.observability.registry import metrics_sink_kind

    if metrics_sink_kind() == "null":
        state += "; the metrics sink is null, so no row is recorded to forward"
    return True, f"telemetry forwarding is on: {state}; {counts}", ""
