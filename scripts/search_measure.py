"""What CI runs for #1302: the set of questions that ships with the product's search, measured with
the configured model, printed, and failed by name (`beeverforge/product/index/measure.py`).

    python scripts/search_measure.py
"""

from __future__ import annotations

import sys

from beeverforge.adapters.embed.registry import for_the_index
from beeverforge.product.index.measure import measure


def main() -> int:
    """A model with no floor fails here — a run that judges nothing is not a pass."""
    embedder, why = for_the_index()
    measured = measure(embedder, why)
    print(f"search measure ({measured.embedder or 'no model'}, {measured.seconds:.1f} s): "
          f"{measured.numbers()}")
    for name, count in measured.counts():
        print(f"{name}, not in the first 3: {', '.join(count.missed3) or 'none'}")
        print(f"{name}, not in the first 8: {', '.join(count.missed8) or 'none'}")
    wrong = measured.failures()
    if not wrong and measured.floors is None:
        wrong = [f"no floor is written for the model {measured.embedder}"]
    for line in wrong:
        print(f"FAIL: {line}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
