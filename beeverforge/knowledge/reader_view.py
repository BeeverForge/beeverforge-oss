"""What a reader is given of a knowledge bundle: the descriptions that match the code it reads, and
one line for what was left out.

KNOWLEDGE OF THE CODE THAT IS OUT OF DATE IS WORSE THAN NONE. Whoever opens a description believes
it. ADR-0052 D20 as first written kept a stale description in the reader's folder and NAMED it stale
in the prompt. On a deployment that meant 285 descriptions of one source that no longer matched its
code, in the folder the product owner role opened, linked from the index it reads first, while the
prompt section that named them was bounded at fourteen lines. A name in one place does not undo a
file in another: the reader opened the file.

SO WHAT THE READER'S OWN CHECK FINDS BROKEN IS NOT IN WHAT IT READS. `reader_view` takes a copy of a
bundle THAT THE READER OWNS (the turn's own view of the context repository, the checkout the Tech
Lead fetched, the material lent to a builder's run) and the check that reader already ran against
the tree it reads (`check.check_concepts`, `check.check_across`), and leaves in the copy only what
may be read:

    fresh           given
    unsourced       given: it cites no code, so there is no code it could contradict
    unverifiable    given, MARKED NOT VERIFIED in the index and at the top of its file: it cites
                    code and records no fingerprint of it (written before fingerprints existed, or
                    a person's answer about a file), so nothing can tell whether that code moved.
                    Leaving it out would drop what a person said along with what a machine read;
                    giving it plain would pass it for checked
    stale, missing  LEFT OUT: its file removed from the copy, every line of the index that links
                    it removed, and, for a flow, its row of `flows.yaml`

A reader with no tree for a source (`report=None`) can check nothing of it: every description that
cites code is left out, and the line says the source could not be checked.

NEVER THE PUBLISHED BUNDLE. Only a copy the caller owns is changed. The published bundle belongs to
its writers (`onboarding/renew.py`), and the next refresh describes those modules again.

SAID IN ONE LINE PER SOURCE (`ReaderView.line`), which the caller puts where its reader looks and
never cuts: "N of M descriptions of <source> do not match its code and were left out: read the code
for these areas: <folders>". The folders are the modules the left-out descriptions describe, or the
folders of the files they cite that moved, with a folder inside another listed already dropped.

NO SECOND WALK OF THE TREE. The report is the check the reader already ran; this reads the bundle's
own files and nothing of the code.
"""

from __future__ import annotations

import logging
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from beeverforge.knowledge.check import MISSING, STALE, UNVERIFIABLE, CheckReport, ConceptCheck
from beeverforge.knowledge.contracts import Concept

log = logging.getLogger("beeverforge.knowledge.reader_view")

#: What the index says beside a description given without a check, and what its file says on top.
NOT_VERIFIED = "not verified"
_NOT_VERIFIED_WHY = ("it records no fingerprint of the code it cites, so nothing can tell whether "
                     "that code moved since it was written: check what it says against the code")
_BROKEN = (STALE, MISSING)
#: `left_out` of a copy left out whole, its descriptions not counted.
WHOLE = ("*",)
_LINK = re.compile(r"\]\(([^)\s]+)\)")
_FRONTMATTER = re.compile(r"\A(---\n.*?\n---\n)", re.DOTALL)
#: The concepts' folder and the bundle's files a reader opens (`okf.py`, `flows.py`), spelled here
#: so this module reads no writer to know them.
_CONCEPTS = "concepts"
_INDEX = "index.md"
_FLOWS = "flows.yaml"


