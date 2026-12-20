"""Design records, as the Documents area lists them — one kind in one list (T4).

SEEN ON A DEPLOYMENT: the product owner role cited a design record by number. The person could not
find it: it lived in the code repository's documentation (a card had delivered it), and Documents
listed only the product's context repository.

DECIDED: design records are product documents (T7). Documents is ONE list and a design record is a
kind in it ("Design record"), found by number and by words, each with the card that delivered it.
Where a file lives is never the person's concern:

  * a project whose records MOVED (`docs.records: context`) keeps them in its context repository's
    records folder (`contracts.product.records_folder`): they are documents of the product's store
    already, and `documents_view` marks them as records (`kind_in_context`), each with the card its
    provenance names (`provenance.json`, `source: delivered`, `card`);
  * a project whose records did NOT move keeps them where its manifest declares them,
    `docs.constraints`, a glob in the code repository: `listed` reads them there, READ ONLY, into
    the same list, each with the card whose job's commit added it.

THE CODE REPOSITORY IS READ IN ONE PLACE (`_source`), so a project that moves its records changes
where they are read from and nothing of how they are listed, found, opened or linked. The records
themselves are read by T7's own reader (`product/records.py`: number, title, text).

THE GLOB IS RESOLVED BY THE ONE RESOLVER every reader of `docs.constraints` shares
(`records.declared`). SEEN ON A DEPLOYMENT (2026-12-12): a manifest saying `docs/adr/**` over 41
records listed none, with no gap — this module globbed on its own, and Python 3.12 reads a trailing
`**` as "the folders under here". The builder read the same records all along.

BOUNDED AND CACHED: `records.listing`'s own bounds, and the listing kept per project for
`FRESH_FOR_SECONDS` in a bounded map. NEVER RAISES, AND NEVER SILENT: a checkout that could not be
made is a gap, said, and the context repository's documents are listed as before; a glob that names
no record is a gap too, said in words and in a classed log line (`BEEVERFORGE_DESIGN_RECORDS_NONE`)
— an empty list is never the answer for "the manifest declares records and none was found".
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from types import SimpleNamespace

from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.product.design_records")

#: The kinds a row of Documents is.
RECORD, DOCUMENT = "design_record", "document"
#: How long a listing is reused before the code repository is read again.
FRESH_FOR_SECONDS = 300
#: The ids of what is listed from the code repository start with this, so `product_document` knows
#: where to read it.
ID_PREFIX = "rec-"

_CACHE: BoundedDict[str, tuple[float, list[dict], list[str]]] = BoundedDict(64)

#: WHAT A GAP OF THIS LISTING SAYS, in the project's language — the Documents area shows it to
#: whoever reads the product's documents.
_SAID = {
    "en": {
        "unread": "the design records could not be read just now",
        "none": "the manifest declares the design records at `{glob}`, and no record was found "
                "there",
        "beside": " — `{folder}/` holds {n} file(s) it does not name",
        "link": "{path} is a symbolic link, and is not read",
        "past": "only the first {limit} design records are listed",
        "file_unread": "{path} could not be read ({why})",
    },
    "pt-BR": {
        "unread": "os registros de design não puderam ser lidos agora",
        "none": "o manifesto declara os registros de design em `{glob}`, e nenhum registro foi "
                "encontrado lá",
        "beside": " — `{folder}/` tem {n} arquivo(s) que ele não nomeia",
        "link": "{path} é um link simbólico, e não é lido",
        "past": "só os primeiros {limit} registros de design estão listados",
        "file_unread": "não foi possível ler {path} ({why})",
    },
}


def _said(key: str, language: str | None, **params: object) -> str:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)[key].format(**params)


@dataclass(frozen=True)
class Source:
    """Where an unmoved project's records are read from: a checkout and the glob in it."""

    root: Path
    glob: str


# ── where a project's records live, as whoever writes cards is told ─────────────────────────────

#: Where a project's design records live: its product's context repository, its code repository, or
#: not known — no record is declared anywhere, or what says so could not be read.
IN_CONTEXT, IN_CODE, NOT_KNOWN = "context", "code", ""


