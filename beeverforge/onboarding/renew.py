"""The merge re-authors the concepts its change invalidated — one function, for every trigger.

THE CODE IS THE GROUND TRUTH, SO A CHANGE TO IT MOVES THE OKF. Until this module, the concepts
were written ONCE, at the backfill, and never again: `propose_concepts` had exactly one caller
(`onboard.py::_backfill`), while the refresh that runs after every merge and every six hours
(`_do_refresh_knowledge`) regenerated the module map alone. A file rewritten on day 30 left its
concept describing day 1 forever, and the checker (`knowledge/check.py`) could only tell a reader
so at the moment of reading. The product owner's expectation, 2026-09-04: *"o OKF atualiza depois
da mudança do código"* — the trigger is the change, not a question and not a clock.

ONE PATH, THREE TRIGGERS. This is the only place concepts are renewed. The merge-time refresh and
the scheduled refresh are already one activity, and it calls this; nothing else re-implements the
decision. Three call sites of one function cannot drift the way three copies would.

THE FINGERPRINT IS THE SIGNAL, NOT THE DIFF. A merge knows which files it touched, and it is
tempting to intersect that with the concepts' sources — but the fingerprint already compares the
bytes a concept READ with the bytes that are there now, exactly, per concept, and needs no git
history to do it (the worker's checkout may be shallow). The diff would be a second, weaker
answer to a question the bundle already answers precisely.

WHAT A BROKEN CONCEPT COSTS, AND WHO PAYS. A concept is re-authored per MODULE (the unit the prompt
describes), under the project's own budget, with the same harness the backfill used. A broken
concept the budget did not reach this round — or that no harness on this machine could rewrite —
is written into the manifest as a `stale` gap naming it, so the index shows it until a round
reaches it. That is the platform's rule for anything it could not establish: data, not silence.

ONE DESCRIPTION PER MODULE, AND NEVER A GUESS (`knowledge/identity.py`). A concept's identity is
the module it describes, not the type and title the model chose: a module re-authored this round
replaces its older machine-written descriptions whatever they were called, a module whose newest
description holds has its stale older twins dropped with no agent pass, and a broken description
asks for its module once. It was `(type, title)`, so a retitled rewrite landed beside the old one,
which stayed stale and had its module authored again the next round, for ever: on a deployment one
module was described nine times and the bundle grew by five to seven every round for weeks.

NEVER DELETES WHAT WAS NOT REPLACED, NEVER RAISES. `write_okf` removes only the list this hands it,
derived from what was really rewritten: a person's concept, a verified one, another module's, one
whose module cannot be told, and everything of a module whose authoring failed or was not reached
stay exactly where they are. And a failure anywhere here costs the renewal, never the merge that
triggered it.

WHAT IT LEFT BEHIND IS REMEMBERED (`knowledge/behind.py`). Each area still with no description
matching the code after the round — a module owed a pass it did not get, a file no module owns —
is recorded in the manifest with why, and the memory says when the operators are to be told: once,
when the number stops going down. A round with nothing behind clears it, and publishes the clearing.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import NamedTuple

from beeverforge.knowledge import behind as remembered
from beeverforge.knowledge import corrections, identity, rounds
from beeverforge.knowledge.check import (
    FRESH,
    CheckReport,
    ConceptCheck,
    check_concepts,
    fingerprint_from_its_commit,
)
from beeverforge.knowledge.contracts import (
    Behind,
    Concept,
    CoverageRow,
    Gap,
    Inventory,
    OkfManifest,
)
from beeverforge.knowledge.gaps import answered_gaps, merge_gaps
from beeverforge.knowledge.inventory import (
    INVENTORY_GAP_KINDS,
    coverage_by_kind,
    inventory_gaps,
    read_inventory,
    take_inventory,
    write_inventory,
)
from beeverforge.knowledge.okf import (
    OKF_INDEX_FILE,
    SCOPE_LIMIT,
    ManifestUnreadable,
    load_manifest,
    read_concepts,
    render_index,
    write_okf,
)

log = logging.getLogger("beeverforge.onboarding.renew")

#: The gap kind a broken concept becomes when this round could not re-author it. Open, like every
#: other kind (`Gap.kind` is deliberately not an enum); named here so the reader and the writer
#: agree on the string.
STALE_GAP = "stale"
#: The mode of a round that found a manifest it cannot read, and so wrote nothing.
MANIFEST_UNREADABLE = "manifest-unreadable"
#: …and that what people corrected could not be read, so the round wrote nothing either (#214).
CORRECTIONS_UNREADABLE = "corrections-unreadable"


class Renewal(NamedTuple):
    """What one renewal did, for the log line and the outcome word."""

    checked: int      # concepts in the published bundle
    broken: int       # of those, stale or missing against this checkout
    rewritten: int    # re-authored this round
    left: int         # broken, or nobody can check them, and NOT re-authored — `stale` gaps
    mode: str         # "nothing-published" / "fresh" / the harness mode / "failed"
    #: the inventory was re-taken and had CHANGED — files, kinds, fingerprints or risks — so the
    #: bundle on disk changed even when every concept was fresh (#48 joins the renewal path)
    inventoried: bool = False
    #: why nothing was written, when the mode alone cannot say it — the manifest's sentence
    reason: str = ""
    #: machine-written descriptions removed because a newer current one of their module replaces
    #: them (`knowledge/identity.py`) — with no agent pass when it was written in an earlier round
    removed: int = 0
    #: the areas left with no description that matches the code, each with why
    #: (`knowledge/behind.py`) — `module path → why`, or `file → unowned`
    behind: dict[str, str] = {}
    #: the memory this round wrote into the manifest, None when nothing is behind
    memory: Behind | None = None
    #: the number behind has stopped going down, and the operators were not told yet this episode
    tell: bool = False
    #: a round with nothing behind cleared the memory an earlier round left
    cleared: bool = False
    #: of `checked`, machine drafts nobody can check against the code, owed like broken ones
    #: (`identity.unchecked`)
    unverifiable: int = 0
    #: sources that recorded the commit they were read at and no fingerprint, given one from that
    #: commit's bytes this round (`check.fingerprint_from_its_commit`) — written into their files
    fingerprinted: int = 0
    #: concept files amended by a person's record, or a record newly to be looked at again
    corrected: int = 0

    @property
    def wrote(self) -> bool:
        """Whether the bundle on disk changed — the manifest is rewritten whenever anything was
        broken, so a round that rewrote nothing but recorded gaps still has to publish; a round
        that only removed what was replaced has to publish the removal; and one that cleared the
        memory of what was behind, the clearing; and one that fingerprinted a source from its
        commit, the fingerprint — or every other reader of the bundle could still not check it."""
        return ((self.broken > 0 or self.unverifiable > 0 or self.inventoried
                 or self.removed > 0 or self.cleared or self.fingerprinted > 0
                 or self.corrected > 0)
                and self.mode != "failed")

    def summary(self) -> str:
        if self.mode == MANIFEST_UNREADABLE:
            return f"manifest cannot be read — {self.reason}"
        if self.mode == CORRECTIONS_UNREADABLE:
            return f"nothing renewed — {self.reason}"
        return self._counts()

    def _counts(self) -> str:
        """The summary of a round that read its manifest: what it checked and what it did."""
        tail = " — inventory refreshed" if self.inventoried else ""
        gone = f", {self.removed} replaced and removed" if self.removed else ""
        if self.checked == 0:
            return "no concepts published" + tail
        if self.broken == 0 and self.unverifiable == 0:
            return f"{self.checked} concepts, all fresh{gone}{tail}"
        owed = ", ".join(f"{n} {word}" for n, word in ((self.broken, "broken"),
                                                        (self.unverifiable, "unverifiable")) if n)
        return (f"{self.checked} concepts, {owed}: {self.rewritten} re-authored, "
                f"{self.left} left as gaps{gone} ({self.mode})")


def renew_concepts(project, bundle_dir: Path, source: Path, *, commit: str,
                   generated_at: str, modules: list[str] | None = None) -> Renewal:
    """Re-author the concepts in `bundle_dir` that no longer match the checkout at `source`.

    `bundle_dir` is the published `.okf/repos/<source>/` as the refresh has it on disk — with the
    module map beside the concepts, which is why the manifest is `okf.yaml` and not `manifest.yaml`.
    `modules` is the map's modules (`Module.path`) when the caller has just built it; derived from
    `source` otherwise.
    """
    try:
        return _renew(project, Path(bundle_dir), Path(source), commit=commit,
                      generated_at=generated_at, modules=modules)
    except Exception as exc:  # noqa: BLE001 — the merge already happened; the renewal is best-effort
        log.warning("concept renewal failed for %s (%s)", getattr(project, "name", "?"),
                    str(exc)[:200])
        return Renewal(0, 0, 0, 0, "failed")


def _renew(project, bundle_dir: Path, source: Path, *, commit: str, generated_at: str,
           modules: list[str] | None = None) -> Renewal:
    existing = read_concepts(bundle_dir)
    if not existing and read_inventory(bundle_dir) is None:
        return Renewal(0, 0, 0, 0, "nothing-published")
    # THE MANIFEST BEFORE ANY WRITE: one that exists and cannot be read holds the answered
    # questions, and a fresh one written over it would lose them — so the round writes nothing,
    # not even the inventory, and says which file and why.
    try:
        previous = load_manifest(bundle_dir)
    except ManifestUnreadable as exc:
        log.warning("BEEVERFORGE_OKF_MANIFEST_UNREADABLE %s", exc)
        return Renewal(len(existing), 0, 0, 0, MANIFEST_UNREADABLE, reason=str(exc))
    # NOR IS ANYTHING WRITTEN WITHOUT WHAT PEOPLE CORRECTED: a pass not told of it would say the
    # refuted statement again, and a concept that carries a record would lose it
    try:
        corrections.standing(project, source, at=generated_at)
    except corrections.CorrectionsUnreadable as exc:
        log.warning("BEEVERFORGE_OKF_CORRECTIONS_UNREADABLE %s", exc)
        return Renewal(len(existing), 0, 0, 0, CORRECTIONS_UNREADABLE, reason=str(exc))
    # THE INVENTORY FIRST, EVERY ROUND (#48 joins the renewal path). The backfill took it once; a
    # bundle whose concepts were all fresh kept an inventory of a tree that no longer existed —
    # the coverage table divided by yesterday's files, a credential risk that was fixed still a
    # gap, a file added since read as `new-file` by the gate for ever. Re-taken and compared by
    # SHAPE (paths, kinds, fingerprints, risks), so an unchanged tree writes nothing.
    inventory, inventoried = _refresh_inventory(bundle_dir, source, commit=commit,
                                                generated_at=generated_at)
    # A SOURCE READ AT A COMMIT AND WRITTEN WITH NO FINGERPRINT gets one from that commit's bytes
    # before the check (the live refresh of 2026-12-15): unverifiable for ever, it was never
    # described again — now it is fresh, or stale and described afresh
    fingerprinted = fingerprint_from_its_commit(bundle_dir, source) if existing else 0
    if fingerprinted:
        existing = read_concepts(bundle_dir)
    report = check_concepts(bundle_dir, source) if existing else CheckReport(())
    broken = list(report.broken)
    verdicts = {c.file: c.verdict for c in report.concepts}
    mods = list(modules) if modules is not None else (
        identity.modules_of(source) if existing else [])
    # WHAT A PERSON SAID IS WRONG, OR CONFIRMED (#214, `knowledge/corrections.py`), before what
    # the round owes is settled: a `status` it changes decides what may be replaced
    said = corrections.apply(project, bundle_dir, source, existing, verdicts, mods,
                             at=generated_at)
    if said.changed:
        existing = read_concepts(bundle_dir)
    looked = [g for g in (previous.gaps if previous else []) if g.kind == corrections.LOOK_AGAIN]
    corrected = said.changed + (sorted(g.key for g in looked)
                                != sorted({g.key for g in said.gaps}))
    # ONE DESCRIPTION PER MODULE (`knowledge/identity.py`): what the bundle owes before any pass —
    # the modules a broken description asks for, and the stale twins of a module already
    # described afresh, which go now, with no agent pass
    plan = identity.settle(existing, verdicts, mods)
    unverifiable = sum(1 for c in existing if identity.unchecked(c, verdicts))
    if not broken and not plan.remove and not plan.author and not said.owed:
        cleared = previous is not None and previous.behind is not None
        if inventoried or cleared or corrected:
            manifest = _manifest_for(previous, inventory, existing, commit=commit,
                                     generated_at=generated_at,
                                     stale_gaps=list(said.gaps))
            write_okf(bundle_dir, manifest=manifest, concepts=[])
            (bundle_dir / OKF_INDEX_FILE).write_text(render_index(manifest, existing),
                                                     encoding="utf-8")
        return Renewal(len(existing), 0, 0, 0, "fresh", inventoried, cleared=cleared,
                       fingerprinted=fingerprinted, corrected=corrected)

    authored = None
    owed = list(dict.fromkeys([*plan.author, *said.owed]))
    if owed:
        # THE SAME HARNESS, BUDGET AND SURVEY THE BACKFILL USES — imported here, not copied, so
        # the refresh cannot come to a different answer than onboarding about what this machine
        # can run. THE ONE AUTHORING (#56), asked for the MODULES a broken description is owed —
        # never every module its files touch, which re-authored half the repository for one
        # description that cited a shared configuration file.
        from beeverforge.onboarding.concepts import author_for_paths

        authored = author_for_paths(project, source, owed, commit=commit,
                                    generated_at=generated_at, answered=answered_gaps(previous))
        if authored.concepts:
            plan = identity.settle(existing, verdicts, mods, rewritten=authored.concepts)
    rewritten = list(authored.concepts) if authored is not None else []
    checks = {c.file: c for c in report.concepts}
    stale_gaps = [
        Gap(kind=STALE_GAP, path=_first_broken_path(checks[k.file]),
            detail=f"'{k.title}' {_what_is_wrong(k)}{_why_kept(k, authored)}")
        for k in plan.kept
    ]
    # WHAT IS ON DISK AFTER THIS WRITE: what stays, plus what was rewritten — the coverage table
    # counts exactly that, and nothing the removal takes away.
    gone = set(plan.remove)
    now = [c for c in existing if c._file not in gone] + rewritten
    left = _behind(plan, authored, checks)
    memory, tell = remembered.remember(previous.behind if previous is not None else None, left,
                                       at=generated_at)
    manifest = _manifest_for(previous, inventory, now, commit=commit, generated_at=generated_at,
                             new_gaps=list(authored.gaps) if authored is not None else [],
                             stale_gaps=[*stale_gaps, *said.gaps], behind=memory)
    write_okf(bundle_dir, manifest=manifest, concepts=rewritten, replaced=plan.remove)
    # THE INDEX LISTS WHAT IS THERE NOW — the untouched, the rewritten and the gaps — not only what
    # this round wrote. Re-derived from the directory for the reason `_front_door` gives.
    (bundle_dir / OKF_INDEX_FILE).write_text(
        render_index(manifest, read_concepts(bundle_dir)), encoding="utf-8")
    mode = authored.mode if authored is not None else "no pass needed"
    return Renewal(len(existing), len(broken), len(rewritten), len(plan.kept), mode,
                   inventoried, removed=len(gone), behind=left, memory=memory, tell=tell,
                   unverifiable=unverifiable, fingerprinted=fingerprinted, corrected=corrected)


def _what_is_wrong(kept: identity.Kept) -> str:
    """What is wrong with a description a round keeps, after its title."""
    if kept.unverifiable:
        return ("cannot be checked against the source (no fingerprint was recorded when it was "
                "written)")
    return "no longer matches the source"


def _behind(plan: identity.Settled, authored, checks: dict[str, ConceptCheck]) -> dict[str, str]:
    """The areas this round leaves with no description that matches the code, each with why: the
    modules a kept description is still owed, and, for a machine's description no module owns,
    the file it cites. A person's description whose module is described afresh is not behind."""
    out: dict[str, str] = {}
    for kept in plan.kept:
        for module in kept.owed:
            out.setdefault(module, _why_behind(module, authored))
        if not kept.owed and kept.replaceable:
            check = checks.get(kept.file)
            out.setdefault((_first_broken_path(check) if check else "") or kept.file,
                           remembered.UNOWNED)
    return out


