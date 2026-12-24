"""What a card delivers, and where it goes (T7 of the call of 2026-12-11).

DECIDED BY THE PRODUCT'S ARCHITECT AND THE OPERATOR: a product's design records are product
documents. They live in the product's context repository, and a card whose deliverable is a
document is delivered INTO THE CONTEXT REPOSITORY — no pull request in the code repository, no
merge wait, no application deploy.

WHAT HAPPENED BEFORE (one project, one week). Every design record or assessment a business person
asked for ran as a code delivery: it took the lane, opened a pull request in the code repository,
waited for a merge, and set off the deploy of the whole application for one markdown file. One such
card stayed "not delivered" for three days because that deploy failed.

THE RULE, PURE (this module reads only what it is handed):

    `delivery_of`   what a card delivers — `code`, `documents` or `both` — decided FROM THE CARD
                    before it starts, and said on it (`delivers:` in its front matter, written by
                    the start check through the card's door). Never discovered at the end of a run.
    `OUTBOX`        where the builder writes the documents, in its own workspace, at the path each
                    will have in the context repository. The product's material it is lent stays
                    read only; the platform carries the outbox (`collect`) and files it through the
                    Documents door (`authoring.file_delivered_documents`) — the builder never has
                    write access to the context repository.
    `refused`       what of an outbox may not be filed: only prose, only under the product's
                    records folder or its documents folder, never the platform's own directory.

A PROJECT THAT NAMES NO CONTEXT REPOSITORY, or whose product keeps no records there yet (the
records folder is not in the repository), delivers every card as code, exactly as before: a record
card writes its record in the code repository by its pull request. ORDER: this rule before the
move — a project whose records were moved and whose next record card still wrote into the code
repository would split them again (`product/records.py` moves them).
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from beeverforge.contracts.run import DeliveredDocument
from beeverforge.contracts.ticket import BOTH, CODE, DELIVERIES, DOCUMENTS

__all__ = ["BOTH", "CODE", "DELIVERIES", "DOCUMENTS", "Delivery", "Undecided", "delivery_of"]

#: WHERE THE BUILDER WRITES WHAT A CARD DELIVERS INTO THE CONTEXT REPOSITORY: a folder at the root
#: of its workspace, laid out as the context repository is (`.beeverforge-outbox/design-records/
#: 0042-the-cache.md`). Never committed to the code repository (`machine._commit` leaves it out),
#: read by the platform once the review passed, and gone with the workspace.
OUTBOX = ".beeverforge-outbox"
#: Where a product document that is not a design record goes in the context repository.
DOCUMENTS_FOLDER = "docs"
#: What a delivered document may be: prose, as the rest of the product's documents.
PROSE = (".md", ".markdown", ".rst", ".txt", ".adoc")
#: THE BOUNDS OF AN OUTBOX: the documents travel in the run's result to the worker, so they are
#: bounded like every payload of the engine. A design record is a page or two; past these the
#: run holds and says which file, and nothing is filed.
FILE_MAX_BYTES = 256_000
TOTAL_MAX_BYTES = 512_000
FILES_MAX = 20

#: A DESIGN RECORD ASKED FOR AS THE DELIVERABLE, never one that is only mentioned: a verb of making
#: it ("write", "draft", "propose", "escreva", "redigir", "elabore") and then the record itself, a
#: record AMENDED by its number ("amend ADR-0037", "supersede design record 12") or by its path
#: ("update `docs/adr/0037-x.md`", wherever the card still says it is), and — in a title
#: only — a title that opens with the record ("ADR proposal: …", "ADR: …"). Everything else is a
#: mention: "implement what the ADR describes", "the ADRs list is empty", "show the design records
#: in the Documents page" are code cards, and so is "as ADR-0012 says". Read on a card written in
#: English, Brazilian or European Portuguese ("registo" and "registro"), whole words only.
_RECORD_ASKED = re.compile(
    r"(?<!\w)(?:write|draft|propose|create|author|prepare|produce|compose|escrev\w+|redig\w+"
    r"|redij\w+|elabor\w+|criar|crie|produz\w+|propor|proponha|prepar\w+)\s+"
    r"(?:(?:a|an|the|new|one|um|uma|o|os|as|novo|nova)\s+){0,2}"
    r"(?:ADRs?|design\s+records?|architecture\s+decision\s+records?"
    r"|regist(?:o|ro)s?\s+de\s+decis(?:ão|ao|ões|oes)(?:\s+de\s+arquitet?ura|\s+de\s+arquitectura)?"
    r"|regist(?:o|ro)s?\s+de\s+design)\b"
    r"(?![\s\-]*\d)(?!\s+(?:list|page|view|screen|panel|tab|column|field|link|filter|search|table"
    r"|section|index|count))"
    r"|(?<!\w)(?:amend|update|revise|supersede|replace|rewrite|alter|atualiz|actualiz|revis"
    r"|substitu|reescrev)\w*\s+(?:(?:the|o)\s+)?(?:(?:ADR|design record)[\s\-]*\d+"
    r"|`?(?:\./)?(?:[\w.\-]+/)+\d{2,6}[-_][\w.\-]*\.(?:md|markdown)\b)",
    re.IGNORECASE)
#: …AND A TITLE THAT OPENS WITH THE RECORD: "ADR proposal: …", "ADR: …", "ADR - …", "ADR for the
#: cache" — after the tags a title may open with ("[API] ADR for …").
_TITLE_OPENS_WITH_THE_RECORD = re.compile(
    r"^(?:\W*\[[^\]\n]*\])*\W*ADR\b(?![\s\-]*\d)(?:\s*(?::|—|–)|\s+(?:-\s|(?:proposals?|proposta"
    r"|for|about|para|sobre)\b))",
    re.IGNORECASE)


#: The requirement a card's title opens with, as a breakdown titles its cards ("REQ-0025: ADR for
#: …"). It says whose card it is, not what the card delivers, so the title is read after it.
_THE_REQUIREMENT_FIRST = re.compile(r"^\W*REQ-\d+\s*(?::|—|–|-)\s*", re.IGNORECASE)


def _own_title(title: str) -> str:
    return _THE_REQUIREMENT_FIRST.sub("", title)


def _record_asked(text: str) -> bool:
    return bool(_RECORD_ASKED.search(text))


def _delivers_a_record(card) -> bool:
    """Whether a card's title or objective asks for a design record as its DELIVERY: stricter than
    `asks_for_a_record`, because a card taken for one is not built as code."""
    title = _own_title(str(getattr(card, "title", "") or ""))
    return bool(_record_asked(title) or _TITLE_OPENS_WITH_THE_RECORD.search(title)
                or _TITLE_NAMES_THE_RECORD.search(title)
                or _record_asked(str(getattr(card, "objective", "") or "")))


#: THE ENDINGS A FILE OF A REPOSITORY CARRIES. A dotted name is a path only when it ends as one of
#: these does: `orders.approve` (a permission), `feature.flags.enabled` (a setting key) and
#: `OrderService.approve` (a method) end as no file does, and a card that names them in its text
#: names no file. The platform cannot look in the repository from a card's text, so the ending is
#: the evidence it has; a file with an ending not listed is not read as one, and the card is
#: judged by the rest of what it says (a criterion proved by a check, a path it does name).
#:
#: WIDE ON PURPOSE, BECAUSE THE TWO MISTAKES DO NOT COST THE SAME. A name wrongly read as a file
#: sends a record card down the longer path, and it still delivers its record (a pass that wrote
#: only the document delivers the document). A file wrongly read as no file can take the code out
#: of a card that asked for code and a record. So an ending that some stack really gives its files
#: belongs here even when a setting key could end the same way (`app.config`, `response.json`,
#: `mutex.lock`, `session.cmd`, a host under a country code that is also an ending): those stay
#: read as files, on purpose.
FILE_ENDINGS = frozenset((
    "md mdx markdown rst txt adoc tex "
    "py pyi pyw ipynb js jsx mjs cjs ts tsx mts cts vue svelte astro elm "
    "java kt kts scala groovy gradle jsp "
    "cs csproj fs fsproj vb vbproj sln sqlproj nuspec cshtml razor xaml resx props targets "
    "config aspx ascx "
    "go mod rs c h cc cpp cxx hpp hh m mm swift dart zig nim ml "
    "rb erb rake gemspec php pl pm lua r jl ex exs erl hs clj sql prisma "
    "sh bash zsh ps1 psm1 bat cmd mk cmake nix "
    "json json5 jsonc jsonl ndjson yaml yml toml ini cfg conf properties xml xsd xsl xslt "
    "wsdl plist env lock "
    "html htm css scss sass less ejs hbs pug twig liquid "
    "tf tfvars hcl bicep proto graphql gql rego feature http "
    "csv tsv xls xlsx xlsm doc docx ppt pptx pdf svg png jpg jpeg gif ico webp bmp "
    "puml drawio "
    "tpl tmpl j2 jinja njk mustache haml slim styl coffee "
    # contracts, build tools, binaries and archives a card may name beside its code
    "sol vy sbt cabal wasm wat jar war ear zip tar gz tgz whl gem nupkg dll exe so class pyc "
    "pyx pxd rbi rbs podspec cls bas vbs vba ino asm vhd vhdl sv "
    "cljs cljc edn lisp el mli fsx fsi pas f90 cob cbl rkt tcl awk "
    "glsl vert frag hlsl wgsl metal cu cuh hxx gd tscn "
    "sum dockerfile gitignore editorconfig dockerignore npmrc "
    "ps sqlite db parquet avro rmd qmd jsonnet cue dhall tfstate pem crt cer key "
    "csx master svc asmx ashx proj pbxproj xcconfig storyboard xib strings m4 spec rpm "
    "deb").split())
_ENDING = "(?:" + "|".join(sorted(FILE_ENDINGS, key=len, reverse=True)) + ")"

#: A path the card names: one with a folder (`src/jobs/run.py`, `docs/adr/0003-x.md`), or a bare
#: file name written in backticks (`` `setup.py` ``), either ending as a file does (`FILE_ENDINGS`).
#: A bare name in prose is not one: `Node.js`, `Vue.js`, `Next.js` and `appsettings.json` are
#: technologies and settings a record talks about.
_PATH = re.compile(r"(?<![\w/.\-])(?:\./)?((?:[\w\-]+/)+[\w\-.]+\." + _ENDING + r")\b"
                   r"|`(?:\./)?([\w\-]+\." + _ENDING + r")`", re.IGNORECASE)


@dataclass(frozen=True)
class Delivery:
    """What one card delivers. `why` is the platform's own clause — for the brief, the log and the
    card's comment — and "" for a code card; `records_dir` is where the product keeps its design
    records in its context repository ("" when it keeps none there); `named` the documents the card
    names, as paths in the context repository; `said` whether the card says it itself."""

    kind: str = CODE
    why: str = ""
    records_dir: str = ""
    named: tuple[str, ...] = ()
    said: bool = False

    @property
    def files_documents(self) -> bool:
        """Whether this card delivers documents into the context repository."""
        return self.kind in (DOCUMENTS, BOTH)


def _texts(card) -> list[str]:
    return [str(getattr(card, "title", "") or ""), str(getattr(card, "objective", "") or ""),
            str(getattr(card, "context", "") or ""),
            *(str(x) for x in getattr(card, "in_scope", None) or ()),
            *(str(getattr(c, "text", "") or "") for c in getattr(card, "acceptance_criteria",
                                                                  None) or ())]


def paths_named(card) -> list[str]:
    """Every path `card`'s texts name, once, in order (`_PATH`)."""
    return _paths(card)


