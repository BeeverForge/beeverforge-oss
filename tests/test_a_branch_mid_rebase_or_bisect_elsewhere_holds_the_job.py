"""#54 — a card's branch mid-rebase or mid-bisect in another worktree holds the job, naming the
path and the remedy, and that worktree's state is never touched.

During a rebase or a bisect git lists the worktree as `detached`, with no `branch` line, so the
porcelain check of #623 passed and `worktree add` failed with git's own sentence. Proven against
REAL repositories: a rebase stopped on a conflict, and a bisect started on the card's branch.
"""

from __future__ import annotations

import shlex
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox.base import BranchHeldElsewhere
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from tests import the_git_bed
from tests.the_git_bed import a_card_repository

BRANCH = the_git_bed.CARD_BRANCH
#: The worker's repository bed (`tests/the_git_bed.py`), this module's fixture.
git_bed = the_git_bed.git_bed


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", "-C", str(cwd), "-c", "user.name=t", "-c", "user.email=t@t",
                        "-c", "commit.gpgSign=false", *args],
                       capture_output=True, text=True, timeout=60)
    if check:
        assert p.returncode == 0, f"git {' '.join(args)}: {p.stderr}"
    return p.stdout.strip()


def _commit(repo: Path, name: str, text: str, message: str) -> None:
    (repo / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)


@pytest.fixture(params=["review", "review tree"], ids=["plain-path", "path-with-a-space"])
def stage(tmp_path, request, git_bed):
    """A repository whose `main` and card branch both changed `work.py`, with the card's branch
    out in a second worktree."""
    repo = a_card_repository(git_bed, tmp_path / "myapp")
    _git(repo, "switch", "-q", BRANCH)
    _commit(repo, "work.py", "WORK = 2\n", "second")
    _git(repo, "switch", "-q", "main")
    _commit(repo, "work.py", "WORK = 9\n", "main moved")
    other = tmp_path / request.param
    _git(repo, "worktree", "add", "-q", str(other), BRANCH)
    return repo, other, WorktreeSandbox(root=tmp_path / "boxes")


def _git_dir(other: Path) -> Path:
    return Path(_git(other, "rev-parse", "--absolute-git-dir"))


def _prepare(box: WorktreeSandbox, repo: Path):
    return box.prepare(repo_path=repo, base_branch="main", branch=BRANCH)


def _rebase(other: Path) -> None:
    _git(other, "rebase", "main", check=False)
    assert (_git_dir(other) / "rebase-merge").is_dir()


def _bisect(other: Path) -> None:
    _git(other, "bisect", "start")
    _git(other, "bisect", "bad")
    _git(other, "bisect", "good", "HEAD~2")
    assert (_git_dir(other) / "BISECT_START").is_file()


def test_a_rebase_stopped_in_another_worktree_holds_the_job_with_the_rebase_remedy(stage):
    repo, other, box = stage
    _rebase(other)
    with pytest.raises(BranchHeldElsewhere) as caught:
        _prepare(box, repo)
    said = str(caught.value)
    where = shlex.quote(str(other.resolve()))
    assert str(other.resolve()) in said, said
    assert "rebase" in said, said
    assert f"git -C {where} rebase --continue" in said, said
    assert f"git -C {where} rebase --abort" in said, said
    assert "already used by worktree" not in said
    assert caught.value.path == str(other.resolve())
    assert caught.value.branch == BRANCH


def test_an_apply_rebase_stopped_in_another_worktree_holds_the_job_too(stage):
    """`git rebase --apply` keeps its state under `rebase-apply/`, not `rebase-merge/`: a rebase
    stopped that way holds the job with the same remedy."""
    repo, other, box = stage
    _git(other, "rebase", "--apply", "main", check=False)
    assert (_git_dir(other) / "rebase-apply").is_dir()
    assert not (_git_dir(other) / "rebase-merge").exists()

    with pytest.raises(BranchHeldElsewhere) as held:
        _prepare(box, repo)

    said = str(held.value)
    where = shlex.quote(str(other.resolve()))
    assert f"git -C {where} rebase --abort" in said, said
    assert held.value.path == str(other.resolve())


