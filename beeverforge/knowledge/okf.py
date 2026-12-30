"""The OKF on disk: concepts as files a role can open, and a manifest that admits what is missing.

WHY FILES AND NOT ONE INJECTED BLOB, which is the decision this module turns on. `render.py` caps
the module map at 8,000 characters and sheds detail to fit — measured on this repository, only the
barest level survives, so the agent receives `path`, `purpose` and an anchor and never learns a
dependency. That is the right answer for a NAVIGATION AID and the wrong one for knowledge: a
concept truncated in the middle is worse than a concept nobody opened, because the model cannot
tell which happened.

`techlead/pack.py` already solved this exact problem for the tech-lead's facts, and its reasoning
transfers whole: *"The caps are logged when they bite and INVISIBLE to the model, so it answered
thin and confident about a floor it had been shown a truncation of."* Its answer — write the facts
as FILES, hand over an index, and let the role open what its question needs — works on all four
harnesses today with no new flag, because every one of them ships a read-only file tool. So the
OKF is written the same way: `concepts/<type>/<slug>.md`, one fact per file, plus a manifest that
names what is NOT there.

WHAT THIS MODULE WILL NOT DO. It never invents a fact and never edits one: it renders what
`onboarding/context.py` produced and verified, and reads it back. The verification lives there
(`_Anchorer`, which checks every `file:line` against the working tree and demotes a claim that
loses all of its citations into a question) precisely so that a claim reaching this module is
already anchored. A renderer that could also author would be a second place for an unverified
sentence to enter the bundle.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from collections.abc import Iterable
from pathlib import Path

import yaml

from beeverforge.knowledge.contracts import (
    BusinessRule,
    Concept,
    ConceptSource,
    CoverageRow,
    Gap,
    OkfManifest,
)
from beeverforge.util import utf8, yaml_io

log = logging.getLogger("beeverforge.knowledge.okf")

#: The bundle's own directory name, and the manifest inside it. `.okf/` rather than `knowledge/`
#: so the name cannot collide with a client directory called `knowledge` — which
#: `onboarding/onboard.py` already has to detect and step around.
OKF_DIRNAME = ".okf"
CONCEPTS_DIRNAME = "concepts"
#: `okf.yaml`, NOT `manifest.yaml` — measured 2026-09-04. The module map publishes `modules.yaml` +
#: `manifest.yaml` into the SAME `.okf/repos/<source>/` directory this writes into, and both
#: manifests carried the same filename with different schemas. They took turns destroying each
#: other: a backfill after a map refresh replaced the map's manifest with this one, which pydantic
#: (`extra="ignore"`) accepted as a `BundleManifest` with EMPTY checksums — so `is_stale` called the
#: map stale forever and it was never served again; a map refresh after a backfill replaced this
#: one, silently losing coverage, gaps, `source_commit` and `scope_limit`. No test ran both writers
#: on one directory. This file had one writer and no reader, so it is the one that moved.
OKF_MANIFEST_FILE = "okf.yaml"

#: THE SENTENCE THAT STOPS A READER TREATING THE BUNDLE AS A SPECIFICATION. One definition, written
#: by the backfill and by a renewal that finds no manifest to carry it from — the first reader of
#: `okf.yaml` (the review of the renewal) asked what a bundle whose manifest was lost would
#: publish, and the answer was an index with no scope statement at all. Prose on purpose; see
#: `OkfManifest.scope_limit`.
SCOPE_LIMIT = (
    "Machine-generated from the code and verified only by citation: every business rule here "
    "resolves to a line that existed at the commit above. That makes it checkable, not "
    "authoritative — it is a reading of what the system DOES, never a specification of what it "
    "SHOULD do, and it authorises no change on its own.")
#: THE CEILING THE WRITER KEEPS, set under the one its own reader holds (`yaml_io.MAX_BYTES`). The
#: manifest grew from 983,741 to 1,009,826 bytes in three rounds, and the next round could not read
#: what the last had written: no description was renewed for five days (BOSS-74). A manifest whose
#: gaps do not fit is SPLIT, never cut: the rest goes to `okf.gaps-<n>.yaml` beside it, each file
#: within this, and the readers here put them back together.
MANIFEST_BUDGET = yaml_io.MAX_BYTES * 9 // 10
OKF_GAPS_FILE = "okf.gaps-{n}.yaml"
_GAPS_FILE = re.compile(r"\Aokf\.gaps-(\d+)\.yaml\Z")
OKF_INDEX_FILE = "index.md"
CORRECTED_HEADING = "Corrected by a person"

_FRONTMATTER = re.compile(r"\A---\n(.*?)\n---\n(.*)\Z", re.DOTALL)


def _dump(data: object) -> str:
    """Deterministic YAML — the same contract `bundle.py::_dump` states: keys sorted, block style,
    no aliases, unicode preserved, so one repository state serializes to identical bytes."""
    return yaml_io.dump(data, sort_keys=True, default_flow_style=False, allow_unicode=True)


def slug(title: str) -> str:
    """A filename from a title, stable and collision-visible.

    Lowercase, accents folded to their base letters, non-alphanumerics collapsed to single
    hyphens, trimmed. `""` becomes `"untitled"` rather than an empty filename — a concept with no
    title is a defect upstream, and writing `.md` with nothing before the dot would hide it as a
    filesystem oddity instead.

    FOLDED, NOT DROPPED. The first live backfill (2026-09-06) wrote its concepts in the client's
    language and this function, keeping only `[a-z0-9]`, cut every accented letter out of the
    filename: *Superfície* became `superf-cie`, *Ecrãs (páginas React)* became
    `ecr-s-p-ginas-react`, *aplicação* became `aplica-o`. A filename a reader cannot sound out
    is a filename nobody types, links or greps for — and Portuguese, Spanish, French and German
    titles are the ordinary case, not the edge. NFKD splits each accented letter into its base
    letter plus a combining mark; dropping the marks is the transliteration, and a script with no
    Latin base (CJK, Cyrillic) still ends in `untitled`, exactly as before.
    """
    folded = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode("ascii")
    out = re.sub(r"[^a-z0-9]+", "-", folded.strip().lower()).strip("-")
    return out or "untitled"


def concept_path(concept: Concept) -> Path:
    """`concepts/<type>/<slug>.md`. The TYPE is a directory, which is what makes an open taxonomy
    survive contact with a filesystem: a client's own kind needs no registration anywhere, it just
    becomes a folder.

    NOT UNIQUE ON ITS OWN — see `assign_paths`, which is what the writer uses. Two modules can
    honestly produce the same title (`Configuration`, `API routes`), and a filename derived from
    the title alone would let the second silently overwrite the first: a concept would vanish and
    the bundle would still read as complete. Measured on the first end-to-end run of this module.
    """
    return Path(CONCEPTS_DIRNAME) / slug(concept.type) / f"{slug(concept.title)}.md"


def assign_paths(concepts: list[Concept], *,
                 taken: Iterable[str] = ()) -> list[tuple[Concept, Path]]:
    """Every concept with the path it will actually occupy — unique, deterministic, and never
    silently merged.

    A COLLISION IS DISAMBIGUATED, NEVER DROPPED. Two concepts of one type sharing a title keep
    both files: the second becomes `<slug>-2.md`. Ordered by (type, title) first so the same
    bundle always assigns the same names — a suffix that moved between runs would make every diff
    unreadable and would silently relabel a human's earlier file.

    `taken` are the files already there that this write keeps (`concepts/<type>/<name>.md`): a new
    concept never lands on one of them. It did — a rewrite that came back with the title of
    another module's description, or of a person's, overwrote it in silence.
    """
    out: list[tuple[Concept, Path]] = []
    held = {Path(t).as_posix() for t in taken}
    for concept in sorted(concepts, key=lambda c: (c.type, c.title)):
        base = concept_path(concept)
        candidate, n = base, 1
        while candidate.as_posix() in held:
            n += 1
            candidate = base.with_name(f"{base.stem}-{n}{base.suffix}")
        held.add(candidate.as_posix())
        out.append((concept, candidate))
    return out


def placed(concepts: list[Concept]) -> list[tuple[Concept, Path]]:
    """Every concept with the file it is in: the one it was read from (`Concept._file`), or, for
    one not written yet, the path the writer will give it. THE ONE ANSWER for a link to a concept —
    the index's, the flows', a reader's — so none of them can point where nothing is."""
    read = [(c, Path(c._file)) for c in concepts if c._file]
    fresh = assign_paths([c for c in concepts if not c._file],
                         taken=[p.as_posix() for _, p in read])
    return sorted(read + fresh, key=lambda pair: (pair[0].type, pair[0].title, pair[1].as_posix()))


