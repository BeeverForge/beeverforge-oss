"""What each source repository declares: the gates a card's criteria are judged against (#486), and
where its written rules are, which whoever writes the cards is told.

Each source's `.beeverforge/project.yaml` is read through the `Manifest` model, the one a job
runs, from the checkout on disk. The project's own source is read by `loader.load_manifest` — its
`manifest_path`, its validation context — so this and the job hold one verdict on one file.

Neither reader raises: a source that is not checked out, or a manifest that is not YAML or that
`Manifest` refuses, comes back with why its gates could not be read, and names no written rule.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from beeverforge import namespace
from beeverforge.knowledge.system.text import clip, load_yaml

if TYPE_CHECKING:
    from beeverforge.contracts.manifest import Manifest

log = logging.getLogger(__name__)

#: A gate's command, as long as it is carried (the deployment floor's scan is a page).
_COMMAND_CHARS = 160


@dataclass(frozen=True)
class SourceGates:
    gates: tuple[str, ...] = ()     # `name: command`
    unread: str = ""                # why they could not be read, when they could not
    no_manifest: bool = False


def _why(exc: BaseException) -> str:
    return f"{type(exc).__name__}: {clip(str(exc), 160)}"


def _gate(name: str, value) -> str:
    command = value.command if hasattr(value, "command") else str(value)
    return f"{name}: {clip(command, _COMMAND_CHARS)}"


def _declared(manifest) -> tuple[str, ...]:
    """Repository-wide gates first, then each component's."""
    gates = [_gate(n, v) for n, v in manifest.validation.items()]
    for spec in manifest.components.values():
        gates.extend(_gate(n, v) for n, v in spec.validation.items())
    return tuple(gates)


def _rel(project) -> str:
    return str(getattr(project, "manifest_path", "") or namespace.MANIFEST)


def _manifest(root: Path, project) -> Manifest | None:
    """The checkout's manifest, or None when there is none. RAISES when it cannot be read."""
    from beeverforge.contracts.manifest import Manifest

    path = namespace.resolve(root, _rel(project), project=getattr(project, "name", "") or "")
    if not path.exists():
        return None
    if project is not None:
        from beeverforge import loader

        return loader.load_manifest(project, repo_root=root)
    return Manifest.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})


def read_gates(checkout: Path | str | None, why_missing: str = "", *, project=None) -> SourceGates:
    """What the source checked out at `checkout` declares; `why_missing` when it is not checked
    out. `project` is the registry's row when this is that project's own source."""
    if not checkout:
        return SourceGates(unread=why_missing or "the source was not checked out")
    try:
        manifest = _manifest(Path(checkout), project)
    except Exception as exc:  # not YAML, refused, unreadable: one "could not read"
        return SourceGates(unread=_why(exc))
    return SourceGates(no_manifest=True) if manifest is None else SourceGates(
        gates=_declared(manifest))


def written_rules(checkout: Path | str, *, project=None) -> tuple[list[str], str]:
    """The guideline files the source declares that are there, and its `docs.constraints` when it
    names a decision record: paths relative to the checkout. Nothing when it cannot be read."""
    from beeverforge.orchestrator.context import (
        _md_files,
        declared_guidelines,
        resolve_inside,
    )

    root = Path(checkout)
    try:
        manifest = _manifest(root, project)
        if manifest is None:
            return [], ""
        guidelines = []
        for _by, named in declared_guidelines(manifest):
            try:
                path, refused = resolve_inside(root, named)
            except OSError:  # one entry that cannot be resolved (a link to itself) hides no other
                continue
            if not refused and path.is_file():
                guidelines.append(Path(named).as_posix())
        glob = str(manifest.docs.constraints or "")
        records = any(p.resolve().is_relative_to(root.resolve()) for p in _md_files(root, glob))
        return list(dict.fromkeys(guidelines)), Path(glob).as_posix() if records else ""
    except Exception:  # an unreadable repository says nothing, and stops nothing
        log.warning("BEEVERFORGE_WRITTEN_RULES_UNREAD checkout=%s", root, exc_info=True)
        return [], ""


__all__ = ["SourceGates", "read_gates", "written_rules"]
