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
    #: what the file says, whole; "" when it could not be read
    text: str = ""
    #: why it was not filed, in one plain sentence — "" when it was
    why: str = ""
    #: it was already the product's before this
    already: bool = False
    #: why its text could not be read — "" when it was
    unread: str = ""
    #: how many characters of it whoever read it never got
    left_out: int = 0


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


def _names(text: str, name: str) -> bool:
    """Whether `text` names the file `name`: by the whole file name, as a word of its own, or by its
    stem when the text MARKS it as a name ("notes", `notes`): a bare word of the sentence ("no notes
    yet") is a word, and a file was attached to a requirement on it. Whatever the case."""
    stem = name.rsplit(".", 1)[0]
    whole = rf"(?<![\w.-]){re.escape(name)}(?![\w-])"
    marked = rf"[{_MARKS}]{re.escape(stem)}[{_MARKS}]"
    return bool(re.search(whole, text, re.IGNORECASE) or (
        len(stem) >= 4 and stem != name and re.search(marked, text, re.IGNORECASE)))


def cited(key: str, conversation: str, text: str) -> list[dict]:
    """The files sent in `conversation` that `text` names (`_names`) — `{id, name, type, size,
    filed}` rows of `attachments.listed_in`, newest first."""
    from beeverforge.product import attachments

    if not (text or "").strip():
        return []
    return [item for item in attachments.listed_in(key, conversation)
            if _names(text, str(item["name"]))]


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


def text_of(project, found, data: bytes) -> tuple[str, str]:
    """`(what the attachment says, "")`, the whole of it — or `("", why it could not be read)`,
    which the log says too: a breakdown handed no text of a document writes cards that cannot quote
    it. HOW MUCH OF IT ONE CALL IS HANDED is decided where it is read (`documents/given.py`)."""
    from pathlib import PurePosixPath

    suffix = PurePosixPath(found.name).suffix.lower()
    why = "the platform could not open it"
    try:
        if suffix in _PLAIN:
            return data.decode("utf-8", errors="replace").strip(), ""
        from beeverforge.product import attachments

        extraction = attachments.read(project, found, data)
        if getattr(extraction, "readable", False):
            return str(extraction.text or "").strip(), ""
        why = str(getattr(extraction, "reason", "") or "") or why
        log.warning("BEEVERFORGE_FROM_CHAT_UNREADABLE file=%s — %s", found.name, why)
    except Exception:  # noqa: BLE001 — the file is filed; the breakdown is handed no text for it
        log.warning("BEEVERFORGE_FROM_CHAT_UNREADABLE file=%s — its text could not be read",
                    found.name, exc_info=True)
    return "", why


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
        text, unread = text_of(project, found, data)
        out.append(FiledDocument(name=found.name, path=filing.path, text=text, unread=unread,
                                 already=filing.already))
    return out


def kept_for(project, requirement, docs_path: str) -> list[FiledDocument]:
    """The documents people gave that `requirement` names, read from the product's own copy
    (`docs_path`, the context repository): what a breakdown asked for AFTER the first yes is handed,
    which had none of them. Each by the path it is kept at, or by the name it was sent with."""
    from pathlib import Path

    from beeverforge.adapters.extract.registry import document_type
    from beeverforge.product.attachments import Attachment
    from beeverforge.product.authoring import FILED_FOLDER
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key

    folder = Path(docs_path) / FILED_FOLDER if docs_path else None
    if folder is None or not folder.is_dir():
        return []
    said = f"{requirement.title}\n{requirement.body}"
    try:
        sent_as = provenance.read(product_key(project))
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_UNREAD (%s) — a document is known by the name "
                    "it is kept with alone", str(exc)[:120])
        sent_as = {}
    out = []
    for file in sorted(f for f in folder.iterdir() if f.is_file()):
        path = f"{FILED_FOLDER}/{file.name}"
        name = str((sent_as.get(path) or {}).get("name") or "") or re.sub(
            r"^\d{4}-\d{2}-\d{2}-", "", file.name)
        if not (_names(said, file.name) or _names(said, name)):
            continue
        data = file.read_bytes()
        text, unread = text_of(project, Attachment(
            id="", name=file.name, type=document_type(file.name), size=len(data)), data)
        out.append(FiledDocument(name=name, path=path, text=text, unread=unread, already=True))
    return out
