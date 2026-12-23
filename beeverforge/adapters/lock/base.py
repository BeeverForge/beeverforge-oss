"""The lock port and the pieces both kinds share: the refusal a timeout raises, the protocol and
the in-process guard that queues threads and makes a lock re-entrant for its holder.

A LOCK IS BORN WITH TWO KINDS (ADR-0022): `file`, today's `flock` on one host and the default,
and `shared`, a lease in a directory every host of the deployment sees. Every lock in the core
takes its lock through `beeverforge.locks::lock_for` / `lock_beside`, never by importing a kind.
"""

from __future__ import annotations

import threading
import weakref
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

    __slots__ = ("__weakref__", "depth", "handle", "mutex", "owner")

    def __init__(self) -> None:
        self.mutex = threading.Lock()
        self.owner: int | None = None
        self.depth = 0
        self.handle = None


#: One guard per lock some object of this process stands for: it goes with the last of them, since
#: a conversation has a lock of its own and a deployment has as many of those as people start.
_GUARDS: weakref.WeakValueDictionary[str, _Guard] = weakref.WeakValueDictionary()
_GUARDS_LOCK = threading.Lock()


def _guard(path: str) -> _Guard:
    with _GUARDS_LOCK:
        guard = _GUARDS.get(path)
        if guard is None:
            guard = _GUARDS[path] = _Guard()
        return guard