@dataclass(frozen=True)
class ReaderView:
    """What a reader was given of one bundle: how many descriptions it held, which were left out
    (files, relative to the bundle), the folders a reader should read the code of instead, and the
    descriptions given marked not verified."""

    source: str
    total: int
    left_out: tuple[str, ...] = ()
    areas: tuple[str, ...] = ()
    unverified: tuple[str, ...] = ()
    checked: bool = True

    def line(self) -> str:
        """The one sentence for the reader, "" when nothing was left out."""
        if not self.left_out:
            return ""
        if not self.checked:
            many = "" if self.left_out == WHOLE else f"{len(self.left_out)} "
            return (f"the {many}descriptions of {self.source} could not be checked against its "
                    f"code here and were left out: read its code")
        areas = ", ".join(self.areas) or "the code they cite"
        return (f"{len(self.left_out)} of {self.total} descriptions of {self.source} do not match "
                f"its code and were left out: read the code for these areas: {areas}")


def reader_view(bundle: Path, report: CheckReport | None, *, source: str) -> ReaderView:
    """Leave in `bundle`, a copy the caller owns, only what `report` (the caller's check of it
    against the tree its reader reads) says may be read, and say what was left out. `report` None:
    nothing of it could be checked. Never raises: a bundle that cannot be pruned is left out whole,
    because a reader is never handed what was not judged."""
    from beeverforge.knowledge.okf import read_concepts

    root = Path(bundle)
    if root.is_symlink() or (root / _CONCEPTS).is_symlink():
        # pruned through a link, the bundle it points at would change: the link goes, whole
        log.warning("BEEVERFORGE_KNOWLEDGE_NOT_GIVEN source=%s — the copy at %s is a link, so "
                    "none of it is given", source, root)
        _gone(root)
        return ReaderView(source, 0, WHOLE, checked=False)
    try:
        concepts = {c._file: c for c in read_concepts(root)}
        checks = {c.file: c for c in (report.concepts if report is not None else ()) if c.file}
        if report is None:
            out = [f for f, c in concepts.items() if c.sources]
            unverified: list[str] = []
        else:
            out = [f for f, c in checks.items() if c.verdict in _BROKEN and f in concepts]
            unverified = [f for f, c in checks.items()
                          if c.verdict == UNVERIFIABLE and f in concepts]
        removed = [f for f in out if _remove(root, f)]
        for rel in unverified:
            _mark(root, rel)
        _rewrite_index(root, gone=set(removed), unverified=set(unverified))
        _drop_flows(root, set(removed))
    except Exception as exc:  # noqa: BLE001 — what could not be judged is not given
        log.warning("BEEVERFORGE_KNOWLEDGE_NOT_GIVEN source=%s — the copy at %s could not be "
                    "pruned (%s), so none of it is given", source, root, exc)
        _gone(root)
        return ReaderView(source, 0, WHOLE, checked=False)
    view = ReaderView(source, len(concepts), tuple(removed),
                      _areas([concepts[f] for f in removed], [checks.get(f) for f in removed]),
                      tuple(unverified), checked=report is not None)
    if removed or unverified:
        log.info("BEEVERFORGE_KNOWLEDGE_LEFT_OUT source=%s left_out=%d of %d unverified=%d — %s",
                 source, len(removed), len(concepts), len(unverified), view.line() or "-")
    return view


# ── the copy, pruned ────────────────────────────────────────────────────────────────────────────

def _inside(root: Path, rel: str) -> Path | None:
    """`root/rel` when `rel` names a concept file of this bundle, None otherwise."""
    clean = posixpath.normpath(rel)
    if clean.startswith(("/", "..")) or clean.split("/")[0] != _CONCEPTS:
        return None
    return root / clean


def _remove(root: Path, rel: str) -> bool:
    """Remove one concept file from the copy, and its folder when it is left empty. A link is
    removed as a link: what it points at is never touched."""
    path = _inside(root, rel)
    if path is None or not (path.is_symlink() or path.is_file()):
        return False
    path.unlink()
    folder = path.parent
    while folder != root / _CONCEPTS and root in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            break
        folder = folder.parent
    return True


def _mark(root: Path, rel: str) -> None:
    """Say at the top of the file, under its front matter, that it is not verified. A link is not
    written through: the index's mark is what it gets."""
    path = _inside(root, rel)
    if path is None or path.is_symlink() or not path.is_file():
        return
    text = path.read_text(encoding="utf-8-sig").replace("\r\n", "\n")
    head = _FRONTMATTER.match(text)
    if head is None:
        return
    note = f"\n> **{NOT_VERIFIED.capitalize()} against the code.** It {_NOT_VERIFIED_WHY}.\n"
    path.write_text(head.group(1) + note + text[head.end():], encoding="utf-8")


