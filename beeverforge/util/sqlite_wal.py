"""Put a SQLite file in WAL and give it its tables, asking again while another connection holds it
(#379).

SQLite refuses the conversion of a file that is not yet in WAL at once when another connection is
writing it, whatever the busy timeout says, so two first openers need a retry and not a longer
wait. Every step that finds something missing writes, so the retry covers them all."""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable

_WAIT_S = 0.01


def open_wal(conn: sqlite3.Connection, prepare: Callable[[sqlite3.Connection], None],
             *, seconds: float) -> None:
    """Run `prepare` after `PRAGMA journal_mode=WAL`, for up to `seconds` while the file is locked,
    and leave `conn` with a busy timeout of `seconds`. `prepare` must be safe to run again.

    The busy handler is off while it runs: an opener that waits inside a refused statement holds a
    lock the other one needs, and the bound here is the whole sequence's, not each statement's."""
    conn.execute("PRAGMA busy_timeout=0")
    deadline = None     # the clock is read only once something was refused
    while True:
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            prepare(conn)
            break
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc):
                raise
            deadline = deadline or time.monotonic() + seconds
            if time.monotonic() >= deadline:
                raise
        time.sleep(_WAIT_S)
    conn.execute(f"PRAGMA busy_timeout={int(seconds * 1000)}")