def file_of(concept: Concept) -> Path:
    """The file one concept is in — its own when it was read from one, `concept_path` otherwise."""
    return Path(concept._file) if concept._file else concept_path(concept)


def render_concept(concept: Concept) -> str:
    """One concept as YAML frontmatter plus prose.

    THE FRONTMATTER IS FOR MACHINES AND THE BODY IS FOR PEOPLE, and both are in one file on
    purpose: a role that opens this reads the prose, and the checker that invalidates it reads the
    fingerprints, and neither can drift from the other because there is only one artifact.
    """
    head: dict[str, object] = {
        "type": concept.type,
        "title": concept.title,
        "status": concept.status,
    }
    if concept.description:
        head["description"] = concept.description
    if concept.module:
        head["module"] = concept.module
    if concept.corrections:
        head["corrections"] = concept.corrections
    generated = {k: v for k, v in (("by", concept.generated_by), ("at", concept.generated_at)) if v}
    if generated:
        head["generated"] = generated
    if concept.sources:
        head["sources"] = [
            {k: v for k, v in s.model_dump().items() if v} for s in concept.sources
        ]

    lines = ["---", _dump(head).rstrip(), "---", "", f"# {concept.title}", ""]
    if concept.what_it_does:
        lines += ["## What it does", "", concept.what_it_does, ""]
    if concept.behaviour:
        lines += ["## Behaviour", "", *[f"- {b}" for b in concept.behaviour], ""]
    if concept.business_rules:
        lines += ["## Business rules", ""]
        for rule in concept.business_rules:
            cites = f" ({', '.join(f'`{c}`' for c in rule.cites)})" if rule.cites else ""
            lines.append(f"- {rule.text}{cites}")
        lines.append("")
    for heading, items in (("Depends on", concept.depends_on),
                           ("Consumed by", concept.consumed_by),
                           ("Gaps and caveats", concept.caveats),
                           (CORRECTED_HEADING, concept.corrected)):
        if items:
            lines += [f"## {heading}", "", *[f"- {i}" for i in items], ""]
    return "\n".join(lines).rstrip() + "\n"


