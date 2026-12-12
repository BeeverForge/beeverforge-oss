"""A document a person gave in a conversation, kept with the product and handed to the work that
depends on it (flow v2, lot 3 slice S3, #1020).

THE DEFECT. A person gave the product role a decision package in the conversation. The role read it
and wrote a requirement and cards that said "as written in table B8", and the document stayed with
the conversation: nobody downstream could open table B8, and the person was told, afterwards, to
ask the role to copy the content into the card — which they had no way of knowing.

WHAT HAPPENS NOW. At the first yes (the requester's, on the requirement), the attachments the
draft cites by name are filed into the product's documents — `from-chat/`, internal by default
(`documents/record.py`), through THE SAME FUNCTION the catalogue's row uses when an admin files one
by hand (`file_attachment`) — and the person is told the path. The breakdown of the requirement is
handed each document's text, so a card that depends on part of it carries that part quoted
(`readiness.UNCITED_MATERIAL` refuses a card that says "as written in" a document with no quote).

AUTHORISED BY THE REQUESTER'S YES, not by an admin's separate one (the owner's decision of
2026-12-09): the person said yes to a requirement that cites the file, which is the act that makes
it the product's.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

log = logging.getLogger("beeverforge.product.from_chat")

#: How much of one document's text travels with the breakdown; the whole file is in the product.
TEXT_CHARS = 12000

#: How long the document reader may take on a file filed just now, in seconds.
INGEST_SECONDS = 90

#: Suffixes read as plain text, with no row of the document reader asked.
_PLAIN = frozenset({".md", ".txt", ".csv", ".rst", ".json", ".yaml", ".yml", ".tsv", ".html"})


@dataclass(frozen=True)
class FiledDocument:
    """One attachment, as the product keeps it: where it is now and what it says."""

    name: str
    #: the path in the context repository (`from-chat/…`); "" when it could not be filed
    path: str
    #: what the file says, bounded (`TEXT_CHARS`); "" when it could not be read
    text: str = ""
    #: why it was not filed, in one plain sentence — "" when it was
    why: str = ""
    #: it was already the product's before this
    already: bool = False


@dataclass(frozen=True)
class Filing:
    """What `file_attachment` did: `path` when it is the product's now."""

    ok: bool
    path: str = ""
    why: str = ""
    already: bool = False
    #: whether the document reader took it at once (otherwise: on the next pass)
    read: bool = True


#: The marks a person puts round a name to say it is one: quotes of every kind, and backticks.
_MARKS = "\"'`\u201c\u201d\u2018\u2019"


def cited(key: str, conversation: str, text: str) -> list[dict]:
    """The files sent in `conversation` that `text` names — `{id, name, type, size, filed}` rows of
    `attachments.listed_in`, newest first. Named by the whole file name, as a word of its own, or by
    its stem when the draft MARKS it as a name ("notes", `notes`): a bare word of the sentence ("no
    notes yet") is a word, and a file was attached to a requirement on it. Whatever the case."""
    from beeverforge.product import attachments

    if not (text or "").strip():
        return []
    found = []
    for item in attachments.listed_in(key, conversation):
        name = str(item["name"])
        stem = name.rsplit(".", 1)[0]
        whole = rf"(?<![\w.-]){re.escape(name)}(?![\w-])"
        marked = rf"[{_MARKS}]{re.escape(stem)}[{_MARKS}]"
        if re.search(whole, text, re.IGNORECASE) or (
                len(stem) >= 4 and stem != name and re.search(marked, text, re.IGNORECASE)):
            found.append(item)
    return found


def file_attachment(module, project, *, key: str, conversation: str, found, data: bytes,
                    by: str, budget_seconds: int = INGEST_SECONDS, filer=None,
                    source: str = "conversation") -> Filing:
    """File one attachment of a conversation into the product's documents (#336): committed to
    `from-chat/` in the context repository, read at once, and from then on the product's.

    THE ONE FUNCTION behind the catalogue's `product.file_attachment` row and the first yes of a
    requirement. The caller has decided that whoever is filing may (an admin's row, a requester's
    yes on a requirement that cites the file). `filer` is the module's `file_document`."""
    from pathlib import Path

    from beeverforge.product import attachments as files

    already = next((f["filed"] for f in files.listed_in(key, conversation)
                    if f["id"] == found.id and f["filed"]), "")
    if already:
        return Filing(ok=True, path=already, already=True)
    written = (filer or module.file_document)(name=found.name, data=data, brought_by=by,
                                               conversation=conversation)
    if not written.ok or not written.ref:
        return Filing(ok=False, why=written.detail or "the document could not be filed just now.")
    files.mark_filed(key, found.id, written.ref)
    # WHO BROUGHT IT, WHEN AND FROM WHERE — the one thing the repository does not say of a PDF
    # (`documents/provenance.py`); a line that could not be written is logged there
    from beeverforge.product.documents import provenance

    provenance.record(key, written.ref, by=by, source=source, thread=conversation,
                      name=found.name)
    # READ AT ONCE, from a checkout that holds the commit just made: the role finds it in the next
    # turn of any conversation, and the conversation it was brought from is told it was read
    from beeverforge.product.documents.ingest import ingest

    ctx = module.context(refresh=True)
    read = True
    if ctx.docs_path:
        report = ingest(project, root=Path(ctx.docs_path), commit=ctx.docs_commit,
                        paths=[written.ref], terms=[fact.term for fact in ctx.domain.live()],
                        conversation=conversation, budget_seconds=budget_seconds)
        read = written.ref in report.ingested
    return Filing(ok=True, path=written.ref, read=read)


def text_of(project, found, data: bytes) -> str:
    """What the attachment says, bounded — "" when it cannot be read, and said in the log (a
    document the breakdown is handed without its text is a card that cannot quote it)."""
    from pathlib import PurePosixPath

    suffix = PurePosixPath(found.name).suffix.lower()
    try:
        if suffix in _PLAIN:
            return data.decode("utf-8", errors="replace").strip()[:TEXT_CHARS]
        from beeverforge.product import attachments

        extraction = attachments.read(project, found, data)
        if getattr(extraction, "readable", False):
            return str(extraction.text or "").strip()[:TEXT_CHARS]
        log.warning("BEEVERFORGE_FROM_CHAT_UNREADABLE file=%s — %s", found.name,
                    getattr(extraction, "reason", ""))
    except Exception:  # noqa: BLE001 — the file is filed; the breakdown is handed no text for it
        log.warning("BEEVERFORGE_FROM_CHAT_UNREADABLE file=%s — its text could not be read",
                    found.name, exc_info=True)
    return ""


def file_cited(module, project, text: str, *, conversation: str, by: str) -> list[FiledDocument]:
    """Every attachment `text` names, filed (`file_attachment`) and read: one `FiledDocument` each,
    in the order they are cited. A file that could not be filed comes back with `why`."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    key = product_key(project)
    out: list[FiledDocument] = []
    for item in cited(key, conversation, text):
        found = files.find(key, conversation=conversation, ident=item["id"])
        data = files.data_of(key, found) if found else None
        if found is None or data is None:
            out.append(FiledDocument(name=str(item["name"]), path="",
                                     why="the file is no longer in this conversation."))
            continue
        filing = file_attachment(module, project, key=key, conversation=conversation, found=found,
                                 data=data, by=by)
        if not filing.ok:
            out.append(FiledDocument(name=found.name, path="", why=filing.why))
            continue
        out.append(FiledDocument(name=found.name, path=filing.path,
                                 text=text_of(project, found, data), already=filing.already))
    return out
