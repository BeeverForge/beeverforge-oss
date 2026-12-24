"""What the index holds, one ITEM at a time, and how each source becomes items (#269 slice 2).

AN ITEM IS A THING THAT CAN BE CITED. Each carries what a citation needs — where it is (`source`,
and `locator`: a page, a section, a row), when it is dated and by what (`date`, `date_from`), how
it was read (`origin`) — and what the filters need before any ranking: the product, the audience
label, and for a line of a conversation, which conversation (as a digest), whether it is somebody's
private one, and whether it was said to the role.

    document     a chunk of one document's text, as slice 1 read it (`DocumentRecord`) — or, for
                 one that could not be read, the fact that it exists and why: "could not read"
                 never becomes "nothing there" (ADR-0053 D11)
    decision     a decision a model read in a document (marked as a model's reading), or a row of a
                 requirement's decision register
    requirement  one requirement of the corpus — the curated truth — with its status and what
                 superseded it
    card         a closed card of the board, and how it closed
    turn         one line of a conversation of the product
    distillate   a chunk of what a conversation that went quiet agreed, asked and decided, as a
                 model distilled it into the context repository (#269 slice 3, ADR-0053 D4) — a
                 reading, cited as evidence; a DIRECT conversation's comes back only to it
    memory       one thing the role remembered of a person or of the product, written by a
                 distiller or corrected by a person (`memory/people.py`, ADR-0060)

EVERY ITEM SAYS HOW IT REACHED THE ROLE (ADR-0060). `origin_kind` is `private` (said in one
person's own conversation), `room` (in a room), `shared` or `product` (what the product records
itself), and `person` is the sealed digest of whom it is about — never a name. They are columns of
every item and so of every vector, and the filters of `search.py` read them before any ranking.

TIME AND SUPERSESSION ARE DATA (ADR-0053 D3). A requirement carries its status and the number that
superseded it, exactly as the corpus says (`corpus.Requirement`); a row of its register carries the
requirement's. A document is not given a status here: whether it speaks for what holds today
depends on the requirements it cites, which the corpus can change without the document changing,
so the search decides it when it reads (`search.py`). Nothing a model wrote is ever given more
weight than that: a decision read from a document is `origin` "a model's reading".

PIECES. A long text is never ONE item: one vector averaged over twenty thousand characters
is close to nothing in particular, so what was said in the middle of a long answer, or one rule of
a long requirement, could be found only when the words happened to match. A document's chunks were
already pieces; a line of a conversation, a requirement and a card's body are cut the same way
(`in_pieces`: at headings, paragraphs, list items, then sentences, never in the middle of a word; a
requirement's numbered rule stays whole). Every piece is an item of its source's group and carries
every mark of it - audience, privacy, conversation, person, status, the requirements and cards it
cites - so the filters, the supersession rule and an erasure treat a piece as the whole, and the
search shows one hit per group, at the piece that matched. A text that fits in one piece is the
item it always was.

GROUPS. Every item belongs to the GROUP of its source — a document's path, a requirement's number,
a card, a line — and a group is replaced whole when its source's version changes (`sync.py`).
"""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field, replace
from pathlib import PurePosixPath

from beeverforge.contracts.document import CLIENT, INTERNAL, DocumentRecord, narrowest

log = logging.getLogger("beeverforge.product.index")

DOCUMENT, DECISION, REQUIREMENT, CARD, TURN = ("document", "decision", "requirement", "card",
                                               "turn")
DISTILLATE = "distillate"
#: What the role remembered of its people and its product (`memory/people.py`, ADR-0060): a card
#: entry, a promise, a decision, a nameless paraphrase of what was said in a private conversation.
MEMORY = "memory"
KINDS = (DOCUMENT, DECISION, REQUIREMENT, CARD, TURN, DISTILLATE, MEMORY)

#: WHAT A PRODUCT PUBLISHES, and what it does not — every kind of `KINDS` on one side or the other
#: (#988). A product publishes its context repository's documents, the decisions a model read in
#: them, the requirements corpus and its board's cards; a search read a client makes
#: (`api/app.py::product_search`) returns ONLY these. A line of a conversation and a model's
#: distillate of one are a conversation's, private or not, and are never a hit of that read — the
#: recall block and the role's own `[[BUSCA: …]]` searches are where a turn meets them, never a
#: client. A kind added to `KINDS` later belongs on one side here before the suite passes
#: (`tests/test_the_product_search_read_model.py`): "every kind is classified" is the guard that
#: keeps a new kind from reaching a client's read by default.
PUBLISHED_KINDS = (DOCUMENT, DECISION, REQUIREMENT, CARD)
CONVERSATION_KINDS = (TURN, DISTILLATE, MEMORY)

