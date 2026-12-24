"""The lock port and the pieces both kinds share: the refusal a timeout raises, the protocol and
the in-process guard that queues threads and makes a lock re-entrant for its holder.

A LOCK IS BORN WITH TWO KINDS (ADR-0022): `file`, today's `flock` on one host and the default,
and `shared`, a lease in a directory every host of the deployment sees. Every lock the deployed
processes take goes through `beeverforge.locks::lock_for` / `lock_beside`, never by importing a
kind; the one standalone exception is the pytest plugin copied into a client's box
(`beeverforge/orchestrator/session_guard.py`), where the core package may not be importable.
"""

from __future__ import annotations

import contextlib
import threading
from typing import Protocol, runtime_checkable


class Waited(TimeoutError):
    """The lock was not had within the timeout. `waited` is how long was spent asking."""

    def __init__(self, path: str, waited: float) -> None:
        super().__init__(f"{path} was held by somebody else for the whole {waited:.1f}s waited")
        self.path = path
        self.waited = waited


@runtime_checkable
class Lock(Protocol):
    """What every kind answers: an exclusive hold, a timeout that speaks, and re-entry on the
    thread that already holds it."""

    path: str

    def held_here(self) -> bool:
        """Whether the CALLING thread holds it."""
        ...

    def acquire(self, *, timeout: float) -> None:
        """Take it, or raise `Waited` after `timeout` seconds."""
        ...

    def release(self) -> None:
        """Let it go; raises when the calling thread does not hold it."""
        ...

    def held(self, *, timeout: float):
        """Context manager around `acquire` and `release`."""
        ...


class _Guard:
    """One lock as THIS process holds it: which thread, how deeply, on which backend state."""

    __slots__ = ("depth", "handle", "mutex", "owner", "users")

    def __init__(self) -> None:
        self.mutex = threading.Lock()
        self.owner: int | None = None
        self.depth = 0
        self.handle = None
        self.users = 0


#: One guard per lock some thread of this process holds or waits for, and none otherwise: there is
#: a lock per conversation, so a guard kept after its last user would grow with traffic.
_GUARDS: dict[str, _Guard] = {}
_GUARDS_LOCK = threading.Lock()


def _claim(path: str) -> _Guard:
    """The guard of `path`, kept until the matching `_drop`."""
    with _GUARDS_LOCK:
        guard = _GUARDS.get(path)
        if guard is None:
            guard = _GUARDS[path] = _Guard()
        guard.users += 1
        return guard


def _drop(path: str, guard: _Guard) -> None:
    with _GUARDS_LOCK:
        guard.users -= 1
        if not guard.users:
            del _GUARDS[path]


def _found(path: str) -> _Guard | None:
    """The guard of `path` while somebody uses it, without claiming it."""
    with _GUARDS_LOCK:
        return _GUARDS.get(path)


def held_context(lock: Lock, timeout: float):
    """`lock` held around a block, released on every way out."""
    lock.acquire(timeout=timeout)
    try:
        yield lock
    finally:
        lock.release()


held = contextlib.contextmanager(held_context)
