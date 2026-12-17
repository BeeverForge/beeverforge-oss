"""The checker: re-derives what a published concept claims about its sources, and says which of
those claims no longer hold.

WHY THIS EXISTS — measured 2026-09-04 and recorded in ADR-0045. `ConceptSource.fingerprint` had two
writers (`onboarding/concepts.py`) and ZERO readers, while `okf.py::render_concept`'s own docstring
already named *"the checker that invalidates it reads the fingerprints"*. The promise at the centre
of the OKF — the bytes move, the fingerprint moves, the concept is stale with nobody in the loop —
was design intent with no mechanism behind it. Nothing re-verified a published bundle, so a concept
whose source was rewritten last month read as current to every role that opened it.

WHAT IT CHECKS, AND WHAT IT DELIBERATELY DOES NOT. A concept's `sources` are EARNED, not declared:
`_verified_rules` builds them from the citations that survived `_Anchorer` at authoring time, so
they name exactly the files the concept's claims were read from. Each is re-derived against a
checkout with the one test that is exact: the file is there or it is not, and its bytes hash to the
recorded fingerprint or they do not. The hash is `bundle.py`'s own — the same function that wrote
the fingerprint — so the two cannot drift. It does NOT re-parse the prose for `path:line`
citations: `parse_concept` reads only the frontmatter on purpose (the body is the human half), and
every file a citation was read from is already in `sources`.

A VERDICT PER SOURCE, THE WORST ONE PER CONCEPT, AND NEVER AN EXCEPTION. A concept with one fresh
source and one stale one is stale — a claim is as good as its weakest support. A bundle written
before fingerprints existed is `unverifiable`, which is reported and is NOT `fresh`: the absence of
a measurement is not a measurement. And like everything under `knowledge/`, this answers at the
caller and never raises: a checker that takes the tech-lead's answer down with it has not checked
anything.

WHAT A READER IS GIVEN IS DECIDED IN ONE PLACE. The module map is dropped whole when stale
(`staleness.is_trustworthy`), because it is regenerated in 0.24s. A concept cost a model call under
a budget the project declared, so one moved file does not cost the other forty: the bundle is
kept, and every concept this check finds stale or missing is removed from the reader's own copy,
with one line saying how many and which folders' code to read instead
(`knowledge/reader_view.py`, which every reader goes through).

**Amended (2026-12-14, #1460):** the stale concepts used to be kept in the pack and NAMED as a gap,
as "history worth opening". They were opened and believed: knowledge of the code that is out of
date is worse than none. `stale_bundle_gap` stays for a caller that only reports.
"""

from __future__ import annotations

import logging
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

from beeverforge.knowledge.bundle import _sha256
from beeverforge.knowledge.okf import read_concepts, with_sources

_log = logging.getLogger("beeverforge.knowledge.check")

#: The verdicts, in order of SEVERITY — a concept's verdict is the worst of its sources'. `fresh`
#: is the only one that means "verified and holds"; `unverifiable` and `unsourced` mean the check
#: could not be made, which is a different fact from either outcome.
FRESH = "fresh"
UNSOURCED = "unsourced"        # the concept names no source at all — nothing to check
UNVERIFIABLE = "unverifiable"  # a source with no fingerprint recorded — an older bundle
STALE = "stale"                # the file is there and its bytes are not what the concept read
MISSING = "missing"            # the file is gone from this checkout

_SEVERITY = {FRESH: 0, UNSOURCED: 1, UNVERIFIABLE: 2, STALE: 3, MISSING: 4}


class SourceCheck(NamedTuple):
    """One source of one concept, re-derived."""

    path: str
    verdict: str
    detail: str = ""


class ConceptCheck(NamedTuple):
    """One concept, with the worst of its sources as its own verdict."""

    title: str
    type: str
    verdict: str
    sources: tuple[SourceCheck, ...]
    #: the concept's file in its bundle (`concepts/<type>/<name>.md`) — what tells two concepts of
    #: one title apart, and what a reader leaves out or a round removes
    file: str = ""

    @property
    def broken(self) -> bool:
        """Stale or missing — the claims this concept makes are no longer supported by this tree."""
        return self.verdict in (STALE, MISSING)


