"""The product's documents, as the Documents area reads them (#1034).

Two reads and the rules of the writes, composed from what the product already keeps — the document
store (`documents/store.py`: the index and one record per version), the provenance of who added a
document (`documents/provenance.py`), the requirements and the board's cards — with no store of its
own.

`product_documents` lists EVERY document of the product — the ones that could not be read too, with
why — each with its name, file, type, size or pages where known, who added it and when, its
audience, its source (uploaded, from a conversation with its thread, or written by the PO) and how
many requirements and cards use it. `product_document` returns one document's text as BLOCKS a page
can render (headings, paragraphs, lists, tables, code), and who uses it, with the passages a card
quotes marked.

WHAT "USES" MEANS, AND WHAT IS NOT RECORDED. Nothing records that a card quotes a document: it
quotes its text (`readiness.UNCITED_MATERIAL` asks for the quotation). So a requirement or a card
USES a document when its text names the document (its path, its file name or its title), and a card
QUOTES a passage when a line it quotes — a blockquote, or words between quotation marks — is found
in the document's text. Both are read now, from the texts; neither is a link somebody made.

THE ID OF A DOCUMENT is made from its path with the folder its audience puts it in taken off, so
changing who may read it (which moves it into or out of `shared/`) does not change its id. Two
documents never share one (`ids`): a client's copy kept beside a document of the same path
(`shared/notes/x.md` and `notes/x.md`, laid out by hand) is keyed by its whole path.
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path, PurePosixPath

log = logging.getLogger("beeverforge.product.documents")

#: The top folder a document read by the client sits under, when its audience is changed here. The
#: folders that label a document for an audience are the record's (`documents/record.py`).
CLIENT_FOLDER = "shared"
#: What one read carries: the blocks of one document, the passages of one card, the users listed.
MAX_BLOCKS = 4000
MAX_PASSAGES = 5
MAX_USERS = 100
MIN_PASSAGE = 30
MAX_TEXT = 300
#: The kinds of source a document has.
UPLOADED, CONVERSATION, PO = "uploaded", "conversation", "po"


def canonical(path: str) -> str:
    """`path` without the folder that makes it the client's (`shared/`): the same document before
    and after its audience changed."""
    parts = PurePosixPath(path).parts
    return "/".join(parts[1:]) if len(parts) > 1 and parts[0] == CLIENT_FOLDER else path


def doc_id(path: str) -> str:
    """The id of the document at `path`, when no other document has its canonical path (`ids`)."""
    return hashlib.sha1(canonical(path).encode("utf-8")).hexdigest()[:16]


def ids(paths) -> dict[str, str]:
    """`{path: id}` for every document of `paths`, each id its own. A document keeps `doc_id`, the
    same before and after its audience changed; a client's copy whose canonical path is ALSO a
    document of the product is keyed by its whole path, so a read, an audience change or a delete
    reaches the one asked for — never whichever came first in the index."""
    held = list(paths)
    present = set(held)
    out: dict[str, str] = {}
    for path in held:
        base = canonical(path)
        beside = base != path and base in present
        out[path] = (hashlib.sha1(f"path:{path}".encode()).hexdigest()[:16] if beside
                     else doc_id(path))
    return out


def path_of(ident: str, paths) -> str:
    """The path in `paths` whose id is `ident`, or ""."""
    return next((p for p, i in ids(paths).items() if i == str(ident or "")), "")


def audience_path(path: str, audience: str) -> str:
    """Where `path` lives when `audience` may read it: under `shared/` for the client — unless a
    folder on its path already makes it the client's, where it stays — and the canonical path for
    internal."""
    from beeverforge.product.documents.record import CLIENT, path_audience

    base = canonical(path)
    if audience == "client":
        return path if path_audience(path) == CLIENT else f"{CLIENT_FOLDER}/{base}"
    return base


def _declared_by(path: str, record) -> str:
    """What the document's own front matter says, as far as its record tells: the label when the
    record's audience came from its front matter and the folders of `path` did not decide it, ""
    when nothing was declared (or it cannot change the answer)."""
    from beeverforge.product.documents.record import CLIENT, INTERNAL, path_audience

    if record is None or "front matter" not in str(getattr(record, "audience_from", "") or ""):
        return ""
    label = str(getattr(record, "audience", "") or "")
    if label == CLIENT:
        return CLIENT          # the narrowest was the client's: the front matter says so too
    # INTERNAL: from the front matter unless a folder on the path already said it
    return INTERNAL if path_audience(path) != INTERNAL else ""


def audience_refusal(path: str, audience: str, record) -> tuple[str, str] | None:
    """Why moving `path` (`audience_path`) cannot make `audience` its effective one, or None when
    it can: `("folder", label)` when a folder it sits in labels it for another audience, and
    `("front matter", label)` when the document itself says it is narrower than asked.

    THE AUDIENCE OF A DOCUMENT IS THE NARROWEST OF EVERY FOLDER AND ITS OWN FRONT MATTER
    (`documents/record.py::audience`); `audience_path` only adds or strips a top-level `shared/`.
    Without this a document under `client/` set to internal answered "now read by internal" and
    stayed client-visible, and one under `internal/` set to client moved and stayed internal."""
    from beeverforge.product.documents.record import audience as effective

    new = audience_path(path, audience)
    from_path = effective(new)[0] if new else ""
    if from_path != audience:
        return "folder", from_path
    # EITHER WAY (second review of #1061): front matter that says `client` keeps a document the
    # client's wherever it sits, so it cannot be made internal, as one that says `internal` cannot
    # be made the client's
    declared = _declared_by(path, record)
    if declared and effective(new, declared)[0] != audience:
        return "front matter", declared
    return None


#: KEPT BETWEEN READS: each document is held against every card, and the same few hundred texts were
#: normalised again for each pair (on a board of 390 cards the page took 37 seconds, 7 with this).
@lru_cache(maxsize=4096)
def _norm(text: str) -> str:
    return " ".join(re.sub(r"[|>*_`#]", " ", str(text or "")).lower().split())


# ── the text, as blocks ────────────────────────────────────────────────────────────────────────

_HEADING = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
_ITEM = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+(.*\S)\s*$")
_ORDERED = re.compile(r"^\s*\d+[.)]\s+")
_SEPARATOR = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def blocks_of(text: str) -> list[dict]:
    """`text` as the blocks a page draws: `heading` (`level`, `text`), `paragraph` (`text`), `list`
    (`ordered`, `items`), `table` (`header`, `rows`) and `code` (`text`). At most `MAX_BLOCKS`; a
    text cut there says so in its last block (`cut`)."""
    lines = str(text or "").replace("\r\n", "\n").split("\n")
    out: list[dict] = []
    para: list[str] = []
    i = 0

    def flush() -> None:
        if para:
            out.append({"type": "paragraph", "text": " ".join(s.strip() for s in para)})
            para.clear()

    while i < len(lines) and len(out) < MAX_BLOCKS:
        line = lines[i]
        if line.strip().startswith("```"):
            flush()
            code, i = [], i + 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            out.append({"type": "code", "text": "\n".join(code)})
            i += 1
            continue
        heading = _HEADING.match(line)
        if heading:
            flush()
            out.append({"type": "heading", "level": len(heading.group(1)),
                        "text": heading.group(2)})
        elif "|" in line and i + 1 < len(lines) and _SEPARATOR.match(lines[i + 1]):
            flush()
            header, rows, i = _cells(line), [], i + 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(_cells(lines[i]))
                i += 1
            out.append({"type": "table", "header": header, "rows": rows})
            continue
        elif _ITEM.match(line):
            flush()
            ordered, items = bool(_ORDERED.match(line)), []
            while i < len(lines) and _ITEM.match(lines[i]):
                items.append(_ITEM.match(lines[i]).group(1))
                i += 1
            out.append({"type": "list", "ordered": ordered, "items": items})
            continue
        elif not line.strip():
            flush()
        else:
            para.append(line)
        i += 1
    flush()
    if i < len(lines):
        out.append({"type": "paragraph", "text": "", "cut": True})
    return out


def _block_text(block: dict) -> str:
    if block["type"] == "list":
        return " ".join(block["items"])
    if block["type"] == "table":
        return " ".join([*block["header"], *(c for row in block["rows"] for c in row)])
    return str(block.get("text") or "")


# ── what uses a document ───────────────────────────────────────────────────────────────────────

@dataclass
class Uses:
    """The texts that may use a document: the requirements `(number, title, body)` and the board's
    cards `(ref, title, body)`; `gaps` says what could not be read."""

    requirements: list[tuple] = field(default_factory=list)
    cards: list[tuple] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)


def _needles(path: str, title: str) -> list[str]:
    name = PurePosixPath(path).name
    found = {_norm(canonical(path)), _norm(path), _norm(name), _norm(title)}
    return [n for n in found if len(n) >= (8 if n == _norm(title) else 4)]


def _mentions(text: str, needles: list[str]) -> bool:
    body = _norm(text)
    return any(n in body for n in needles)


_QUOTED = re.compile(rf"[“\"]([^”\"\n]{{{MIN_PASSAGE},}})[”\"]")


def _candidates(body: str) -> list[str]:
    """What a card QUOTES: its blockquote lines, and the words it puts between quotation marks."""
    out = [line.lstrip("> ").strip() for line in str(body or "").splitlines()
           if line.lstrip().startswith(">")]
    out += _QUOTED.findall(str(body or ""))
    return [c for c in out if len(_norm(c)) >= MIN_PASSAGE]


def passages_quoted(body: str, text: str) -> list[str]:
    """The passages of `body` that are found in the document's `text` — what a card quotes of it."""
    held = _norm(text)
    found: list[str] = []
    for candidate in _candidates(body):
        # a quoted answer is `Q: … — A: …`; the passage is what the document holds of it
        for part in re.split(r"\s+[—-]\s+(?=A:|R:)|(?:^|\s)(?:Q|P|A|R):\s", candidate):
            if len(_norm(part)) >= MIN_PASSAGE and _norm(part) in held and part not in found:
                found.append(part.strip()[:MAX_TEXT])
    return found[:MAX_PASSAGES]


