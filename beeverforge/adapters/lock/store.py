"""The `shared` lock kind: a lease in a directory every host of the deployment sees.

WHY IT HOLDS ACROSS HOSTS. `file` (`file.py`) is a `flock` on one host's kernel: two machines do
not share that lock. This kind's exclusion is the `rename` of a directory on a shared filesystem,
which refuses one that is not empty — the holder's identity, a token in `owner.json`, is written
inside before the rename, so the lock never exists without it — renewed while the lock is
held. A holder that dies stops renewing; past the lease another host
claims the stale directory with an exclusive file inside it, renames it aside and takes the lock,
so a contender that saw an old lease never clears a new holder's. The directory is selected by
`BEEVERFORGE_LOCK_STORE`, a path every host must see; a deployment that sets
`BEEVERFORGE_LOCK=shared` without it is refused by name.

KEYED BY THE CALLER'S KEY, NOT BY THE LOCAL PATH. A product's semaphore passes `product:<key>`,
so two hosts with different journal roots still share one lock for one product.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import shutil
import threading
import time
import uuid
from pathlib import Path

from beeverforge.adapters.lock.base import Waited, _claim, _drop, _found

log = logging.getLogger("beeverforge.adapters.lock.store")

#: How long a lease lasts without a renewal, and how often the holder renews it. A lock is held for
#: seconds (a comparison and a push); a holder that dies stops renewing and is let go within the
#: lease, rather than holding every host for ever.
LEASE_SECONDS = 120.0
POLL_SECONDS = 0.05
#: How long a lock directory with no readable owner file is given to its creator to write one.
CREATING_SECONDS = 5.0

OWNER_FILE = "owner.json"
#: The claim a clearer writes inside a stale lock directory, so one contender clears it and a
#: new holder cannot take the directory while it is being cleared.
CLEARING = ".clearing"


class SharedStoreLock:
    """An exclusive lock on a key in a directory every host sees; `acquire` raises `Waited`."""

    def __init__(self, path: Path | str, *, key: str = "", root: Path | str) -> None:
        self.path = str(path)
        self.root = Path(root)
        identity = key or str(path)
        digest = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        self._dir = self.root / "locks" / f"{digest}.lock"
        self._guard_key = f"store:{self.root.resolve()}:{digest}"
        self._token = uuid.uuid4().hex
        self._stop: threading.Event | None = None
        self._renewer: threading.Thread | None = None

    def held_here(self) -> bool:
        guard = _found(self._guard_key)
        return guard is not None and guard.owner == threading.get_ident()

    def acquire(self, *, timeout: float) -> None:
        guard = _claim(self._guard_key)
        me = threading.get_ident()
        if guard.owner == me:
            guard.depth += 1
            _drop(self._guard_key, guard)  # the hold already claims it
            return
        started = time.monotonic()
        if not guard.mutex.acquire(timeout=max(0.0, timeout)):
            _drop(self._guard_key, guard)
            raise Waited(self.path, time.monotonic() - started)
        try:
            self._take(started, timeout)
        except BaseException:
            guard.mutex.release()
            _drop(self._guard_key, guard)
            raise
        guard.owner, guard.depth, guard.handle = me, 1, self._dir

    def _take(self, started: float, timeout: float) -> None:
        self._dir.parent.mkdir(parents=True, exist_ok=True)
        while True:
            if not self._dir.exists():
                if self._create():
                    self._start_renewer()
                    return
            elif self._stale() and self._clear_stale():
                continue
            spent = time.monotonic() - started
            if spent >= timeout:
                raise Waited(self.path, spent)
            time.sleep(POLL_SECONDS)

    def _create(self) -> bool:
        """Put the lock's directory in place with its owner already in it; `False` when another
        holder's is there. A directory made first and filled after could be judged ownerless in
        between and cleared, by a contender that had seen the one before it expire."""
        staged = self._dir.with_name(f"{self._dir.name}.new.{uuid.uuid4().hex}")
        staged.mkdir()
        try:
            self._write_owner(time.time() + LEASE_SECONDS, staged)
            os.rename(staged, self._dir)
        except OSError:
            shutil.rmtree(staged, ignore_errors=True)
            if self._dir.exists():
                return False
            raise
        return True

    def _owner(self) -> dict | None:
        try:
            data = json.loads((self._dir / OWNER_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def _expired(self, owner: dict) -> bool:
        try:
            return float(owner.get("expires", 0.0)) <= time.time()
        except (TypeError, ValueError):
            return True

    def _stale(self) -> bool:
        owner = self._owner()
        if owner is not None:
            return self._expired(owner)
        try:
            # a directory whose creator died between mkdir and writing owner.json
            return time.time() - self._dir.stat().st_mtime >= CREATING_SECONDS
        except OSError:
            return False

    def _still_stale(self) -> bool:
        owner = self._owner()
        return True if owner is None else self._expired(owner)

    def _claim_clearing(self) -> Path | None:
        claim = self._dir / CLEARING
        try:
            fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                if time.time() - claim.stat().st_mtime < CREATING_SECONDS:
                    return None
                claim.unlink(missing_ok=True)
            except OSError:
                return None
            try:
                fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except OSError:
                return None
        except OSError:
            return None
        os.close(fd)
        return claim

    def _clear_stale(self) -> bool:
        claim = self._claim_clearing()
        if claim is None:
            return False
        # The directory claimed is the one judged stale; no other clearer can be in it and a new
        # holder cannot mkdir it while it exists. If its owner was renewed in between, leave it.
        if not self._still_stale():
            claim.unlink(missing_ok=True)
            return False
        stale = self._dir.with_name(f"{self._dir.name}.stale.{uuid.uuid4().hex}")
        try:
            os.rename(self._dir, stale)
        except OSError:
            return False
        shutil.rmtree(stale, ignore_errors=True)
        return True

    def _write_owner(self, expires: float, directory: Path | None = None) -> None:
        directory = directory or self._dir
        tmp = directory / f".owner.{uuid.uuid4().hex}.tmp"
        tmp.write_text(json.dumps({"token": self._token, "expires": expires}), encoding="utf-8")
        os.replace(tmp, directory / OWNER_FILE)

    def _start_renewer(self) -> None:
        stop = threading.Event()
        self._stop = stop
        every = max(0.05, LEASE_SECONDS / 3)

        def renew() -> None:
            expires = time.time() + LEASE_SECONDS
            while not stop.wait(every):
                owner = self._owner()
                if owner is not None and owner.get("token") != self._token:
                    break
                if owner is not None:
                    try:
                        renewed = time.time() + LEASE_SECONDS
                        self._write_owner(renewed)
                        expires = renewed
                        continue
                    except OSError as exc:
                        log.warning("the lease of %s was not renewed (%s); asking again",
                                    self.path, exc)
                # a share that did not answer is asked again for as long as the lease lasts
                if time.time() >= expires:
                    break
            else:
                return
            log.error("BEEVERFORGE_LOCK_LEASE_LOST %s: this holder no longer has the lock and "
                      "another host may take it", self.path)

        thread = threading.Thread(target=renew, name="shared-lock-renew", daemon=True)
        self._renewer = thread
        thread.start()

    def release(self) -> None:
        guard = _found(self._guard_key)
        if guard is None or guard.owner != threading.get_ident():
            raise RuntimeError(f"{self.path} released by a thread that does not hold it")
        guard.depth -= 1
        if guard.depth:
            return
        if self._stop is not None:
            self._stop.set()
        if self._renewer is not None:
            self._renewer.join(timeout=1.0)
        try:
            owner = self._owner()
            if owner is not None and owner.get("token") == self._token:
                trash = self._dir.with_name(f"{self._dir.name}.released.{uuid.uuid4().hex}")
                try:
                    os.rename(self._dir, trash)
                except OSError:
                    pass
                else:
                    shutil.rmtree(trash, ignore_errors=True)
        finally:
            guard.handle = None
            guard.owner = None
            guard.mutex.release()
            _drop(self._guard_key, guard)
            self._stop = None
            self._renewer = None

    @contextlib.contextmanager
    def held(self, *, timeout: float):
        self.acquire(timeout=timeout)
        try:
            yield self
        finally:
            self.release()
