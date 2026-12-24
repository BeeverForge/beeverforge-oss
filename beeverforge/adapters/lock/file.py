"""The `file` lock kind: `flock` on a file every thread and every process on one host agrees on.

WHY `flock` AND NOT `fcntl.lockf`. A POSIX record lock belongs to the PROCESS: two threads of one
worker — which runs eight activities at once — would both "hold" it, and the lock would guard
nothing between the two conversations it exists for. `flock` belongs to the open file
description, so each acquisition opens the file afresh and two threads contend exactly as two
processes do. The kernel holds it on the inode, so it also holds across the worker's and the
panel's containers where they share the volume (compose mounts one), and it is released by the
kernel when a holder dies: a process killed mid-write leaves no lock behind for anyone to clear.

WHY A THREAD LOCK IN FRONT OF IT. Threads of one process queue on a `threading.Lock` with a real
timeout instead of polling the file; only the thread at the head polls. It also makes the lock
RE-ENTRANT for its holder, which `flock` alone cannot be: a second open of the same file by the
thread that already holds it would wait for itself until the timeout.

A SIBLING LOCK FILE, NEVER THE FILE BEING WRITTEN. The data file is replaced on every write, and a
lock held on a replaced inode protects nothing (`registry.py::_locked` says the same).

WHAT IT DOES NOT DO: hold across HOSTS. `shared` (`store.py`) is the kind a deployment whose writers
span machines selects.
"""

from __future__ import annotations

import contextlib
import fcntl
import threading
import time
from pathlib import Path

from beeverforge.adapters.lock.base import Waited, _claim, _drop, _found

#: How often the thread at the head of the queue asks the file again. Short, because a hold is a
#: comparison and a push — seconds — and the waiter should not add a noticeable fraction to it.
POLL_SECONDS = 0.05


class FileLock:
    """An exclusive lock on `path`, for threads and processes alike. `acquire` raises `Waited`."""

    def __init__(self, path: Path | str) -> None:
        self.path = str(path)

    def held_here(self) -> bool:
        """Whether the CALLING thread holds it."""
        guard = _found(self.path)
        return guard is not None and guard.owner == threading.get_ident()

    def acquire(self, *, timeout: float) -> None:
        guard = _claim(self.path)
        me = threading.get_ident()
        if guard.owner == me:
            guard.depth += 1
            _drop(self.path, guard)  # the hold already claims it
            return
        started = time.monotonic()
        if not guard.mutex.acquire(timeout=max(0.0, timeout)):
            _drop(self.path, guard)
            raise Waited(self.path, time.monotonic() - started)
        try:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            # "a": never truncate — the file holds nothing, but a mode that truncates on open is
            # one edit away from somebody using it to hold something
            handle = open(self.path, "a")  # noqa: SIM115 — closed by `release`, not by a block
            try:
                while True:
                    try:
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        spent = time.monotonic() - started
                        if spent >= timeout:
                            raise Waited(self.path, spent) from None
                        time.sleep(POLL_SECONDS)
            except BaseException:
                handle.close()
                raise
        except BaseException:
            guard.mutex.release()
            _drop(self.path, guard)
            raise
        guard.owner, guard.depth, guard.handle = me, 1, handle

    def release(self) -> None:
        guard = _found(self.path)
        if guard is None or guard.owner != threading.get_ident():
            raise RuntimeError(f"{self.path} released by a thread that does not hold it")
        guard.depth -= 1
        if guard.depth:
            return
        handle, guard.handle, guard.owner = guard.handle, None, None
        try:
            fcntl.flock(handle, fcntl.LOCK_UN)
        finally:
            handle.close()
            guard.mutex.release()
            _drop(self.path, guard)

    @contextlib.contextmanager
    def held(self, *, timeout: float):
        self.acquire(timeout=timeout)
        try:
            yield self
        finally:
            self.release()
