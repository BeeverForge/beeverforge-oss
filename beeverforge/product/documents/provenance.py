"""Who added a document, when, and from where (#1034).

THE DOCUMENT IS THE RAW AND STAYS IN THE CONTEXT REPOSITORY; this is the one thing the repository
does not say: a PDF has no front matter to say who brought it. Written when a document is filed or
uploaded (`from_chat.file_attachment`), beside the document records in the product's state
(`store.documents_dir`), one line per path:

    by       who added it (the person's id in the product area)
    at       when
    source   `uploaded` (dropped in the Documents area) or `conversation` (filed from a chat)
    thread   the SHARED conversation it came from — a private conversation's key is a person's id
             and is never written here, so a document filed from one says only that it came from a
             conversation
    name     the file's name as it was sent

A document filed before this existed has no line, and says so: nothing is guessed. DERIVED STATE,
like the records: delete the file and the documents lose only who brought them.

BOUNDED: at most `MAX_LINES` paths are kept, the oldest forgotten first, and each field is cut.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime

log = logging.getLogger("beeverforge.product.documents")

FILE = "provenance.json"
MAX_LINES = 5000
MAX_FIELD = 200
UPLOADED, CONVERSATION = "uploaded", "conversation"
#: …and the two ways a design record or a document reaches the context repository from a card
#: (T7): DELIVERED by a card the factory built (`card` names it), MOVED there from a code
#: repository by `beeverforge records move` (`moved_from` names where it was).
DELIVERED, MOVED = "delivered", "moved"


def _where(key: str):
    from beeverforge.product.documents.store import documents_dir

    return documents_dir(key) / FILE


def read(key: str) -> dict[str, dict]:
    """`{path: line}` — empty when nothing was recorded. RAISES on a file that cannot be read: the
    caller says so, and the documents are listed without provenance, never as having none."""
    try:
        data = json.loads(_where(key).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    found = data.get("paths") if isinstance(data, dict) else None
    if not isinstance(found, dict):
        raise ValueError(f"{_where(key)} is not a provenance file")
    return {str(p): dict(v) for p, v in found.items() if isinstance(v, dict)}


def record(key: str, path: str, *, by: str, source: str, thread: str = "", name: str = "",
           at: str = "", title: str = "", card: str = "", moved_from: str = "") -> bool:
    """Write the line for `path`. False — and logged — when it could not be written: the document
    is filed all the same, and only its provenance is missing. `card` is the card that delivered
    it, `moved_from` where it was moved from (T7) — each written only when set."""
    from beeverforge.product.conversation import is_private
    from beeverforge.util.filelock import lock_beside, replace_atomically

    where = _where(key)
    try:
        where.parent.mkdir(parents=True, exist_ok=True)
        with lock_beside(where).held(timeout=10.0):
            try:
                lines = read(key)
            except (OSError, ValueError) as exc:
                log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_REBUILT product=%s (%s)", key, exc)
                lines = {}
            lines.pop(path, None)
            lines[path] = {"by": str(by or "")[:MAX_FIELD], "source": source,
                           "at": at or datetime.now(UTC).isoformat(timespec="seconds"),
                           "thread": "" if is_private(thread) else str(thread or "")[:MAX_FIELD],
                           "from_conversation": bool(thread),
                           "name": str(name or "")[:MAX_FIELD],
                           # THE TITLE THE PERSON AGREED TO (K3), when the document was filed on
                           # their word; "" when nobody gave one
                           **({"title": str(title)[:MAX_FIELD]} if title else {}),
                           # THE CARD THAT DELIVERED IT, or WHERE IT WAS MOVED FROM (T7)
                           **({"card": str(card)[:MAX_FIELD]} if card else {}),
                           **({"moved_from": str(moved_from)[:MAX_FIELD]} if moved_from else {})}
            for old in list(lines)[:-MAX_LINES]:
                lines.pop(old)
            replace_atomically(where, json.dumps({"paths": lines}, ensure_ascii=False,
                                                 sort_keys=True))
        return True
    except Exception as exc:  # noqa: BLE001 — the document is filed; its provenance is said missing
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_NOT_RECORDED product=%s path=%s (%s)", key,
                    path, str(exc)[:120])
        return False


def delivered_by(key: str, card: str) -> list[str]:
    """The paths a card delivered into the context repository (T7), in the order they were recorded
    — `[]` when none were, or the lines cannot be read (said in the log)."""
    from beeverforge.contracts.refs import canonical_ref

    try:
        lines = read(key)
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_UNREAD product=%s (%s)", key, exc)
        return []
    ref = canonical_ref(card)
    return [path for path, line in lines.items() if line.get("source") == DELIVERED
            and canonical_ref(str(line.get("card") or "")) == ref]


def move(key: str, old: str, new: str) -> None:
    """A document that changed path keeps its line under the new one."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    where = _where(key)
    try:
        with lock_beside(where).held(timeout=10.0):
            lines = read(key)
            if old in lines:
                lines[new] = lines.pop(old)
                replace_atomically(where, json.dumps({"paths": lines}, ensure_ascii=False,
                                                     sort_keys=True))
    except Exception as exc:  # noqa: BLE001 — said; the document moved all the same
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_NOT_MOVED product=%s (%s)", key,
                    str(exc)[:120])


def forget(key: str, path: str) -> None:
    """A deleted document's line goes with it."""
    from beeverforge.util.filelock import lock_beside, replace_atomically

    where = _where(key)
    try:
        with lock_beside(where).held(timeout=10.0):
            lines = read(key)
            if lines.pop(path, None) is not None:
                replace_atomically(where, json.dumps({"paths": lines}, ensure_ascii=False,
                                                     sort_keys=True))
    except Exception as exc:  # noqa: BLE001 — said; the document is gone all the same
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_NOT_FORGOTTEN product=%s (%s)", key,
                    str(exc)[:120])