class CheckReport(NamedTuple):
    """Every concept in a bundle, checked against one checkout."""

    concepts: tuple[ConceptCheck, ...]

    def count(self, verdict: str) -> int:
        return sum(1 for c in self.concepts if c.verdict == verdict)

    @property
    def broken(self) -> tuple[ConceptCheck, ...]:
        return tuple(c for c in self.concepts if c.broken)

    @property
    def holds(self) -> bool:
        """No concept is stale or missing. An `unverifiable` concept does not fail the bundle —
        it is reported, and it is never counted as fresh. An EMPTY bundle holds vacuously and says
        so in `summary()`; a caller that needs "verified" rather than "not contradicted" reads
        `count(FRESH)`."""
        return not self.broken

    def summary(self) -> str:
        """One line a person can read, and a log line can carry."""
        n = len(self.concepts)
        if n == 0:
            return "0 concepts checked"
        parts = [f"{self.count(v)} {v}" for v in (FRESH, STALE, MISSING, UNVERIFIABLE, UNSOURCED)
                 if self.count(v)]
        return f"{n} concepts checked: " + ", ".join(parts)


def check_concepts(bundle_dir: Path, repo: Path) -> CheckReport:
    """Re-derive every concept in `bundle_dir` against the checkout at `repo`.

    `bundle_dir` is the directory holding `concepts/` — the one `fetch_bundle` returns and
    `write_okf` writes into. Unreadable concept files are skipped by `read_concepts`, for the
    reason it gives; an unreadable SOURCE here is `missing`, because to this checkout it is.
    """
    root = Path(repo).expanduser().resolve()
    out: list[ConceptCheck] = []
    try:
        concepts = read_concepts(Path(bundle_dir))
    except Exception as exc:  # noqa: BLE001 — the bundle cost the bundle, never the caller
        _log.warning("knowledge: could not read the bundle at %s for checking (%s)",
                     bundle_dir, exc)
        return CheckReport(())
    for concept in concepts:
        checks = tuple(_check_source(root, s.path, s.fingerprint) for s in concept.sources)
        out.append(ConceptCheck(title=concept.title, type=concept.type, verdict=_worst(checks),
                                sources=checks, file=concept._file))
    return CheckReport(tuple(out))


def _worst(checks) -> str:
    """A concept's verdict: the worst of its sources' — a claim is as good as its weakest support —
    and `unsourced` when it names none."""
    return max((c.verdict for c in checks), key=_SEVERITY.__getitem__, default=UNSOURCED)


def check_across(bundle_dir: Path, checkouts: Mapping[str, Path]) -> CheckReport:
    """Re-derive every concept in `bundle_dir` whose sources name THEIR repository, each source
    against the checkout of the repository it names (#268, ADR-0052 D19–D20).

    A FLOW THAT CROSSES SERVICES HAS A CONCEPT OF ITS OWN, and its sources lie in several
    repositories — `ConceptSource.repo` says which. `check_concepts` checks a bundle against ONE
    checkout, which is right for a source's own bundle and wrong for this one: checked against the
    orders service, the billing half of a flow reads as missing. `checkouts` maps a repository to
    the tree mounted for it; a source whose repository has no checkout here is `unverifiable` with
    that reason, and is never looked for anywhere else — a path is only ever read inside the tree
    of the repository it names."""
    from beeverforge.product.config import repo_match

    roots = {repo: Path(path).expanduser().resolve() for repo, path in checkouts.items()}
    out: list[ConceptCheck] = []
    try:
        concepts = read_concepts(Path(bundle_dir))
    except Exception as exc:  # noqa: BLE001 — the bundle cost the bundle, never the caller
        _log.warning("knowledge: could not read the bundle at %s for checking (%s)",
                     bundle_dir, exc)
        return CheckReport(())
    for concept in concepts:
        checks = []
        for s in concept.sources:
            root = next((r for repo, r in roots.items() if repo_match(repo, s.repo)), None)
            checks.append(_check_source(root, s.path, s.fingerprint) if root is not None
                          else SourceCheck(s.path, UNVERIFIABLE,
                                           f"its repository `{s.repo or '?'}` is not mounted "
                                           f"here"))
        out.append(ConceptCheck(title=concept.title, type=concept.type, verdict=_worst(checks),
                                sources=tuple(checks), file=concept._file))
    return CheckReport(tuple(out))