@dataclass(frozen=True)
class Home:
    """WHERE A PROJECT'S DESIGN RECORDS LIVE NOW: `place` (`IN_CONTEXT`, `IN_CODE`, `NOT_KNOWN`),
    the repository and the folder a new one is written in.

    SEEN ON A DEPLOYMENT, minutes after a project's records had moved: the product owner role
    drafted the card for a new one as "write docs/adr/0006-… in the code repository", twice, and
    used the right folder only once the person had told it. Nothing had told the role: its
    instruction said a card's document goes in the code repository. So whoever writes a card is told
    (`rule`), and a draft that puts a record elsewhere is sent back before a person reads it
    (`misplaced`)."""

    place: str = NOT_KNOWN
    repo: str = ""
    folder: str = ""

    def rule(self) -> str:
        """What a role that writes cards is told — `""` when it is not known: nothing is claimed."""
        if self.place == IN_CONTEXT:
            return (f"WHERE THIS PROJECT'S DESIGN RECORDS (ADRs) LIVE: in the product's documents, "
                    f"the repository `{self.repo}`, folder `{self.folder}/` — NOT in the code "
                    f"repository, whatever an older card, a manifest or a `docs/adr/` folder there "
                    f"still says. A card that writes or amends one names it there, "
                    f"`{self.folder}/NNNN-short-title.md`, says nothing of the code repository, "
                    f"and leaves `deliverable_path` empty where it has one.")
        if self.place == IN_CODE:
            return (f"WHERE THIS PROJECT'S DESIGN RECORDS (ADRs) LIVE: in its code repository, "
                    f"under `{self.folder}/`. A card that writes or amends one names its path "
                    f"there, `{self.folder}/NNNN-short-title.md`.")
        return ""

    def misplaced(self, *, title: str, objective: str = "", texts=(),
                  deliverable_path: str = "") -> str:
        """Why a drafted card puts a design record where this project keeps none — `""` when it does
        not. Judged only where the records live in the context repository, of a card that asks for
        a record (or whose document is one), and of a path that is a record's by its number: a card
        that names its place there as well is right about it, and may mention the old one."""
        from beeverforge.product import delivery, records

        if self.place != IN_CONTEXT or not self.folder:
            return ""
        card = SimpleNamespace(title=title, objective=objective, context="",
                               in_scope=list(texts), acceptance_criteria=[])
        wanted = deliverable_path.strip().lstrip("./")
        named = [p for p in (*delivery.paths_named(card), wanted)
                 if p and PurePosixPath(p).suffix.lower() in records.RECORD_SUFFIXES
                 and records.number_of(p) is not None]
        there = [p for p in named if p.startswith(f"{self.folder}/")]
        away = [p for p in named if not p.startswith(f"{self.folder}/")]
        if not away or (there and not wanted):
            return ""
        if not (delivery.asks_for_a_record(title, objective, *texts) or wanted in away):
            return ""
        name = PurePosixPath(away[0]).name
        return (f"the card writes its design record at `{away[0]}`, and this project's design "
                f"records live in the product's documents, `{self.repo}`, folder `{self.folder}/` "
                f"— name it `{self.folder}/{name}` everywhere on the card, and say nothing of the "
                f"code repository")


def home(project, *, docs_path: str | Path = "", code_path: str | Path = "") -> Home:
    """WHERE `project`'s DESIGN RECORDS LIVE NOW, by the one thing that decides it for a delivery
    (`delivery.delivery_of`), for Documents and for a run's brief: the records folder of the
    product's context repository, when it is there (`product_material.records_dir_in`) — ALSO WHILE
    A MOVE IS HALF DONE, with the code repository's manifest still declaring `docs/adr/**`.

    Read from the checkouts the caller already holds: `docs_path` the context repository (without
    it, as a run would be lent it), `code_path` the project's own source, whose manifest is read
    only for a project that keeps no records in its context repository. Nothing is fetched for it.
    Never raises: what could not be read is `NOT_KNOWN`, and said in the log."""
    from beeverforge.loader import load_manifest
    from beeverforge.product.readiness import _top_folder
    from beeverforge.runtime import product_material

    name = str(getattr(project, "name", "") or "")
    docs = product_material.docs_repo_of(project)
    if docs:
        folder = (product_material.records_dir_in(Path(docs_path), project=name) if docs_path
                  else product_material.records_dir_of(project))
        if folder:
            return Home(IN_CONTEXT, docs, folder)
    if not code_path:
        return Home()
    try:
        declared = getattr(load_manifest(project, repo_root=Path(code_path)), "docs", None)
    except Exception as exc:  # noqa: BLE001 — not known, and nothing is claimed
        log.info("BEEVERFORGE_DESIGN_RECORDS_UNREAD project=%s (%s) — where its design records "
                 "live is not told to whoever writes the card", name, str(exc)[:160])
        return Home()
    glob = "" if getattr(declared, "records", None) == "context" else str(
        getattr(declared, "constraints", None) or "")
    folder = (_top_folder(glob) or "").strip("/")
    return Home(IN_CODE, folder=folder) if folder else Home()