def usage(path: str, title: str, text: str, uses: Uses) -> dict:
    """Who uses the document: `requirements` (`number`, `title`) and `cards` (`ref`, `title`,
    `passages` — what it quotes of the document, when it does)."""
    needles = _needles(path, title)
    requirements = [{"number": n, "title": str(t or "")}
                    for n, t, body in uses.requirements if _mentions(body, needles)]
    cards = []
    for ref, card_title, body in uses.cards:
        passages = passages_quoted(body, text) if text else []
        if passages or _mentions(body, needles):
            cards.append({"ref": str(ref), "title": str(card_title or ""), "passages": passages})
    return {"requirements": requirements[:MAX_USERS], "cards": cards[:MAX_USERS]}


# ── the reads ──────────────────────────────────────────────────────────────────────────────────

def _store(project):
    from beeverforge.product.documents.store import Store
    from beeverforge.product.key import product_key

    return Store(product_key(project))


def gather_uses(project) -> Uses:
    """The requirements' and the cards' texts — read now, and what could not be read named."""
    uses = Uses()
    try:
        from beeverforge.product.module import ProductModule

        ctx = ProductModule(project, via="api").context()
        for req in getattr(getattr(ctx, "corpus", None), "requirements", []) or []:
            uses.requirements.append((getattr(req, "number", ""), getattr(req, "title", ""),
                                      getattr(req, "body", "")))
    except Exception as exc:  # noqa: BLE001 — said: a count of 0 here is not "nothing uses it"
        log.warning("BEEVERFORGE_DOCUMENTS_NO_REQUIREMENTS product (%s)", str(exc)[:120])
        uses.gaps.append("which requirements use each document could not be read")
    try:
        from beeverforge.product.board import read_board

        tickets, error = read_board(project, limit=0)
        if error:
            raise RuntimeError(error)
        uses.cards = [(t.number, t.title, t.body) for t in tickets]
    except Exception as exc:  # noqa: BLE001 — said, as above
        log.warning("BEEVERFORGE_DOCUMENTS_NO_CARDS product (%s)", str(exc)[:120])
        uses.gaps.append("which cards use each document could not be read")
    return uses


