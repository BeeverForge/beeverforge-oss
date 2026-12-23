"""Whether the product's searches ran by meaning — as each search and each sync of the index said
it, kept beside the index, for the health answer (`GET /api/v1/health`, `project.product_search`).

WHY A RECORD. The product owner answers people's questions from the product's index, by exact words
AND by meaning (`search.py`). When an unpinned library left the model unable to load in the image,
every search of every product fell back to words for days, and the only places that said so were
the file the role reads on each turn (`Found.degraded`) and a log line nobody watches
(`BEEVERFORGE_PRODUCT_INDEX_SEARCH … degraded=yes`). The searches run where the product role runs —
the WORKER — and a client's read of a product's knowledge runs in the core; the health answer is
the core's, and it searches nothing to answer. So the search and the sync, which already know, say
it here: in the product's state directory, which compose mounts into both halves
(`paths.product_state_dir`), read by the core as the code map's record is
(`knowledge/freshness.py`).

WHAT IT HOLDS: TIMES, COUNTS AND ONE WORD. For each of the newest `MAX_SEARCHES` searches, when it
ran and whether the meaning stage ran, and when it did not, one word for why (`WHY`); for the
newest sync, how many items the index holds and how many of them have a vector; and whether the
process that wrote last had a model to embed with. Never a query, a hit, a person or a path — so the
record holds nothing a conversation's deletion must take away (the search record that holds the
queries, `searches.jsonl`, is forgotten with the conversation, `retrieval.forget_conversations`).

CHEAP AND BOUNDED. One file of a few kilobytes, rewritten whole under its own lock, which a write
waits `WAIT_SECONDS` for and then gives up: one search missing from a count is a smaller harm than a
person's turn waiting on a file.

IT NEVER BREAKS A SEARCH. A write that fails — whatever it raises — is said in the log once per
product, until a write succeeds again, and the search answers exactly as it would have.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

log = logging.getLogger("beeverforge.product.index")

#: The record's file, beside the product's index file (`store.index_path`).
RECORD_FILE = "search-by-meaning.json"
#: The record's shape, said in it so a later one can be told apart.
SHAPE = 1
#: How many searches the record keeps, the newest. The health answer counts the searches of its
#: window (an hour by default) among these: a product searched more often than this in a window is
#: judged on its newest `MAX_SEARCHES`, which is plenty to tell "some" from "all".
MAX_SEARCHES = 200
#: How long a write waits for the record's lock before it gives this one up.
WAIT_SECONDS = 1.0

#: Whether the process that wrote had a row to embed with — `ON` — or why not, in one word each.
ON = "on"
OFF = "off"                    # the deployment turned it off on purpose (`BEEVERFORGE_EMBED=none`)
NO_MODEL = "no-model"          # no row could be built here: none configured, or it cannot run
STAGE_FAILED = "stage-failed"  # a row was there and the stage still did not run: the index's
#                                vectors are another model's (being made again), or the row failed
#                                on the query
WHY = (OFF, NO_MODEL, STAGE_FAILED)

#: The products whose failed write the log has said — once each, until a write succeeds again.
_TOLD: set[str] = set()


def path_beside(index_file: Path | str) -> Path:
    """The record of the index at `index_file`."""
    return Path(index_file).with_name(RECORD_FILE)


def record_path(key: str) -> Path:
    """The record of product `key`, where its index lives (`store.index_path`)."""
    from beeverforge.product.index.store import index_path

    return path_beside(index_path(key))


def meaning_here(embedder) -> str:
    """`ON` when this process has a row to embed with; otherwise `OFF` when the deployment turned
    the stage off on purpose, `NO_MODEL` when it could not build one."""
    if embedder is not None:
        return ON
    from beeverforge.adapters.embed import registry

    return OFF if registry.kind() == registry.OFF else NO_MODEL


def note_search(index, *, embedder, ran: bool, now: datetime | None = None) -> None:
    """One search of `index`: whether its meaning stage ran, and when it did not, why. NEVER
    RAISES."""
    def change(held: dict) -> None:
        here = meaning_here(embedder)
        entry: dict = {"at": _stamp(now), "ran": bool(ran)}
        if not ran:
            entry["why"] = STAGE_FAILED if embedder is not None else here
        held["searches"] = [*_searches(held), entry][-MAX_SEARCHES:]
        held.update(meaning=here, meaning_at=entry["at"])

    _update(index, change)


def note_sync(index, *, embedder, items: int, with_vector: int,
              now: datetime | None = None) -> None:
    """One sync of `index`: how many items it holds and how many have a vector. NEVER RAISES."""
    def change(held: dict) -> None:
        at = _stamp(now)
        held["index"] = {"at": at, "items": int(items), "with_vector": int(with_vector)}
        held.update(meaning=meaning_here(embedder), meaning_at=at)

    _update(index, change)


def read(key: str) -> dict | None:
    """Product `key`'s record — None when nothing was ever recorded. RAISES when the record exists
    and cannot be read: "unknown" and "never searched" are two different answers."""
    path = record_path(key)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    held = json.loads(text)
    if not isinstance(held, dict):
        raise ValueError("the record of searches by meaning is not an object")
    return held


def _stamp(now: datetime | None) -> str:
    return (now or datetime.now(UTC)).astimezone(UTC).isoformat()


def _searches(held: dict) -> list[dict]:
    kept = held.get("searches")
    return [s for s in kept if isinstance(s, dict)] if isinstance(kept, list) else []


def _held(path: Path) -> dict:
    """What the record holds now — `{}` when there is none, or when it cannot be read: it is
    written again whole, so a damaged record costs its past, never the searches after it."""
    try:
        held = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        log.info("the record of searches by meaning at %s could not be read (%s) — it is written "
                 "again", path.name, str(exc)[:160])
        return {}
    return held if isinstance(held, dict) else {}


def _update(index, change: Callable[[dict], None]) -> None:
    """Read the record, `change` it, write it whole — under its lock, and never raising."""
    from beeverforge.util import filelock

    key = str(getattr(index, "key", "") or "?")
    try:
        path = path_beside(index.path)
        lock = filelock.lock_beside(path)
        lock.acquire(timeout=WAIT_SECONDS)
        try:
            held = _held(path)
            change(held)
            held["shape"] = SHAPE
            filelock.replace_atomically(path, json.dumps(held, sort_keys=True))
        finally:
            lock.release()
    except Exception as exc:  # noqa: BLE001 — the search answers whatever became of its record
        if key not in _TOLD:
            _TOLD.add(key)
            log.warning("BEEVERFORGE_PRODUCT_SEARCH_MEANING_UNRECORDED product=%s (%s: %s) — the "
                        "health answer does not see this product's searches until a write "
                        "succeeds again; said once until then", key, type(exc).__name__,
                        str(exc)[:160])
        return
    _TOLD.discard(key)


__all__ = ["MAX_SEARCHES", "NO_MODEL", "OFF", "ON", "RECORD_FILE", "STAGE_FAILED", "WHY",
           "meaning_here", "note_search", "note_sync", "path_beside", "read", "record_path"]