def asks_for_a_record(title: str, *texts: str) -> bool:
    """Whether a card so titled, saying `texts`, asks for a design record as what it delivers."""
    title = _own_title(title)
    return bool(_record_asked(title) or _TITLE_OPENS_WITH_THE_RECORD.search(title)
                or _TITLE_IS_THE_RECORD.search(title) or any(_record_asked(t) for t in texts))


def _paths(card) -> list[str]:
    found: list[str] = []
    for text in _texts(card):
        for folder_path, bare_path in _PATH.findall(text):
            clean = (folder_path or bare_path).lstrip("./")
            if clean not in found:
                found.append(clean)
    return found


def _under(path: str, folder: str) -> bool:
    return bool(folder) and path.startswith(folder.strip("/") + "/")


def _prose(path: str) -> bool:
    return PurePosixPath(path).suffix.lower() in PROSE


def documents_named(card, records_dir: str) -> tuple[str, ...]:
    """The design records `card` names by their path in the context repository's records folder,
    in its texts or as the path it declares for its document (`deliverable_path:`)."""
    declared = str(getattr(card, "deliverable_path", None) or "").strip().removeprefix("./")
    return tuple(p for p in dict.fromkeys([*_paths(card), declared])
                 if _under(p, records_dir) and _prose(p))


