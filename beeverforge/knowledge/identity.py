"""A concept's identity is the module it describes: so a module has ONE machine-written description,
and re-describing it removes the ones it replaces.

SEEN ON A DEPLOYMENT. A source repository of about forty modules held 311 descriptions, the same
module described up to nine times under nine titles, and five to seven more every round for weeks.
The identity of a concept was `(type, title)` (`okf.concept_path`), both chosen by the model each
time: re-authoring a module almost always landed on a NEW file, the old one stayed, stale, and the
renewal counted it as a gap whose module it authored again the next round, an agent pass each time.

THE IDENTITY. `Concept.module`, recorded by the pass that wrote the description
(`onboarding/concepts.py::propose_concepts`), is the platform's word. A concept written before it
was recorded is placed by its sources, with the rule the renewal uses to choose what to author
(`owners`, the longest directory prefix): one whose sources all lie in one module describes that
module. One whose sources span several cannot be told, and is never removed on a guess. It goes
only when it no longer matches the code AND every module it spans has been described afresh since
it was written: whichever of them it described, that one has a newer description.

WHAT IS REMOVED, AND WHAT NEVER IS. Only a machine's draft (`generated_by: machine:…`, `status:
draft`). Never a person's (`human:…`, or no author at all: a file somebody wrote by hand), never one
a person verified or retired (`stable`, `deprecated`). And only one OLDER than a CURRENT description
of its module: one written this round, or one that still matches the code. So a round whose
authoring of a module failed, was refused or was not reached removes nothing of that module.
`write_okf`'s promise (one bad run never becomes data loss) holds for everything but what was
really replaced, and the removal is a list its caller hands it (`replaced=`). Git keeps the rest.

WHAT IS AUTHORED. A module whose newest description holds is not authored again: its stale older
twins go at once, with no agent pass. A broken description that stays asks for the modules it names
that have no current description newer than it, once: the pass writes a newer one, so the same
broken file never pays twice. A person's stale concept is kept for a person to update, and costs
one pass, not one every round.

A DESCRIPTION NOBODY CAN CHECK IS OWED LIKE A BROKEN ONE (`unchecked`). Measured on a real bundle:
91 machine drafts, 25 of them `unverifiable` — their sources carry no fingerprint, written before
fingerprints existed — 3 the only description of their module, 22 spanning modules each already
described afresh. Owed nothing, they stayed, and every reader was handed them marked unverified.
So such a draft asks for the module it describes, and is replaced when the new one is written
(never removed before); one that spans several goes once every module it spans has a fresh
description newer than it, with no agent pass, as a broken one does. ONCE: a description that
records its module was written by the platform's own pass, which records the fingerprints too — if
nobody can check it, its citations did not anchor and its source is the module's directory, and a
second pass would come to the same, paid for every round. It is not owed again.

Pure: no model, no network, no writes. The callers read the bundle and check it against the code;
this decides.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.knowledge.contracts import Concept

#: Who wrote a description a round may replace: a pass of the platform (`machine:backfill`, …).
MACHINE = "machine:"
#: The one status a machine's description has until a person touches it (`CONCEPT_STATUSES`).
DRAFT = "draft"
#: The checker's verdicts this module reads (`knowledge/check.py`), spelled once there.
_FRESH = "fresh"
_BROKEN = frozenset({"stale", "missing"})
_UNVERIFIABLE = "unverifiable"

_EPOCH = datetime.min.replace(tzinfo=UTC)
_THIS_ROUND = datetime.max.replace(tzinfo=UTC)


def _parts(path: str) -> tuple[str, ...]:
    return tuple(x for x in str(path).replace("\\", "/").split("/") if x and x != ".")


def owners(modules: Sequence[str], paths: Iterable[str]) -> list[str]:
    """The modules of `modules` that own `paths`: for each path the longest directory prefix, each
    module once, in the order `modules` lists them. The root (`.` or `""`) owns what nothing else
    does. THE renewal's rule (`concepts.modules_for_sources` reads it), so what is authored for a
    broken file and what a description is taken to describe can never disagree."""
    shaped = [(m, _parts(m)) for m in modules]
    found: set[str] = set()
    for path in paths:
        file_parts = _parts(path)
        best, best_len = None, -1
        for module, mod_parts in shaped:
            if file_parts[:len(mod_parts)] == mod_parts and len(mod_parts) > best_len:
                best, best_len = module, len(mod_parts)
        if best is not None:
            found.add(best)
    return [m for m in dict.fromkeys(modules) if m in found]


def modules_of(source: Path) -> list[str]:
    """Every module of the map of the tree at `source` (`Module.path`) — the whole map, never the
    survey's first two hundred: a module left out of the list would hand its files to its parent,
    and a description of it would be taken for one of the parent's."""
    from beeverforge.knowledge.generator import build_module_map

    return [m.path for m in build_module_map(Path(source)).modules]