def _why_behind(module: str, authored) -> str:
    """Why `module`, owed a pass this round, has none that matches the code after it."""
    from beeverforge.onboarding.concepts import (
        NO_AGENT_CONFIGURED,
        NO_MODULE_OWNS,
        UNREADABLE_ANSWER,
    )

    if authored is None or not authored.ran:
        owned = authored is None or authored.mode != NO_MODULE_OWNS
        return remembered.NO_AGENT if owned else remembered.UNOWNED
    detail = (getattr(authored, "failed", {}) or {}).get(module)
    if detail is None:
        return remembered.WAITING
    if detail.startswith(UNREADABLE_ANSWER):
        return remembered.UNREADABLE
    if detail.startswith(NO_AGENT_CONFIGURED):
        return remembered.NO_AGENT
    return remembered.REFUSED


def _why_kept(kept: identity.Kept, authored) -> str:
    """Why a broken description stays this round, after the words "no longer matches the source"."""
    if not kept.replaceable:
        afresh = "" if kept.owed else "; its module is described afresh beside it"
        return (" — written or verified by a person, so it is kept for a person to update"
                + afresh)
    if not kept.owed:
        return (" and was not re-authored — no module of the map owns the files it cites, so "
                "nothing can describe it again")
    if authored is not None:
        failed = [authored.failed[m] for m in kept.owed if m in getattr(authored, "failed", {})]
        if failed:
            return f" and was not re-authored — {failed[0]}"
    return f" and was not re-authored — {_why_not_rewritten(authored)}"


