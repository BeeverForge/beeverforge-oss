"""How the time a reader takes grows with the size of its text: measured as a RATIO, never in seconds.

A reader is run on n and on 4n, and the ratio of their processor times must stay below 8, where
linear work gives about 4 and quadratic work 16 or more. Load slows both readings alike, so a test
that uses this runs in the unit gate, with neighbours. What load does move is a scan whose small text
fits the processor's cache and whose large one does not: a step met once, at one size, which is why
`linear` reads one size up before it fails. It lives outside the test modules because a shard never imports a file another
shard owns (CONTRIBUTING.md, "The shard table").
"""

from __future__ import annotations

import time
from collections.abc import Callable

#: linear work grows about 4×, quadratic about 16×
LINEAR_AT_MOST = 8.0
#: a reading shorter than this is mostly the clock; the small size is repeated until it is longer
CALIBRATED = 0.02
#: paired readings to take before a ratio above the bound stands: the unit gate runs beside
#: neighbours on a slow machine, where one reading can be slowed and the next one is clean
TRIES = 5


def _seconds(read: Callable[[str], object], text: str, reps: int) -> float:
    """The processor time `reps` reads of `text` took."""
    since = time.process_time()
    for _ in range(reps):
        read(text)
    return time.process_time() - since


def growth(read: Callable[[str], object], make: Callable[[int], str], n: int) -> float:
    """How many times longer `read` takes on `make(4 * n)` than on `make(n)`.

    Each try reads the small text and then the large one, keeping the least reading of each size:
    a machine that changes its speed between two readings moves one size and not the other, and
    pairing them gives the ratio both cost in the same conditions. At least two pairs are read,
    so one sped-up or slowed reading cannot stand alone; a ratio under `LINEAR_AT_MOST` ends the
    tries there, while a quadratic reader stays above it in all `TRIES` pairs."""
    small, large = make(n), make(4 * n)
    reps = 1
    while _seconds(read, small, reps) < CALIBRATED:
        reps *= 2
    best_small = best_large = float("inf")
    for attempt in range(TRIES):
        best_small = min(best_small, _seconds(read, small, reps))
        best_large = min(best_large, _seconds(read, large, reps))
        ratio = best_large / best_small
        if attempt >= 1 and ratio < LINEAR_AT_MOST:
            break
    return ratio


def linear(read: Callable[[str], object], make: Callable[[int], str], n: int = 1_000) -> None:
    """Fails when `read` grows too fast from n to 4n AND from 4n to 16n. The cache's step is behind
    the larger pair, where linear work is back at 4; quadratic work is at 16 there too."""
    ratio = growth(read, make, n)
    if ratio < LINEAR_AT_MOST:
        return
    above = growth(read, make, 4 * n)
    assert above < LINEAR_AT_MOST, (
        f"4× the input took {ratio:.1f}× the processor time, and {above:.1f}× one size up; "
        f"linear is about 4, quadratic 16")