def parse_concept(text: str) -> Concept | None:
    """Read a concept file back. `None` when the file carries no frontmatter at all.

    READING BACK IS NOT A CONVENIENCE — it is what lets a later pass know which concepts already
    exist, so a refresh can leave a human's edits alone instead of overwriting the file every
    time. Only the frontmatter is parsed: the body is the human half, and a renderer that tried to
    round-trip prose would start owning wording it did not write.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")     # a CRLF file keeps its front matter
    match = _FRONTMATTER.match(text)
    if match is None:
        return None
    try:
        head = yaml_io.load(match.group(1)) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(head, dict):
        return None
    generated = head.get("generated") or {}
    return Concept(
        type=str(head.get("type") or ""),
        title=str(head.get("title") or ""),
        description=str(head.get("description") or ""),
        status=str(head.get("status") or "draft"),
        generated_by=str(generated.get("by") or "") if isinstance(generated, dict) else "",
        generated_at=str(generated.get("at") or "") if isinstance(generated, dict) else "",
        module=str(head.get("module") or ""),
        corrections=[str(i) for i in (head.get("corrections") or [])],
        sources=[ConceptSource(**s) for s in (head.get("sources") or [])
                 if isinstance(s, dict) and s.get("path")],
    )


def with_sources(text: str, sources: Iterable[ConceptSource]) -> str | None:
    """`text`, a concept file, with the `sources` of its front matter written as `sources` — every
    other key, and the prose after the front matter, as they were. None when it carries none a
    reader could parse. What lets a check's fingerprint be written into a concept a person may have
    edited without the platform rewriting their words (`knowledge/check.py`)."""
    match = _FRONTMATTER.match(text or "")
    if match is None:
        return None
    try:
        head = yaml_io.load(match.group(1)) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(head, dict):
        return None
    head["sources"] = [{k: v for k, v in s.model_dump().items() if v} for s in sources]
    return "---\n" + _dump(head).rstrip() + "\n---\n" + match.group(2)


def amended(text: str, *, status: str, corrections: list[str], notes: list[str]) -> str | None:
    """`text`, a concept file, with its `status` and `corrections` set and `notes` it does not
    hold yet added under "Corrected by a person" — the rest as it was. None when it carries no
    front matter a reader could parse."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    match = _FRONTMATTER.match(text)
    if match is None:
        return None
    try:
        head = yaml_io.load(match.group(1)) or {}
    except yaml.YAMLError:
        return None
    if not isinstance(head, dict):
        return None
    head["status"] = status
    head.pop("corrections", None)
    if corrections:
        head["corrections"] = corrections
    body = match.group(2).rstrip()
    new = [n for n in notes if n not in body]
    if new:
        title = f"## {CORRECTED_HEADING}"
        before, found, after = body.partition(title)
        lines = "\n".join(f"- {n}" for n in new)
        body = (f"{before}{title}\n\n{lines}\n{after.lstrip(chr(10))}" if found
                else f"{body}\n\n{title}\n\n{lines}")
    return "---\n" + _dump(head).rstrip() + "\n---\n" + body.rstrip() + "\n"


