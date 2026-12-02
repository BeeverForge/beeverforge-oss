"""What only real ownership can show for `project init` run as root (#732): the manifest names
the branch a checkout of another user's is on, and what it wrote belongs to that user.

Measured before the change on v0.2.0-rc.2 (compose stack, a checkout of uid 1000 on `main`):
the read was refused for dubious ownership and `.beeverforge/` and `project.yaml` were uid 0's.
`test_project_init_writes_the_manifest_as_the_checkouts_owner.py` proves the same through
injected ownership without root; here it is made for real, on a repository chowned to a user
that is not root.

These need root, and are skipped with a reason otherwise. They start no container.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from tests import the_git_bed

pytestmark = pytest.mark.skipif(
    os.geteuid() != 0, reason="needs root: only root can give a checkout to another user")

sys.path.insert(0, "tests")
import one_machine as om  # noqa: E402 - the one-machine helpers live beside the tests

git_bed = the_git_bed.git_bed

#: A user with no entry in any passwd file: the platform must need none.
UID, GID = 4242, 4343


@pytest.fixture
def open_root():
    """A directory anybody may enter: pytest's own is the runner's alone."""
    root = Path(tempfile.mkdtemp(prefix="beeverforge-owned-"))
    root.chmod(0o755)
    yield root
    shutil.rmtree(root, ignore_errors=True)


def _git(where, *args) -> None:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, f"setup: git {' '.join(args)}: {done.stderr}"


def _give(where: Path) -> None:
    for path in (where, *where.rglob("*")):
        os.chown(path, UID, GID, follow_symlinks=False)


def _roots(where: Path) -> list[str]:
    return sorted(str(p.relative_to(where)) for p in (where, *where.rglob("*"))
                  if p.lstat().st_uid == 0)


def test_as_root_project_init_writes_the_owners_branch_and_leaves_the_manifest_to_them(
        open_root, git_bed, monkeypatch):
    home = open_root / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    om.a_deployment(home, monkeypatch=monkeypatch)
    repo = the_git_bed.a_card_repository(git_bed, open_root / "acme")
    _git(repo, "branch", "-m", "main", "master")
    repo.chmod(0o755)
    _give(repo)

    code, out = om.cli("project", "init", "acme", str(repo))

    assert code == 0, out
    manifest = repo / ".beeverforge" / "project.yaml"
    assert "base_branch: master" in manifest.read_text()
    assert manifest.parent.stat().st_uid == UID
    assert manifest.stat().st_uid == UID
    assert _roots(repo) == [], "root left its own files in the person's checkout"
