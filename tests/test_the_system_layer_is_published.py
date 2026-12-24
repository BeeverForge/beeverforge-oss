# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "evaluation" / "quayside"


SOURCES = ("quayside-billing", "quayside-freight", "quayside-orders", "quayside-platform")


_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t"}


def _git(cwd: Path, *args: str) -> str:
    import os

    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True, env={**os.environ, **_ENV, "HOME": str(cwd)}).stdout


#: Weight — what the sparse cone leaves out when a directory holds nothing else. A PNG's first
#: bytes, so nothing about it reads as text.
_PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


#: Pictures planted in the fixture's repositories: directories of nothing but pictures (left out),
#: a picture beside a declaration, and pictures under a directory that holds one (both kept: cone
#: mode takes a directory with a file of code in it whole, and errs towards disk).
WEIGHT = {"quayside-billing": {"design/invoice-flow.png": _PNG,
                               "docs/adr/diagrams/states.png": _PNG},
          "quayside-orders": {"api/sequence.png": _PNG},
          "quayside-platform": {"assets/fonts/quay.woff2": _PNG}}


def _remote(src: Path, work: Path, remote: Path, extra: dict[str, str] | None = None,
            weight: dict[str, bytes] | None = None) -> Path:
    """A bare remote at `remote` holding `src` (plus `extra` files and `weight`), on `main`, one
    commit, serving partial clones."""
    shutil.copytree(src, work)
    for rel, text in (extra or {}).items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_text(text)
    for rel, data in (weight or {}).items():
        (work / rel).parent.mkdir(parents=True, exist_ok=True)
        (work / rel).write_bytes(data)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    _git(work, "add", "-A")
    _git(work, "commit", "-qm", "seed")
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(remote)], check=True)
    _git(remote, "config", "uploadpack.allowFilter", "true")
    _git(remote, "config", "uploadpack.allowAnySHA1InWant", "true")
    return remote


@pytest.fixture
def product(tmp_path, monkeypatch):
    """The quayside product on one machine: five bare remotes, a registry entry, a cache."""
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    remotes = {name: _remote(FIXTURE / "sources" / name, tmp_path / "work" / name,
                             tmp_path / "remotes" / f"{name}.git", weight=WEIGHT.get(name))
               for name in SOURCES}
    remotes["quayside-context"] = _remote(
        FIXTURE / "context", tmp_path / "work" / "quayside-context",
        tmp_path / "remotes" / "quayside-context.git",
        extra={"docs/survey.md": "# Survey\n",
               ".okf/repos/quayside-orders/index.md": "# Knowledge bundle\n"})
    # over `file://`, where a filter is honoured: a local path is cloned whole whatever is asked
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda project, repo="", *, token=None:
                        remotes[repo].as_uri() if repo in remotes else repo)
    local = {"kind": "local", "repo": "quayside-orders", "options": {}}
    project = Project(name="quayside", repo_path=str(tmp_path / "work" / "quayside-orders"),
                      tracker=ProviderRef(**local), forge=ProviderRef(**local),
                      ci=ProviderRef(kind="none", repo="quayside-orders", options={}),
                      product=ProductConfig(docs_repo="quayside-context"))
    return project, remotes, tmp_path / "cache", tmp_path


def _published(remote: Path, into: Path) -> Path:
    shutil.rmtree(into, ignore_errors=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(into)], check=True)
    return into


def _commits(remote: Path) -> list[str]:
    return _git(remote, "log", "--format=%s", "main").splitlines()