#: What an item says about itself. `current` is the only one handed over as what holds today;
#: `superseded` and `dropped` are history, `closed` a card that is done with, `open` a card still
#: on the board as the index last read it, `unreadable` a document that exists and could not be
#: read.
CURRENT, SUPERSEDED, DROPPED, CLOSED, UNREADABLE = ("current", "superseded", "dropped", "closed",
                                                     "unreadable")
OPEN = "open"

#: How long a chunk of a document is, in characters — about a paragraph or two: long enough to
#: carry a decision with its reason, short enough that a hit points at the page that says it.
CHUNK_CHARS = 1200
#: The most one source (a line of a conversation, a requirement, a card's body) is indexed from:
#: a runaway text (a log pasted into a card, a file pasted into a chat) is cut here, and the cut is
#: logged. It was 4,000 for a card only, because a card was ONE item with ONE vector - a longer
#: body diluted it into a vector of nothing in particular. A card is cut into pieces now, each with
#: its own vector, so the body is kept whole and this is only the bound on what one source may cost.
CARD_CHARS = 100_000
SOURCE_CHARS = 400_000
#: A numbered rule of a requirement stays whole in one piece up to this long (past it, it is cut
#: at its sentences): a rule cut in the middle is a rule nobody can find by meaning, or read.
RULE_CHARS = 3 * CHUNK_CHARS
#: The cutter's version, in the digest of a source that is cut into pieces - raised when the way
#: of cutting changes, so every source cut by the old way is cut again by the next sync (a source
#: of one piece keeps its digest, and its vector).
PIECING = "pieces:1"


@dataclass(frozen=True)
class Item:
    """One citable thing. `grp` is its source's group; `id` is unique within the product."""

    id: str
    grp: str
    product: str
    kind: str
    source: str
    text: str
    audience: str = INTERNAL
    status: str = CURRENT
    locator: str = ""
    title: str = ""
    date: str = ""
    date_from: str = ""
    origin: str = ""
    #: for a requirement, and a row of its register: the requirement that superseded it
    successor: int | None = None
    #: the exact references the item carries — requirement numbers and card refs
    requirements: tuple[int, ...] = ()
    cards: tuple[str, ...] = ()
    #: a line of a conversation, or a conversation's distillate: the conversation's digest,
    #: whether it is one person's, and whether it was said to the role (ADR-0051 D14)
    conversation: str = ""
    private: bool = False
    addressed: bool = True
    #: how the item reached the role (`memory.people.ORIGINS`) and whom it is about (a sealed
    #: digest, `speaker.sealed`) - "" when the item is nobody's
    origin_kind: str = ""
    person: str = ""
    extra: dict = field(default_factory=dict, compare=False)

    def marked(self) -> str:
        """`origin_kind`, as the item says it or as its kind implies it: a conversation's line is
        private or a room's, everything the product holds itself is the product's."""
        if self.origin_kind:
            return self.origin_kind
        if self.kind in (TURN, DISTILLATE, MEMORY):
            return "private" if self.private else "room"
        return "product"


def conversation_digest(key: str) -> str:
    """A conversation's key as the index keeps it — compared, never read back. The same spelling
    the write log keeps a conversation in (`product/semaphore.py::_where`)."""
    return hashlib.sha256(str(key).encode("utf-8")).hexdigest()[:16] if key else ""


def digest_of(*parts: object) -> str:
    """A source's version, for a source that has no digest of its own."""
    return hashlib.sha256("\x1f".join(str(p) for p in parts).encode("utf-8")).hexdigest()


# ── documents ───────────────────────────────────────────────────────────────────────────────────

_PAGE = re.compile(r"^\[page (\d+)\]")
#: The heading runs to the end of its line; `_heading_name` drops its closing `#`s (#76): a lazy
#: `.+?` closed by `\s*#*\s*$` scanned the rest of the line from every end it tried.
_HEADING = re.compile(r"^#{1,6}\s+([^\n]+)", re.MULTILINE)


