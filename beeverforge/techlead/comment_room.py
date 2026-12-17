"""The room where comments are answered, and the order in which waiting comments get into it.

A worker answers `slots` comments at one time. A comment that finds no room asks again later; what
decides who gets in when one is free is here, so that it is never "whoever asked at the right
second":

  * ARRIVAL ORDER inside one project: the comment that first asked is the first let in;
  * ROUND ROBIN between projects: the project served least recently goes first, so one project
    with a hundred comments waiting lets another project's one in after the first of its own, not
    after the hundredth. The ceiling stays `slots`, across every project.

A comment is waiting while it keeps asking; one that has not asked for `lapse` seconds (its
workflow ended or moved to another worker) leaves the line. The order is a counter, not a clock:
nothing here is in a workflow, so the workflow stays deterministic.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable


class Room:
    def __init__(self, slots: int, *, lapse: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._slots, self._lapse, self._clock = slots, lapse, clock
        self._lock = threading.Lock()
        self._running = 0
        self._arrived = 0
        self._served = 0
        #: (project, comment) -> [arrival number, last asked]
        self._waiting: dict[tuple[str, str], list[float]] = {}
        #: project -> number of its last admission
        self._last: dict[str, int] = {}

    def _order(self, now: float) -> list[tuple[str, str]]:
        for key in [k for k, (_n, seen) in self._waiting.items() if now - seen > self._lapse]:
            del self._waiting[key]
        by_project: dict[str, list[tuple[str, str]]] = {}
        for key in sorted(self._waiting, key=lambda k: self._waiting[k][0]):
            by_project.setdefault(key[0], []).append(key)
        rounds = [(at, self._last.get(project, 0), self._waiting[key][0], key)
                  for project, keys in by_project.items() for at, key in enumerate(keys)]
        return [key for *_rest, key in sorted(rounds)]

    def enter(self, project: str, comment: str) -> int | None:
        """None when `comment` has a place now (`leave` gives it back); otherwise how many answers
        are ahead of it, those being answered included."""
        key = (project, comment)
        with self._lock:
            now = self._clock()
            if key not in self._waiting:
                self._arrived += 1
                self._waiting[key] = [self._arrived, now]
            self._waiting[key][1] = now
            line = self._order(now)
            at = line.index(key)
            if self._running + at < self._slots:
                del self._waiting[key]
                self._running += 1
                self._served += 1
                self._last[project] = self._served
                return None
            return self._running + at

    def leave(self) -> None:
        with self._lock:
            self._running = max(0, self._running - 1)

    def leave_the_line(self, project: str, comment: str) -> None:
        """A comment that will not ask again."""
        with self._lock:
            self._waiting.pop((project, comment), None)
