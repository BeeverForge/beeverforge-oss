"""What a source repository declares that sizes a card: its ADRs, conventions and gates (#486).

A breakdown filed one card asking, in one change, for what an ADR of the repository splits into a
separate ruleset with its own dependency and its own cross-evaluator test. The job failed the
gates, repair could not fix it, and the card parked; the tech-lead's triage then said what the
breakdown could have read before filing. So, before the breakdown drafts, the platform reads each
source repository's checkout on disk — its ADR index (`knowledge/system/adrs.py`, read only) and
the gates its `.beeverforge/project.yaml` declares (through the `Manifest` model, the one a job
runs) — and hands them to the role as facts (ADR-0019: the agent is never sent to find them).

NEVER A STOPPED BREAKDOWN. `read_rules` does not raise: a source that is not checked out, a walk
or a file that cannot be read, a project.yaml that is not YAML or that `Manifest` refuses, each
becomes a sentence saying it could not be read, and the breakdown sizes without it. A repository
that declares no project.yaml, or no ADR, says that instead — a fact, not a failure.

WHERE EACH IS READ FROM (the review of PR #836). The ADRs are the records `docs.constraints`
declares — the glob the job's executor is held to (`orchestrator/context._md_files`, ADR-0056) —
and the fixed-directory heuristic (`adrs.is_adr`) only when nothing is declared; a declared glob
that finds nothing, or a manifest that could not be read, is "could not be shown", never "declares
no ADRs". The conventions are the files `docs.guidelines` and each component's `guidelines` name,
contained in the checkout the way the job contains them. The gates of the project's own source are
read by `loader.load_manifest` — its `manifest_path`, its validation context — so the breakdown and
the job hold one verdict on one file.

BOUNDED (ADR-0056): at most `ADRS_PER_REPOSITORY` ADRs and `CONVENTIONS_PER_REPOSITORY`
conventions per repository, each convention cut at `CONVENTION_CHARS`, and what is left out is
named; a gate's command is clipped.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from beeverforge import namespace
from beeverforge.knowledge.system import adrs as adr_index
from beeverforge.knowledge.system.text import clip, load_yaml

if TYPE_CHECKING:
    from beeverforge.contracts.manifest import Manifest

#: The most ADRs one repository puts in the prompt; the rest are counted, never silently dropped.
ADRS_PER_REPOSITORY = 80
#: The most convention files one repository puts in the prompt; the rest are named by path.
CONVENTIONS_PER_REPOSITORY = 6
#: How much of one convention file the prompt carries; the rest is at its path.
CONVENTION_CHARS = 1500
#: A gate's command, as long as the prompt carries it (the deployment floor's scan is a page).
_COMMAND_CHARS = 160
#: Directories no ADR lives in, pruned so the walk stays cheap on a large checkout.
_PRUNED = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__"})
HEADING = "## What each source repository decided and must pass"


@dataclass(frozen=True)
class AdrEntry:
    number: str
    title: str
    status: str
    path: str       # repository-relative, posix


@dataclass(frozen=True)
class GateEntry:
    name: str
    command: str
    component: str = ""     # empty for a repository-wide gate


@dataclass(frozen=True)
class Convention:
    named_by: str           # `docs.guidelines` or `components.<name>.guidelines`
    path: str               # as the manifest names it
    text: str = ""          # cut at `CONVENTION_CHARS`
    cut: bool = False
    unread: str = ""        # why it is not here, when it is not


@dataclass(frozen=True)
class SourceRules:
    repo: str
    adrs: tuple[AdrEntry, ...] = ()
    adrs_unread: str = ""
    gates: tuple[GateEntry, ...] = ()
    gates_unread: str = ""
    no_manifest: bool = False
    adrs_left_out: int = 0
    adrs_from: str = ""                             # where the ADRs were looked for
    conventions: tuple[Convention, ...] = ()
    conventions_left_out: tuple[str, ...] = ()      # the paths past the bound
    manifest_rel: str = namespace.MANIFEST


def _why(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {clip(str(exc), 160)}"


def unread(repo: str, why: str) -> SourceRules:
    """A source nothing could be read from, and why — every half carries the reason."""
    return SourceRules(repo=repo, adrs_unread=why, gates_unread=why)


#: Where the ADRs are looked for when the manifest declares no `docs.constraints`.
_HEURISTIC = "no `docs.constraints` declared; looked for in the usual ADR directories"


def _adr_files(checkout: Path) -> list[str]:
    found = []
    for here, dirs, files in os.walk(checkout):
        dirs[:] = [d for d in dirs if d not in _PRUNED]
        rel_dir = Path(here).relative_to(checkout).as_posix()
        for name in files:
            rel = name if rel_dir == "." else f"{rel_dir}/{name}"
            if adr_index.is_adr(rel):
                found.append(rel)
    return found


def _declared_adr_files(checkout: Path, declared: str) -> list[str]:
    """The `.md` files `docs.constraints` names, as the job's context reads them, kept inside the
    checkout."""
    from beeverforge.orchestrator.context import _md_files

    root = checkout.resolve()
    return [p.relative_to(checkout).as_posix() for p in _md_files(checkout, declared)
            if p.resolve().is_relative_to(root)]


def _read_entries(checkout: Path, paths: list[str]) -> tuple[list[AdrEntry], int]:
    entries, failed = [], 0
    for rel in paths:
        try:
            decl = adr_index.read_adr((checkout / rel).read_text(encoding="utf-8"), rel)
        except (OSError, UnicodeDecodeError):
            failed += 1
            continue
        entries.append(AdrEntry(decl.number, decl.title, decl.status, rel))
    entries.sort(key=lambda a: (int(a.number) if a.number.isdigit() else 0, a.path))
    return entries, failed


def _read_adrs(checkout: Path, declared: str | None,
               manifest_unread: bool) -> tuple[list[AdrEntry], str, str]:
    """The ADRs, sorted by number then path; why some or all could not be shown; and where they
    were looked for — what `docs.constraints` declares, else the usual ADR directories."""
    where = f"`docs.constraints`: `{declared}`" if declared else _HEURISTIC
    try:
        paths = _declared_adr_files(checkout, declared) if declared else _adr_files(checkout)
    except Exception as exc:  # any failure of the walk is the same "could not read"
        return [], _why(exc), where
    entries, failed = _read_entries(checkout, paths)
    if failed:
        return entries, f"{failed} ADR file(s) could not be read and are left out", where
    if entries:
        return entries, "", where
    if declared:
        return [], (f"`docs.constraints` names `{declared}` and no ADR was found there, so they "
                    f"could not be shown — not that there are none"), where
    if manifest_unread:
        return [], ("none is in the usual ADR directories, and the manifest that would say where "
                    "they live could not be read"), where
    return [], "", where


def _gate(name: str, value, component: str = "") -> GateEntry:
    command = value.command if hasattr(value, "command") else str(value)
    return GateEntry(name=name, command=clip(command, _COMMAND_CHARS), component=component)


def _load(checkout: Path, project) -> tuple[Manifest | None, str, bool, str]:
    """The manifest, why it could not be read, whether there is none, and its path as named.

    The project's own source is read by `loader.load_manifest` — its `manifest_path`, validated
    with the registry's context — so a manifest the job would refuse is refused here too, and one
    it reads is read. Another source has no registry row in hand, so its file is the default path,
    validated as `Manifest` validates without a context."""
    from beeverforge.contracts.manifest import Manifest

    rel = str(getattr(project, "manifest_path", "") or namespace.MANIFEST)
    try:
        path = namespace.resolve(checkout, rel, project=getattr(project, "name", "") or "")
        if not path.exists():
            return None, "", True, rel
        if project is not None:
            from beeverforge import loader

            return loader.load_manifest(project, repo_root=checkout), "", False, rel
        data = load_yaml(path.read_text(encoding="utf-8")) or {}
        return Manifest.model_validate(data), "", False, rel
    except Exception as exc:  # not YAML, refused, unreadable: one "could not read"
        return None, _why(exc), False, rel


def _gates_of(manifest) -> list[GateEntry]:
    """The gates the manifest declares — repository-wide first, then each component's."""
    if manifest is None:
        return []
    gates = [_gate(n, v) for n, v in manifest.validation.items()]
    for component, spec in manifest.components.items():
        gates.extend(_gate(n, v, component) for n, v in spec.validation.items())
    return gates


