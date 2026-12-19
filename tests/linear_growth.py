"""How the time a reader takes grows with the size of its text: measured as a RATIO, never in seconds.

A reader is run on n and on 4n, and the ratio of their processor times must stay below 8, where
linear work gives about 4 and quadratic work 16 or more. A ratio of two readings in the same process
at the same moment is what machine load cannot move, so a test that uses this runs in the unit gate,
with neighbours. It lives outside the test modules because a shard never imports a file another
shard owns (CONTRIBUTING.md, "The shard table").
"""

from __future__ import annotations

import time
from collections.abc import Callable

#: linear work grows about 4×, quadratic about 16×
LINEAR_AT_MOST = 8.0
#: a reading shorter than this is mostly the clock; the small size is repeated until it is longer
CALIBRATED = 0.02


def _seconds(read: Callable[[str], object], text: str, reps: int) -> float:
    """The processor time `reps` reads of `text` took."""
    since = time.process_time()
    for _ in range(reps):
        read(text)
    return time.process_time() - since


def growth(read: Callable[[str], object], make: Callable[[int], str], n: int) -> float:
    """How many times longer `read` takes on `make(4 * n)` than on `make(n)`: the least of three
    tries each, the larger stopping at its first try under `LINEAR_AT_MOST`, since a reading is
    only ever made longer by what else the machine does, never shorter."""
    small, large = make(n), make(4 * n)
    reps = 1
    while (first := _seconds(read, small, reps)) < CALIBRATED:
        reps *= 2
    base = max(min([first] + [_seconds(read, small, reps) for _ in range(2)]), 1e-9)
    ratio = float("inf")
    for _ in range(3):
        ratio = min(ratio, _seconds(read, large, reps) / base)
        if ratio < LINEAR_AT_MOST:
            break
    return ratio


def linear(read: Callable[[str], object], make: Callable[[int], str], n: int = 1_000) -> None:
    ratio = growth(read, make, n)
    assert ratio < LINEAR_AT_MOST, (
        f"4× the input took {ratio:.1f}× the processor time; linear is about 4, quadratic 16")