def _code_signs(card, records_dir: str) -> str:
    """Why `card` also changes the code repository — `""` when nothing on it says so: a file that is
    not a document of the records folder, or a criterion whose declared proof is a check (a gate, a
    test), which something must execute against code."""
    from beeverforge.product.readiness import proof_is_reading

    for path in _paths(card):
        if _under(path, records_dir):
            continue
        if not _prose(path):
            return f"it names `{path}`"
    for criterion in getattr(card, "acceptance_criteria", None) or ():
        if proof_is_reading(getattr(criterion, "verified_by", None)) is False:
            return f"a criterion is proved by a check ({criterion.verified_by})"
    return ""


class Undecided(Exception):
    """WHAT A CARD DELIVERS CANNOT BE DECIDED: the product's context repository could not be read,
    so where it keeps its design records is unknown, and the card asks for one (or says it delivers
    documents). Read as "keeps none", the card would be built as code and the record written where
    it does not belong. The sentence says why; the run holds on it."""


def _the_folder_decides(card) -> bool:
    """Whether what `card` delivers turns on where the product keeps its records: it says it
    delivers documents, asks for a design record, or names one in the platform's records folder."""
    from beeverforge.contracts.product import records_folder

    said = str(getattr(card, "delivers", "") or "").strip().lower()
    if said == CODE:
        return False
    if said in DELIVERIES:
        return True
    if _delivers_a_record(card):
        return True
    return bool(documents_named(card, records_folder(None)[0]))


