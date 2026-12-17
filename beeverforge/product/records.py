"""A product's design records, read where they live (T7 of the call of 2026-12-11).

DESIGN RECORDS ARE PRODUCT DOCUMENTS, and a product keeps them in one folder of its context
repository (`ProductDocs.records_dir`, `design-records/` unless its `product.yaml` names another),
ids and file names kept: `0037-the-cache.md` is ADR-0037 wherever it lives.

WHAT A PASS IS HANDED OF THEM (READ). The builder is lent the product's material read only
(`runtime/product_material.py`), the records with it. A project's records used to be declared
documents of EVERY pass, inlined newest first under the prompt budget — on one deployment "the
prompt budget of 160,000 bytes leaves 14 of 45 declared documents out of this pass", on every run.
Read from the context repository:

    the records the card, its requirement or its documents CITE are in the prompt whole and first
    (`cited`): ADR-0037, "design record 37", its file name or its path;
    every other one is NAMED by title and path, where the builder can open it — none is left out
    of a pass without being named.

A project with no context repository, or whose records are still where its manifest declares them
in the code repository, is read exactly as before (`orchestrator/context.py`).

Pure over a directory: the caller says where the lent tree is and what the card's texts are.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

log = logging.getLogger("beeverforge.product.records")

#: The most records one folder is read for, and the most of one record's text that is read. A
#: product's records are tens; past these the rest are counted and said, never silently dropped.
RECORDS_MAX = 1_000
RECORD_READ_MAX = 400_000
#: The most of a document of the card's that is read to find the records it cites.
CITING_READ_MAX = 200_000
#: What a record is: prose, as the rest of the product's documents.
RECORD_SUFFIXES = (".md", ".markdown")
#: A file of the folder that is not a record: its index or its pointer.
NOT_A_RECORD = frozenset({"readme.md", "index.md", "template.md", "_template.md"})


@dataclass(frozen=True)
class Record:
    """One design record: its path in the context repository, its number (from its file name, None
    when it has none), its title and its text."""

    path: str
    number: int | None
    title: str
    text: str

    @property
    def name(self) -> str:
        return PurePosixPath(self.path).name


#: A design record cited by a path: folders, then a numbered prose file (`docs/adr/0037-x.md`).
_CITED_PATH = re.compile(r"(?<![\w/.\-])(?:\./)?((?:[\w.\-]+/)+\d{1,6}[\w.\-]*\.(?:md|markdown))\b",
                         re.IGNORECASE)


def moved_to(path: str, held, folder: str) -> str:
    """WHERE A DESIGN RECORD CITED BY A PATH IT NO LONGER HAS LIVES NOW — `""` when `path` is no
    such citation. THE ONE RULE for every reader of a citation: the start check, the builder's
    brief, the review and a rehearsed plan.

    A move keeps each record's number and file name (`onboarding/move_records.py`), so a numbered
    prose file of the name a record of the product's records `folder` has IS that record, whatever
    folder the card names it in. `held` are the paths of the context repository. A path that is
    there as it is written is no moved one, and a name two records share is nobody's to choose."""
    clean, top = str(path or "").strip().removeprefix("./"), str(folder or "").strip("/")
    name = PurePosixPath(clean).name
    if (not top or not clean or clean.startswith(f"{top}/") or number_of(name) is None
            or PurePosixPath(name).suffix.lower() not in RECORD_SUFFIXES):
        return ""
    found = [h for h in held if h.startswith(f"{top}/") and PurePosixPath(h).name == name]
    return found[0] if len(found) == 1 and clean not in held else ""


def cited_by_former_path(texts, held, folder: str) -> list[tuple[str, str]]:
    """`(the path as it is cited, where the record lives now)` for every record `texts` cite by a
    path it no longer has (`moved_to`), each once, in the order cited."""
    held = set(held)
    found = dict.fromkeys(p for text in texts if text for p in _CITED_PATH.findall(text))
    return [(path, now) for path in found if (now := moved_to(path, held, folder))]


@dataclass(frozen=True)
class LentRecords:
    """The product's design records as one run was lent them: the folder, where the box opens the
    lent tree (`open_root`), the records the card cites (whole) and every other one (named), and
    how many past `RECORDS_MAX` were not read at all — said in the brief, never dropped."""

    folder: str
    open_root: str
    cited: list[Record] = field(default_factory=list)
    others: list[Record] = field(default_factory=list)
    not_read: int = 0
    #: the records the card cites by a path they no longer have: `(that path, where each is now)`
    moved: list[tuple[str, str]] = field(default_factory=list)

    def open_at(self, record: Record) -> str:
        return f"{self.open_root.rstrip('/')}/{record.path}" if self.open_root else record.path

    @property
    def names(self) -> set[str]:
        """The file names of every record here — what a record of the same name in the code
        repository is, once moved."""
        return {r.name for r in (*self.cited, *self.others)}


_NUMBER = re.compile(r"^(\d{1,6})(?=[-_. ]|$)")


def number_of(name: str) -> int | None:
    """The record's number from its file name (`0037-the-cache.md` → 37), None when it has none."""
    found = _NUMBER.match(PurePosixPath(name).name)
    return int(found.group(1)) if found else None


#: What makes a glob a pattern rather than a path.
_GLOB_SIGNS = frozenset("*?[")


