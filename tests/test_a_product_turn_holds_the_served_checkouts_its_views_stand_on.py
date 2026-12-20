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


def _admin(worktree: Path) -> Path:
    return Path(_git("rev-parse", "--absolute-git-dir", cwd=worktree).strip())


def _marker(worktree: Path, turn: ProductModule | None = None) -> Path:
    """The turn's OWN marker on `worktree` (#92: one per turn, `<MARKER>.turn-<holder>`), or with
    no turn named, the one turn marker there is (a `Path` that does not exist when there is none)."""
    admin = _admin(worktree)
    if turn is not None:
        return admin / f"{gitworktrees.TURN_MARKER_PREFIX}{turn._hold_token()}"
    found = sorted(admin.glob(f"{gitworktrees.TURN_MARKER_PREFIX}*"))
    return found[0] if found else admin / f"{gitworktrees.TURN_MARKER_PREFIX}none"


def test_a_sync_during_a_turn_leaves_the_served_tree_and_git_works_in_the_view(world):
    turn = world.turn()
    before = world.served_head()
    wt = world.the_view_worktree()
    world.origin.advance("x = 2\n")

    other = world.sync()
    assert other != world.served, "the base that moved is served beside it (#93)"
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
    def refused(worktree, **holder):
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
    gitworktrees.unmark_as_job(wt, holder=turn._hold_token())
    gitworktrees.unmark_as_job(wt, holder=turn._hold_token())             # already gone
    engine.release(turn)
    gitworktrees.unmark_as_job(tmp_path / "no-such-worktree")   # not a worktree at all



def test_two_turns_over_the_same_views_each_hold_until_their_own_end(world):
    """THE REVIEW OF #799: two turns of one product share the views' worktrees. One marker would be
    removed by the first turn to end while the second still stands on the tree; each turn's own
    marker keeps the tree held until the LAST one ends."""
    first, second = world.turn(), world.turn()
    wt = world.the_view_worktree()
    assert _marker(wt, first).is_file() and _marker(wt, second).is_file()

    engine.release(first)
    before = world.served_head()
    world.origin.advance("x = 2\n")
    world.sync()

    assert world.served_head() == before, "one turn's end took the hold another still needed"
    _git("rev-parse", "HEAD", cwd=wt)
    engine.release(second)
    world.sync()
    assert world.served_head() != before, "the hold outlived both turns"


def test_a_turn_nobody_releases_holds_its_source_half_an_hour_not_a_day(world):
    """A caller that composes a view and never releases it (THE REVIEW OF #799): its marker ages out
    after `TURN_MARKER_MAX_AGE`, twice the longest a product turn runs, not after the job marker's
    day. Aged by its mtime, as the cache reads it."""
    import os

    turn = world.turn()
    wt = world.the_view_worktree()
    marker = _marker(wt, turn)
    old = marker.stat().st_mtime - gitworktrees.TURN_MARKER_MAX_AGE - 1
    os.utime(marker, (old, old))
    before = world.served_head()
    world.origin.advance("x = 2\n")

    world.sync()

    assert world.served_head() != before, "a forgotten turn held its source past its limit"
    assert gitworktrees.TURN_MARKER_MAX_AGE < gitworktrees.JOB_MARKER_MAX_AGE


def test_a_jobs_marker_and_a_turns_are_read_with_their_own_limits(tmp_path, world):
    """A job's marker still holds for its day when a turn's has aged out beside it — even when the
    turn's is the YOUNGER of the two: each marker is judged by its own limit, never by whichever
    happens to be newest."""
    import os

    turn = world.turn()
    wt = world.the_view_worktree()
    gitworktrees.mark_as_job(wt)
    now = _marker(wt, turn).stat().st_mtime
    job = _admin(wt) / gitworktrees.JOB_MARKER
    os.utime(job, (now - 2 * 60 * 60, now - 2 * 60 * 60))               # two hours: inside its day
    aged = now - gitworktrees.TURN_MARKER_MAX_AGE - 1                    # past a turn's half hour
    os.utime(_marker(wt, turn), (aged, aged))

    marks = gitworktrees.live_job_marks(world.served)

    assert [m.worktree for m in marks.live] == [str(wt.resolve())]
    gitworktrees.unmark_as_job(wt)
    engine.release(turn)


def test_a_holder_that_is_not_a_file_name_is_refused(world):
    turn = world.turn()
    with pytest.raises(ValueError):
        gitworktrees.mark_as_job(world.the_view_worktree(), holder="../job")
    engine.release(turn)