def _convention(checkout: Path, named_by: str, rel: str) -> Convention:
    from beeverforge.orchestrator.context import _inside

    doc = _inside(checkout, rel, named_by=named_by)
    if doc is None:
        return Convention(named_by, rel, unread="it is not a file inside the repository")
    try:
        text = doc.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError) as exc:
        return Convention(named_by, rel, unread=_why(exc))
    cut = len(text) > CONVENTION_CHARS
    return Convention(named_by, rel, text=text[:CONVENTION_CHARS].rstrip(), cut=cut)


def _read_conventions(checkout: Path, manifest) -> tuple[list[Convention], list[str]]:
    """The conventions `docs.guidelines` and each component's `guidelines` name, bounded, and the
    paths past the bound."""
    if manifest is None:
        return [], []
    from beeverforge.orchestrator.context import declared_guidelines

    named = declared_guidelines(manifest)
    kept = named[:CONVENTIONS_PER_REPOSITORY]
    return ([_convention(checkout, by, rel) for by, rel in kept],
            [rel for _, rel in named[CONVENTIONS_PER_REPOSITORY:]])


def read_rules(repo: str, checkout: Path | str | None, why_missing: str, *,
               project=None) -> SourceRules:
    """What `repo` declares at `checkout`; `why_missing` when not checked out. `project` is the
    registry's row when `repo` is that project's own source. Never raises."""
    if not checkout:
        return unread(repo, why_missing or "the source was not checked out for this breakdown")
    root = Path(checkout)
    manifest, gates_unread, no_manifest, rel = _load(root, project)
    declared = manifest.docs.constraints if manifest is not None else None
    adrs, adrs_unread, adrs_from = _read_adrs(root, declared, bool(gates_unread))
    conventions, conventions_left_out = _read_conventions(root, manifest)
    return SourceRules(repo=repo, adrs=tuple(adrs[:ADRS_PER_REPOSITORY]), adrs_unread=adrs_unread,
                       gates=tuple(_gates_of(manifest)), gates_unread=gates_unread,
                       no_manifest=no_manifest,
                       adrs_left_out=max(0, len(adrs) - ADRS_PER_REPOSITORY), adrs_from=adrs_from,
                       conventions=tuple(conventions),
                       conventions_left_out=tuple(conventions_left_out), manifest_rel=rel)


