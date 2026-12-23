"""STOP: the turn a person ended, and the one thing that carries that to every place it must reach.

A product turn is a thread on the worker that asks a model, reads what it says and — only after —
stages and records. A person who presses Stop wants all of that to end where it is: the harness
process killed, nothing drafted, nothing staged, nothing written but the account that the turn was
stopped. A Python thread cannot be cancelled, so the turn carries ONE object everything checks:

  `TurnStop`   the flag, the box's own stop (`adapters/sandbox/stopping.Stop`, which kills the
               harness's whole process group and every descendant that carries its mark), and the
               words the person had already been shown (`shown`) — what the transcript keeps of an
               answer that was cut short.
  `holding`    installs it for the turn's thread, as `progress.reporting` installs a sink: the
               code deep inside the turn — the role's one `_ask`, the staging door — asks
               `checkpoint()` with no parameter threaded to it.
  `checkpoint` raises `TurnStopped` when a person stopped the turn, `TurnCancelled` when the
               turn was given up, and does nothing otherwise, and outside a turn.
  `wrote`      counts a write of the running turn, from the door it goes through (the product's
               record, the ledger, the message store, the plans, the cases, the card door, the
               knowledge inbox, the operators' notice, the documents a card delivers, `records
               move`, the door before the lane, an impediment's card — every door, as
               `tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py` walks them),
               from a confirmed act and each card of a batch, and once for a retried turn, which
               cannot rule a write out: what the line a stopped turn says reads, so it never says
               "nothing was recorded" after one. Free, and nothing, outside a turn.

`TurnStopped` IS A `BaseException`, as `JobStopped` is, and for its reason: the turn is full of
`except Exception` that keep a failed best-effort write from costing the answer, and a stop one of
them swallowed would carry on to the draft or the staged proposal it exists to prevent. Only
`engine.turn` catches it, and turns it into the stopped answer.

THE CLOCK STOPS A TURN TOO, AND SAYS SO (#1270). A turn has a time (`ends_within`), and one past it
was ended by the engine from outside: run again whole, beside the thread of the first, and then
answered "something broke on my side". The platform's own loop ends it now (`out_of_time`): the
same kill and the same checkpoints as a person's Stop, with `late` set, so the line says that it
took too long, what was already written and what to do. `left` is what the long work of a turn asks
before it starts another piece (a breakdown, its next card).

ONLY A PERSON'S STOP SAYS "STOPPED". The same object ends a turn nobody stopped: its activity was
cancelled (the turn's ceiling, a worker going down), and the harness must not run on for nobody.
That is `cancel`, not `request`: the kill is the same, and the turn then raises `TurnCancelled`,
which `engine.turn` answers with nothing: no "Stopped" line, in the conversation or in its
record, for a Stop nobody pressed. Whichever of the two comes first is what the turn was.

WHO CALLS WHICH: the activity's loop asks the conversation on its own short clock whether a
person made a stop and calls `request` (`activities._turning`); when the activity itself is
cancelled it calls `cancel`.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Iterator
from contextvars import ContextVar

from beeverforge.adapters.sandbox.stopping import Stop

#: How long one turn of a conversation may take, in seconds. NOT A SETTING: nobody waits longer for
#: one answer, and what takes longer (a breakdown) goes on in a workflow of its own.
TURN_SECONDS = 15 * 60


class TurnStopped(BaseException):
    """The turn was stopped by a person, and this step was not taken. See the module's note on why
    it is not an `Exception`."""

    def __init__(self, shown: str = "", late: bool = False) -> None:
        self.shown = shown
        #: nobody pressed Stop: the turn reached its time
        self.late = late
        super().__init__("the turn was stopped")


class TurnCancelled(BaseException):
    """The turn was given up and nobody pressed Stop (its activity was cancelled), and this step
    was not taken. A `BaseException` for `TurnStopped`'s reason."""

    def __init__(self, why: str = "") -> None:
        self.why = why
        super().__init__("the turn was cancelled")