def _heading_name(raw: str) -> str:
    """A heading's name: its text without the closing `#`s and the space around them, never
    shorter than one character — what `(.+?)\\s*#*\\s*$` took."""
    return (raw.rstrip().rstrip("#").rstrip() or raw[:1]).strip()


#: A line that starts a list item - a bullet or a number - at the margin or nearly: what a long
#: answer or a requirement is made of, and where it may be cut.
_LIST_ITEM = re.compile(r"[ ]{0,3}(?:[-*+\u2022]|\d{1,3}[.)]|[A-Za-z][.)])[ \t]+")
#: A requirement's numbered rule: `1.`, `2)`, `**3.**`, `R4`, `BR-5` - never cut in the middle.
_RULE = re.compile(r"[ ]{0,3}[*_]{0,2}(?:\d{1,3}[.)]|(?:R|RF|RN|BR|REQ)-?\d+(?![\w]))")
_RULE_AT = re.compile(r"\n(?=" + _RULE.pattern + ")")
_SENTENCE_END = re.compile(r"(?<=[.!?;:])\s+")


def _pack(parts: list[str], joiner: str) -> list[str]:
    """`parts` joined in order into texts of at most `CHUNK_CHARS` - a part is never cut here."""
    out: list[str] = []
    buf: list[str] = []
    size = 0
    for part in parts:
        if buf and size + len(joiner) + len(part) > CHUNK_CHARS:
            out.append(joiner.join(buf))
            buf, size = [], 0
        buf.append(part)
        size += len(part) + (len(joiner) if len(buf) > 1 else 0)
    if buf:
        out.append(joiner.join(buf))
    return out


def _words(text: str) -> list[str]:
    """A text longer than a piece cut where a word ends: at its sentences, then at its spaces. A
    word longer than a piece (a pasted blob with no space) is the one thing cut inside."""
    parts: list[str] = []
    for sentence in _SENTENCE_END.split(text):
        if len(sentence) <= CHUNK_CHARS:
            parts.append(sentence)
            continue
        for word in sentence.split():
            parts.extend(word[i:i + CHUNK_CHARS] for i in range(0, len(word), CHUNK_CHARS))
    return _pack(parts, " ")


def _units(piece: str) -> list[str]:
    """A paragraph as the lines it is made of, a list item with its indented continuation lines
    kept together - the places a long paragraph may be cut at."""
    units: list[str] = []
    for line in piece.split("\n"):
        if units and line[:1] in (" ", "\t") and not _LIST_ITEM.match(line):
            units[-1] += "\n" + line
        else:
            units.append(line)
    return units


def _split_long(piece: str, *, rules: bool) -> list[str]:
    """A paragraph longer than a piece cut at its list items and lines, then at its sentences,
    then at its words - never in the middle of a word. With `rules` a numbered rule stays whole up
    to `RULE_CHARS`."""
    out: list[str] = []
    buf: list[str] = []
    size = 0

    def flush() -> None:
        nonlocal buf, size
        if buf:
            out.append("\n".join(buf))
        buf, size = [], 0

    for unit in _units(piece):
        if not unit.strip():
            continue
        whole = rules and len(unit) <= RULE_CHARS and bool(_RULE.match(unit))
        if len(unit) > CHUNK_CHARS and not whole:
            flush()
            out.extend(_words(unit))
        elif len(unit) > CHUNK_CHARS:
            flush()
            out.append(unit)
        else:
            if buf and size + 1 + len(unit) > CHUNK_CHARS:
                flush()
            buf.append(unit)
            size += len(unit) + (1 if len(buf) > 1 else 0)
    flush()
    return out


def _paragraphs(text: str, rules: bool) -> list[str]:
    """The paragraphs of `text`. With `rules`: each numbered rule is a paragraph of its own, and a
    paragraph indented under a rule (its continuation after a blank line) stays with it."""
    paras = re.split(r"\n\s*\n", text or "")
    if not rules:
        return paras
    out: list[str] = []
    for para in paras:
        for part in _RULE_AT.split(para):
            indented = part[:2].strip() == "" and bool(part.strip())
            if out and indented and _RULE.match(out[-1]):
                out[-1] += "\n\n" + part
            else:
                out.append(part)
    return out