#: A TITLE THAT IS THE RECORD'S OWN: "Design record ADR-0006: a VPN connection is …", "Registro de
#: design: …". The card's deliverable is named by its title, with no verb of making it.
_THE_RECORDS_NAME = (r"(?:design\s+record|architecture\s+decision\s+record"
                     r"|regist(?:o|ro)\s+de\s+(?:design|decis(?:ão|ao)(?:\s+de\s+arquitet?ura)?))\b")
_TITLE_IS_THE_RECORD = re.compile(
    rf"^\W*(?:ADR\b|{_THE_RECORDS_NAME})[^:\n]{{0,40}}(?::|—|–)", re.IGNORECASE)
#: …with nothing but the record's number before the colon: "Design record page: add a filter" is
#: about a page, and "ADR-0012: …" cites one.
_TITLE_NAMES_THE_RECORD = re.compile(
    rf"^\W*{_THE_RECORDS_NAME}(?:[\s\-]*(?:ADR[\s\-]*)?\d+)?\s*(?::|—|–)", re.IGNORECASE)


def records_a_decision(card, *, also: str = "") -> bool:
    """WHETHER WHAT `card` DELIVERS IS THE RECORD OF A DECISION, AND NOTHING ELSE — in whichever
    repository the project keeps its design records, read from the card alone.

    It is what the platform asks before it treats a card about an accepted requirement as that
    requirement's implementation work: recording why something was decided builds none of it. A card
    that only MENTIONS a record is not one ("implement what ADR-0012 describes"), and one that also
    changes code, or proves a criterion by running something, is (`_code_signs`). `also` is the
    request the card was written from, which says what was asked for when the card does not."""
    asked = asks_for_a_record(str(getattr(card, "title", "") or ""),
                              str(getattr(card, "objective", "") or ""), also)
    return asked and not _code_signs(card, "")


