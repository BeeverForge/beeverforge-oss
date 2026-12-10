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
  `checkpoint` raises `TurnStopped` when the turn was stopped, and does nothing otherwise, and
               outside a turn.

`TurnStopped` IS A `BaseException`, as `JobStopped` is, and for its reason: the turn is full of
`except Exception` that keep a failed best-effort write from costing the answer, and a stop one of
them swallowed would carry on to the draft or the staged proposal it exists to prevent. Only
`engine.turn` catches it, and turns it into the stopped answer.

WHO CALLS `request`: the activity's loop, which asks the conversation on its own short clock
whether a stop was made (`activities._turning`) and, when the activity itself is cancelled, the
same; and the box's own `Stop`, which it carries into the kill.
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


class TurnStop:
    """One turn's stop. Thread-safe: `request` is called from the activity's loop, and everything
    else from the turn's thread."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self.by = ""
        #: the box's stop: what the adapter lends to the box that runs the harness. Requested with
        #: this one — a command the box starts after the request is killed as it is adopted.
        self.box = Stop()
        self._shown = ""

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    def is_set(self) -> bool:
        """Read as an `Event` is, so a wait for a slot (`cap.Ceiling.hold`) can be given this."""
        return self.requested

    def request(self, by: str = "") -> None:
        """End the turn: set the flag and kill what the harness started. Idempotent."""
        with self._lock:
            first = not self._event.is_set()
            if first:
                self.by = by
                self._event.set()
        # outside the lock: the kill sweeps `/proc` and takes the box's own
        self.box.request("stopped by a person" if first else "")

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


def checkpoint() -> None:
    """Raise `TurnStopped` when this thread's turn was stopped. Free otherwise."""
    turn = _CURRENT.get()
    if turn is not None and turn.requested:
        raise TurnStopped(turn.shown)
