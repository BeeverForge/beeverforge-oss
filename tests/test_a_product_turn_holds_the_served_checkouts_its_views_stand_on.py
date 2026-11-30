"""A product turn holds the served checkouts its views stand on, for the turn and no longer (#92).

WHY. The product workspace adds `--detach` worktrees to the repository cache's served checkouts
and did not mark them, so a sync of a source key during a turn swapped the served tree under them
and git inside the view failed (`fatal: not a git repository`) until the next turn rebuilt it. The
view persists across turns (`_already_at` reuses it), so a mark left in place would hold that
source's refresh for up to `JOB_MARKER_MAX_AGE`: the mark is written when the turn starts using a
view and removed when the turn ends, well or by an exception.

The cache is the real `RepoCache` over a local origin and the views are the real `compose`; no
sleep, no network.
"""

from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters import gitworktrees
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.product import engine
from beeverforge.product.module import ProductModule
from beeverforge.product.sources import Checkout
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed

#: The worker's repository bed (`tests/the_git_bed.py`)
git_bed = the_git_bed.git_bed

MARKER = "beeverforge-job"


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout


def _project():
    return Project(name="books", repo_path="/t",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo="a/docs", channel_id="C0", agent_name="Nina"))


class Origin:
    """The bed's hosted forge: a bare `forge.git` and `myapp`, a clone of it on `main`."""

    def __init__(self, tmp: Path, bed) -> None:
        door = the_git_bed.a_hosted_door(bed, tmp / "door")
        self.work = door / "myapp"
        self.bare = door / "forge.git"
        self.url = str(self.bare)

    def advance(self, text: str) -> None:
        (self.work / "work.py").write_text(text)
        _git("add", "-A", cwd=self.work)
        _git("commit", "-qm", "advance", cwd=self.work)
        _git("push", "-q", "origin", "main", cwd=self.work)


class World:
    def __init__(self, tmp: Path, monkeypatch, bed) -> None:
        self.origin = Origin(tmp, bed)
        self.cache = RepoCache(root=tmp / "cache" / "repos")
        self.served = self.cache.sync("a-b", self.origin.url, "main")
        assert self.served is not None
        docs = tmp / "cache" / "docs"  # the view root is built beside it
        docs.mkdir(parents=True)
        (docs / "0001-x.md").write_text("---\naudience: client\n---\n# REQ-0001\n")
        (docs / ".beeverforge").mkdir()
        (docs / ".beeverforge" / "product.yaml").write_text("product: books\nsources: [a/b]\n")
        monkeypatch.setattr(ProductModule, "context", lambda self_: SimpleNamespace(docs_path=docs))
        monkeypatch.setattr(ProductModule, "_source_checkout",
                            lambda self_, repo, spelling="", own=False: Checkout(path=self.served))
        monkeypatch.setattr(ProductModule, "_source_repo", lambda self_: "a/b")

    def turn(self) -> ProductModule:
        module = ProductModule(_project())
        module._workspace()
        return module

    def view_of(self, module: ProductModule) -> Path:
        return Path(module._combined) / module.mounted()["code"]

    def sync(self) -> Path | None:
        return self.cache.sync("a-b", self.origin.url, "main")

    def served_head(self) -> str:
        return _git("rev-parse", "HEAD", cwd=self.served).strip()

    def the_view_worktree(self) -> Path:
        return self.served.parent.parent / "books-view" / "src" / "b"


@pytest.fixture
def world(tmp_path, monkeypatch, git_bed) -> World:
    return World(tmp_path, monkeypatch, git_bed)


def _marker(worktree: Path) -> Path:
    admin = _git("rev-parse", "--absolute-git-dir", cwd=worktree).strip()
    return Path(admin) / MARKER


def test_a_sync_during_a_turn_leaves_the_served_tree_and_git_works_in_the_view(world):
    turn = world.turn()
    before = world.served_head()
    wt = world.the_view_worktree()
    world.origin.advance("x = 2\n")

    assert world.sync() == world.served
    assert world.served_head() == before, "the sync swapped the tree the turn stands on"
    _git("rev-parse", "HEAD", cwd=wt)         # raises when the view lost its git directory
    engine.release(turn)


def test_when_the_turn_ends_the_mark_is_gone_and_the_next_sync_swaps_the_tree(world):
    turn = world.turn()
    wt = world.the_view_worktree()
    marker = _marker(wt)
    assert marker.is_file()

    engine.release(turn)

    assert not marker.exists()
    before = world.served_head()
    world.origin.advance("x = 2\n")
    world.sync()
    assert world.served_head() != before, "the hold outlived the turn"


def test_a_turn_that_ends_by_an_exception_lets_go_too(world):
    turn = world.turn()
    marker = _marker(world.the_view_worktree())
    assert marker.is_file()

    with pytest.raises(RuntimeError):
        try:
            raise RuntimeError("the turn failed")
        finally:
            engine.release(turn)

    assert not marker.exists()


def test_a_view_reused_on_a_later_turn_is_marked_again(world):
    first = world.turn()
    wt = world.the_view_worktree()
    engine.release(first)
    assert not _marker(wt).exists()

    second = world.turn()                      # `_already_at`: nothing is checked out again

    assert _marker(wt).is_file()
    engine.release(second)
    assert not _marker(wt).exists()


def test_a_mark_that_cannot_be_written_is_said_and_the_turn_goes_on(world, monkeypatch, caplog):
    def refused(worktree):
        raise OSError("disk full")

    monkeypatch.setattr(gitworktrees, "mark_as_job", refused)
    with caplog.at_level(logging.WARNING, logger="beeverforge.product"):
        turn = world.turn()

    assert (world.view_of(turn) / "README.md").is_file()
    assert "disk full" in caplog.text
    engine.release(turn)


def test_removing_a_mark_that_is_already_gone_is_not_an_error(tmp_path, world):
    wt = world.the_view_worktree()
    turn = world.turn()
    gitworktrees.unmark_as_job(wt)
    gitworktrees.unmark_as_job(wt)             # already gone
    engine.release(turn)
    gitworktrees.unmark_as_job(tmp_path / "no-such-worktree")   # not a worktree at all