def _why_not_rewritten(authored) -> str:
    """Why a broken concept this round's authoring did not re-author was left as a gap."""
    if authored is None:
        return "nothing could be asked to describe it"
    if authored.ran:
        round_ = rounds.current()
        if round_ is not None and round_.ran_out:
            return "the refresh's time ran out first, and the next round goes on from here"
        return "over budget this round"
    return f"nobody could write one — {authored.mode}"


def _shape(inventory: Inventory) -> tuple:
    """What makes two inventories the same inventory: the files, their kinds and bytes, the
    remainders and the risks — never the commit stamp or the clock."""
    return (tuple((f.path, f.kind, f.fingerprint) for f in inventory.files),
            tuple(inventory.unclassified), tuple(inventory.ignored), tuple(inventory.unreadable),
            tuple(inventory.errors), inventory.truncated,
            tuple((r.path, r.key, r.line, r.severity) for r in inventory.secret_risks))


def _refresh_inventory(bundle_dir: Path, source: Path, *, commit: str,
                       generated_at: str) -> tuple[Inventory, bool]:
    """The inventory of `source` now — written into the bundle only when its shape changed, and
    the one already there otherwise, so an unchanged tree leaves the bundle byte-identical."""
    # THE BUNDLE IS NOT THE REPOSITORY: the refresh stages it INSIDE the checkout it renews.
    fresh = take_inventory(source, commit=commit, generated_at=generated_at, exclude=bundle_dir)
    old = read_inventory(bundle_dir)
    if old is not None and _shape(old) == _shape(fresh):
        return old, False
    write_inventory(bundle_dir, fresh)
    return fresh, True


