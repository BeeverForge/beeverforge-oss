# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from beeverforge.knowledge.bundle import compute_checksums
from beeverforge.knowledge.contracts import Concept, ConceptSource, OkfManifest
from beeverforge.knowledge.okf import write_okf
from beeverforge.onboarding import onboard

_PROJECT = SimpleNamespace(name="podbeam", language=None)


_OLD = "2026-01-01T00:00:00+00:00"


_NOW = "2026-03-01T00:00:00+00:00"


def _repo(tmp_path: Path) -> Path:
    """Two modules, `billing` and `shipping`, two lines each so a citation of line 2 anchors."""
    src = tmp_path / "src"
    for module, body in (("billing", "def charge():\n    return 1\n"),
                         ("shipping", "def ship():\n    return 1\n")):
        (src / module).mkdir(parents=True)
        (src / module / "__init__.py").write_text(f'"""{module}."""\n', encoding="utf-8")
        (src / module / "rules.py").write_text(body, encoding="utf-8")
    return src


def _fps(repo: Path) -> dict[str, str]:
    return {c.file: c.sha256 for c in compute_checksums(repo)}


def _machine(title: str, *paths: str, fps: dict[str, str], module: str = "",
             at: str = _OLD, kind: str = "service", status: str = "draft",
             by: str = "machine:backfill") -> Concept:
    return Concept(type=kind, title=title, status=status, generated_by=by, generated_at=at,
                   module=module, what_it_does=f"{title}, as it was read.",
                   sources=[ConceptSource(path=p, fingerprint=fps.get(p, ""), commit="c1")
                            for p in paths])


def _bundle(tmp_path: Path, concepts: list[Concept]) -> Path:
    bundle = tmp_path / "bundle"
    write_okf(bundle, manifest=OkfManifest(source_commit="c1", generated_at=_OLD),
              concepts=concepts)
    return bundle


def _harness(monkeypatch, answers, budget: int = 5) -> list[str]:
    """The backfill's seams, faked where the renewal imports them; `answers` maps a module path to
    the JSON the agent returns for it (None: the agent's answer cannot be read)."""
    asked: list[str] = []

    def ask(prompt: str) -> str:
        asked.append(prompt)
        module = prompt.split("`", 2)[1]
        answer = answers.get(module)
        return json.dumps(answer) if answer is not None else "I would rather not."

    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (ask, "fake-harness"))
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: budget)
    return asked


def _no_harness(monkeypatch) -> None:
    monkeypatch.setattr(onboard, "semantic_pass_for",
                        lambda project, source: (None, "no harness on this machine"))
    monkeypatch.setattr(onboard, "_concept_budget", lambda project, source: 5)
