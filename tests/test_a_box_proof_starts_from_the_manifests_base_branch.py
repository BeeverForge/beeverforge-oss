"""A box proof starts from the base branch the manifest names, read from the forge the way a job
reads it, whether or not that is the repository's default branch."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

from beeverforge import box_prove
from beeverforge.adapters.sandbox import registry as sandboxes
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox


def _git(where: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@t", *args],
        check=True, capture_output=True, text=True)
    return done.stdout.strip()


def _a_repository(root: Path) -> Path:
    """A repository whose default branch is main and which also has a branch `test` ahead of it."""
    repo = root / "forge"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "f.txt").write_text("main\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "main")
    _git(repo, "checkout", "-qb", "test")
    (repo / "f.txt").write_text("test\n")
    _git(repo, "commit", "-qam", "test")
    _git(repo, "checkout", "-q", "main")
    return repo


def _the_cache_of(forge: Path, root: Path) -> Path:
    """What `resolve_repo_path` leaves: a clone of the default branch alone."""
    cache = root / "cache"
    subprocess.run(["git", "clone", "-q", "--single-branch", "-b", "main", str(forge), str(cache)],
                   check=True, capture_output=True)
    return cache


def _prove(monkeypatch, tmp_path, *, registered_as: str, cache: Path, base: str, forge_url: str):
    import beeverforge.adapters.forge.registry as forges
    import beeverforge.factory as factory

    monkeypatch.setattr(box_prove, "PROOF_DIR", tmp_path / "proofs")
    monkeypatch.setattr(sandboxes, "installed_box_traits",
                        lambda _kind: SimpleNamespace(honours_image=False))
    monkeypatch.setattr(sandboxes, "build_sandbox",
                        lambda *_a, **_kw: WorktreeSandbox(root=tmp_path / "boxes"))
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: cache)
    monkeypatch.setattr(forges, "build_forge",
                        lambda *_a, **_kw: SimpleNamespace(push_remote=lambda: forge_url))
    project = SimpleNamespace(name="myapp", box=None, repo_path=registered_as)
    manifest = SimpleNamespace(base_branch=base, setup=[], validation={})
    with box_prove.box_probes(project, "img", manifest=manifest, key="myapp",
                              sandbox="worktree"):
        pass


def _started_from(monkeypatch, tmp_path, **kw):
    started = {}
    real = WorktreeSandbox.prepare

    def watching(self, **args):
        try:
            ws = real(self, **args)
        except Exception as exc:  # noqa: BLE001 — the refusal is what the test reads
            started["error"] = str(exc)
            raise
        started["head"] = _git(ws.path, "rev-parse", "HEAD")
        return ws

    monkeypatch.setattr(WorktreeSandbox, "prepare", watching)
    _prove(monkeypatch, tmp_path, **kw)
    return started


def test_a_url_project_whose_manifest_names_another_branch_starts_from_its_tip(
        monkeypatch, tmp_path):
    forge = _a_repository(tmp_path)
    started = _started_from(
        monkeypatch, tmp_path, registered_as="https://forge.example/o/n.git",
        cache=_the_cache_of(forge, tmp_path), base="test", forge_url=forge.as_uri())
    assert started.get("error") is None, started
    assert started["head"] == _git(forge, "rev-parse", "test")


def test_a_base_the_forge_does_not_have_is_refused_by_name(monkeypatch, tmp_path):
    forge = _a_repository(tmp_path)
    started = _started_from(
        monkeypatch, tmp_path, registered_as="https://forge.example/o/n.git",
        cache=_the_cache_of(forge, tmp_path), base="nowhere", forge_url=forge.as_uri())
    assert "nowhere" in started["error"] and "has no branch" in started["error"]


def test_a_local_path_proof_still_reads_the_base_from_the_local_repository(
        monkeypatch, tmp_path):
    forge = _a_repository(tmp_path)
    started = _started_from(
        monkeypatch, tmp_path, registered_as=str(forge), cache=forge, base="test",
        forge_url="file:///must/not/be/asked")
    assert started.get("error") is None, started
    assert started["head"] == _git(forge, "rev-parse", "test")


def test_a_proof_of_another_checkout_asks_no_forge():
    project = SimpleNamespace(repo_path="https://forge.example/o/n.git")
    assert box_prove._the_forge_to_read_the_base_from(project, Path("/elsewhere")) is None
