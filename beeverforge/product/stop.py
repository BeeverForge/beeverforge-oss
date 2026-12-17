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
from collections.abc import Iterator
from contextvars import ContextVar

from beeverforge.adapters.sandbox.stopping import Stop


class TurnStopped(BaseException):
    """The turn was stopped by a person, and this step was not taken. See the module's note on why
    it is not an `Exception`."""

    def __init__(self, shown: str = "") -> None:
        self.shown = shown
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
        self._writes = 0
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

    def wrote(self) -> None:
        """One write of this turn's, or one it cannot rule out."""
        with self._lock:
            self._writes += 1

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


def wrote() -> None:
    """A WRITE OF THE RUNNING TURN'S SUCCEEDED (#1016): counted on its stop, so the line a stopped
    turn says knows. Called where a write succeeds, whoever asked for it; nothing outside a turn."""
    turn = _CURRENT.get()
    if turn is not None:
        turn.wrote()


def checkpoint() -> None:
    """Raise `TurnStopped` when a person stopped this thread's turn, `TurnCancelled` when the turn
    was given up. Free otherwise."""
    turn = _CURRENT.get()
    if turn is None:
        return
    if turn.requested:
        raise TurnStopped(turn.shown)
    if turn.cancelled:
        raise TurnCancelled(turn.why)
