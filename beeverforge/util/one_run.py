"""What one run was told, remembered until that run ends and by nobody else.

THE DOCTOR'S CHECKS EACH ASK FOR WHAT THEY NEED, and a dozen of them need the code: each brought
the checkout up again, asked the remote for the same branch's head again, and on a deployment that
mints its credential minted another token to ask with. Thirteen questions in one run over a project
registered by its address, a second or more each against a hosted forge.

THE MEMORY BELONGS TO THE RUN, NEVER TO THE PROCESS. The server and the worker live for weeks and
run doctors in threads that overlap. A run is a context variable, so another thread has its own or
none, and a job, which is in no run, asks every question itself as it always did. A thread started
with the run's context may outlive it (`util/beside.py`): once the run has ended nothing answers
from it. So an answer is never older than the run that uses it.

AN ANSWER IS KEPT, AN EXCEPTION IS NOT: the one who asks next asks for itself."""

from __future__ import annotations

import threading
from collections.abc import Callable, Hashable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class _Run:
    def __init__(self) -> None:
        self.ended = False
        self._told: dict[Hashable, object] = {}
        self._asking: dict[Hashable, threading.Lock] = {}

    def once[T](self, what: Hashable, ask: Callable[[], T]) -> T:
        with self._asking.setdefault(what, threading.Lock()):   # one asks, and the others wait
            if what not in self._told:
                self._told[what] = ask()
            return self._told[what]


_RUN: ContextVar[_Run | None] = ContextVar("beeverforge_one_run", default=None)


@contextmanager
def one_run() -> Iterator[None]:
    """A run of its own, also inside another one: what an outer run was told is older than this."""
    run = _Run()
    token = _RUN.set(run)
    try:
        yield
    finally:
        run.ended = True
        _RUN.reset(token)


def running() -> bool:
    run = _RUN.get()
    return run is not None and not run.ended


def once[T](what: Hashable, ask: Callable[[], T]) -> T:
    """`ask()`, or what this run was already told of `what`. Outside a run, exactly `ask()`."""
    run = _RUN.get()
    return ask() if run is None or run.ended else run.once(what, ask)


__all__ = ["once", "one_run", "running"]
