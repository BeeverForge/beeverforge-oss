"""What the prompt cache saved, worked out from the counts every run records.

The cost a harness reports already has the cache's discount in it, so nothing in it says what the
same run would have cost without the cache. For one run, at the API's list price:

    what it read from the cache, at the price of ordinary input less the price of a cached read,
    less what it wrote to the cache, at the price of a write less the price of ordinary input.

A write costs more than ordinary input, and more for an hour's life than for five minutes'. A run
that wrote a cache nobody read therefore saved less than nothing, and says so.

NO MONEY WHERE THE ARITHMETIC HAS A HOLE: a model with no row in `model_prices.yaml`, a run that
several models answered, or a write whose lifetime was not recorded. The tokens are said all the
same.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from beeverforge.util import yaml_io

PRICES_FILE = Path(__file__).with_name("model_prices.yaml")

#: what the money of a saving is priced at, as the read says it
BASIS = "api_list_price"

_A_MILLION = 1_000_000
_AMOUNTS = ("input", "cache_read", "cache_write_5m", "cache_write_1h")
#: what an id carries beside the model's name: the context window the CLI was asked for (`[1m]`)
#: and the day of the snapshot
_BESIDE_THE_NAME = re.compile(r"(-\d{8})?(\[[^\]]*\])?$")


@dataclass(frozen=True)
class Price:
    """One model's list price, in US dollars per million tokens, and where it was read, when."""

    model: str
    input: float
    cache_read: float
    cache_write_5m: float
    cache_write_1h: float
    source: str
    as_of: date


def load_prices(path: Path = PRICES_FILE) -> dict[str, Price]:
    """The prices of `path` by model. Raises `ValueError` on a row that says no price, source or
    date, and on a model written twice."""
    found: dict[str, Price] = {}
    for row in yaml_io.load(path.read_text(encoding="utf-8"))["prices"]:
        model = str(row.get("model") or "")
        amounts = {name: row.get(name) for name in _AMOUNTS}
        wrong = [name for name, said in amounts.items()
                 if isinstance(said, bool) or not isinstance(said, int | float) or said < 0]
        if not str(row.get("source") or "").strip():
            wrong.append("source")
        if not isinstance(row.get("as_of"), date):
            wrong.append("as_of")
        if not model or wrong or model in found:
            raise ValueError(f"the price of {model or 'a model with no name'} in {path.name} "
                             + (f"does not say its {', '.join(wrong)}" if wrong
                                else "is written twice" if model else "names no model"))
        found[model] = Price(model=model, source=str(row["source"]), as_of=row["as_of"],
                             **{name: float(said) for name, said in amounts.items()})
    return found


@lru_cache(maxsize=1)
def _shipped() -> dict[str, Price]:
    return load_prices()


def price_of(model: str | None) -> Price | None:
    """The list price of the model an id names, or None when the list has no row for it."""
    return _shipped().get(_BESIDE_THE_NAME.sub("", model or "", count=1))


def _count(run: Mapping, name: str) -> int | None:
    said = run.get(name)
    return None if said is None else int(said)


def saved_usd(run: Mapping) -> float | None:
    """What the cache saved on one run at the API's list price, below zero when writing it cost
    more than reading it spared; None when it cannot be worked out."""
    read, written = _count(run, "cache_read_tokens"), _count(run, "cache_creation_tokens")
    if read is None or written is None:
        return None
    if not read and not written:
        return 0.0
    for_an_hour = _count(run, "cache_creation_1h_tokens") if written else 0
    price = price_of(run.get("served_model"))
    if price is None or for_an_hour is None or for_an_hour > written:
        return None
    return round((read * (price.input - price.cache_read)
                  - (written - for_an_hour) * (price.cache_write_5m - price.input)
                  - for_an_hour * (price.cache_write_1h - price.input)) / _A_MILLION, 6)


def saving(runs: Iterable[Mapping]) -> dict:
    """What the cache saved over some runs: `tokens`, the input it served and no model was paid to
    read again; `usd`, the runs' `saved_usd` added; `unpriced_runs`, those that said what the cache
    did and have no figure in money, so `usd` is short of them; and `subscription_runs`, those a
    subscription paid, whose money was never a bill. A run that did not say what the cache did is in
    none of them. None, never zero, where no run said."""
    measured = [r for r in runs if _count(r, "cache_read_tokens") is not None
                and _count(r, "cache_creation_tokens") is not None]
    priced = [usd for r in measured if (usd := saved_usd(r)) is not None]
    return {
        "tokens": sum(int(r["cache_read_tokens"]) for r in measured) if measured else None,
        "usd": round(sum(priced), 4) if priced else None,
        "unpriced_runs": len(measured) - len(priced),
        "subscription_runs": sum(r.get("paid_by") == "subscription" for r in measured),
    }
