"""`product init` asks a person to add `docs_repo` only to a source whose manifest does not name the
context repository (#244): one that names another, or cannot be read, is said as that."""

from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge.actions import catalog
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import onboard

DOCS = "acme/context"


def _source(root: Path, name: str, manifest: str) -> Path:
    repo = root / name
    (repo / ".beeverforge").mkdir(parents=True)
    (repo / ".beeverforge" / "project.yaml").write_text(manifest, encoding="utf-8")
    for args in (["init", "-q", "-b", "main"], ["add", "."],
                 ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "x"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    return repo


def test_only_a_source_that_does_not_name_the_context_is_asked_to(tmp_path, monkeypatch):
    repos = {
        "acme/own": _source(tmp_path, "own", f"docs_repo: {DOCS}\n"),
        "acme/named": _source(tmp_path, "named", "docs_repo: context\n"),
        "acme/silent": _source(tmp_path, "silent", "version: 1\n"),
        "acme/elsewhere": _source(tmp_path, "elsewhere", "docs_repo: acme/other-docs\n"),
    }
    project = Project(name="acme", repo_path=str(repos["acme/own"]),
                      forge=ProviderRef(kind="github", repo="acme/own", options={}),
                      product=ProductConfig(docs_repo=DOCS))
    monkeypatch.setattr(onboard, "context_clone_url",
                        lambda _project, repo: str(repos.get(repo, tmp_path / "gone")))
    sources = [*repos, "acme/gone"]
    into = tmp_path / "work"
    into.mkdir()

    claims = catalog._what_the_sources_claim(project, sources, into)
    todo = onboard.plan(project, into, sources=sources, claims=claims).todo

    assert claims == {"acme/own": DOCS, "acme/named": "context", "acme/silent": "",
                      "acme/elsewhere": "acme/other-docs", "acme/gone": None}
    said = {line.partition(":")[0]: line for line in todo}
    assert set(said) == {"acme/silent", "acme/elsewhere", "acme/gone"}
    assert "add `docs_repo:" in said["acme/silent"]
    assert "`acme/other-docs`" in said["acme/elsewhere"]
    assert "add `docs_repo:" not in said["acme/elsewhere"] + said["acme/gone"]