def _adr_lines(rules: SourceRules) -> list[str]:
    lines = [f"- ADR {a.number} - {a.title or '(untitled)'} ({a.status or 'no status'}) - {a.path}"
             for a in rules.adrs]
    if rules.adrs_left_out:
        lines.append(f"- {rules.adrs_left_out} more ADR(s) left out of this prompt")
    if rules.adrs_unread and rules.adrs:    # some read, some not: the listed ones still hold
        lines.append(f"- {rules.adrs_unread}; size by the ADRs listed above")
    elif rules.adrs_unread:
        lines.append(f"- the ADRs of {rules.repo} could not be read: {rules.adrs_unread}; size "
                     f"without them")
    elif not rules.adrs:
        lines.append(f"- {rules.repo} declares no `docs.constraints`, and no ADR is in the usual "
                     f"ADR directories")
    return lines


def _adrs_heading(rules: SourceRules) -> str:
    return f"ADRs ({rules.adrs_from}):" if rules.adrs_from else "ADRs:"


def _convention_lines(rules: SourceRules) -> list[str]:
    if rules.gates_unread:
        return [f"- the conventions of {rules.repo} could not be read: {rules.gates_unread}; "
                f"size without them"]
    lines = []
    for c in rules.conventions:
        if c.unread:
            lines.append(f"- `{c.path}` ({c.named_by}) could not be read: {c.unread}")
            continue
        tail = f"\n  (cut at {CONVENTION_CHARS} characters; the rest is in `{c.path}`)" \
            if c.cut else ""
        lines.append(f"- `{c.path}` ({c.named_by}):\n" + "\n".join(
            f"  {line}".rstrip() for line in c.text.splitlines()) + tail)
    if rules.conventions_left_out:
        lines.append(f"- {len(rules.conventions_left_out)} more convention file(s) left out of "
                     f"this prompt: " + ", ".join(f"`{p}`" for p in rules.conventions_left_out))
    return lines or [f"- {rules.repo} declares no conventions (`docs.guidelines`)"]


def _gate_lines(rules: SourceRules) -> list[str]:
    if rules.gates_unread:
        return [f"- the declared gates of {rules.repo} could not be read: {rules.gates_unread}; "
                f"size without them"]
    if rules.no_manifest:
        return [f"- {rules.repo} declares no {rules.manifest_rel}, so no gate is declared"]
    return [f"- gate `{g.name}`" + (f" (component {g.component})" if g.component else "")
            + f": {g.command}" for g in rules.gates] or [f"- {rules.repo} declares no gate"]


def rules_section(rules: list[SourceRules]) -> str:
    """The prompt section: per repository, its ADRs, its conventions and the gates every card of
    it must pass."""
    out = [HEADING]
    for one in rules:
        out += [f"\n### {one.repo}", _adrs_heading(one), *_adr_lines(one), "Conventions:",
                *_convention_lines(one), "Declared gates:", *_gate_lines(one)]
    return "\n".join(out)


__all__ = ["ADRS_PER_REPOSITORY", "CONVENTIONS_PER_REPOSITORY", "CONVENTION_CHARS", "AdrEntry",
           "Convention", "GateEntry", "HEADING", "SourceRules", "read_rules", "rules_section",
           "unread"]
