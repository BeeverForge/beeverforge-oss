"""What a source repository declares that sizes a card: its ADRs and its gates (#486).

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

BOUNDED (ADR-0056): at most `ADRS_PER_REPOSITORY` ADRs per repository, and the count left out is
said; a gate's command is clipped.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from beeverforge import namespace
from beeverforge.knowledge.system import adrs as adr_index
from beeverforge.knowledge.system.text import clip, load_yaml

#: The most ADRs one repository puts in the prompt; the rest are counted, never silently dropped.
ADRS_PER_REPOSITORY = 80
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
class SourceRules:
    repo: str
    adrs: tuple[AdrEntry, ...] = ()
    adrs_unread: str = ""
    gates: tuple[GateEntry, ...] = ()
    gates_unread: str = ""
    no_manifest: bool = False
    adrs_left_out: int = 0


def _why(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {clip(str(exc), 160)}"


def unread(repo: str, why: str) -> SourceRules:
    """A source nothing could be read from, and why — both halves carry the reason."""
    return SourceRules(repo=repo, adrs_unread=why, gates_unread=why)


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


def _read_adrs(checkout: Path) -> tuple[list[AdrEntry], str]:
    """Every ADR the checkout holds, sorted by number then path, and why some could not be read."""
    try:
        paths = _adr_files(checkout)
    except Exception as exc:  # any failure of the walk is the same "could not read"
        return [], _why(exc)
    entries, failed = [], 0
    for rel in paths:
        try:
            decl = adr_index.read_adr((checkout / rel).read_text(encoding="utf-8"), rel)
        except (OSError, UnicodeDecodeError):
            failed += 1
            continue
        entries.append(AdrEntry(decl.number, decl.title, decl.status, rel))
    entries.sort(key=lambda a: (int(a.number) if a.number.isdigit() else 0, a.path))
    return entries, (f"{failed} ADR file(s) could not be read and are left out" if failed else "")


def _gate(name: str, value, component: str = "") -> GateEntry:
    command = value.command if hasattr(value, "command") else str(value)
    return GateEntry(name=name, command=clip(command, _COMMAND_CHARS), component=component)


def _read_gates(checkout: Path) -> tuple[list[GateEntry], str, bool]:
    """The gates the manifest declares — repository-wide first, then each component's — and why
    they could not be read, and whether there is no project.yaml at all."""
    from beeverforge.contracts.manifest import Manifest

    try:
        path = namespace.resolve(checkout, namespace.MANIFEST)
        if not path.exists():
            return [], "", True
        manifest = Manifest.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
    except Exception as exc:  # not YAML, refused, unreadable: one "could not read"
        return [], _why(exc), False
    gates = [_gate(n, v) for n, v in manifest.validation.items()]
    for component, spec in manifest.components.items():
        gates.extend(_gate(n, v, component) for n, v in spec.validation.items())
    return gates, "", False


def read_rules(repo: str, checkout: Path | str | None, why_missing: str) -> SourceRules:
    """What `repo` declares at `checkout`; `why_missing` when not checked out. Never raises."""
    if not checkout:
        return unread(repo, why_missing or "the source was not checked out for this breakdown")
    root = Path(checkout)
    adrs, adrs_unread = _read_adrs(root)
    gates, gates_unread, no_manifest = _read_gates(root)
    return SourceRules(repo=repo, adrs=tuple(adrs[:ADRS_PER_REPOSITORY]), adrs_unread=adrs_unread,
                       gates=tuple(gates), gates_unread=gates_unread, no_manifest=no_manifest,
                       adrs_left_out=max(0, len(adrs) - ADRS_PER_REPOSITORY))


def _adr_lines(rules: SourceRules) -> list[str]:
    lines = [f"- ADR {a.number} - {a.title or '(untitled)'} ({a.status or 'no status'}) - {a.path}"
             for a in rules.adrs]
    if rules.adrs_left_out:
        lines.append(f"- {rules.adrs_left_out} more ADR(s) left out of this prompt")
    if rules.adrs_unread:
        lines.append(f"- the ADRs of {rules.repo} could not be read: {rules.adrs_unread}; size "
                     f"without them")
    elif not rules.adrs:
        lines.append(f"- {rules.repo} declares no ADRs")
    return lines


def _gate_lines(rules: SourceRules) -> list[str]:
    if rules.gates_unread:
        return [f"- the declared gates of {rules.repo} could not be read: {rules.gates_unread}; "
                f"size without them"]
    if rules.no_manifest:
        return [f"- {rules.repo} declares no {namespace.MANIFEST}, so no gate is declared"]
    return [f"- gate `{g.name}`" + (f" (component {g.component})" if g.component else "")
            + f": {g.command}" for g in rules.gates] or [f"- {rules.repo} declares no gate"]


def rules_section(rules: list[SourceRules]) -> str:
    """The prompt section: per repository, its ADRs and the gates every card of it must pass."""
    out = [HEADING]
    for one in rules:
        out += [f"\n### {one.repo}", "ADRs:", *_adr_lines(one), "Declared gates:",
                *_gate_lines(one)]
    return "\n".join(out)


__all__ = ["ADRS_PER_REPOSITORY", "AdrEntry", "GateEntry", "HEADING", "SourceRules", "read_rules",
           "rules_section", "unread"]