def delivery_of(card, *, context: bool, records_dir: str, unread: str = "") -> Delivery:
    """WHAT `card` DELIVERS, decided from the card alone (T7).

    `context` says the project names a context repository; `records_dir` is the folder the
    product's design records live in there, `""` when the product keeps none there (the folder is
    not in the repository, or its `product.yaml` names one that cannot be used).

      * no context repository, or a product that keeps no records there: code, exactly as before
        — THE FOLDER IS THE ONE SWITCH, so nothing of this changes a project until its records
        are moved, a card that says otherwise included;
      * the card says it (`delivers:`): that, whatever its text;
      * the card asks for a design record, or names one by its path in the records folder:
        documents — and both when the card also changes code (`_code_signs`);
      * anything else: code, as before. A product document that is not a design record is
        delivered into the context repository when the card says so (`delivers: documents`).

    UNREADABLE IS NOT NONE (`unread`: why the context repository could not be read): a card whose
    delivery turns on the folder (`_the_folder_decides`) RAISES `Undecided` — never decided as code
    on a folder nobody could see; any other card is code, as it would be either way."""
    if context and not records_dir and unread and _the_folder_decides(card):
        raise Undecided(
            f"what this card delivers cannot be decided: the product's context repository could "
            f"not be read ({' '.join(str(unread).split())[:300]}), and the card asks for a design "
            f"record — where the product keeps them is unknown, not none. It is decided once the "
            f"repository can be read")
    if not context or not records_dir:
        return Delivery()
    said = str(getattr(card, "delivers", "") or "").strip().lower()
    if said in DELIVERIES:
        return Delivery(kind=said, records_dir=records_dir, said=True,
                        named=documents_named(card, records_dir),
                        why=("" if said == CODE else "the card says it delivers "
                             + ("documents and code" if said == BOTH else "documents")))
    named = documents_named(card, records_dir)
    asked = _delivers_a_record(card)
    if not (named or asked):
        return Delivery(records_dir=records_dir)
    why = (f"the card names `{named[0]}`, in the product's design records" if named
           else "the card asks for a design record")
    code = _code_signs(card, records_dir)
    if code:
        return Delivery(kind=BOTH, why=f"{why}, and {code}", records_dir=records_dir, named=named)
    return Delivery(kind=DOCUMENTS, why=why, records_dir=records_dir, named=named)


# ── what may be filed ─────────────────────────────────────────────────────────────────────────

def allowed_folders(records_dir: str) -> tuple[str, ...]:
    """The folders of the context repository a delivered document may land in."""
    return tuple(f for f in (records_dir.strip("/"), DOCUMENTS_FOLDER) if f)


def refused(paths, records_dir: str) -> list[str]:
    """Every path of `paths` that may NOT be filed as a delivered document: one that leaves the
    repository or lands in the platform's directory (`context_writes.outside`), one outside the
    records folder and the documents folder, or one that is not prose."""
    from beeverforge.policy.context_writes import outside

    paths = list(paths)
    out = outside(paths, allowed_folders(records_dir))
    return out + [p for p in paths if p not in out and not _prose(p)]


# ── the outbox, as the platform carries it ────────────────────────────────────────────────────