def _coverage_rows(previous: list[CoverageRow], concepts: list[Concept],
                   inventory: Inventory) -> list[CoverageRow]:
    """The coverage table re-derived from what is on disk now. The module row stays as the
    backfill wrote it (it needs the survey the backfill had); the type rows and the per-kind rows
    are recomputed, so a rewritten concept and a changed tree both move the numbers."""
    rows = [r for r in previous if r.kind == "module"]
    by_type: dict[str, int] = {}
    for concept in concepts:
        by_type[concept.type] = by_type.get(concept.type, 0) + 1
    rows += [CoverageRow(kind=kind, inventoried=count, concepts=count)
             for kind, count in sorted(by_type.items())]
    rows += coverage_by_kind(inventory, concepts)
    return rows


def _manifest_for(previous: OkfManifest | None, inventory: Inventory, concepts: list[Concept], *,
                  commit: str, generated_at: str, new_gaps: list[Gap] | None = None,
                  stale_gaps: list[Gap] | None = None,
                  behind: Behind | None = None) -> OkfManifest:
    """The manifest this round publishes: the previous one's gaps minus what is re-derived here
    (`stale`, and every inventory gap — a risk that was fixed leaves rather than accumulating
    beside its successor), plus this round's; the coverage table from the tree and the concepts
    as they are now. `previous` is the manifest the round loaded, or `None` when there was none.

    AN ANSWERED QUESTION IS KEPT, AND KEPT FIRST. It is the record of what a person decided,
    and `merge_gaps` lets it shadow its own re-derivation — the same caveat the author raises
    again lands on the answered one's key and is dropped, so the answer holds across rounds.

    `behind` is the memory of what the refreshes left behind as this round leaves it; None, the
    default, clears it (`knowledge/behind.py`)."""
    manifest = previous or OkfManifest(bundle_kind="source-repo", scope_limit=SCOPE_LIMIT)
    kept = [g for g in manifest.gaps if g.kind not in (STALE_GAP, corrections.LOOK_AGAIN)
            and g.kind not in INVENTORY_GAP_KINDS]
    gaps = merge_gaps(kept, list(new_gaps or []) + list(stale_gaps or [])
                      + inventory_gaps(inventory))
    return manifest.model_copy(update={
        "source_commit": commit, "generated_at": generated_at, "gaps": gaps, "behind": behind,
        "coverage": _coverage_rows(manifest.coverage, concepts, inventory)})


def _first_broken_path(concept: ConceptCheck) -> str:
    return next((s.path for s in concept.sources if s.verdict != FRESH), "")