def replaceable(concept: Concept) -> bool:
    """A machine's draft — the only description a round may remove."""
    return (concept.generated_by or "").startswith(MACHINE) and concept.status == DRAFT


def unchecked(concept: Concept, verdicts: Mapping[str, str]) -> bool:
    """A machine's draft nobody can check against the code, written before the platform recorded
    what it describes — and so before its pass recorded fingerprints: owed a pass, once."""
    return (verdicts.get(concept._file) == _UNVERIFIABLE and replaceable(concept)
            and not (concept.module or "").strip())


def _owed(concept: Concept, verdicts: Mapping[str, str]) -> bool:
    """Whether `concept` asks for the modules it describes: it no longer matches the code, or it
    is a machine's draft nobody can check against it."""
    return verdicts.get(concept._file) in _BROKEN or unchecked(concept, verdicts)


def placed(concept: Concept, modules: Sequence[str]) -> tuple[str | None, list[str]]:
    """`(the module it describes, the modules it could describe)`. The first is None when it cannot
    be told: its recorded module is no longer in the map, or its sources span several modules (or
    none). The second is what its sources' owners are then: what it may be describing."""
    by_shape = {_parts(m): m for m in modules}
    recorded = (concept.module or "").strip()
    if recorded and _parts(recorded) in by_shape:
        module = by_shape[_parts(recorded)]
        return module, [module]
    spans = owners(modules, [s.path for s in concept.sources])
    if not recorded and len(spans) == 1:
        return spans[0], spans
    return None, spans


def _when(stamp: str) -> datetime:
    """A concept's `generated_at` as a moment; an absent or unreadable one is the oldest one."""
    try:
        moment = datetime.fromisoformat(str(stamp).strip())
    except ValueError:
        return _EPOCH
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


@dataclass(frozen=True)
class Kept:
    """A broken description, or a machine's draft nobody can check, that stays this round, and
    what it is owed."""

    file: str
    title: str
    #: a machine's draft — False for a person's or a verified one, kept for a person to update
    replaceable: bool
    #: the modules a pass must describe before it can go (empty: no module of the map owns it)
    owed: tuple[str, ...]
    #: the module it describes, or "" when that cannot be told
    module: str = ""
    #: it is not broken: nobody can check it against the code (`unchecked`)
    unverifiable: bool = False


@dataclass(frozen=True)
class Settled:
    """What one round does to a bundle's descriptions."""

    #: files to remove, relative to the bundle — every one a machine's draft a newer current
    #: description of its module replaces
    remove: tuple[str, ...] = ()
    #: the modules owed a pass, in the map's order
    author: tuple[str, ...] = ()
    #: the broken descriptions, and the machine's drafts nobody can check, that stay, each with
    #: what it is owed
    kept: tuple[Kept, ...] = ()
    #: `module → the files describing it` — the measurement's view of the bundle
    by_module: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    #: machine descriptions whose module cannot be told (their sources span several, or none)
    unassigned: tuple[str, ...] = ()