def declared(root: Path, glob: str | None) -> list[Path]:
    """Every file the manifest's `docs.constraints` glob names under `root`, sorted — THE ONE
    RESOLVER of that glob: the builder's and the review's records (`orchestrator/context.py`),
    Documents (`design_records`), the move's plan (`onboarding/move_records.py`) and the
    conformance check all read it here, so a glob that names records for one names them for all.

    A GLOB ENDING IN `**` MEANS EVERYTHING UNDER THE FOLDER. Python 3.12 reads such a pattern as
    "the folders under here": `Path.glob("docs/adr/**")` yields `docs/adr` and no file. The
    builder's reader normalised it once; Documents globbed on its own and listed a deployment's 41
    records as none, with no gap (2026-12-12). A glob that is a folder (`docs/adr`, `docs/adr/`)
    names everything under it too. Files only, links included — each caller decides what it
    keeps."""
    pattern = str(glob or "").strip()
    if not pattern:
        return []
    pattern = pattern.rstrip("/") or pattern
    if pattern.endswith("/**") or pattern == "**":
        pattern += "/*"
    elif not _GLOB_SIGNS & set(pattern) and (Path(root) / pattern).is_dir():
        pattern += "/**/*"
    try:
        return sorted(p for p in Path(root).glob(pattern) if p.is_file())
    except (OSError, ValueError, NotImplementedError) as exc:
        # AN ABSOLUTE OR MALFORMED PATTERN NAMES NOTHING INSIDE THE REPOSITORY: said here, and each
        # caller says "no record there" in its own words
        log.warning("BEEVERFORGE_RECORDS_GLOB_UNREAD glob=%s (%s) — read as naming no file",
                    pattern, str(exc)[:120])
        return []


def title_of(text: str, fallback: str) -> str:
    """The record's title: its front matter's `title`, else its first heading, else `fallback`."""
    body = text or ""
    if body.startswith("---"):
        parts = body.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].splitlines():
                key, _, value = line.partition(":")
                if key.strip().lower() == "title" and value.strip():
                    return " ".join(value.strip().strip("\"'").split())[:200]
            body = parts[2]
    for line in body.splitlines():
        if line.startswith("#"):
            return " ".join(line.lstrip("#").split())[:200] or fallback
    return fallback


def listing(root: Path, folder: str) -> tuple[list[Record], int]:
    """The records under `root/folder` — every prose file but an index, read up to
    `RECORD_READ_MAX` — sorted by path, and how many past `RECORDS_MAX` were not read. `([], 0)`
    for a folder that is not there. A file that is not UTF-8 is read with replacements: a record is
    never left out for its encoding."""
    top = Path(root) / folder
    if not folder or not top.is_dir():
        return [], 0
    found: list[Record] = []
    skipped = 0
    for path in sorted(p for p in top.rglob("*") if p.is_file() and not p.is_symlink()):
        if path.suffix.lower() not in RECORD_SUFFIXES or path.name.lower() in NOT_A_RECORD:
            continue
        if len(found) >= RECORDS_MAX:
            skipped += 1
            continue
        rel = path.relative_to(Path(root)).as_posix()
        try:
            text = path.read_bytes()[:RECORD_READ_MAX].decode("utf-8", errors="replace")
        except OSError:
            text = ""
        found.append(Record(path=rel, number=number_of(path.name),
                            title=title_of(text, path.stem), text=text))
    return found, skipped


def cites(text: str, record: Record) -> bool:
    """Whether `text` cites `record`: by its number as a record (`ADR-0037`, `ADR 37`, `design
    record 37`), or by its file name, its name without the extension, or its path."""
    if not text:
        return False
    if record.number is not None and re.search(
            rf"\b(?:ADR|design[\s\-]record|registro(?:\s+de\s+design)?)[\s\-#]*0*{record.number}"
            rf"(?!\d)", text, re.IGNORECASE):
        return True
    stem = PurePosixPath(record.name).stem
    return any(word and word in text for word in (record.path, record.name, stem)
               if len(word) > 4)


def split(records: list[Record], texts: list[str]) -> tuple[list[Record], list[Record]]:
    """`(cited, others)`: the records any of `texts` cites, in the folder's order, and the rest."""
    joined = "\n".join(t for t in texts if t)
    cited = [r for r in records if cites(joined, r)]
    return cited, [r for r in records if r not in cited]


def card_texts(card) -> list[str]:
    """Everything a card says that may cite a record: its fields and its body as written."""
    return [str(getattr(card, "title", "") or ""), str(getattr(card, "objective", "") or ""),
            str(getattr(card, "context", "") or ""), str(getattr(card, "raw", "") or ""),
            *(str(x) for x in getattr(card, "in_scope", None) or ()),
            *(str(getattr(c, "text", "") or "") for c in
              getattr(card, "acceptance_criteria", None) or ())]


def read_lent(root: Path, rel: str) -> str:
    """One file of a lent tree, up to `CITING_READ_MAX`, `""` when it is not one inside it."""
    try:
        target = (Path(root) / rel).resolve()
        target.relative_to(Path(root).resolve())
        if not target.is_file():
            return ""
        return target.read_bytes()[:CITING_READ_MAX].decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return ""
