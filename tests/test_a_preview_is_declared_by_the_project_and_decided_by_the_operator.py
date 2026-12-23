# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations


def _shape(tmp_path, protected_hits, files: dict[str, str]):
    from types import SimpleNamespace

    from beeverforge.adapters.sandbox.base import Workspace
    from beeverforge.orchestrator.machine import JobRunner

    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8")
    holder = SimpleNamespace(_protected=tuple(protected_hits),
                             _SHAPE_NAMES=JobRunner._SHAPE_NAMES)
    ws = Workspace(path=tmp_path, host_path=tmp_path, branch="b", base_branch="main")
    return JobRunner._preview_shape(holder, ws)