def _source(path: str, line: dict | None) -> dict:
    """Where a document came from, as far as it is recorded: the conversation's thread when it was
    a shared one, and the PO's own distillates, which the platform writes."""
    if line:
        return {"kind": line.get("source", UPLOADED), "thread": line.get("thread", ""),
                "conversation": bool(line.get("from_conversation")) or
                line.get("source") == CONVERSATION}
    from beeverforge.product.documents.record import DISTILLATES

    if PurePosixPath(path).parts[:1] == (DISTILLATES,):
        return {"kind": PO, "thread": "", "conversation": False}
    if PurePosixPath(canonical(path)).parts[:1] == ("from-chat",):
        return {"kind": CONVERSATION, "thread": "", "conversation": True}
    return {"kind": UPLOADED, "thread": "", "conversation": False}


def _ingested_name(path: str, line: dict, record) -> str:
    """The title the ingestion read from the document, else its file name — what a card or a
    requirement that uses it names."""
    return str(getattr(record, "title", "") or line.get("title") or PurePosixPath(path).name)


def _summary(path: str, line: dict, record, prov: dict | None) -> dict:
    """One document's row. Its `name` is THE TITLE THE PERSON AGREED TO when it was filed on their
    yes (K3, kept in its provenance), and the ingested one otherwise."""
    name = PurePosixPath(path).name
    return {"id": doc_id(path), "path": path, "file": name,
            "name": str((prov or {}).get("title") or _ingested_name(path, line, record)),
            "type": str(line.get("type") or "") or "unknown",
            "size": int(line.get("size") or 0), "pages": getattr(record, "pages", None),
            "added_by": str((prov or {}).get("by") or ""),
            "added_at": str((prov or {}).get("at") or getattr(record, "ingested_at", "") or ""),
            "date": str(getattr(record, "date", "") or ""),
            "audience": str(line.get("audience") or "internal"),
            "source": _source(path, prov), "readable": bool(line.get("readable")),
            "reason": str(line.get("reason") or "")}


