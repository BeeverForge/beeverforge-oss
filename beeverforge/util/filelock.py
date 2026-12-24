"""Compatibility names for the lock port and the atomic replace that goes with it.

The lock kinds moved to `beeverforge/adapters/lock/` (`file.py` is today's `flock`, `store.py` holds
across hosts) and are chosen through `beeverforge.locks`. `FileLock` stays exported as the FILE
kind's class for tests that patch it; new code asks `lock_for` or `lock_beside`.
"""

from __future__ import annotations

import os
import stat
import tempfile
from pathlib import Path

from beeverforge.adapters.lock.base import Waited
from beeverforge.adapters.lock.file import FileLock
from beeverforge.locks import lock_beside, lock_for


def replace_atomically(path: Path | str, text: str) -> None:
    """Write `text` to `path` so a reader sees the old file or the new one, never half of either.

    A temporary file in the SAME directory, flushed to disk, then `os.replace` — atomic on one
    filesystem. `write_text` truncates first, so a crash, a full disk or a kill in between left an
    empty store, which each of these stores reads as "nothing there" rather than as damage."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = stat.S_IMODE(target.stat().st_mode)
    except FileNotFoundError:
        mode = None
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
            fh.flush()
            if mode is not None:
                os.fchmod(fh.fileno(), mode)
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)  # never leave debris beside the store
        raise


__all__ = ["FileLock", "Waited", "lock_beside", "lock_for", "replace_atomically"]