def _check_source(root: Path, rel: str, fingerprint: str) -> SourceCheck:
    """One file against one recorded fingerprint. Exact, and never raises.

    ONLY INSIDE `root`. A citation is a path somebody wrote into a file of the context repository,
    and `..` or a link in the tree it names would have this read a file of the machine the check
    runs on — hashed, never shown, and still a read outside the repository the concept is about.
    The product role checks what it cites on every turn (#268), so the guard sits here, under
    every reader: resolved first, and anything that lands outside the checkout, or is not a regular
    file in it, is `missing` from that checkout without being opened."""
    path = root / rel
    try:
        real = path.resolve()
    except (OSError, RuntimeError):
        return SourceCheck(rel, MISSING, "could not be resolved in this checkout")
    if real != root and root not in real.parents:
        return SourceCheck(rel, MISSING, "outside this checkout — not read")
    path = real
    if not path.exists():
        return SourceCheck(rel, MISSING, "not in this checkout")
    if path.is_dir():
        # A MODULE'S DIRECTORY, NOT A FILE. `propose_concepts` falls back to the module path when
        # no citation survived, so this concept carries no verified line to hash. That is a fact
        # about the authoring, not about the tree — reported as unverifiable, never as missing:
        # called missing it would be "broken" on every refresh and re-authored, paid for, forever
        # (found by the renewal's own guard, 2026-09-04).
        return SourceCheck(rel, UNVERIFIABLE, "a directory — no verified citation to hash")
    if not path.is_file():
        # a FIFO or a device would block or stream for ever; neither is a source a concept read
        return SourceCheck(rel, MISSING, "not a regular file in this checkout")
    try:
        data = path.read_bytes()
    except OSError:
        return SourceCheck(rel, MISSING, "could not be read in this checkout")
    if not fingerprint:
        return SourceCheck(rel, UNVERIFIABLE, "no fingerprint was recorded when this was written")
    actual = _sha256(data)
    if actual != fingerprint:
        return SourceCheck(rel, STALE,
                           f"bytes moved: recorded {fingerprint[:12]}…, now {actual[:12]}…")
    return SourceCheck(rel, FRESH)


def stale_bundle_gap(report: CheckReport) -> str:
    """The sentence a pack's gaps section carries when the bundle no longer matches the checkout.

    NAMES THE CONCEPTS, because "some concepts are stale" sends a reader to open all forty to find
    the three. Capped, because a bundle where every concept moved is one sentence, not a list."""
    broken = report.broken
    if not broken:
        return ""
    titles = ", ".join(f"'{c.title}'" for c in broken[:6])
    more = f" and {len(broken) - 6} more" if len(broken) > 6 else ""
    return (f"{len(broken)} of {len(report.concepts)} concepts in the knowledge bundle no longer "
            f"match this checkout ({report.count(STALE)} stale, {report.count(MISSING)} missing): "
            f"{titles}{more} — read those as history, not as what the code does today")



# ── a source read at a commit, fingerprinted from it ───────────────────────────────────────────

#: The log line of a source that names the commit it was read at, whose bytes at that commit this
#: checkout could not give: it stays `unverifiable`, as it was.
NO_BYTES_AT_ITS_COMMIT = "BEEVERFORGE_OKF_NO_BYTES_AT_ITS_COMMIT"
#: A commit as a description records it: a hash, never an option or a range git would read.
_A_COMMIT = re.compile(r"[0-9a-f]{7,64}")