def _provenance(project) -> tuple[dict, list[str]]:
    from beeverforge.product.documents import provenance
    from beeverforge.product.key import product_key

    try:
        return provenance.read(product_key(project)), []
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_DOCUMENT_PROVENANCE_UNREAD product (%s)", str(exc)[:120])
        return {}, ["who added each document could not be read"]


def _records_dir(project) -> str:
    """The folder of the product's context repository its design records live in (T7,
    `product_material.records_dir_in`) — `""` when it keeps none there or it cannot be read."""
    try:
        from beeverforge.product.module import ProductModule
        from beeverforge.runtime.product_material import records_dir_in

        ctx = ProductModule(project, via="api").context()
        root = getattr(ctx, "docs_path", "") or ""
        return records_dir_in(Path(root), project=str(getattr(project, "name", "") or "")) \
            if root else ""
    except Exception as exc:  # noqa: BLE001 — every document is then listed as a document
        log.info("the records folder of %s could not be read (%s)",
                 getattr(project, "name", "?"), str(exc)[:120])
        return ""


def _delivered_by(card: str, titles: dict[str, str]) -> dict | None:
    ref = str(card or "").strip().lstrip("#")
    return {"ref": ref, "title": titles.get(ref, "")} if ref else None


def _as_a_kind(row: dict, path: str, records_dir: str, prov: dict | None,
               titles: dict[str, str]) -> dict:
    """A document of the context repository with its KIND (T4): a design record when it sits in
    the records folder, with its number, and the card that delivered it from its provenance."""
    from beeverforge.product import design_records, records

    kind = design_records.kind_in_context(path, records_dir)
    number = records.number_of(PurePosixPath(path).name) if kind == design_records.RECORD else None
    return {**row, "kind": kind, "number": design_records.shown_number(number),
            "read_only": False,
            "delivered_by": _delivered_by(str((prov or {}).get("card") or ""), titles)}