def chunks(text: str, *, rules: bool = False) -> list[tuple[str, str]]:
    """`(locator, text)` - a document cut into chunks at paragraph boundaries, each told where it
    is: `page N` for a PDF's page (the PDF row marks them, `[page N]`), `§ heading` for a section
    of markdown. A new page or a new section starts a new chunk, so a citation points at it. A
    paragraph longer than a chunk is cut at its list items, sentences and words, never in the
    middle of one; with `rules` (a requirement) a numbered rule is kept whole."""
    out: list[tuple[str, str]] = []
    buf: list[str] = []
    size = 0
    here = where = ""
    for para in _paragraphs(text, rules):
        piece = para.strip()
        if not piece:
            continue
        page = _PAGE.match(piece)
        heading = _HEADING.match(piece.splitlines()[0])
        if page:
            here = f"page {page.group(1)}"
        elif heading:
            here = f"§ {_heading_name(heading.group(1))[:80]}"
        if buf and (size + len(piece) > CHUNK_CHARS or here != where):
            out.append((where, "\n\n".join(buf)))
            buf, size = [], 0
        if not buf:
            where = here
        if len(piece) > CHUNK_CHARS:
            if buf:
                out.append((where, "\n\n".join(buf)))
                buf, size = [], 0
            out.extend((here, part) for part in _split_long(piece, rules=rules))
            continue
        buf.append(piece)
        size += len(piece)
    if buf:
        out.append((where, "\n\n".join(buf)))
    return out


def piecing(text: str) -> str:
    """What a source's digest says of how it was cut: nothing for a text that is one piece (its
    digest, and its vector, are what they were before pieces), the cutter's version for a longer
    one - so the next sync cuts it again, whichever way it was held before."""
    return PIECING if len(text or "") > CHUNK_CHARS else ""


def _capped(text: str, what: str) -> str:
    if len(text) <= SOURCE_CHARS:
        return text
    log.warning("BEEVERFORGE_INDEX_SOURCE_CAPPED %s of %d characters is indexed up to %d", what,
                len(text), SOURCE_CHARS)
    return text[:SOURCE_CHARS]


def in_pieces(item: Item, *, body: str | None = None, head: str = "",
              rules: bool = False) -> list[Item]:
    """`item` as the pieces of its text, one item each: the same group, and every mark of the
    source (audience, status, privacy, conversation, person, cited requirements and cards) on each
    - so every filter, the supersession rule and an erasure hold for a piece as for the whole.

    A text that fits in one piece is the item exactly as it was. Otherwise the first piece keeps
    the item's id and the rest are `<id>#p<n>`; each says in `locator` which part of how many (and
    the section it is in), and in `extra` where in the source it starts and ends, so a reader
    opens the source at that place. `head` is a card's title: the first piece's, never cut."""
    text = item.text if body is None else body
    text = _capped(text, item.id)
    if len(text) <= CHUNK_CHARS:
        return [item] if body is None else [replace(item, text=f"{head}\n\n{text}".strip())]
    cut = chunks(text, rules=rules)
    total = len(cut)
    out: list[Item] = []
    cursor = 0
    for n, (where, said) in enumerate(cut):
        # WHERE IN THE SOURCE: pieces are in order and do not overlap, so each is looked for from
        # where the last one ended - whole first (joined paragraphs read as they were written),
        # else by its opening
        at = text.find(said, cursor)
        if at < 0:
            at = text.find(said[:60], cursor)
        start = at if at >= 0 else cursor
        cursor = start + len(said)
        part = f"part {n + 1} of {total}"
        out.append(replace(
            item, id=item.id if n == 0 else f"{item.id}#p{n}",
            text=f"{head}\n\n{said}".strip() if n == 0 and head else said,
            locator=(f"{where}, {part}" if where else part) if total > 1 else where,
            extra={**item.extra, "piece": n + 1, "pieces": total, "from": start,
                   "to": start + len(said)}))
    return out


def _read_by(record: DocumentRecord) -> str:
    """How the record's text was read — the part of a citation that says how far to trust it."""
    if record.from_image:
        return (f"read from an image ({record.row or record.type}) — a number read off it may be "
                f"wrong")
    kind = {"email": "an e-mail", "pdf": "a PDF", "markdown": "a markdown document",
            "text": "a text file", "mermaid": "a mermaid diagram", "drawio": "a draw.io diagram",
            "svg": "an SVG drawing", "html": "an HTML page"}.get(record.type, "a document")
    return f"{kind}, parsed ({record.row or record.type})"