def _rewrite_index(root: Path, *, gone: set[str], unverified: set[str]) -> None:
    """The bundle's index without a line that links a file left out, every line that links a
    description given unverified marked, and a heading left with nothing under it removed."""
    index = root / _INDEX
    if index.is_symlink() or not index.is_file() or not (gone or unverified):
        return
    kept: list[str] = []
    for line in index.read_text(encoding="utf-8-sig").splitlines():
        targets = {posixpath.normpath(t) for t in _LINK.findall(line)}
        if targets & gone:
            continue
        if targets & unverified:
            line = f"{line} — **{NOT_VERIFIED}**: it {_NOT_VERIFIED_WHY}"
        kept.append(line)
    index.write_text("\n".join(_without_empty_headings(kept)) + "\n", encoding="utf-8")


def _without_empty_headings(lines: list[str]) -> list[str]:
    """`lines` without a `###` heading whose section holds nothing but blank lines."""
    out: list[str] = []
    for i, line in enumerate(lines):
        if line.startswith("### "):
            rest = next((x for x in lines[i + 1:] if x.strip()), "")
            if not rest or rest.startswith("#"):
                continue
        if not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return out


def _drop_flows(root: Path, gone: set[str]) -> None:
    """A flows bundle's `flows.yaml` without the flows whose concept was left out: a capability or
    a chain read from it would otherwise link a file the reader does not have."""
    from beeverforge.knowledge.flows import read_flows
    from beeverforge.util import yaml_io

    if not gone or not (root / _FLOWS).is_file() or (root / _FLOWS).is_symlink():
        return
    flows = read_flows(root)
    if flows is None:
        return
    flows.flows = [f for f in flows.flows if posixpath.normpath(f.concept) not in gone]
    (root / _FLOWS).write_text(
        yaml_io.dump(flows.model_dump(by_alias=True, mode="json"), sort_keys=True,
                     default_flow_style=False, allow_unicode=True, width=100), encoding="utf-8")


def _gone(root: Path) -> None:
    """Every description of the copy removed: what could not be judged is not given. A link is
    removed as a link, never followed."""
    import shutil

    if root.is_symlink():
        root.unlink()
        return
    concepts = root / _CONCEPTS
    if concepts.is_symlink():
        concepts.unlink()
    else:
        shutil.rmtree(concepts, ignore_errors=True)
    (root / _INDEX).unlink(missing_ok=True)


# ── where to read the code instead ──────────────────────────────────────────────────────────────

def _areas(concepts: Iterable[Concept], checks: Iterable[ConceptCheck | None]) -> tuple[str, ...]:
    """The folders to read the code of: each left-out description's module when it records one,
    else the folders of the files it cites that moved (all it cites, unchecked); a folder inside
    one already listed is dropped. A flow's folder is said with its repository."""
    found: set[tuple[str, str]] = set()
    for concept, check in zip(concepts, checks, strict=True):
        moved = {s.path for s in (check.sources if check else ()) if s.verdict in _BROKEN}
        repo = {s.path: s.repo for s in concept.sources}
        if concept.module and concept.module != "." and not any(repo.values()):
            found.add(("", concept.module.strip("/")))
            continue
        for path in sorted(moved or repo):
            found.add((repo.get(path, ""), posixpath.dirname(path.strip("/")) or "."))
    kept = [(r, d) for r, d in sorted(found)
            if not any(r == r2 and d2 != "." and d.startswith(d2 + "/") for r2, d2 in found)]
    return tuple(("the top folder" if d == "." else f"`{d}/`") + (f" of `{r}`" if r else "")
                 for r, d in kept)


__all__ = ["NOT_VERIFIED", "ReaderView", "reader_view"]
