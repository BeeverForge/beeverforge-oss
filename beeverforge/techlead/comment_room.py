"""The line comments stand in for their answer: whose turn is next, and when a turn comes.

A worker answers `slots` comments at one time and, across every project of the deployment, takes
up `per_minute` of them a minute. A comment that does not get its turn asks again later; what
decides whose turn is next is here, so that it is never "whoever asked at the right second":

  * ARRIVAL ORDER inside one project: the comment that arrived first is the first let in;
  * ROUND ROBIN between projects: the next turn goes to the project that has waited longest since
    its last answer, so one project with a hundred comments waiting lets another project's one in
    after the first of its own, not after the hundredth. The ceilings stay what they are, across
    every project.

THE TURN IS DECIDED WHEN IT COMES, NEVER WHEN THE COMMENT ARRIVES. The pace used to be handed out
ahead, as a minute to wait for (a counter, first come first served): a burst of twelve comments on
one project was given the next three minutes the moment it was read, and another project's one
question, written eight seconds later, got the minute after them — answered last (seen on a
deployment: 197 seconds, behind all twelve). The round robin above only ordered comments that
found the room full, which at four starts a minute and ten seconds an answer never happened. So
the pace is counted here, as turns: `per_minute` of them to begin with, and one more every
`60 / per_minute` seconds, never more than `per_minute` kept. A burst takes the turns there are
and then one at a time, and whoever is first in the order above when a turn comes takes it.

A COMMENT STANDS IN THE LINE FROM THE MOMENT IT IS READ (the minute's look: `place`, `arrive`),
so its place is the order it was written in and not the order its workflow happened to ask in —
and so its acknowledgement can say how many answers are ahead and about when its own comes. One
that a project's cap holds on its card (`held`) keeps its place and is counted by those behind
it, and is passed over when a turn is given: it has no workflow to take it.

A comment is waiting while it keeps asking; one that has not asked for `lapse` seconds (its
workflow ended or moved to another worker) leaves the line. A held one is refreshed by each look,
and leaves after five of them without one. The order is a counter, not a clock: nothing here is
in a workflow, so the workflow stays deterministic.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

#: What an answer is taken to last before this worker has measured one, in seconds.
ANSWER_SECONDS = 30.0
#: How many of the last answers the measured time per answer is the mean of.
MEASURED = 20
#: How many times `lapse` a comment held on its card keeps its place without a look refreshing it.
HELD_LAPSES = 5


class Room:
    def __init__(self, slots: int, *, per_minute: int = 0, lapse: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._slots, self._lapse, self._clock = slots, lapse, clock
        #: the turns a minute; 0 for a room with no pace, where only `slots` holds a comment back
        self._per_minute = per_minute
        self._lock = threading.Lock()
        self._running = 0
        self._arrived = 0
        self._served = 0
        #: (project, comment) -> [arrival number, last asked, held on its card]
        self._waiting: dict[tuple[str, str], list] = {}
        #: project -> number of its last admission
        self._last: dict[str, int] = {}
        #: the turns not taken yet (at most `per_minute`), and when they were last counted
        self._turns = float(per_minute)
        self._counted = clock()
        #: how long the last answers worked out here took, in seconds (`leave`)
        self._took: deque[float] = deque(maxlen=MEASURED)

    def _count_turns(self, now: float) -> None:
        """One more turn every `60 / per_minute` seconds, and never more than `per_minute` kept:
        a quiet hour does not buy a burst of sixty."""
        if self._per_minute:
            self._turns = min(float(self._per_minute),
                              self._turns + (now - self._counted) * self._per_minute / 60.0)
        self._counted = now

    def _order(self, now: float) -> list[tuple[str, str]]:
        gone = [k for k, (_n, seen, held) in self._waiting.items()
                if now - seen > self._lapse * (HELD_LAPSES if held else 1)]
        for key in gone:
            del self._waiting[key]
        by_project: dict[str, list[tuple[str, str]]] = {}
        for key in sorted(self._waiting, key=lambda k: self._waiting[k][0]):
            by_project.setdefault(key[0], []).append(key)
        rounds = [(at, self._last.get(project, 0), self._waiting[key][0], key)
                  for project, keys in by_project.items() for at, key in enumerate(keys)]
        return [key for *_rest, key in sorted(rounds)]

    def _stand(self, key: tuple[str, str], now: float, *, held: bool) -> None:
        """`key` in the line, at its end when it was not there, and asked now."""
        if key not in self._waiting:
            self._arrived += 1
            self._waiting[key] = [self._arrived, now, held]
        self._waiting[key][1:] = [now, held]

    def arrive(self, project: str, comment: str, *, held: bool = False) -> None:
        """`comment` stands in the line from now, at the end of its project's, without asking for
        a turn yet: the look that read it calls this, in the order the comments were written.
        `held`: its project's cap keeps it on its card, with no workflow to take a turn. A comment
        already in the line keeps its place."""
        with self._lock:
            self._stand((project, comment), self._clock(), held=held)

    def _ask(self, project: str, comment: str, *, take: bool) -> int | None:
        """`comment` asks for its turn: None when it is its turn now — taken when `take` — and
        otherwise how many answers are ahead of it, those being answered included."""
        key = (project, comment)
        with self._lock:
            now = self._clock()
            self._count_turns(now)
            self._stand(key, now, held=False)
            line = self._order(now)
            # A COMMENT HELD ON ITS CARD IS PASSED OVER: it cannot take the turn, and a turn kept
            # for it would be another project's wait for one project's cap
            at = [k for k in line if not self._waiting[k][2]].index(key)
            free = self._slots - self._running
            if self._per_minute:
                # a hair over, so that turns counted in thirds of one add up to one
                free = min(free, int(self._turns + 1e-9))
            if at >= free:
                return self._running + line.index(key)
            if take:
                del self._waiting[key]
                self._running += 1
                self._served += 1
                self._last[project] = self._served
                if self._per_minute:
                    self._turns -= 1
            return None

    def enter(self, project: str, comment: str) -> int | None:
        """None when it is `comment`'s turn and it has a place now (`leave` gives the place back);
        otherwise how many answers are ahead of it, those being answered included — 0 for the
        first of the line waiting for the next turn of the pace."""
        return self._ask(project, comment, take=True)

    def waits(self, project: str, comment: str) -> int | None:
        """What `enter` would answer, and nothing taken: a comment asks this first, so that the
        many asks of a long line cost a look at the line and nothing else. It counts as asking:
        the comment keeps its place."""
        return self._ask(project, comment, take=False)

    def place(self, project: str, comment: str) -> tuple[int, float]:
        """Where `comment` stands, for what its person is told: how many answers are ahead of it
        (those being answered, and every comment before it in the order turns are given — of its
        own project and of the others), and in about how many seconds its own answer is there.

        THE SECONDS ARE COUNTED FROM WHAT IS AHEAD, never a fixed promise (people were told five
        to eight minutes for answers that took six seconds to three minutes): the later of the
        turn the pace gives it and the place the answers ahead leave it, each taking what the
        last ones measured here took (`ANSWER_SECONDS` before any was), and then its own answer.
        A comment not in the line yet stands in it from this call."""
        key = (project, comment)
        with self._lock:
            now = self._clock()
            self._count_turns(now)
            if key not in self._waiting:
                self._stand(key, now, held=False)
            # being told its place is being heard from: it does not lapse under this very read
            self._waiting[key][1] = now
            before = self._order(now).index(key)
            each = sum(self._took) / len(self._took) if self._took else ANSWER_SECONDS
            by_room = ((self._running + before) // self._slots) * each
            by_pace = 0.0
            if self._per_minute:
                by_pace = max(0.0, before + 1 - self._turns) * 60.0 / self._per_minute
            return self._running + before, max(by_room, by_pace) + each

    def leave(self, *, took: float | None = None) -> None:
        """The place `enter` gave is free again. `took`: the seconds the answer took to work out,
        which count in what the next person is told (`place`) — left out for a comment that
        turned out answered already and for a try that failed, which say nothing of how long an
        answer takes."""
        with self._lock:
            self._running = max(0, self._running - 1)
            if took is not None:
                self._took.append(max(0.0, took))

    def leave_the_line(self, project: str, comment: str) -> None:
        """A comment that will not ask again."""
        with self._lock:
            self._waiting.pop((project, comment), None)
