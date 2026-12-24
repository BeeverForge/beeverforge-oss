"""Jobs that overlap on one repository cannot keep its cached checkout at an old commit (#93).

A running job's worktree holds the served checkout it stands on (#747). Each hold ends; with two
jobs at once there was always one, and every new job was handed the commit the first one had. A key
has a second served place now, used while the first is held.

The measurement on many jobs is `tools/measure_how_long_a_key_is_held.py`, and its smallest case is
the first test here: the real cache, the real worktree box and a real bare origin.
"""

from __future__ import annotations

import logging
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox, _cache_key_held
from beeverforge.runtime import repo_cache
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.test_a_worktree_the_box_adds_while_a_sync_stages_keeps_its_git import (
    _git,
    _git_dir,
    _head,
    first_commit,  # noqa: F401 — a fixture
    origin,  # noqa: F401 — a fixture
)

git_bed = the_git_bed.git_bed


@pytest.fixture
def lane(tmp_path, origin):  # noqa: F811
    """`start(n)` hands job `n` the checkout a sync answers and stands it there; `end(n)` ends it
    and merges, so the base moves."""
    class Lane:
        cache = RepoCache(root=tmp_path / "cache")
        box = WorktreeSandbox(root=tmp_path / "jobs")
        jobs: dict[int, object] = {}

        def sync(self) -> Path:
            return self.cache.sync("p", origin.url, "main")

        def start(self, n: int) -> Path:
            served = self.sync()
            self.jobs[n] = self.box.prepare(repo_path=served, base_branch="main",
                                            branch=f"beeverforge/{n}", remote_url=origin.url)
            return served

        def end(self, n: int) -> str:
            self.box.cleanup(workspace=self.jobs.pop(n))
            return origin.advance(f"x = {n + 100}\n")

    return Lane()


def test_with_two_jobs_always_running_every_new_one_gets_the_base_as_it_is(lane, origin):  # noqa: F811
    lane.start(0)
    tip = origin.tip()
    handed = []
    for n in range(1, 8):
        served = lane.start(n)
        handed.append(served)
        assert _head(served) == tip, f"job {n} was handed an old commit"
        assert all(_git_dir(job.path)[0] == 0 for job in lane.jobs.values())
        tip = lane.end(n - 1)

    assert set(handed) == set(repo_cache.served_places(lane.cache.root, "p"))


def _deep(origin, n: int) -> None:  # noqa: F811
    (origin.work / "pkg").mkdir(exist_ok=True)
    (origin.work / "pkg" / "deep.py").write_text(f"n = {n}\n")
    _git("add", "-A", cwd=origin.work)
    _git("commit", "-qm", f"deep {n}", cwd=origin.work)
    _git("push", "-q", "origin", "main", cwd=origin.work)


def test_with_a_job_on_each_place_the_newer_is_handed_out_and_the_other_drains(lane, origin):  # noqa: F811
    """Only a file inside a directory changes, so the top directory's own time says nothing."""
    _deep(origin, 0)
    first = lane.start(1)
    _deep(origin, 1)
    second = lane.start(2)
    newest = _head(second)
    _deep(origin, 2)

    assert first != second
    assert lane.start(3) == second and _head(second) == newest
    assert lane.cache.held, "a tree behind the base was answered and nothing says so"

    tip = lane.end(1)
    assert lane.start(4) == first and _head(first) == tip
    assert not lane.cache.held


def test_a_key_nobody_overlaps_on_keeps_one_place(lane):
    for n in range(3):
        served = lane.start(n)
        tip = lane.end(n)
        assert served == lane.cache.root / "p"
    assert _head(lane.sync()) == tip
    assert not (lane.cache.root / repo_cache._BESIDE_DIRNAME).exists()


def test_a_job_on_the_second_place_holds_it_and_takes_the_keys_lock(
        lane, origin, caplog):  # noqa: F811
    lane.start(1)
    origin.advance()
    second = lane.start(2)
    lock = repo_cache._key_lock(lane.cache.root, "p")
    with _cache_key_held(second):
        assert lock.held_here(), "the box wrote in the second place without the key's lock"

    origin.advance("x = 3\n")
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="beeverforge.repo_cache"):
        lane.sync()
    said = [r.getMessage() for r in caplog.records if "BEEVERFORGE_CACHE_HELD" in r.getMessage()]
    assert len(said) == 2 and str(second) in said[1], said
    assert _git_dir(lane.jobs[2].path)[0] == 0


def test_the_box_takes_the_keys_lock_when_every_host_shares_it(lane, monkeypatch, tmp_path):
    """The `shared` kind keeps its lease elsewhere, so the cache itself leaves the file that says
    the checkout is served."""
    monkeypatch.setenv("BEEVERFORGE_LOCK", "shared")
    monkeypatch.setenv("BEEVERFORGE_LOCK_STORE", str(tmp_path / "every-host"))
    served = lane.sync()

    with _cache_key_held(served):
        assert repo_cache._key_lock(lane.cache.root, "p").held_here()


def test_a_checkout_at_either_place_is_known_for_its_projects(lane, monkeypatch):
    from beeverforge.orchestrator import explain

    project = SimpleNamespace(name="p", repo_path="https://forge.example/o/r.git")
    monkeypatch.setenv("BEEVERFORGE_REPO_CACHE", str(lane.cache.root))
    monkeypatch.setattr("beeverforge.registry.ProjectRegistry.list", lambda _self: [project])

    for place in repo_cache.served_places(lane.cache.root, "p"):
        assert explain._registered_at(place) is project