#: How a distillate says it was read — a model's reading of a conversation, never its words.
DISTILLED = ("a conversation, distilled by a model after it went quiet — a reading of what was "
             "said, cited as evidence, never a decision")


def from_record(record: DocumentRecord) -> list[Item]:
    """One version of one document as items: its chunks and the decisions a model read in it — or,
    when it could not be read, one item saying that it exists and why.

    A CONVERSATION'S DISTILLATE (`documents/record.py::distillate_of`) is a document of its own
    kind, carrying its conversation's digest and whether it was one person's: the filter that sends
    a private conversation's lines back only to it sends its distillate back only to it too."""
    from beeverforge.product.documents.record import distillate_of

    grp = f"doc:{record.path}"
    distilled = distillate_of(record.path)
    kind = DOCUMENT if distilled is None else DISTILLATE
    # A RESOURCE SERVER'S DOCUMENT IS CITED TO ITS RESOURCE AND VERSION (#274): its `path` is the
    # store's key, its `source_uri` the address the reader can name, and every locator carries the
    # version so a chunk is never cited without it. A file document has neither and reads as before.
    citation = record.source_uri or record.path
    version = f"version {record.source_version}" if record.source_version else ""

    def _located(locator: str) -> str:
        return ", ".join(part for part in (version, locator) if part)

    base = dict(grp=grp, product=record.product, source=citation,
                audience=narrowest(record.audience), title=record.title or record.path,
                date=record.date, date_from=record.date_from,
                requirements=tuple(record.requirements), cards=tuple(record.cards))
    if distilled is not None:
        base.update(private=distilled[0], conversation=distilled[1],
                    origin_kind="private" if distilled[0] else "room")
    if not record.readable:
        # NAMED BY ITS PATH AND ITS TITLE, so a search for it finds it — and finds that it could
        # not be read, which is the answer, rather than nothing
        words = " ".join(re.split(r"[/_.\-]+", record.path))
        return [Item(id=f"{grp}#0", kind=kind, status=UNREADABLE, origin="not read",
                     locator=_located(""),
                     text=f"{record.title or record.path} ({words}) — this document exists in the "
                          f"context repository and could not be read: {record.reason}",
                     **base)]
    origin = _read_by(record) if distilled is None else DISTILLED
    items = [Item(id=f"{grp}#{n}", kind=kind, locator=_located(locator), text=text, origin=origin,
                  **base)
             for n, (locator, text) in enumerate(chunks(record.text))]
    if distilled is not None:
        # A READING IS NOT READ AGAIN: the decisions of a distillate are its own sections, and a
        # model's reading of a model's reading is not given a line of its own
        return items
    for n, decision in enumerate(record.decisions if record.derived.decisions else ()):
        said = str(decision.text or "").strip()
        if not said:
            continue
        items.append(Item(id=f"{grp}!d{n}", kind=DECISION, locator=_located(f"decision {n + 1}"),
                          text=said, origin=f"a model's reading of {origin.split(',')[0]} — not "
                                            f"the document's own words",
                          **{**base, "date": str(decision.date or "") or record.date,
                             "date_from": ("the document, as the model read it" if decision.date
                                           else record.date_from)}))
    return items


# ── requirements ────────────────────────────────────────────────────────────────────────────────

#: The lines of a requirement file that are not what it promises: its heading and its header —
#: status, date, what it supersedes, and who asked (a name, which never crosses into another
#: conversation — ADR-0051 D9) — which the item carries as fields; and the register's own table,
#: indexed row by row as decisions.
#: `[ \t]`, not `\s`, before and after the bullet (#76): `^\s*` spanned blank lines and backtracked.
_HEADER_LINE = re.compile(r"^[ \t]*(?:#\s+REQ-\d+.*"
                          r"|[-*][ \t]*\**(?:Asked by|Status|Date|Supersedes):?\**.*)$",
                          re.MULTILINE | re.IGNORECASE)