def test_a_bisect_on_the_branch_in_another_worktree_holds_the_job_with_bisect_reset(stage):
    repo, other, box = stage
    _bisect(other)
    with pytest.raises(BranchHeldElsewhere) as caught:
        _prepare(box, repo)
    said = str(caught.value)
    where = shlex.quote(str(other.resolve()))
    assert str(other.resolve()) in said, said
    assert f"git -C {where} bisect reset" in said, said
    assert "already used by worktree" not in said
    assert caught.value.path == str(other.resolve())


def test_a_rebase_of_another_branch_does_not_hold_this_job(stage, tmp_path):
    """Only the card's branch is held: a rebase of a different branch leaves this job free."""
    repo, other, box = stage
    _git(other, "switch", "-q", "--detach")
    _git(repo, "branch", "elsewhere", BRANCH)
    third = tmp_path / "third"
    _git(repo, "worktree", "add", "-q", str(third), "elsewhere")
    _git(third, "rebase", "main", check=False)
    assert (_git_dir(third) / "rebase-merge").is_dir()
    assert _prepare(box, repo).path.is_dir()


def test_the_other_worktrees_rebase_state_is_untouched_after_the_hold(stage):
    repo, other, box = stage
    _rebase(other)
    gd = _git_dir(other)
    before = sorted(p.name for p in (gd / "rebase-merge").iterdir())
    head = (gd / "rebase-merge" / "head-name").read_text()
    with pytest.raises(BranchHeldElsewhere):
        _prepare(box, repo)
    assert sorted(p.name for p in (gd / "rebase-merge").iterdir()) == before
    assert (gd / "rebase-merge" / "head-name").read_text() == head


def test_the_other_worktrees_bisect_state_is_untouched_after_the_hold(stage):
    repo, other, box = stage
    _bisect(other)
    gd = _git_dir(other)
    before = sorted(p.name for p in gd.glob("BISECT_*"))
    assert before
    with pytest.raises(BranchHeldElsewhere):
        _prepare(box, repo)
    assert sorted(p.name for p in gd.glob("BISECT_*")) == before


def test_a_branch_held_in_the_ordinary_way_says_what_it_said_before(stage):
    repo, other, box = stage
    with pytest.raises(BranchHeldElsewhere) as caught:
        _prepare(box, repo)
    said = str(caught.value)
    assert "is checked out in another working tree" in said, said
    assert "rebase" not in said and "bisect" not in said, said


def test_following_the_sentence_once_lets_the_job_start(stage):
    """Ending the rebase puts the branch back as that tree's HEAD (review of #784), so the sentence
    also gives the step that frees it; done in order, the next prepare starts the job."""
    repo, other, box = stage
    _rebase(other)
    with pytest.raises(BranchHeldElsewhere) as held:
        _prepare(box, repo)
    said = str(held.value)
    where = shlex.quote(str(other.resolve()))
    assert f"git -C {where} rebase --abort" in said, said
    assert f"git -C {where} switch -c <a branch of yours>" in said, said

    _git(other, "rebase", "--abort")
    _git(other, "switch", "-c", "someone-keeps-this")

    workspace = _prepare(box, repo)

    assert workspace is not None
    assert _git(other, "branch", "--show-current") == "someone-keeps-this"


def test_a_rebase_in_the_repositorys_own_checkout_holds_the_job_naming_it(stage):
    """The main working tree keeps its rebase state in the common git directory, not under
    `worktrees/`: a rebase of the card's branch there holds the job too, naming the repository."""
    repo, other, box = stage
    _git(repo, "worktree", "remove", str(other))
    _git(repo, "switch", "-q", BRANCH)
    _git(repo, "rebase", "main", check=False)
    assert (Path(_git(repo, "rev-parse", "--absolute-git-dir")) / "rebase-merge").is_dir()

    with pytest.raises(BranchHeldElsewhere) as held:
        _prepare(box, repo)

    said = str(held.value)
    assert f"in your repository at {repo.resolve()}" in said, said
    assert held.value.main is True
