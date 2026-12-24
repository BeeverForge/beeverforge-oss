"""Which lock kind a deployment uses — from configuration, never from an import (ADR-0022).

`BEEVERFORGE_LOCK` names the kind: `file` (unset means this — today's `flock` on one host) or
`shared` (a lease in `BEEVERFORGE_LOCK_STORE`, a directory every host sees). An unknown kind
RAISES naming what is known; a stranger's row joins through the `lock.<kind>` entry point
(`plugins.py`). Built-ins win a collision, as on every axis.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from beeverforge import plugins
from beeverforge.adapters.lock.base import Lock
from beeverforge.adapters.lock.file import FileLock
from beeverforge.adapters.lock.store import SharedStoreLock

#: The entry-point axis name: `lock.<kind>` — a builder `build(path, key=...) -> Lock`.
AXIS = "lock"

#: The deployment's choice of kind, and what it is when nobody chose.
KIND_ENV = "BEEVERFORGE_LOCK"
DEFAULT_KIND = "file"

#: The directory every host sees, read only by the `shared` kind.
STORE_ENV = "BEEVERFORGE_LOCK_STORE"


def _file(path, *, key: str = "") -> Lock:
    return FileLock(path)


def _shared(path, *, key: str = "") -> Lock:
    root = (os.environ.get(STORE_ENV) or "").strip()
    if not root:
        raise ValueError(
            f"the lock kind 'shared' needs {STORE_ENV}: name a directory every host of this "
            f"deployment sees (a shared volume), or unset {KIND_ENV} to use the local file lock")
    return SharedStoreLock(path, key=key, root=root)


#: kind → builder, `build(path, key=...) -> Lock`. Every row the platform ships; an add-on's join
#: through the entry point, and a built-in wins a collision (`plugins.builder`).
LOCKS: dict[str, Callable[..., object]] = {
    "file": _file,
    "shared": _shared,
}


def kind() -> str:
    return (os.environ.get(KIND_ENV) or "").strip().lower() or DEFAULT_KIND


def build_lock(path, *, key: str = "", kind: str | None = None) -> Lock:
    """The row `kind` (the configured one when None) as a lock — `ValueError` for a row nobody
    knows, naming the kinds that are known."""
    chosen = (kind or globals()["kind"]()).strip().lower()
    builder = LOCKS.get(chosen) or plugins.builder(AXIS, chosen, builtin=LOCKS)
    if builder is None:
        raise ValueError(f"unknown lock {chosen!r} — known: "
                         f"{', '.join(plugins.known(AXIS, LOCKS))}")
    lock = builder(path, key=key)
    if not isinstance(lock, Lock):
        raise ValueError(f"the lock row {chosen!r} built something that is not a Lock")
    return lock