def _from_the_code(row: dict, uses: Uses, titles: dict[str, str]) -> dict:
    """A design record an unmoved project keeps in its code repository, as a row of the ONE list:
    read only, with the card whose job added it (`design_records.listed`)."""
    used = usage(row["path"], row["name"], row["text"], uses)
    return {"id": row["id"], "path": row["path"], "file": row["file"], "name": row["name"],
            "type": row["type"], "size": row["size"], "pages": None, "added_by": "",
            "added_at": "", "date": "", "audience": "internal",
            "source": {"kind": "delivered" if row["delivered_by"] else "repository",
                       "thread": "", "conversation": False},
            "readable": True, "reason": "", "kind": row["kind"], "number": row["number"],
            "read_only": True, "delivered_by": _delivered_by(row["delivered_by"], titles),
            "requirements": len(used["requirements"]), "cards": len(used["cards"])}


def _found(row: dict, text: str, query: str) -> bool:
    from beeverforge.product import design_records

    return design_records.matches({**row, "text": text}, query)


def product_documents(project, *, store=None, uses: Uses | None = None,
                      provenance: dict | None = None, q: str = "", records=None,
                      records_dir: str | None = None) -> dict:
    """Every document of the product — see the module. RAISES `OSError`/`ValueError` when the
    document index cannot be read: the caller says so, and it is never "no documents".

    ONE LIST (T4): each row has its `kind` — `design_record` for one in the context repository's
    records folder, with its `number` ("ADR-0037") and `delivered_by: {ref, title}` from its
    provenance, else `document` — and an unmoved project's records, read only from the code
    repository (`design_records.listed`), join the same list. `q` finds any of them by number or
    by words. `records` is those rows `(rows, gaps)` and `records_dir` the records folder, as the
    caller read them (the `product_documents` row does): left out, no code repository is read and
    the folder is the platform's default — this function reads no repository of its own."""
    store = store or _store(project)
    index = store.index()
    gaps: list[str] = []
    if provenance is None:
        provenance, said = _provenance(project)
        gaps += said
    if uses is None:
        uses = gather_uses(project)
    gaps += uses.gaps

    from beeverforge.contracts.product import records_folder

    folder = records_folder(None)[0] if records_dir is None else records_dir
    titles = {str(n): str(t) for n, t, _b in uses.cards}
    rows = []
    table = ids(index.get("paths") or {})
    for path, line in sorted((index.get("paths") or {}).items()):
        record = store.get(path, line["digest"]) if line.get("digest") else None
        row = {**_summary(path, line, record, provenance.get(path)), "id": table[path]}
        text = getattr(record, "text", "") or ""
        row = _as_a_kind(row, path, folder, provenance.get(path), titles)
        if q and not _found(row, text, q):
            continue
        # what uses it is read by the document's own title, never the agreed one (K3)
        used = usage(path, _ingested_name(path, line, record), text, uses)
        row["requirements"], row["cards"] = len(used["requirements"]), len(used["cards"])
        rows.append(row)
    listed, said = records if records is not None else ([], [])
    gaps += said
    # A RECORD HELD IN BOTH PLACES IS LISTED ONCE, FROM THE CONTEXT REPOSITORY: while `records
    # move` is half done — filed into the context, the card that takes them out of the code not
    # yet delivered — every pass reads it from there (`orchestrator/context.py`, REPLACED), and so
    # does this list. Asked of the whole index, never of what `q` kept
    from beeverforge.product import design_records

    moved = {PurePosixPath(p).name for p in (index.get("paths") or {})
             if design_records.kind_in_context(p, folder) == design_records.RECORD}
    rows += [_from_the_code(r, uses, titles) for r in listed
             if r["file"] not in moved and (not q or _found(r, r["text"], q))]
    return {"project": str(getattr(project, "name", "") or ""), "documents": rows,
            "total": len(rows), "checked_at": index.get("checked_at"), "gaps": gaps,
            "query": q}