def render_manifest(manifest: OkfManifest) -> str:
    """The bundle's account of itself, as YAML.

    COVERAGE AND GAPS ARE WRITTEN EVEN WHEN EMPTY, and that is deliberate. An absent `gaps:` key
    reads as "nothing was missing"; an empty list reads as "this pass looked and found none". The
    three-state discipline `BundleManifest` already keeps for its own blindness counters
    (never-surveyed / surveyed-clean / blind) is the same distinction, one artifact along.
    """
    data: dict[str, object] = {
        "okf_version": manifest.okf_version,
        "bundle_kind": manifest.bundle_kind,
        "coverage": [row.model_dump() for row in manifest.coverage],
        "gaps": [gap.model_dump(exclude_defaults=False) for gap in manifest.gaps],
    }
    for key, value in (("generated_at", manifest.generated_at),
                       ("source_commit", manifest.source_commit),
                       ("scope_limit", manifest.scope_limit)):
        if value:
            data[key] = value
    if manifest.behind is not None:
        data["behind"] = manifest.behind.model_dump()
    return _dump(data)


def _size(data: object) -> int:
    return len(_dump(data).encode("utf-8"))


def split_manifest(manifest: OkfManifest) -> list[str]:
    """The manifest as the files it is written in, each within `MANIFEST_BUDGET`: `okf.yaml` first,
    then the shards of gaps (`okf.gaps-<n>.yaml`) the first could not hold. One element — exactly
    `render_manifest` — when it fits. Gaps keep their order and none is dropped: the answered ones
    lead, so they stay in the main file."""
    whole = render_manifest(manifest)
    if len(whole.encode("utf-8")) <= MANIFEST_BUDGET:
        return [whole]
    gaps = [gap.model_dump(exclude_defaults=False) for gap in manifest.gaps]
    bare = render_manifest(manifest.model_copy(update={"gaps": []}))
    room = MANIFEST_BUDGET - len(bare.encode("utf-8"))
    files: list[list[dict]] = [[]]
    for gap in gaps:
        size = _size([gap])
        if files[-1] and room < size:
            files.append([])
            room = MANIFEST_BUDGET - len("gaps:\n")
        files[-1].append(gap)
        room -= size
    out = [render_manifest(manifest.model_copy(update={"gaps": [Gap(**g) for g in files[0]]}))]
    out += [_dump({"gaps": chunk}) for chunk in files[1:]]
    if len(out[0].encode("utf-8")) > MANIFEST_BUDGET:
        log.warning("BEEVERFORGE_OKF_MANIFEST_OVER the manifest is %d bytes without a gap in it, "
                    "over the %d it is kept to — what else it holds cannot be split",
                    len(out[0].encode("utf-8")), MANIFEST_BUDGET)
    return out


def _shards(bundle_dir: Path) -> list[Path]:
    """The shard files of gaps beside `okf.yaml`, in the order they were written."""
    found = [(int(m.group(1)), p) for p in Path(bundle_dir).glob("okf.gaps-*.yaml")
             if (m := _GAPS_FILE.match(p.name))]
    return [p for _, p in sorted(found)]


