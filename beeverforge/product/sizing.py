"""The gates each source repository declares, which a card's criteria are judged against (#486).

Each source's `.beeverforge/project.yaml` is read through the `Manifest` model, the one a job
runs, from the checkout on disk. The project's own source is read by `loader.load_manifest` — its
`manifest_path`, its validation context — so this and the job hold one verdict on one file.

`read_gates` does not raise: a source that is not checked out, or a manifest that is not YAML or
that `Manifest` refuses, comes back with why its gates could not be read.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from beeverforge import namespace
from beeverforge.knowledge.system.text import clip, load_yaml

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


def read_gates(checkout: Path | str | None, why_missing: str = "", *, project=None) -> SourceGates:
    """What the source checked out at `checkout` declares; `why_missing` when it is not checked
    out. `project` is the registry's row when this is that project's own source."""
    from beeverforge.contracts.manifest import Manifest

    if not checkout:
        return SourceGates(unread=why_missing or "the source was not checked out")
    root = Path(checkout)
    rel = str(getattr(project, "manifest_path", "") or namespace.MANIFEST)
    try:
        path = namespace.resolve(root, rel, project=getattr(project, "name", "") or "")
        if not path.exists():
            return SourceGates(no_manifest=True)
        if project is not None:
            from beeverforge import loader

            manifest = loader.load_manifest(project, repo_root=root)
        else:
            manifest = Manifest.model_validate(load_yaml(path.read_text(encoding="utf-8")) or {})
        return SourceGates(gates=_declared(manifest))
    except Exception as exc:  # not YAML, refused, unreadable: one "could not read"
        return SourceGates(unread=_why(exc))


__all__ = ["SourceGates", "read_gates"]
