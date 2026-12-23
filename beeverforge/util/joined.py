"""One slow read shared by those who ask for the same thing while it is waited for.

WHO WAITED ITS TURN TAKES THE READ THAT BEGAN AFTER IT ASKED: that one is as fresh as its own would
be, so nothing said is older than the question. Ten people's pages on one board were ten whole reads
in a row, each waiting for those before it, and the last answered after 103 seconds.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Hashable

from beeverforge.util.bounded import BoundedDict


class Joined[T]:
    """The latest read of each key, given only to those who asked before it began."""

    def __init__(self, maxsize: int = 64) -> None:
        self._locks: BoundedDict[Hashable, threading.Lock] = BoundedDict(maxsize)
        self._latest: BoundedDict[Hashable, tuple[float, T]] = BoundedDict(maxsize)
        self._making = threading.Lock()

    def read(self, key: Hashable, fresh: Callable[[], T]) -> T:
        """`fresh()`, or what another's `fresh()` gave when it began after this was asked. A read
        that raises is its own asker's failure: the next one in turn reads for itself."""
        asked = time.monotonic()
        with self._making:
            lock = self._locks.get(key)
            if lock is None:
                lock = self._locks[key] = threading.Lock()
        with lock:
            found = self._latest.get(key)
            if found is not None and found[0] >= asked:
                return found[1]
            began = time.monotonic()
            value = fresh()
            self._latest[key] = (began, value)
            return value
