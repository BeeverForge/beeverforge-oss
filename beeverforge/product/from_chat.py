"""A document a person gave in a conversation, kept with the product where the work that depends
on it can open it (flow v2, lot 3 slice S3, #1020).

THE DEFECT. A person gave the product role a decision package in the conversation. The role read it
and wrote a requirement and cards that said "as written in table B8", and the document stayed with
the conversation: nobody downstream could open table B8, and the person was told, afterwards, to
ask the role to copy the content into the card — which they had no way of knowing.

WHAT HAPPENS NOW. The attachments are filed into the product's documents — `from-chat/`, internal
by default (`documents/record.py`), through THE SAME FUNCTION the catalogue's row uses when an admin
files one by hand (`file_attachment`) — and the person is told the path. A card that says "as
written in" a document with no quote is refused (`readiness.UNCITED_MATERIAL`).

WHO AUTHORISES IT is decided where it is asked for, not here: the session's tool
(`roles/product_act_tools.py::file_documents`) files what the person sent themselves, and asks for
the permission to agree when somebody else sent it; the catalogue's `product_file_attachment` is a
product admin's, and its row that adds a document is anybody's in the product area.
"""

from __future__ import annotations

from dataclasses import dataclass

#: How long the document reader may take on a file filed just now, in seconds.
INGEST_SECONDS = 90


@dataclass(frozen=True)
class Filing:
    """What `file_attachment` did: `path` when it is the product's now."""

    ok: bool
    path: str = ""
    why: str = ""
    already: bool = False
    #: whether the document reader took it at once (otherwise: on the next pass)
    read: bool = True


def file_attachment(module, project, *, key: str, conversation: str, found, data: bytes,
                    by: str, budget_seconds: int = INGEST_SECONDS, filer=None,
                    source: str = "conversation") -> Filing:
    """File one attachment of a conversation into the product's documents (#336): committed to
    `from-chat/` in the context repository, read at once, and from then on the product's.

    THE ONE FUNCTION behind the catalogue's `product.file_attachment` row and every other filing of
    a file a person sent. The caller has decided that whoever is filing may. `filer` is the
    module's `file_document`."""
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

