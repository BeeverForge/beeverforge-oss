"""The public door to the lock port: every lock the deployed processes take goes through here,
never through a kind directly (the standalone box test plugin keeps its own lock).

`lock_for` (a named lock) and `lock_beside` (the sibling of a data file) dispatch on
`BEEVERFORGE_LOCK` through `adapters/lock/registry.py`. A caller that passes `key` gives the lock an
identity independent of the local path, which is what the product's semaphore does across hosts.
"""

from __future__ import annotations

from beeverforge.adapters.lock.base import Lock, Waited
from beeverforge.adapters.lock.registry import build_lock, kind


def lock_for(path, *, key: str = "", kind: str | None = None) -> Lock:
    """The configured lock for `path` (its identity `key` when given, else the path)."""
    return build_lock(path, key=key, kind=kind)


def lock_beside(path, *, key: str = "", kind: str | None = None) -> Lock:
    """The sibling lock of a data file — `cases.json` → `cases.json.lock`."""
    return lock_for(f"{path}.lock", key=key, kind=kind)


__all__ = ["Lock", "Waited", "build_lock", "kind", "lock_beside", "lock_for"]
