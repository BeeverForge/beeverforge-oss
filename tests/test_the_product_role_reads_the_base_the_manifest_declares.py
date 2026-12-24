"""A manifest that declares a base branch other than the repository's default: the product role's
source checkout and the baseline read that branch, where the jobs start from."""

# ruff: noqa: F811 — fixtures are imported by name

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge.product.module import ProductModule
from tests import the_git_bed
from tests.a_product_session import git_bed, session  # noqa: F401


def _git(at: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(at), *args], check=True, capture_output=True)


@pytest.fixture
def repository(session, tmp_path, git_bed, monkeypatch):
    """`main` (the default) says the base is `develop`; `develop` holds other code."""
    # a cache of this test's own: the suite's is shared by every test of a worker, under this same name
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(tmp_path / "cache"))
    origin = the_git_bed.a_bare_origin(git_bed, _files(tmp_path / "files"), tmp_path / "code-forge")
    seed = origin.parent / "seed"
    _git(seed, "checkout", "-q", "-b", "develop")
    (seed / "app.py").write_text("WHERE = 'develop'\n")
    _git(seed, "commit", "-qam", "develop")
    _git(seed, "push", "-q", str(origin), "develop")
    real = ProductModule._clone_url
    monkeypatch.setattr(
        ProductModule, "_clone_url",
        lambda self, repo: str(origin) if repo == "acme" else real(self, repo))
    return origin


def _files(where: Path) -> Path:
    (where / ".beeverforge").mkdir(parents=True)
    (where / ".beeverforge" / "project.yaml").write_text(
        "version: 1\nsetup: []\nbase_branch: develop\n")
    (where / "app.py").write_text("WHERE = 'main'\n")
    return where


def _read(path) -> str:
    return (Path(path) / "app.py").read_text()


def test_the_source_checkout_and_the_baseline_read_the_declared_branch(session, repository):
    module = ProductModule(session.project)
    assert _read(module._source_checkout("acme", own=True).path) == "WHERE = 'develop'\n"
    _box, workspace = module._source_workspace()
    assert (_read(workspace.path), workspace.branch) == ("WHERE = 'develop'\n", "develop")


def test_the_registrys_branch_still_wins(session, repository):
    project = session.project.model_copy(update={"tracker": session.project.tracker.model_copy(
        update={"options": {"base_branch": "main"}})})
    module = ProductModule(project)
    assert _read(module._source_checkout("acme", own=True).path) == "WHERE = 'main'\n"


def test_a_declared_branch_the_forge_lacks_is_named_and_no_other_code_is_given(session,
                                                                               repository):
    _git(repository, "branch", "-D", "develop")
    module = ProductModule(session.project)
    got = module._source_checkout("acme", own=True)
    assert got.path is None and "develop" in got.why
    assert module._source_workspace() == (None, None)