def shown_number(number: int | None) -> str:
    """A record's number as people write it: `ADR-0037`."""
    return f"ADR-{number:04d}" if number is not None else ""


def kind_in_context(path: str, records_dir: str) -> str:
    """The kind of a document of the context repository: a design record when it sits in the
    product's records folder (`contracts.product.records_folder`), else a document."""
    folder = str(records_dir or "").strip("/")
    return RECORD if folder and str(path).startswith(folder + "/") else DOCUMENT


def ident(path: str) -> str:
    return ID_PREFIX + hashlib.sha1(path.encode()).hexdigest()[:12]


def _source(project) -> Source | None:
    """THE ONE PLACE the code repository is read for records — an unmoved project's synced checkout
    and its `docs.constraints` glob; None for a project whose records moved to its context
    repository, or that declares none. RAISES when the checkout cannot be read: the caller says it
    as a gap."""
    from beeverforge.adapters.forge.registry import clone_url_for, repo_of
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.loader import load_manifest, load_manifest_base_branch
    from beeverforge.runtime.repo_cache import RepoCache

    name = str(getattr(project, "name", "") or "")
    token = forge_token_for(project) or deployment_forge_token(project) or ""
    path = RepoCache().sync(f"{name}-source", clone_url_for(project, repo_of(project),
                                                           token=token),
                            load_manifest_base_branch(project, default=""))
    if path is None:
        raise RuntimeError("the code repository could not be reached")
    manifest = load_manifest(project.model_copy(update={"repo_path": str(path)}))
    docs = getattr(manifest, "docs", None)
    if getattr(docs, "records", None) == "context" or not getattr(docs, "constraints", None):
        return None
    return Source(root=Path(path), glob=str(docs.constraints))