def settle(concepts: Sequence[Concept], verdicts: Mapping[str, str], modules: Sequence[str], *,
           rewritten: Iterable[Concept] = ()) -> Settled:
    """What a round removes and authors, given the bundle's `concepts` (each read from its file,
    `Concept._file`), the checker's verdict per file, the map's `modules`, and what the round
    `rewritten` (each with its module recorded) — newer than everything already there."""
    where = {c._file: placed(c, modules) for c in concepts}
    current = _current(concepts, verdicts, where, modules, rewritten)
    remove: list[str] = []
    for concept in concepts:
        if replaceable(concept) and _replaced(concept, verdicts, where, current):
            remove.append(concept._file)
    gone = set(remove)
    kept: list[Kept] = []
    author: list[str] = []
    for concept in concepts:
        if concept._file in gone or not _owed(concept, verdicts):
            continue
        module, spans = where[concept._file]
        owed = tuple(m for m in ([module] if module else spans)
                     if not _newer(current, m, concept))
        kept.append(Kept(concept._file, concept.title, replaceable(concept), owed, module or "",
                         unverifiable=unchecked(concept, verdicts)))
        author += owed
    by_module: dict[str, list[str]] = {}
    unassigned: list[str] = []
    for concept in concepts:
        if concept._file in gone or not (concept.generated_by or "").startswith(MACHINE):
            continue
        module, _ = where[concept._file]
        if module is None:
            unassigned.append(concept._file)
        else:
            by_module.setdefault(module, []).append(concept._file)
    wanted = set(author)
    return Settled(remove=tuple(sorted(remove)),
                   author=tuple(m for m in dict.fromkeys(modules) if m in wanted),
                   kept=tuple(kept),
                   by_module={m: tuple(sorted(f)) for m, f in by_module.items()},
                   unassigned=tuple(sorted(unassigned)))


def _current(concepts, verdicts, where, modules, rewritten) -> dict[str, datetime]:
    """`module → the newest moment a CURRENT machine description of it was written`: one that still
    matches the code, or one this round wrote."""
    current: dict[str, datetime] = {}

    def seen(module: str | None, moment: datetime) -> None:
        if module is not None and (module not in current or moment > current[module]):
            current[module] = moment

    for concept in concepts:
        if (concept.generated_by or "").startswith(MACHINE) \
                and verdicts.get(concept._file) == _FRESH:
            seen(where[concept._file][0], _when(concept.generated_at))
    # WRITTEN THIS ROUND IS NEWER THAN ANYTHING ALREADY THERE, whatever the stamps say: a stamp
    # is the caller's text, and a clock that went back must not keep a replaced description
    by_shape = {_parts(m): m for m in modules}
    for concept in rewritten:
        seen(by_shape.get(_parts(concept.module)) if concept.module else None, _THIS_ROUND)
    return current


def written_after(concept: Concept, stamp: str) -> bool:
    """Whether a pass wrote `concept` after `stamp`, the `generated_at` of another text."""
    return ((concept.generated_by or "").startswith(MACHINE)
            and _when(concept.generated_at) > _when(stamp))


def _newer(current: Mapping[str, datetime], module: str, concept: Concept) -> bool:
    """Whether `module` has a current description written after `concept`."""
    return module in current and _when(concept.generated_at) < current[module]


def _replaced(concept: Concept, verdicts, where, current) -> bool:
    module, spans = where[concept._file]
    if module is not None:
        return _newer(current, module, concept)
    # CANNOT BE TOLD: only once it no longer holds, or nobody can check it, and every module it
    # spans is described afresh
    return (_owed(concept, verdicts) and bool(spans)
            and all(_newer(current, m, concept) for m in spans))


def replaced_by(bundle_dir: Path, source: Path, rewritten: Sequence[Concept],
                modules: Sequence[str]) -> list[str]:
    """The files of the bundle at `bundle_dir` that `rewritten` replaces — for a writer that
    authored named modules (the gate's covering, the backfill) and decides nothing else: only the
    descriptions of the modules it rewrote, checked against the tree at `source`."""
    from beeverforge.knowledge.check import check_concepts
    from beeverforge.knowledge.okf import read_concepts

    concepts = read_concepts(Path(bundle_dir))
    if not concepts or not rewritten:
        return []
    verdicts = {c.file: c.verdict for c in check_concepts(Path(bundle_dir), Path(source)).concepts}
    plan = settle(concepts, verdicts, modules, rewritten=rewritten)
    by_shape = {_parts(m): m for m in modules}
    touched = {by_shape.get(_parts(c.module)) for c in rewritten if c.module} - {None}
    where = {c._file: placed(c, modules) for c in concepts}
    return [f for f in plan.remove
            if (where[f][0] in touched) or (where[f][0] is None and touched & set(where[f][1]))]


__all__ = ["DRAFT", "MACHINE", "Kept", "Settled", "modules_of", "owners", "placed",
           "replaceable", "replaced_by", "settle", "unchecked"]