def _shard_gaps(path: Path, text: str) -> list:
    """The gaps one shard holds; raises `ManifestUnreadable` when it is not a shard."""
    try:
        data = yaml_io.load(text, loader=yaml_io.MendingLoader)
    except yaml.YAMLError as exc:
        raise ManifestUnreadable(path, f"it is not YAML: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("gaps"), list):
        raise ManifestUnreadable(path, "it is not a list of gaps")
    return data["gaps"]


def parse_manifest(text: str, *, more_gaps: Iterable[object] = ()) -> OkfManifest | None:
    """Read the bundle's account of itself back. `None` when it is not YAML or not a mapping.
    `more_gaps` are the gaps of the shards, after the file's own."""
    try:
        data = yaml_io.load(text, loader=yaml_io.MendingLoader)
    except yaml.YAMLError:
        return None
    if not isinstance(data, dict) or not data:
        return None  # empty is "no manifest", not a default one — the caller makes a fresh one
    try:
        data["gaps"] = [*(data.get("gaps") or []), *more_gaps]
        return OkfManifest(**data)
    except (TypeError, ValueError):
        return None


def read_manifest(bundle_dir: Path) -> OkfManifest | None:
    """The published `okf.yaml`, or `None` when there is none or it cannot be read — a manifest
    that is not UTF-8 included, logged by name with the byte where it stops being UTF-8.

    THE FIRST READER OF THIS FILE. Until the refresh learned to renew concepts, the manifest was
    written by the backfill and read by nothing — which is how it could share a filename with the
    module map's manifest for two days without anybody noticing (see `OKF_MANIFEST_FILE`)."""
    more: list[object] = []
    for shard in _shards(Path(bundle_dir)):
        try:
            more += _shard_gaps(shard, _manifest_text(shard))
        except ManifestUnreadable as exc:
            log.warning("BEEVERFORGE_OKF_GAPS_UNREADABLE %s", exc)
    return parse_manifest(_manifest_text(Path(bundle_dir) / OKF_MANIFEST_FILE), more_gaps=more)


class ManifestUnreadable(ValueError):
    """A bundle's `okf.yaml` that EXISTS and cannot be read — told apart from "there is none".

    `str(exc)` is one sentence: the file, why it cannot be read, and the remedy. A writer that
    gets this writes nothing: the file holds the answered questions, and a fresh manifest in its
    place would lose them and ask them again."""

    def __init__(self, path: Path, reason: str) -> None:
        self.path = Path(path)
        self.reason = " ".join(str(reason).split()).rstrip(".")
        super().__init__(
            f"the knowledge bundle's manifest `{self.path}` cannot be read ({self.reason}) — "
            f"fix it or restore it from the context repository's history; it holds the "
            f"answered questions, so it was left as it is")


def load_manifest(bundle_dir: Path) -> OkfManifest | None:
    """The published `okf.yaml` for a caller that WRITES one back: `None` only when there is none
    (no file, or an empty one), and `ManifestUnreadable` when there is one this cannot read — not
    UTF-8, not YAML, not a mapping, not a valid manifest, or an `OSError` other than a missing
    file. `read_manifest` stays the lenient reader for the callers that only read."""
    path = Path(bundle_dir) / OKF_MANIFEST_FILE
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ManifestUnreadable(path, str(exc)) from exc
    text, unread = utf8.decode(raw, str(path))
    if text is None:
        raise ManifestUnreadable(path, unread)
    more: list[object] = []
    for shard in _shards(Path(bundle_dir)):
        try:
            said, why = utf8.decode(shard.read_bytes(), str(shard))
        except OSError as exc:
            raise ManifestUnreadable(shard, str(exc)) from exc
        if said is None:
            raise ManifestUnreadable(shard, why)
        more += _shard_gaps(shard, said)
    return _strict_manifest(path, text, more)


def _strict_manifest(path: Path, text: str, more: list[object] | None = None) -> OkfManifest | None:
    """READ TO THE MENDING CEILING, NOT THE READERS': a manifest an earlier writer left over
    `yaml_io.MAX_BYTES` is read whole here, so the round that finds it writes it back split."""
    try:
        data = yaml_io.load(text, loader=yaml_io.MendingLoader)
    except yaml.YAMLError as exc:
        raise ManifestUnreadable(path, f"it is not YAML: {exc}") from exc
    if data is None or data == {}:
        return None  # empty is "no manifest", as `parse_manifest` reads it
    if not isinstance(data, dict):
        raise ManifestUnreadable(path, f"it is not a mapping but a YAML {type(data).__name__}")
    try:
        data["gaps"] = [*(data.get("gaps") or []), *(more or [])]
        return OkfManifest(**data)
    except (TypeError, ValueError) as exc:
        raise ManifestUnreadable(path, f"it is not a valid manifest: {exc}") from exc


def _manifest_text(path: Path) -> str:
    """The manifest's text, or `""` — which `parse_manifest` reads as no manifest — when it
    cannot be read, a manifest that is not UTF-8 logged by name with the decoder's sentence."""
    try:
        text, unread = utf8.decode(path.read_bytes(), str(path))
    except OSError:
        return ""
    if text is None:
        log.warning("BEEVERFORGE_OKF_MANIFEST_NOT_UTF8 %s", unread)
        return ""
    return text


def write_okf(bundle_dir: Path, *, manifest: OkfManifest, concepts: list[Concept],
              replaced: Iterable[str] = ()) -> list[Path]:
    """Write the bundle INTO `bundle_dir`, and remove the concept files `replaced` names. Returns
    every path written, sorted.

    THE CALLER DECIDES THE LAYOUT, not this function. One source repository's concepts belong at
    `.okf/repos/<owner>--<name>/` (D-2: one folder per source, so a front end and a back end
    cannot overwrite each other), and the `.okf/` root is reserved for concepts that CROSS
    repositories. A writer that appended `.okf/` itself could only ever produce one of those two,
    and picked the wrong one until this was caught.

    NEVER DELETES WHAT IT WAS NOT TOLD TO. A concept this pass did not produce is left exactly
    where it is — it may be a human's, or an earlier pass's about code this run could not reach,
    and a refresh that prunes what it cannot currently see would turn one bad run into data loss.
    Removing a concept is a decision, and it is the caller's, by name: `replaced` lists the files
    (`concepts/<type>/<name>.md`, relative to `bundle_dir`) a rewrite of their module replaces
    (`knowledge/identity.py`). Only a regular `.md` file under `concepts/` is removed; anything
    else named is refused and logged, and nothing written by this same call is ever removed. The
    diff somebody reads is the publish's commit, and git keeps what it removed.

    A NEW CONCEPT NEVER OVERWRITES A FILE THIS WRITE KEEPS: it takes the next free name
    (`assign_paths`), and lands on a replaced one's file when its type and title give that name.
    """
    okf = Path(bundle_dir)
    okf.mkdir(parents=True, exist_ok=True)
    removing = _removable(okf, replaced)
    kept = [rel for rel in _concept_files(okf) if rel not in removing]
    written = [okf / OKF_MANIFEST_FILE]
    files = split_manifest(manifest)
    (okf / OKF_MANIFEST_FILE).write_text(files[0], encoding="utf-8")
    for n, text in enumerate(files[1:], start=1):
        shard = okf / OKF_GAPS_FILE.format(n=n)
        shard.write_text(text, encoding="utf-8")
        written.append(shard)
    for old in _shards(okf):
        if old not in written:
            old.unlink(missing_ok=True)
    landed: set[str] = set()
    for concept, relative in assign_paths(concepts, taken=kept):
        path = okf / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_concept(concept), encoding="utf-8")
        written.append(path)
        landed.add(relative.as_posix())
    for rel in sorted(removing - landed):
        (okf / rel).unlink(missing_ok=True)
        log.info("BEEVERFORGE_OKF_REPLACED %s — a newer description of its module replaces it", rel)
        _prune_empty((okf / rel).parent, okf / CONCEPTS_DIRNAME)
    return sorted(written)