def _delivered_by(root: Path, path: str) -> str:
    """The card whose job added `path`, read from the commit that added it — `""` when none says."""
    from beeverforge import namespace

    try:
        said = subprocess.run(["git", "-C", str(root), "log", "--diff-filter=A", "--format=%s%n%b",
                               "--", path], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        log.info("who added %s could not be read (%s)", path, str(exc)[:120])
        return ""
    prefixes = {namespace.BRANCH_PREFIX}
    with contextlib.suppress(namespace.BadJobBranchPrefix):
        prefixes.add(namespace.job_branch_prefix())  # #742: the deployment's own, beside ours
    found = (re.search(rf"(?<![\w-])(?:{'|'.join(map(re.escape, sorted(prefixes)))})/(\d+)", said)
             or re.search(r"(?<![\w/])#(\d+)\b", said))
    return found.group(1) if found else ""


def _read(source: Source, *, language: str | None = None) -> tuple[list[dict], list[str]]:
    """Every record the glob names — resolved by `records.declared`, read by T7's reader
    (`records.listing` rules: prose, no index). A glob that names no record is a gap, in words."""
    from beeverforge.product import records

    rows: list[dict] = []
    gaps: list[str] = []
    named = [p for p in records.declared(source.root, source.glob)
             if p.suffix.lower() in records.RECORD_SUFFIXES
             and p.name.lower() not in records.NOT_A_RECORD]
    # A RECORD THAT IS A SYMBOLIC LINK IS NEVER FOLLOWED — read, it would show a file of the host
    # as a record of the product — and it is named, never dropped in silence
    gaps += [_said("link", language, path=p.relative_to(source.root).as_posix())
             for p in named if p.is_symlink()][:records.RECORDS_MAX]
    files = [p for p in named if not p.is_symlink()]
    if not files:
        gaps.append(_said("none", language, glob=source.glob)
                    + _beside(source, language))
    if len(files) > records.RECORDS_MAX:
        gaps.append(_said("past", language, limit=records.RECORDS_MAX))
    for file in files[:records.RECORDS_MAX]:
        rel = file.relative_to(source.root).as_posix()
        try:
            text = file.read_bytes()[:records.RECORD_READ_MAX].decode("utf-8", errors="replace")
        except OSError as exc:
            gaps.append(_said("file_unread", language, path=rel, why=str(exc)[:80]))
            continue
        number = records.number_of(file.name)
        rows.append({"id": ident(rel), "path": rel, "file": file.name,
                     "name": records.title_of(text, file.stem), "kind": RECORD,
                     "number": shown_number(number), "type": file.suffix.lstrip(".").lower(),
                     "size": len(text.encode()), "read_only": True,
                     "delivered_by": _delivered_by(source.root, rel), "text": text})
    return rows, gaps


#: How many files of the declared folder are counted when the glob names none of them.
BESIDE_COUNTED = 10_000


def _beside(source: Source, language: str | None) -> str:
    """What the declared folder holds that the glob does not name — `""` when the folder is not
    there or holds nothing: "no record there" and "records there, under a glob that misses them"
    are two answers, and the second is the operator's to fix in the manifest."""
    from itertools import islice

    from beeverforge.product.readiness import _top_folder

    folder = _top_folder(source.glob) or str(source.glob or "").strip().rstrip("/")
    where = source.root / folder if folder else None
    if where is None or where.is_symlink() or not where.is_dir():
        return ""
    held = sum(1 for p in islice(where.rglob("*"), BESIDE_COUNTED) if p.is_file())
    return _said("beside", language, folder=folder, n=held) if held else ""


def listed(project, *, source: Source | None = None) -> tuple[list[dict], list[str]]:
    """`(rows, gaps)` — the design records an UNMOVED project keeps in its code repository, each
    with its number, title, the card that delivered it and its text, read only; `([], [])` for a
    project whose records moved, or that declares none. Cached per project. NEVER RAISES."""
    name = str(getattr(project, "name", "") or "")
    language = getattr(project, "language", None)
    key = _key(project)
    kept = _CACHE.get(key)
    if source is None and kept is not None and time.monotonic() - kept[0] < FRESH_FOR_SECONDS:
        return kept[1], kept[2]
    try:
        source = source or _source(project)
        rows, gaps = ([], []) if source is None else _read(source, language=language)
        if source is not None and not rows:
            # DECLARED AND NONE FOUND: the gap says it to the reader, and this line to the operator
            log.warning("BEEVERFORGE_DESIGN_RECORDS_NONE project=%s glob=%s — the manifest "
                        "declares the design records there and the code repository holds none; "
                        "Documents says so as a gap", name, source.glob)
    except Exception as exc:  # noqa: BLE001 — said as a gap, never as "no records"
        # KEPT TOO: the board read asks on every read, and an unreachable repository is one
        # attempt a window, said as a gap each time — never a clone per read
        log.warning("BEEVERFORGE_DESIGN_RECORDS_UNREAD project=%s (%s)", name, str(exc)[:160])
        rows, gaps = [], [_said("unread", language)]
    _CACHE[key] = (time.monotonic(), rows, gaps)
    return rows, gaps


def _key(project) -> str:
    """One project's place in the cache: its name and where it is — two deployments' projects of
    one name are two reads."""
    return f"{getattr(project, 'name', '') or ''}\x00{getattr(project, 'repo_path', '') or ''}"


def matches(row: dict, query: str) -> bool:
    """Whether `row` is found by `query`: by its number in any spelling (`ADR-0037`, `ADR-37`,
    `0037`, `37`), else by every word of it in its name, file or text."""
    from beeverforge.product import records

    q = " ".join(str(query or "").split()).lower()
    if not q:
        return True
    wanted = re.fullmatch(r"(?:adr[-_ ]?)?#?0*(\d{1,5})", q)
    if wanted:
        number = records.number_of(PurePosixPath(str(row.get("path", ""))).name)
        return number is not None and number == int(wanted.group(1))
    hay = " ".join(str(row.get(k) or "") for k in ("name", "file", "path", "number", "text"))
    hay = hay.lower()
    return all(word in hay for word in q.split())


def forget(project=None) -> None:
    """Drop the cached listing — of one project, or of all."""
    if project is None:
        _CACHE.clear()
    else:
        _CACHE.pop(_key(project), None)
