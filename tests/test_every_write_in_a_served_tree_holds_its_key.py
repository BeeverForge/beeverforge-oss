"""Nothing is written in a served cache tree while a sync may swap it (#454).

#91 put the worktree box's add and mark under the cache key's lock. A hosted resume fetched its
branch into the served tree before that, so a sync that swapped the tree in between took the branch
away and the add failed on `invalid reference`. The product's views were added with no lock, and
marked after it, so the same swap took their git directory.

The interleave is #91's: a patched `copytree` runs the real call on another thread at the point in
`_publish` where the snapshot is staged, and goes on once that thread asks for the key.
"""

from __future__ import annotations

import threading
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import worktree
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.product.workspace import compose, hold_views
from beeverforge.runtime import repo_cache
from beeverforge.runtime.repo_cache import RepoCache
from tests import the_git_bed
from tests.test_a_worktree_the_box_adds_while_a_sync_stages_keeps_its_git import (
    HANG,
    REVIEWED,
    _git_dir,
    _head,
    _Interleave,
    first_commit,  # noqa: F401 — a fixture
    origin,  # noqa: F401 — a fixture
)

git_bed = the_git_bed.git_bed

#: git's words that write in the repository they are run in
WRITES = {("branch", "-D"), ("worktree", "add"), ("worktree", "remove"), ("update-ref",)}


@pytest.fixture
def cache(tmp_path):
    return RepoCache(root=tmp_path / "cache")


def _resume(tmp_path, served, url):
    return WorktreeSandbox(root=tmp_path / "jobs").prepare(
        repo_path=served, base_branch="main", branch=REVIEWED, checkout_existing=True,
        remote_url=url)


def _view(tmp_path, served, hold=None):
    docs = tmp_path / "docs"
    docs.mkdir(exist_ok=True)
    return compose(docs_checkout=docs, sources={"o/app": served}, root=tmp_path / "view",
                   hold=hold)


def test_a_resume_raced_by_a_sync_starts_from_its_branch(
        tmp_path, origin, cache, monkeypatch):  # noqa: F811
    served = cache.sync("p", origin.url, "main")
    pushed = origin.push_branch(REVIEWED)
    tip = origin.advance()
    interleave = _Interleave(monkeypatch, cache, lambda: _resume(tmp_path, served, origin.url))

    assert cache.sync("p", origin.url, "main") == served
    ws = interleave.done()

    assert _head(ws.path) == pushed and ws.lease == pushed
    assert _head(served) == tip, "the resume did not wait for the publish it raced"


def test_prepare_holds_the_key_at_every_write_it_makes(
        tmp_path, origin, cache, monkeypatch):  # noqa: F811
    """A rerun of a resume: the old tree removed, the old branch deleted, the fetched tip recorded,
    the new tree added."""
    served = cache.sync("p", origin.url, "main")
    origin.push_branch(REVIEWED)
    _resume(tmp_path, served, origin.url)
    lock = repo_cache._key_lock(cache.root, "p")
    wrote: dict[tuple[str, ...], bool] = {}
    real_run, real_fetch = worktree._run, worktree.bring_a_branch_in

    def run(argv, **how):
        for words in WRITES:
            if any(tuple(argv[i:i + len(words)]) == words for i in range(len(argv))):
                wrote[words] = wrote.get(words, True) and lock.held_here()
        return real_run(argv, **how)

    def fetch(branch, **how):
        if branch == REVIEWED:      # the base is read after the mark, which holds the tree itself
            wrote[("fetch", branch)] = lock.held_here()
        return real_fetch(branch, **how)

    monkeypatch.setattr(worktree, "_run", run)
    monkeypatch.setattr(worktree, "bring_a_branch_in", fetch)
    _resume(tmp_path, served, origin.url)

    assert set(wrote) >= WRITES | {("fetch", REVIEWED)}, wrote
    assert [words for words, held in wrote.items() if not held] == []


def test_a_product_view_raced_by_a_sync_keeps_its_git(
        tmp_path, origin, cache, monkeypatch):  # noqa: F811
    served = cache.sync("p", origin.url, "main")
    tip = origin.advance()
    interleave = _Interleave(monkeypatch, cache, lambda: _view(tmp_path, served))

    assert cache.sync("p", origin.url, "main") == served
    view = interleave.done().sources["o/app"]

    rc, said = _git_dir(view)
    assert rc == 0, f"the view lost its git directory to the swap: {said.strip()}"
    assert _head(view) == tip == _head(served)


def test_a_product_view_is_held_before_the_key_is_let_go(
        tmp_path, origin, cache):  # noqa: F811
    """New or reused: a sync that waited for the key meets the mark, and keeps the tree."""
    served = cache.sync("p", origin.url, "main")
    before = _head(served)
    lock = repo_cache._key_lock(cache.root, "p")
    held: list[bool] = []

    def hold(view: Path) -> None:
        held.append(lock.held_here() and hold_views([view], holder="turn") == [view])

    _view(tmp_path, served, hold)
    _view(tmp_path, served, hold)
    assert held == [True, True]

    origin.advance()
    cache.sync("p", origin.url, "main")
    assert _head(served) == before


def test_a_key_that_is_never_let_go_costs_that_source_alone_and_leaves_nothing(
        tmp_path, origin, cache, monkeypatch):  # noqa: F811
    served = cache.sync("p", origin.url, "main")
    other = cache.sync("q", origin.url, "main")
    (tmp_path / "docs").mkdir()
    holding, letgo = threading.Event(), threading.Event()

    def a_sync() -> None:
        with repo_cache._key_lock(cache.root, "p").held(timeout=0):
            holding.set()
            letgo.wait(HANG)

    holder = threading.Thread(target=a_sync, daemon=True)
    holder.start()
    try:
        assert holding.wait(HANG)
        monkeypatch.setattr(worktree, "_CACHE_LOCK_WAIT_SECONDS", 0)
        ws = compose(docs_checkout=tmp_path / "docs", sources={"o/p": served, "o/q": other},
                     root=tmp_path / "view")
        with pytest.raises(RuntimeError, match="cache sync"):
            _resume(tmp_path, served, origin.url)
    finally:
        letgo.set()
        holder.join(HANG)

    assert list(ws.sources) == ["o/q"] and "being updated" in ws.missing["o/p"]
    assert not (tmp_path / "jobs").exists(), "the refused job left something behind"
