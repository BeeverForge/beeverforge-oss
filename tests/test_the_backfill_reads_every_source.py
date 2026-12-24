# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.contracts.project import ProductConfig, Project, ProviderRef


def _bare(tmp_path: Path, name: str, *, seed: dict[str, str] | None = None) -> Path:
    bare = tmp_path / f"{name}.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(bare)], check=True,
                   capture_output=True)
    if seed:
        work = tmp_path / f"seed-{name}"
        work.mkdir()
        for rel, body in seed.items():
            target = work / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(body)
        for args in (["init", "-b", "main"], ["add", "-A"],
                     ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-m", "seed"],
                     ["remote", "add", "origin", str(bare)], ["push", "-u", "origin", "main"]):
            subprocess.run(["git", *args], cwd=work, check=True, capture_output=True)
    return bare


class _Forge:
    def pr_for_head(self, head, *, repo=""):
        return ""

    def list_branches(self, repo="", *, prefix=""):
        return []

    def open_pr(self, *, head, base, title, body, repo=""):
        return f"https://github.com/{repo}/pull/2"

    def push_remote(self):
        return None


def _project() -> Project:
    return Project(name="dsk", repo_path="https://github.com/acme/api.git",
                   tracker=ProviderRef(kind="github", repo="acme/api"),
                   forge=ProviderRef(kind="github", repo="acme/api"),
                   product=ProductConfig(docs_repo="acme/dsk-context"), language="pt-BR")


API = {"pkg/app.py": "def main():\n    return 1\n",
       "pkg/billing/rules.py": "def charge():\n    return 1\n"}


WEB = {"src/pages/home.ts": "export const home = () => 1;\n",
       "src/pages/cart.ts": "export const cart = () => 2;\n"}


@pytest.fixture
def wired(tmp_path, monkeypatch):
    """Two source repositories, a context repository born empty, no harness credential."""
    origins: dict[str, Path] = {
        "acme/api": _bare(tmp_path, "api", seed=API),
        "acme/web": _bare(tmp_path, "web", seed=WEB),
        "acme/dsk-context": _bare(tmp_path, "ctx"),
    }
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                        lambda *a, **kw: _Forge())
    monkeypatch.setattr("beeverforge.adapters.forge.registry.clone_url_for",
                        lambda view, repo, token=None: str(origins.get(repo, tmp_path / "gone")))
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return origins