def _register(body: str) -> tuple[str, list[tuple[str, str]]]:
    """`(body without the register, [(day, decision)])` — the rows of "Decisions taken during
    execution", without who decided (a name, ADR-0051 D9)."""
    from beeverforge.product.corpus import find_decisions_table

    span = find_decisions_table(body)
    if span is None:
        return body, []
    rows: list[tuple[str, str]] = []
    for line in body[span[0]:span[1]].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 2 or not line.strip().startswith("|"):
            continue
        day, said = cells[0], cells[1]
        if not said or set(said) <= set("-: ") or day.lower() in ("date", "data", "day"):
            continue
        rows.append((day if re.match(r"^\d{4}-\d{2}-\d{2}$", day) else "", said))
    return body[:span[0]] + body[span[1]:], rows


def from_requirement(requirement, *, product: str, requirements_dir: str = "") -> list[Item]:
    """A requirement of the corpus, and each row of its decision register — the curated truth, so
    its status and its successor are the corpus's own (`corpus.Requirement`)."""
    from beeverforge.product.corpus import DROPPED as REQ_DROPPED
    from beeverforge.product.corpus import SUPERSEDED as REQ_SUPERSEDED
    from beeverforge.product.documents.record import cards_cited

    number = int(requirement.number)
    grp = f"req:{number:04d}"
    path = str(PurePosixPath(requirements_dir or ".") / str(requirement.path))
    path = path[2:] if path.startswith("./") else path
    status = (SUPERSEDED if requirement.status == REQ_SUPERSEDED
              else DROPPED if requirement.status == REQ_DROPPED else CURRENT)
    successor = requirement.superseded_by if status == SUPERSEDED else None
    body, rows = _register(str(requirement.body or ""))
    body = re.sub(r"\n{3,}", "\n\n", _HEADER_LINE.sub("", body))
    title = f"REQ-{number:04d} — {requirement.title or requirement.slug}"
    # ITS OWN NUMBER, never the ones it cites: a requirement stands or falls by its own status,
    # and "requirement 4" must find REQ-0004 — not every requirement that mentions it
    base = dict(grp=grp, product=product, source=path, audience=CLIENT, status=status,
                successor=successor, requirements=(number,),
                origin="the requirements corpus — the product's agreed record")
    # EVERY NUMBERED RULE STAYS WHOLE in a piece (`in_pieces(rules=True)`), and every piece carries
    # the cards the requirement cites and its status: found by one rule, it is still the requirement
    whole = Item(id=grp, kind=REQUIREMENT, title=title, text=body.strip() or title,
                 date=requirement.date, date_from="the requirement's date" if requirement.date
                 else "", cards=tuple(cards_cited(body)),
                 extra={"corpus_status": requirement.status}, **base)
    items = in_pieces(whole, rules=True)
    for n, (day, said) in enumerate(rows):
        items.append(Item(id=f"{grp}!d{n}", kind=DECISION, title=title, text=said,
                          locator=f"decision register, row {n + 1}", date=day,
                          date_from="the register's row" if day else "",
                          cards=tuple(cards_cited(said)), **base))
    return items


# ── cards ───────────────────────────────────────────────────────────────────────────────────────

def from_card(card, *, product: str, member: str) -> list[Item]:
    """A card with its body, open or closed, and how it stands: closed is not delivered, the
    reason says which.

    OPEN CARDS ARE INDEXED TOO (#567). Only closed ones were — "an open one is the board's
    business" — and the board the role is handed carries a number, a state and a title. On a live
    run the role judged two open cards' overlap from their titles, and advised closing the only
    one that carried a requirement's first front; the other's body opened with "building on the
    per-version storage", and nothing put that sentence in front of it. An open card is now found
    by its words like a closed one, marked open as the board showed it when this read it — where
    it stands now is still the board's to say."""
    from beeverforge.product.documents.record import requirements_cited

    ref = str(getattr(card, "number", "") or "").strip()
    if not ref:
        return []
    title = str(getattr(card, "title", "") or "").strip()
    body = str(getattr(card, "body", "") or "")[:CARD_CHARS]  # a bound on a runaway, not a cut
    closed = str(getattr(card, "state", "") or "").lower() == "closed"
    reason = str(getattr(card, "state_reason", "") or "").lower()
    how = ({"completed": "closed as delivered", "not_planned": "closed as not planned"}.get(
        reason, "closed (the tracker does not say why)") if closed
        else "open when the index last read it")
    when = str(getattr(card, "updated_at", "") or "")[:10]
    whole = Item(id=f"card:{member}:{ref}", grp=f"card:{member}:{ref}", product=product,
                 kind=CARD, source=f"card #{ref} ({member})", title=f"#{ref} — {title}",
                 text=f"{title}\n\n{body}".strip(), audience=CLIENT,
                 status=CLOSED if closed else OPEN,
                 date=when, date_from="the card's last update" if when else "",
                 origin=f"the board — {how}", cards=(ref,),
                 requirements=tuple(requirements_cited(f"{title}\n{body}")))
    # THE WHOLE BODY, IN PIECES: its title is on the first, its title column on every one
    return in_pieces(whole, body=body, head=title) if len(whole.text) > CHUNK_CHARS else [whole]