def product_document(project, ident: str, *, store=None, uses: Uses | None = None,
                     provenance: dict | None = None) -> dict | None:
    """One document: its summary, its text as blocks (the ones a card quotes marked `quoted_by`) and
    who uses it. None when the product holds no document with this id. RAISES as
    `product_documents` does."""
    from beeverforge.product import design_records

    if str(ident or "").startswith(design_records.ID_PREFIX):
        return _a_record(project, str(ident), uses=uses)
    store = store or _store(project)
    index = store.index()
    paths = index.get("paths") or {}
    path = path_of(ident, paths)
    if not path:
        return None
    line = paths[path]
    if provenance is None:
        provenance, _said = _provenance(project)
    if uses is None:
        uses = gather_uses(project)
    record = store.get(path, line["digest"]) if line.get("digest") else None
    text = str(getattr(record, "text", "") or "")
    row = {**_summary(path, line, record, provenance.get(path)), "id": ids(paths)[path]}
    used = usage(path, _ingested_name(path, line, record), text, uses)
    blocks = blocks_of(text)
    for block in blocks:
        held = _norm(_block_text(block))
        refs = [c["ref"] for c in used["cards"] for p in c["passages"]
                if held and len(held) >= MIN_PASSAGE and (_norm(p) in held or held in _norm(p))]
        if refs:
            block["quoted_by"] = list(dict.fromkeys(refs))
    return {**row, "blocks": blocks, "truncated": bool(getattr(record, "truncated", False)),
            "used_by": used, "gaps": uses.gaps, "requirements_cited": list(
                getattr(record, "requirements", []) or []),
            "cards_cited": list(getattr(record, "cards", []) or []),
            "summary": str(getattr(record, "summary", "") or "")}


def _a_record(project, ident: str, *, uses: Uses | None = None, records=None) -> dict | None:
    """One design record of an unmoved project's code repository, read only — its text as blocks,
    who uses it and the card that delivered it. None when no listed record has this id."""
    from beeverforge.product import design_records

    listed, said = records if records is not None else design_records.listed(project)
    found = next((r for r in listed if r["id"] == ident), None)
    if found is None:
        return None
    if uses is None:
        uses = gather_uses(project)
    titles = {str(n): str(t) for n, t, _b in uses.cards}
    return {**_from_the_code(found, uses, titles), "blocks": blocks_of(found["text"]),
            "truncated": False,
            "used_by": usage(found["path"], found["name"], found["text"], uses),
            "gaps": [*uses.gaps, *said], "requirements_cited": [], "cards_cited": [],
            "summary": ""}


def documents_citing(project, number: int, *, store=None,
                     uses: Uses | None = None) -> tuple[list[dict], list[str]]:
    """`([{"id", "name"}], gaps)` — the documents a requirement cites: those whose usage lists
    the requirement (`usage`: the requirement's text names the document). `gaps` says what could
    not be read. RAISES as `product_documents` does when the index cannot be read."""
    store = store or _store(project)
    index = store.index()
    if uses is None:
        uses = gather_uses(project)
    found = []
    for path, line in sorted((index.get("paths") or {}).items()):
        record = store.get(path, line["digest"]) if line.get("digest") else None
        name = str(getattr(record, "title", "") or line.get("title") or PurePosixPath(path).name)
        used = usage(path, name, getattr(record, "text", "") or "", uses)
        if any(str(r["number"]) == str(number) for r in used["requirements"]):
            found.append({"id": doc_id(path), "name": name})
    return found, list(uses.gaps)


def name_of(project, path: str, *, store=None) -> str:
    """What a document is called: its title when it has one, else its file name."""
    line = ((store or _store(project)).index().get("paths") or {}).get(path) or {}
    return str(line.get("title") or PurePosixPath(path).name)