def fingerprint_from_its_commit(bundle_dir: Path, repo: Path) -> int:
    """Every source of the bundle at `bundle_dir` that records the commit it was read at and no
    fingerprint gets one from that commit's bytes in the checkout at `repo` (`git cat-file blob
    <commit>:<path>`), written into its concept's front matter — every other byte of the file as it
    was. How many were fingerprinted. NEVER RAISES.

    WHY (the live refresh of 2026-12-15): a description was written with sources and no
    fingerprint — only the module map's own files had one — so the check reported it
    unverifiable for ever and the renewal never described it again. The bytes it was read from
    are in the repository's history, at the commit it records. The refresh does this before it
    checks; the check then compares with today's bytes as for any source: unchanged is fresh,
    moved is stale and described afresh. A source with no commit, or one this checkout does not
    hold, stays unverifiable, and the log says which (`NO_BYTES_AT_ITS_COMMIT`)."""
    root = Path(repo).expanduser().resolve()
    done = 0
    try:
        concepts = read_concepts(Path(bundle_dir))
    except Exception as exc:  # noqa: BLE001 — the check that follows says what it can
        _log.warning("knowledge: could not read the bundle at %s to fingerprint (%s)",
                     bundle_dir, exc)
        return 0
    for concept in concepts:
        sources, filled = [], 0
        for source in concept.sources:
            # no commit, or a directory (a pass whose citations did not anchor names its module's):
            # no bytes to hash, and the check says so, as it did
            if source.fingerprint or not source.commit or (root / source.path).is_dir():
                sources.append(source)
                continue
            data = _bytes_at(root, source.commit, source.path)
            if data is None:
                sources.append(source)
                continue
            sources.append(source.model_copy(update={"fingerprint": _sha256(data)}))
            filled += 1
        if filled and _rewrite(Path(bundle_dir) / concept._file, sources):
            done += filled
    if done:
        _log.info("BEEVERFORGE_OKF_FINGERPRINTED_FROM_COMMIT bundle=%s sources=%d", bundle_dir,
                  done)
    return done


def _bytes_at(root: Path, commit: str, rel: str) -> bytes | None:
    """The bytes of `rel` at `commit` in the repository at `root`, or None — said in the log."""
    commit, rel = str(commit or "").strip(), str(rel or "").strip()
    if not _A_COMMIT.fullmatch(commit) or not rel or rel.startswith(("/", "-")) \
            or ".." in Path(rel).parts:
        _log.info("%s %s@%s — not a commit and a path inside the repository",
                  NO_BYTES_AT_ITS_COMMIT, rel, commit[:12])
        return None
    try:
        done = subprocess.run(["git", "-C", str(root), "cat-file", "blob", f"{commit}:{rel}"],
                              capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        _log.info("%s %s@%s — git could not be asked (%s)", NO_BYTES_AT_ITS_COMMIT, rel,
                  commit[:12], exc)
        return None
    if done.returncode != 0:
        _log.info("%s %s@%s — %s", NO_BYTES_AT_ITS_COMMIT, rel, commit[:12],
                  " ".join(done.stderr.decode("utf-8", "replace").split())[:160] or "no blob")
        return None
    return done.stdout


def _rewrite(path: Path, sources) -> bool:
    """The concept file at `path` with its sources written as `sources` — False, said, when it
    could not be."""
    try:
        text = path.read_text(encoding="utf-8")
        written = with_sources(text, sources)
        if written is None:
            _log.info("%s %s — its front matter could not be rewritten", NO_BYTES_AT_ITS_COMMIT,
                      path.name)
            return False
        path.write_text(written, encoding="utf-8")
    except OSError as exc:
        _log.warning("knowledge: the concept %s could not be written (%s)", path.name, exc)
        return False
    return True
