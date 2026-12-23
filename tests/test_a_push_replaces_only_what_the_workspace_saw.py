# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.container import (
    ContainerSandbox,
    _lease_of,
    _materialize_workspace,
)
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

#: the real-git harness — a bare origin and a repo with one commit — borrowed rather than rebuilt
repo = spine.repo


BRANCH = "beeverforge/7"


def _git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, f"git {' '.join(args)}: {p.stderr}"
    return p.stdout.strip()


def _commit(where: Path, name: str, *, amend: bool = False) -> str:
    (where / f"{name}.txt").write_text(f"{name}\n")
    _git(where, "add", "-A")
    _git(where, "-c", "user.email=bot@example.invalid", "-c", "user.name=bot", "commit", "-qm",
         name, *(["--amend"] if amend else []))
    return _git(where, "rev-parse", "HEAD")


@pytest.fixture
def remote(repo, tmp_path) -> Path:
    """A bare remote with `main`, and the worker's repository (`tmp_path / "repo"`) pushing to it:
    the walking skeleton's pair, borrowed rather than rebuilt."""
    return tmp_path / "origin.git"


def _worktree(tmp_path: Path, remote: Path, *, resuming: bool = False):
    box = WorktreeSandbox(root=tmp_path / "wt")
    ws = box.prepare(repo_path=tmp_path / "repo", base_branch="main", branch=BRANCH,
                     checkout_existing=resuming, remote_url=str(remote))
    return box, ws


@pytest.fixture(autouse=True)
def frozen(monkeypatch):
    """The container box's `docker pause` and `docker unpause` around its push, without a daemon:
    answered here, every other host command run for real. Counts each, so a test can see the
    box was frozen around what it read."""
    from beeverforge.adapters.sandbox import container

    real, said = container._host, []

    def host(cmd, timeout=120, env=None):
        if cmd[:1] == ["docker"] and cmd[1:2] in (["pause"], ["unpause"]):
            said.append(cmd[1])
            return 0, ""
        return real(cmd, timeout=timeout, env=env)

    monkeypatch.setattr(container, "_host", host)
    return said


def _container(tmp_path: Path, remote: Path, *, resuming: bool = False):
    """The container box's workspace without a running container: its clone, as `prepare` makes
    it, and a container name for the push to freeze (`frozen` answers for docker)."""
    clone = tmp_path / "box-clone"
    _materialize_workspace(repo_path=tmp_path / "repo", host_clone=clone, base_branch="main",
                           branch=BRANCH, checkout_existing=resuming, remote_url=str(remote))
    box = ContainerSandbox(image="img")
    box._host_clone, box._repo_path = clone, tmp_path / "repo"
    box._container = "beeverforge-box-7"
    ws = Workspace(path=Path("/workspace"), host_path=clone, branch=BRANCH, base_branch="main",
                   lease=_lease_of(clone, BRANCH, resuming))
    return box, ws, clone
