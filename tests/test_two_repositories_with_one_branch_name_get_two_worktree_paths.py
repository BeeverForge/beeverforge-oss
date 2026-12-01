"""#79: the box's path is keyed by the repository it serves as well as the branch, so two
repositories sharing one worktree root, each with a card on the same branch name, each get a
working tree, and neither is refused because the other's stands.

Before this the path was `root / <branch>`: the second repository's card was refused as
`path_taken` while the first's tree stood. Every path derived from a branch goes through
`worktree.tree_path`; a tree an earlier version left at `root / <branch>` is neither deleted nor
adopted (it is the very thing `path_taken` refuses at the old path, and the new path is free),
except the one tree this repository's own list has the card's branch out in there: a job in
flight across the upgrade, worked where it is.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from beeverforge.adapters.sandbox import worktree as worktree_box
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from tests import the_git_bed
from tests.the_git_bed import a_card_repository

BRANCH = the_git_bed.CARD_BRANCH
git_bed = the_git_bed.git_bed


def test_two_repositories_on_one_root_each_get_a_tree(tmp_path, git_bed):
    root = tmp_path / "boxes"
    one = a_card_repository(git_bed, tmp_path / "one" / "app")
    two = a_card_repository(git_bed, tmp_path / "two" / "app")
    first = WorktreeSandbox(root=root).prepare(repo_path=one, base_branch="main", branch=BRANCH)
    second = WorktreeSandbox(root=root).prepare(repo_path=two, base_branch="main", branch=BRANCH)
    assert first.path != second.path
    assert first.path.is_dir() and second.path.is_dir()


def test_one_repository_reaches_the_same_path_twice(tmp_path, git_bed):
    root = tmp_path / "boxes"
    repo = a_card_repository(git_bed, tmp_path / "app")
    box = WorktreeSandbox(root=root)
    first = box.prepare(repo_path=repo, base_branch="main", branch=BRANCH)
    again = box.prepare(repo_path=repo, base_branch="main", branch=BRANCH)
    assert first.path == again.path
    assert first.path == worktree_box.tree_path(root, repo, BRANCH)


def test_prepare_tip_and_the_mark_use_the_one_helper(tmp_path, git_bed):
    root = tmp_path / "boxes"
    repo = a_card_repository(git_bed, tmp_path / "app")
    tip = WorktreeSandbox(root=root).prepare_tip(
        repo_path=repo, base_branch="main", branch=BRANCH, remote_url=str(repo))
    wt = worktree_box.tree_path(root, repo, BRANCH)
    assert tip.path == wt
    assert worktree_box._add_mark(wt).parent == wt.parent


def test_a_tree_at_the_old_path_is_left_and_not_adopted(tmp_path, git_bed):
    root = tmp_path / "boxes"
    repo = a_card_repository(git_bed, tmp_path / "app")
    old = root / BRANCH.replace("/", "-")
    old.mkdir(parents=True)
    (old / "notes.txt").write_text("left by an earlier version\n")
    ws = WorktreeSandbox(root=root).prepare(repo_path=repo, base_branch="main", branch=BRANCH)
    assert ws.path != old
    assert (old / "notes.txt").read_text() == "left by an earlier version\n"
    assert not (old / ".git").exists()


def test_the_key_names_the_repository_and_is_one_path_component(tmp_path):
    a, b = Path(tmp_path / "x" / "app"), Path(tmp_path / "y" / "app")
    ta, tb = worktree_box.tree_path(tmp_path, a, "beeverforge/28"), \
        worktree_box.tree_path(tmp_path, b, "beeverforge/28")
    assert ta != tb
    assert ta.parent.parent == tmp_path and ta.name == "beeverforge-28"
    assert ta.parent.name.startswith("app-")


def _an_earlier_versions_tree(repo: Path, root: Path) -> Path:
    """What an earlier version left for a job in flight across the upgrade: the card's branch out
    in a worktree of `repo` at the old path, `root / <branch>`."""
    old = root / BRANCH.replace("/", "-")
    old.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(repo), "worktree", "add", "-q", str(old), BRANCH],
                   capture_output=True, check=True)
    return old


def test_a_job_in_flight_across_the_upgrade_is_worked_where_its_tree_is(tmp_path, git_bed):
    """Its tree holds the card's branch at the old path; at the new one the card would be refused
    as held elsewhere until a person removed it (its own review of #79)."""
    root = tmp_path / "boxes"
    repo = a_card_repository(git_bed, tmp_path / "app")
    old = _an_earlier_versions_tree(repo, root)

    ws = WorktreeSandbox(root=root).prepare(repo_path=repo, base_branch="main", branch=BRANCH)

    assert ws.path.resolve() == old.resolve()


def test_another_repositorys_tree_at_the_old_path_is_not_worked(tmp_path, git_bed):
    """The old path is worked only when THIS repository's list has the branch out there."""
    root = tmp_path / "boxes"
    one = a_card_repository(git_bed, tmp_path / "one" / "app")
    two = a_card_repository(git_bed, tmp_path / "two" / "app")
    old = _an_earlier_versions_tree(one, root)

    ws = WorktreeSandbox(root=root).prepare(repo_path=two, base_branch="main", branch=BRANCH)

    assert ws.path == worktree_box.tree_path(root, two, BRANCH)
    assert (old / ".git").is_file()