def _concept_files(okf: Path) -> list[str]:
    """Every concept file under `okf/concepts/`, relative to `okf`."""
    root = okf / CONCEPTS_DIRNAME
    if not root.is_dir():
        return []
    return sorted(p.relative_to(okf).as_posix() for p in root.rglob("*.md"))


def _removable(okf: Path, replaced: Iterable[str]) -> set[str]:
    """Of `replaced`, the files that may be removed: relative, a regular `.md` file (not a link)
    under `okf/concepts/`. Anything else is refused by name."""
    out: set[str] = set()
    root = (okf / CONCEPTS_DIRNAME).resolve()
    for item in replaced:
        rel = Path(str(item))
        path = okf / rel
        ok = (not rel.is_absolute() and ".." not in rel.parts and rel.suffix == ".md"
              and rel.parts[:1] == (CONCEPTS_DIRNAME,) and not path.is_symlink()
              and path.is_file() and root in path.resolve().parents)
        if ok:
            out.add(rel.as_posix())
        else:
            log.warning("BEEVERFORGE_OKF_NOT_REMOVED %s — only a concept file of this bundle is "
                        "removed, and this is not one (or is not there)", item)
    return out


def _prune_empty(folder: Path, stop: Path) -> None:
    """Remove `folder` and its parents up to `stop` while they are empty: a type's folder left with
    no concept says nothing, and git does not keep it either."""
    while folder != stop and stop in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return
        folder = folder.parent


