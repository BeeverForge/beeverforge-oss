"""The `shared` lock kind: a lease in a directory every host of the deployment sees.

WHY IT HOLDS ACROSS HOSTS. `file` (`file.py`) is a `flock` on one host's kernel: two machines do
not share that lock. This kind's exclusion is ONE RENAME on a shared filesystem: the holder makes a
directory of its own, writes who it is and until when in it, and renames it to the lock's name,
which fails while another's stands there. So the lock is never seen without its owner. The
directory is selected by `BEEVERFORGE_LOCK_STORE`; a deployment that sets `BEEVERFORGE_LOCK=shared`
without it is refused by name.

A HOLDER THAT DIED HOLDS NOTHING FOR EVER. The holder renews its lease while it works; past the
lease of one that stopped, whoever waits puts its directory aside and takes the lock. One waiter at
a time does that, and it looks at what it put aside: a lock another host took meanwhile is put back.
The lease is a time of day, so the hosts' clocks must agree within `LEASE_SECONDS - RENEW_SECONDS`.

A HOLDER WHOSE LEASE WAS LOST IS TOLD OF IN THE LOG (`BEEVERFORGE_LOCK_LOST`): its work cannot be
taken back from here, and an operator who reads two writers' work in one place must find why.

KEYED BY THE CALLER'S KEY, NOT BY THE LOCAL PATH. A product's semaphore passes `product:<key>`,
so two hosts with different journal roots still share one lock for one product.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from beeverforge.adapters.lock.base import Waited, _guard

log = logging.getLogger("beeverforge.adapters.lock.store")

#: How long a lease lasts without a renewal, and how often its holder renews it. Shorter than the
#: callers' own waits (the semaphore's is 45 s, the registry's 60 s), so most of those who find a
#: dead host's lock outwait it rather than being refused.
LEASE_SECONDS = 40.0
RENEW_SECONDS = 10.0
POLL_SECONDS = 0.05
#: How long whoever puts a dead lock aside may take before another may do it: three renames.
BREAKING_SECONDS = 5.0

OWNER_FILE = "owner.json"

#: What a filesystem answers to a rename onto a directory that is there and not empty.
_ANOTHERS_STANDS_THERE = (errno.EEXIST, errno.ENOTEMPTY, errno.EACCES)


class _Lease:
    """What the thread that holds the lock holds: kept with the process's guard, so whichever
    object the lock is released through lets the same lease go."""

    __slots__ = ("lost", "renewer", "stop", "token")

    def __init__(self, token: str) -> None:
        self.token = token
        self.stop = threading.Event()
        self.renewer: threading.Thread | None = None
        self.lost = False


def _owner(where: Path) -> dict | None:
    """Who holds `where` and until when; None when it says nothing readable."""
    try:
        data = json.loads((where / OWNER_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_owner(where: Path, token: str) -> None:
    coming = where / f".owner.{uuid.uuid4().hex}.tmp"
    coming.write_text(json.dumps({"token": token, "expires": time.time() + LEASE_SECONDS}),
                      encoding="utf-8")
    os.replace(coming, where / OWNER_FILE)


def _dead(where: Path) -> bool:
    """Whether the holder of `where` stopped renewing. One whose owner cannot be read is judged by
    when it was last touched: a share that hiccups is not a dead host."""
    owner = _owner(where)
    try:
        if owner is not None:
            return float(owner.get("expires", 0.0)) <= time.time()
        return time.time() - where.stat().st_mtime >= LEASE_SECONDS
    except (TypeError, ValueError):
        return True
    except OSError:
        return False


class SharedStoreLock:
    """An exclusive lock on a key in a directory every host sees; `acquire` raises `Waited`."""

    def __init__(self, path: Path | str, *, key: str = "", root: Path | str) -> None:
        self.path = str(path)
        self.root = Path(root)
        digest = hashlib.sha256((key or str(path)).encode("utf-8")).hexdigest()
        self._dir = self.root / "locks" / f"{digest}.lock"
        self._guard = _guard(f"store:{self.root.resolve()}:{digest}")

    def held_here(self) -> bool:
        return self._guard.owner == threading.get_ident()

    def acquire(self, *, timeout: float) -> None:
        guard = self._guard
        me = threading.get_ident()
        if guard.owner == me:
            guard.depth += 1
            return
        started = time.monotonic()
        if not guard.mutex.acquire(timeout=max(0.0, timeout)):
            raise Waited(self.path, time.monotonic() - started)
        try:
            lease = self._take(started, timeout)
        except BaseException:
            guard.mutex.release()
            raise
        guard.owner, guard.depth, guard.handle = me, 1, lease

    def _take(self, started: float, timeout: float) -> _Lease:
        self._dir.parent.mkdir(parents=True, exist_ok=True)
        while True:
            if not self._dir.exists() or (_dead(self._dir) and self._put_aside_the_dead()):
                lease = self._claim()
                if lease is not None:
                    return lease
            spent = time.monotonic() - started
            if spent >= timeout:
                raise Waited(self.path, spent)
            time.sleep(POLL_SECONDS)

    def _claim(self) -> _Lease | None:
        """The lock as this holder's, or None when another's stands there."""
        lease = _Lease(uuid.uuid4().hex)
        mine = self._dir.with_name(f"{self._dir.name}.{lease.token}.mine")
        try:
            mine.mkdir()
            _write_owner(mine, lease.token)
        except OSError:
            shutil.rmtree(mine, ignore_errors=True)
            raise
        try:
            os.rename(mine, self._dir)
        except OSError as exc:
            shutil.rmtree(mine, ignore_errors=True)
            # A SHARE MAY DO THE RENAME AND LOSE THE ANSWER: whose name stands there says it
            if (_owner(self._dir) or {}).get("token") != lease.token:
                if exc.errno in _ANOTHERS_STANDS_THERE or self._dir.exists():
                    return None
                raise
        lease.renewer = threading.Thread(target=self._renew, args=(lease,), daemon=True,
                                         name="shared-lock-renew")
        lease.renewer.start()
        return lease

    def _put_aside_the_dead(self) -> bool:
        """Whether the dead holder's directory was put aside, by one waiter at a time."""
        breaking = self._dir.with_name(f"{self._dir.name}.breaking")
        try:
            breaking.mkdir()
        except OSError:
            with contextlib.suppress(OSError):  # …whose maker died there too
                if time.time() - breaking.stat().st_mtime >= BREAKING_SECONDS:
                    breaking.rmdir()
            return False
        aside = self._dir.with_name(f"{self._dir.name}.{uuid.uuid4().hex}.aside")
        try:
            if not _dead(self._dir):  # another put it aside, and a third took the lock
                return False
            os.rename(self._dir, aside)
            if not _dead(aside):
                os.rename(aside, self._dir)
                return False
        except OSError as exc:
            log.warning("the lock %s of a holder that stopped could not be put aside (%s)",
                        self.path, exc)
            shutil.rmtree(aside, ignore_errors=True)
            return False
        finally:
            with contextlib.suppress(OSError):
                breaking.rmdir()
        log.warning("BEEVERFORGE_LOCK_EXPIRED %s was held by somebody who stopped renewing it; it "
                    "was let go", self.path)
        shutil.rmtree(aside, ignore_errors=True)
        return True

    def _renew(self, lease: _Lease) -> None:
        good_until = time.monotonic() + LEASE_SECONDS
        while not lease.stop.wait(RENEW_SECONDS):
            owner = _owner(self._dir)
            try:
                if owner is None:
                    raise OSError("its owner could not be read")
                if owner.get("token") == lease.token:
                    _write_owner(self._dir, lease.token)
                    good_until = time.monotonic() + LEASE_SECONDS
                    continue
                why = "another host took it"
            except OSError as exc:  # the share may answer again before the lease ends
                if time.monotonic() < good_until:
                    continue
                why = str(exc)
            lease.lost = True
            log.error("BEEVERFORGE_LOCK_LOST %s is no longer held by the work that took it, which "
                      "goes on: another may write at the same time (%s)", self.path, why)
            return

    def release(self) -> None:
        guard = self._guard
        if guard.owner != threading.get_ident():
            raise RuntimeError(f"{self.path} released by a thread that does not hold it")
        guard.depth -= 1
        if guard.depth:
            return
        lease, guard.handle, guard.owner = guard.handle, None, None
        try:
            lease.stop.set()
            lease.renewer.join(timeout=RENEW_SECONDS)
            if (_owner(self._dir) or {}).get("token") == lease.token:
                gone = self._dir.with_name(f"{self._dir.name}.{lease.token}.gone")
                try:
                    os.rename(self._dir, gone)
                except OSError as exc:
                    log.warning("the lock %s could not be let go (%s); it is free when its lease "
                                "ends, in %.0f s at most", self.path, exc, LEASE_SECONDS)
                else:
                    shutil.rmtree(gone, ignore_errors=True)
        finally:
            guard.mutex.release()

    @contextlib.contextmanager
    def held(self, *, timeout: float):
        self.acquire(timeout=timeout)
        try:
            yield self
        finally:
            self.release()
