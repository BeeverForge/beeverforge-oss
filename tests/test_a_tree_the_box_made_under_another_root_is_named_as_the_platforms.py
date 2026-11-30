"""A tree the worktree box made under another root is named as the platform's when it holds a
card's branch (#631).

The box told its own leftover from a person's tree by path alone, so a tree it added under an
older root, a root a deployment changed, or an old layout path read as a person's. It already
marks every worktree it adds (`beeverforge-job` in the worktree's admin directory): the held-branch
sentence now asks whether the holding tree's admin directory carries that marker.

THE RULE THIS FILE HOLDS:
  1. a marked tree under another root gets the platform's-own sentence; a tree added by hand gets
     the sentence it always had;
  2. a marker that cannot be read is never taken as the platform's;
  3. neither tree is removed or changed: only the sentence differs.

Git is real (temporary repositories); there is no sleeping.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters import gitworktrees
from beeverforge.adapters.sandbox.base import BranchHeldElsewhere
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox

BRANCH = "beeverforge/631"
PLATFORMS = "a tree the platform made for an earlier job"


def _git(cwd: Path, *args: str) -> str:
    p = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, f"git {' '.join(args)}: {p.stderr}"
    return p.stdout.strip()


@pytest.fixture
def repo(tmp_path) -> Path:
    where = tmp_path / "myapp"
    subprocess.run(["git", "init", "-q", "-b", "main", str(where)], capture_output=True, check=True)
    (where / "README.md").write_text("# app\n")
    _git(where, "add", "-A")
    _git(where, "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgSign=false",
         "commit", "-q", "-m", "base")
    _git(where, "branch", BRANCH)
    return where


def _resume(box: WorktreeSandbox, repo: Path):
    return box.prepare(repo_path=repo, base_branch="main", branch=BRANCH,
                       checkout_existing=True, remote_url=str(repo))


def _held_by_the_box_under(repo: Path, root: Path) -> Path:
    """The branch is out in a tree the box added, and marked, under `root`."""
    return _resume(WorktreeSandbox(root=root), repo).path


def _held_by_hand(repo: Path, where: Path) -> Path:
    _git(repo, "worktree", "add", "-q", str(where), BRANCH)
    return where


def _refused(repo: Path, root: Path) -> BranchHeldElsewhere:
    with pytest.raises(BranchHeldElsewhere) as caught:
        _resume(WorktreeSandbox(root=root), repo)
    return caught.value


def _state(repo: Path, tree: Path) -> tuple:
    admin = Path(_git(tree, "rev-parse", "--absolute-git-dir"))
    return (_git(repo, "worktree", "list", "--porcelain"), sorted(p.name for p in admin.iterdir()),
            (tree / "notes.txt").read_text())


def test_a_marked_tree_under_another_root_is_the_platforms_and_a_hand_made_one_is_not(
        tmp_path, repo):
    """Criterion 1: both trees hold the branch in turn; the sentences differ."""
    marked = _held_by_the_box_under(repo, tmp_path / "old-root")
    said = _refused(repo, tmp_path / "new-root")
    assert PLATFORMS in str(said), str(said)
    assert said.path == str(marked.resolve())

    _git(repo, "worktree", "remove", "--force", str(marked))
    by_hand = _held_by_hand(repo, tmp_path / "review")
    theirs = str(_refused(repo, tmp_path / "new-root"))
    assert PLATFORMS not in theirs, theirs
    assert str(by_hand.resolve()) in theirs


def test_an_unreadable_admin_directory_is_not_taken_as_the_platforms(tmp_path, repo, monkeypatch):
    """Criterion 2: the box cannot list the admin directory, so it does not know the marker."""
    marked = _held_by_the_box_under(repo, tmp_path / "old-root")
    admin = Path(_git(marked, "rev-parse", "--absolute-git-dir"))
    real = os.scandir

    def scandir(path):
        if Path(path) == admin:
            raise PermissionError(13, "cannot list", str(path))
        return real(path)

    monkeypatch.setattr(gitworktrees.os, "scandir", scandir)
    said = str(_refused(repo, tmp_path / "new-root"))
    assert PLATFORMS not in said, said
    assert str(marked.resolve()) in said


@pytest.mark.parametrize("by", ["the box", "a person"])
def test_neither_tree_is_removed_or_changed(tmp_path, repo, by):
    """Criterion 3: only the sentence changes."""
    tree = (_held_by_the_box_under(repo, tmp_path / "old-root") if by == "the box"
            else _held_by_hand(repo, tmp_path / "review"))
    (tree / "notes.txt").write_text("not committed\n")
    before = _state(repo, tree)
    _refused(repo, tmp_path / "new-root")
    assert tree.is_dir()
    assert _state(repo, tree) == before
