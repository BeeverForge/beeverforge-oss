# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

from beeverforge.knowledge.bundle import compute_checksums
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import write_okf
from tests.test_knowledge_pipeline import _SUBPATH, _git

_PROJECT = SimpleNamespace(name="p", language=None)


def _seed_concepts(context: Path, work: Path, tmp_path: Path) -> None:
    """Publish one concept into the context repo, written against the client's current bytes."""
    clone = tmp_path / "ctx-clone"
    subprocess.run(["git", "clone", "-q", str(context), str(clone)], check=True)
    fps = {c.file: c.sha256 for c in compute_checksums(work)}
    concept = Concept(type="policy", title="Decision rules", status="draft",
                      generated_by="machine:backfill",
                      sources=[ConceptSource(path="core/rules.py", fingerprint=fps["core/rules.py"],
                                             commit="seed")])
    write_okf(clone / _SUBPATH, manifest=OkfManifest(source_commit="seed"), concepts=[concept])
    _git(clone, "add", "-A")
    _git(clone, "commit", "-qm", "backfill: one concept")
    _git(clone, "push", "-q", "origin", "HEAD")
    shutil.rmtree(clone)
