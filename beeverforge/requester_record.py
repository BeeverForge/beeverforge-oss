"""Who asked for a card, kept where the tracker cannot change it.

The card's own text belongs to the tracker, and the tracker lets people write it. A requester read
from a `requester:` front-matter key or a `Pedido por:` line can therefore be forged by anybody who
can edit the card — including, on a hosted tracker, somebody whose role only lets them open an
issue. So the core keeps the requester it knew when it opened a card in a store of its own, beside
the project's memory, and a read returns that record instead of parsing the card.

A RECORD IS WRITTEN WHEN THE CORE OPENS A CARD, by `record_opened`: the card's reference, the
requester's identity as the core knows it, the conversation the request came from, and when. It is
never rewritten from anything the tracker says. A card with no record — opened by hand, or before
this store existed — reads as having none, which is not the same as nobody having asked.

THE STORE IS A SMALL JSON FILE UNDER `paths.project_memory_dir(project)`, written under a sibling
lock and replaced atomically like the product's other per-project stores. A write fails loudly in
the log and never fails the card it describes; a read raises `Unreadable` for a damaged file
rather than passing it off as empty. Nothing a reader gets from the file is trusted as a shape:
an entry that is not an object of strings is skipped, and the key is always the card's canonical
reference.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.contracts.refs import board_key, canonical_ref

log = logging.getLogger("beeverforge.requester_record")

#: The file in the project's memory directory that holds every card's requester record.
STORE_FILE = "requesters.json"
_LOCK_SECONDS = 10.0


class Unreadable(RuntimeError):
    """The requester record file could not be read as what it is — never an empty store."""


@dataclass(frozen=True)
class Record:
    """One card's requester as the core recorded it when it opened the card."""

    card: str
    requester: str
    conversation: str
    at: str


def store_path(project) -> Path:
    """The store holding `project`'s requester records — beside its other memory."""
    from beeverforge.paths import project_memory_dir

    return Path(project_memory_dir(project)) / STORE_FILE


def identity(who: object) -> str:
    """The identity the core can compare, by the same rule requirements use: a single token,
    mentions stripped, a placeholder or a sentence is nobody."""
    from beeverforge.product.corpus import requester_identity

    return requester_identity(str(who or ""))


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _load(path: Path) -> dict[str, Record]:
    """Every valid record in `path`, by canonical card ref. A missing file is an empty store; a
    path that exists and is not a readable regular file — a directory, a dangling link, an
    unreadable file — is damaged, never empty."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        if path.is_symlink():
            raise Unreadable(f"the requester record store at {path} is a dangling symbolic "
                             f"link") from None
        return {}
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        raise Unreadable(f"the requester record store at {path} could not be read "
                         f"({type(exc).__name__})") from None
    entries = raw.get("cards") if isinstance(raw, dict) else None
    if not isinstance(entries, dict):
        raise Unreadable(f"the requester record store at {path} is not a JSON object of cards")
    out: dict[str, Record] = {}
    for key, value in entries.items():
        if not isinstance(key, str) or not isinstance(value, dict):
            continue
        ref = canonical_ref(key)
        requester, conversation, at = (value.get("requester"), value.get("conversation"),
                                       value.get("at"))
        if not ref or not all(isinstance(x, str) for x in (requester, conversation, at)):
            continue
        out[ref] = Record(card=ref, requester=requester, conversation=conversation, at=at)
    return out


def _written(entries: dict[str, Record]) -> str:
    return json.dumps({"cards": {
        ref: {"card": record.card, "requester": record.requester,
              "conversation": record.conversation, "at": record.at}
        for ref, record in sorted(entries.items())
    }}, sort_keys=True, ensure_ascii=False)


def record_opened(project, card: object, *, requester: object = "",
                  conversation: object = "", at: str | None = None) -> bool:
    """Record who asked for `card`, in which conversation, and when — at the moment the core
    opened it. True when the record landed; a store that cannot be written is logged and costs
    the card nothing."""
    ref = canonical_ref(card)
    if not ref:
        return False
    if project is None:
        log.error("BEEVERFORGE_REQUESTER_RECORD_UNWRITTEN project=? card=%s — no project to keep "
                  "the record beside", ref)
        return False
    path = store_path(project)
    record = Record(card=ref, requester=identity(requester),
                    conversation=str(conversation or "").strip(), at=at or _now())
    try:
        from beeverforge.util.filelock import lock_beside, replace_atomically

        path.parent.mkdir(parents=True, exist_ok=True)
        lock = lock_beside(path)
        lock.acquire(timeout=_LOCK_SECONDS)
        try:
            entries = _load(path)
            entries[ref] = record
            replace_atomically(path, _written(entries))
        finally:
            lock.release()
        return True
    except Unreadable as exc:
        log.error("BEEVERFORGE_REQUESTER_RECORD_UNREADABLE project=%s card=%s — %s; nothing was "
                  "written over it", getattr(project, "name", "?"), ref, exc)
    except (OSError, TimeoutError) as exc:
        log.error("BEEVERFORGE_REQUESTER_RECORD_UNWRITTEN project=%s card=%s — %s",
                  getattr(project, "name", "?"), ref, exc)
    return False


def read(project, card: object) -> Record | None:
    """`card`'s recorded requester, or None when no record exists for it. Raises `Unreadable`
    when the store exists and cannot be read as one. A key typed in lowercase is the same card
    (`refs.board_key`)."""
    if not canonical_ref(card):
        return None
    entries = _load(store_path(project))
    return entries.get(board_key(entries, card))


def record_part(project, card: object, *, of: object) -> bool:
    """`card` was split off `of`: whoever asked for the whole asked for the part. True when the
    record landed. A part that has a record keeps it, and one of a card with no record gets none:
    who asked for it is not known either."""
    try:
        whole = read(project, of)
        if whole is None or read(project, card) is not None:
            return False
    except Unreadable as exc:
        log.error("BEEVERFORGE_REQUESTER_RECORD_UNREADABLE project=%s card=%s — %s; who asked for "
                  "this part was not recorded", getattr(project, "name", "?"),
                  canonical_ref(card), exc)
        return False
    return record_opened(project, card, requester=whole.requester,
                         conversation=whole.conversation)
