"""A read started now, while its caller goes on to another that does not depend on it.

Two questions to a hosted service asked one after the other cost the sum of their times, and asked
side by side the longer of the two (#948)."""

from __future__ import annotations

import contextvars
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor


def beside[T](ask: Callable[[], T]) -> Future[T]:
    """`ask`, begun in a thread of its own with the caller's context. `.result()` waits for it, and
    raises there what it raised."""
    pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="beside")
    started = pool.submit(contextvars.copy_context().run, ask)
    pool.shutdown(wait=False)       # what was submitted still runs
    return started


__all__ = ["beside"]