# ── conversations ───────────────────────────────────────────────────────────────────────────────

def from_turn(said, *, product: str) -> Item:
    """One line of a conversation (`memory/recall.py::Said`). Nobody is named: the actor is not
    kept, only whether a person or the role said it (ADR-0051 D9). The conversation is kept as a
    digest, with whether it is somebody's private one — the filter that sends its lines only back
    to it."""
    from beeverforge.product.conversation import is_private

    where = str(said.where or "")
    who = "the role" if said.role == "agent" else "a person"
    digest = conversation_digest(where)
    # WHOSE IT IS, SEALED (ADR-0060): the owner of a private conversation; in a room, whoever
    # spoke - and nobody for a line the role said
    from beeverforge.memory.people import person_digest

    person = person_digest(where, "" if said.role == "agent" else str(said.actor or ""))
    return Item(id=f"turn:{digest}:{said.ts}", grp=f"turn:{digest}:{said.ts}", product=product,
                kind=TURN, source=f"a {'private ' if is_private(where) else ''}conversation",
                text=str(said.text or ""), audience=CLIENT, date=str(said.ts)[:10],
                date_from="when it was said",
                origin=f"a conversation — {who}"
                       + ("" if said.addressed else ", said in a group to somebody else"),
                conversation=digest, private=is_private(where), addressed=bool(said.addressed),
                origin_kind="private" if is_private(where) else "room", person=person,
                extra={"ts": str(said.ts)})


def from_turn_pieces(said, *, product: str) -> list[Item]:
    """A line of a conversation as the pieces `from_turn` is cut into - the line itself when it is
    short. Every piece is the line's group, with the line's marks (which conversation, whose, said
    to whom), so a private line's pieces are private and a deleted conversation's go with it."""
    return in_pieces(from_turn(said, product=product))


# ── what the role remembered ────────────────────────────────────────────────────────────────────

def from_memory(entry, *, product: str) -> Item:
    """One thing the role remembered (`memory.people.Entry`) as an item. It carries the marks the
    log wrote with it - where it came from, whom it is about, which conversation it was distilled
    from (a digest) - and nothing else about who said it. A private-origin entry is `private`, so
    the filters that keep a private conversation's lines from other people keep it too; it reaches
    another person's turn only through the block the confidence builder makes of it."""
    private = entry.origin_kind == "private"
    title = f"remembered — {entry.kind}" + (f" ({entry.label})" if entry.label else "")
    return Item(id=f"mem:{entry.id}", grp=f"mem:{entry.id}", product=product, kind=MEMORY,
                source="what the role remembered", title=title, text=entry.text,
                audience=CLIENT, date=str(entry.ts)[:10], date_from="when it was learned",
                origin=("what the role remembered of conversations - a reading, never a decision "
                        "or a requirement; never name who said it"),
                conversation=entry.conversation, private=private, addressed=True,
                origin_kind=entry.origin_kind, person=entry.person,
                extra={"scope": entry.scope, "kind": entry.kind, "label": entry.label,
                       "topic": entry.topic})


__all__ = [
    "CARD", "CLOSED", "CONVERSATION_KINDS", "CURRENT", "DECISION", "DISTILLATE", "DOCUMENT",
    "DROPPED", "KINDS", "MEMORY", "OPEN", "PUBLISHED_KINDS", "REQUIREMENT", "SUPERSEDED", "TURN",
    "UNREADABLE", "Item", "chunks", "conversation_digest", "digest_of", "from_card", "from_memory",
    "from_record", "from_requirement", "from_turn", "from_turn_pieces", "in_pieces", "piecing",
]