class TurnStop:
    """One turn's stop. Thread-safe: `request` and `cancel` are called from the activity's loop,
    and everything else from the turn's thread."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._gone = threading.Event()
        self._lock = threading.Lock()
        self.by = ""
        self.why = ""
        self.late = False
        self._writes = 0
        self._done: list[str] = []
        self._ends: float | None = None
        #: the box's stop: what the adapter lends to the box that runs the harness. Requested with
        #: this one — a command the box starts after the request is killed as it is adopted. LENT,
        #: so each command it is lent to gets a temporary directory of this turn's own.
        self.box = Stop()
        self.box.lent = True
        self._shown = ""

    @property
    def requested(self) -> bool:
        """Whether a PERSON ended the turn. A cancellation is not this."""
        return self._event.is_set()

    @property
    def cancelled(self) -> bool:
        """Whether the turn was given up with nobody pressing Stop."""
        return self._gone.is_set()

    def is_set(self) -> bool:
        """Whether the turn is over, either way. Read as an `Event` is, so a wait for a slot
        (`cap.Ceiling.hold`) can be given this."""
        return self._event.is_set() or self._gone.is_set()

    def request(self, by: str = "") -> None:
        """A person ended the turn: set the flag and kill what the harness started. Idempotent,
        and it changes nothing of a turn already cancelled."""
        self._end(self._event, "stopped by a person", by=by)

    def out_of_time(self) -> None:
        """The turn reached its time and has not ended: the same end as a person's Stop, said as
        what it is. Idempotent, and it changes nothing of a turn that is over."""
        self.late = not self.is_set()
        self.request("the clock")

    def ends_within(self, seconds: float) -> None:
        """The turn has this long from now."""
        self._ends = time.monotonic() + seconds

    def left(self) -> float | None:
        """Seconds the turn still has, or None for one with no time of its own."""
        return None if self._ends is None else self._ends - time.monotonic()

    def cancel(self, why: str = "") -> None:
        """The turn was given up and NOBODY PRESSED STOP: the same kill, and a turn that will not
        say it was stopped. Idempotent, and it changes nothing of a turn a person already ended."""
        self._end(self._gone, "the turn was cancelled", why=why)

    def _end(self, flag: threading.Event, reason: str, *, by: str = "", why: str = "") -> None:
        with self._lock:
            first = not self.is_set()
            if first:
                self.by, self.why = by, why
                flag.set()
        # outside the lock: the kill sweeps `/proc` and takes the box's own
        self.box.request(reason if first else "")

    def wrote(self, what: str = "") -> None:
        """One write of this turn's, or one it cannot rule out; `what` names it for the person (a
        card's number, a requirement's), when whoever wrote it knows."""
        with self._lock:
            self._writes += 1
            if what and what not in self._done:
                self._done.append(what)

    @property
    def done(self) -> list[str]:
        """What this turn wrote that has a name, in the order it was written."""
        with self._lock:
            return list(self._done)

    @property
    def writes(self) -> int:
        """How many writes of this turn's were counted so far."""
        with self._lock:
            return self._writes

    def shown_now(self, text: str) -> None:
        """What the person has been shown so far — kept whole, not throttled."""
        with self._lock:
            self._shown = text

    @property
    def shown(self) -> str:
        with self._lock:
            return self._shown


_CURRENT: ContextVar[TurnStop | None] = ContextVar("beeverforge_turn_stop", default=None)


@contextlib.contextmanager
def holding(turn: TurnStop | None) -> Iterator[None]:
    """`turn` is the stop of everything run inside this block, and of nothing after it."""
    token = _CURRENT.set(turn)
    try:
        yield
    finally:
        _CURRENT.reset(token)


def current() -> TurnStop | None:
    return _CURRENT.get()


def left() -> float | None:
    """Seconds the running turn still has (`TurnStop.left`); None outside one."""
    turn = _CURRENT.get()
    return turn.left() if turn is not None else None


def wrote(what: str = "") -> None:
    """A WRITE OF THE RUNNING TURN'S SUCCEEDED (#1016): counted on its stop, so the line a stopped
    turn says knows. Called where a write succeeds, whoever asked for it; nothing outside a turn."""
    turn = _CURRENT.get()
    if turn is not None:
        turn.wrote(what)


def checkpoint() -> None:
    """Raise `TurnStopped` when a person stopped this thread's turn, `TurnCancelled` when the turn
    was given up. Free otherwise."""
    turn = _CURRENT.get()
    if turn is None:
        return
    if turn.requested:
        raise TurnStopped(turn.shown, turn.late)
    if turn.cancelled:
        raise TurnCancelled(turn.why)