def collect(root: Path | None) -> tuple[list[DeliveredDocument], str]:
    """The documents under `root` (the workspace's outbox, on the orchestrator's filesystem) —
    `(documents, "")`, sorted by path — or `([], why)` when they cannot be carried: a link, a file
    that is not UTF-8 text, one past `FILE_MAX_BYTES`, more than `FILES_MAX`, or past
    `TOTAL_MAX_BYTES` in all. Nothing is carried in part: a bound passed is said, by file. An
    outbox that is not there is `([], "")`: the builder wrote nothing in it."""
    if root is None:
        return [], ""
    top = Path(root)
    # A LINK IS NEVER FOLLOWED, AND IT IS NAMED: an outbox that is itself a link was walked into
    # the host, and a linked folder inside it skipped in silence (2026-12-12)
    if top.is_symlink():
        return [], f"`{OUTBOX}` is a symbolic link, not a folder of the workspace"
    if not top.is_dir():
        return [], ""
    found: list[DeliveredDocument] = []
    total = 0
    for folder, dirs, files in os.walk(top):
        dirs.sort()
        linked = [d for d in dirs if (Path(folder) / d).is_symlink()]
        if linked:
            rel = (Path(folder) / linked[0]).relative_to(top).as_posix()
            return [], f"`{OUTBOX}/{rel}` is a symbolic link, not a folder of the outbox"
        for name in sorted(files):
            path = Path(folder) / name
            rel = path.relative_to(top).as_posix()
            if path.is_symlink() or not path.is_file():
                return [], f"`{OUTBOX}/{rel}` is not a regular file"
            if len(found) >= FILES_MAX:
                return [], f"`{OUTBOX}/` holds more than {FILES_MAX} files"
            size = path.stat().st_size
            if size > FILE_MAX_BYTES:
                return [], (f"`{OUTBOX}/{rel}` is {size:,} bytes, past the {FILE_MAX_BYTES:,} a "
                            f"delivered document may be")
            total += size
            if total > TOTAL_MAX_BYTES:
                return [], (f"the documents in `{OUTBOX}/` pass the {TOTAL_MAX_BYTES:,} bytes a "
                            f"delivery may carry")
            try:
                text = path.read_bytes().decode("utf-8")
            except (OSError, UnicodeDecodeError):
                return [], f"`{OUTBOX}/{rel}` is not UTF-8 text"
            found.append(DeliveredDocument(path=rel, text=text))
    return found, ""


def review_diff(documents: list[DeliveredDocument], lent: Path | None) -> str:
    """The documents as a unified diff against the copy of the context repository the run was lent
    (`lent`, None when it had none) — what the independent review reads them as: a new record is
    all added lines, an amended one its change."""
    out: list[str] = []
    for doc in documents:
        before = ""
        if lent is not None:
            here = Path(lent) / doc.path
            try:
                if here.is_file() and not here.is_symlink():
                    before = here.read_text(encoding="utf-8", errors="replace")
            except OSError:
                before = ""
        old = f"a/{doc.path}" if before else "/dev/null"
        out.append(f"diff --git a/{doc.path} b/{doc.path}")
        out.extend(line.rstrip("\n") for line in difflib.unified_diff(
            before.splitlines(keepends=True), doc.text.splitlines(keepends=True),
            fromfile=old, tofile=f"b/{doc.path}"))
    return "\n".join(out) + ("\n" if out else "")


def document_link(project: str, path: str) -> str:
    """WHERE A PERSON READS A DOCUMENT OF THE PRODUCT: the panel's Documents page with the document
    open (`/p/<project>/product/documents?d=<id>`, T4) — what the roles cite opens the panel's own
    page — on the address the panel answers on, the route alone when nobody said that address. The
    one place the link is composed, for the delivery's announcement and the card's comment
    (`links.page`)."""
    from beeverforge.product.documents_view import doc_id
    from beeverforge.product.links import page

    return page(project, "document", doc_id(path))