def read_concepts(bundle_dir: Path) -> list[Concept]:
    """Every concept already in the bundle, sorted by type then title. Unreadable files are
    SKIPPED rather than raising: one hand-edited file with broken frontmatter must not make the
    whole bundle unreadable to the role that needs the other forty."""
    okf = Path(bundle_dir) / CONCEPTS_DIRNAME
    out: list[Concept] = []
    if not okf.is_dir():
        return out
    for path in sorted(okf.rglob("*.md")):
        try:
            parsed = parse_concept(path.read_text(encoding="utf-8-sig"))
        except OSError:
            continue
        if parsed is not None:
            parsed._file = path.relative_to(Path(bundle_dir)).as_posix()
            out.append(parsed)
    return sorted(out, key=lambda c: (c.type, c.title, c._file))


def render_index(manifest: OkfManifest, concepts: list[Concept]) -> str:
    """The front door: what is here, and — first — what is NOT.

    THE GAPS COME BEFORE THE CONTENTS, and the order is the argument. A reader who scrolls a list
    of forty concepts and never reaches a "what we could not establish" section at the bottom has
    been told, by the layout, that the bundle is complete. `techlead/pack.py`'s manifest makes the
    same choice for the same reason — it names every fact it could not gather, with the reason,
    beside the ones it could.
    """
    lines = ["# Knowledge bundle", ""]
    if manifest.scope_limit:
        lines += ["> " + manifest.scope_limit.strip().replace("\n", "\n> "), ""]
    lines += ["## What this bundle could not establish", ""]
    if manifest.gaps:
        for gap in manifest.gaps:
            where = f"`{gap.path}` — " if gap.path else ""
            # THE ANSWER STAYS BESIDE THE QUESTION. A finished question that left the list would
            # read, to the next person, as one nobody ever asked.
            answered = (f" — **answered** by {gap.answered_by or 'somebody'}"
                        + (f" ({gap.answered_at})" if gap.answered_at else "")
                        + (f": {gap.answer}" if gap.answer else "")) if gap.answered else ""
            lines.append(f"- **{gap.kind}** — {where}{gap.detail}{answered}")
    else:
        lines.append("- Nothing was recorded as missing by the pass that wrote this.")
    lines.append("")

    lines += ["## Concepts", ""]
    if not concepts:
        lines += ["- None yet.", ""]
    else:
        # THE FILE EACH CONCEPT IS IN (`placed`), not a second derivation of it. Rendering the
        # index from `concept_path` alone produced two entries pointing at one file the moment two
        # concepts shared a title — a link that lies about which fact it opens; and a link derived
        # from the title pointed at a removed twin's file while the concept was in `-2`.
        where_each = placed(concepts)
        for kind in sorted({c.type for c in concepts}):
            lines += [f"### {kind}", ""]
            for concept, where in [(c, p) for c, p in where_each if c.type == kind]:
                summary = f" — {concept.description}" if concept.description else ""
                mark = "" if concept.status == "stable" else f" **({concept.status})**"
                lines.append(f"- [{concept.title}]({where.as_posix()}){mark}{summary}")
            lines.append("")

    if manifest.coverage:
        lines += ["## Coverage", "",
                  "| kind | inventoried | concepts | why not |", "|---|---:|---:|---|"]
        for row in manifest.coverage:
            lines.append(f"| {row.kind} | {row.inventoried} | {row.concepts} | {row.reason} |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


__all__ = [
    "CONCEPTS_DIRNAME",
    "OKF_DIRNAME",
    "OKF_INDEX_FILE",
    "OKF_MANIFEST_FILE",
    "ManifestUnreadable",
    "load_manifest",
    "parse_manifest",
    "read_manifest",
    "BusinessRule",
    "CoverageRow",
    "Gap",
    "assign_paths",
    "concept_path",
    "file_of",
    "parse_concept",
    "placed",
    "read_concepts",
    "render_concept",
    "render_index",
    "MANIFEST_BUDGET",
    "render_manifest",
    "slug",
    "split_manifest",
    "write_okf",
]
