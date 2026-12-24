"""The documentation a turn reads is copied from a checkout the repository cache swaps by renaming
it away: the copy is of one whole tree, never of nothing and never of two (#1336)."""

from __future__ import annotations

import os
import shutil

import pytest

from beeverforge.product import workspace
from beeverforge.product.workspace import compose, turn_view
from beeverforge.runtime.repo_cache import RepoCache

VIEWS = pytest.mark.parametrize("make", [
    lambda docs, into: compose(docs_checkout=docs, sources={}, root=into).docs,
    lambda docs, into: turn_view(into, docs=docs)], ids=["the shared view", "a turn's own"])


def _tree(at, says):
    at.mkdir()
    for name in ("REQ-1.md", "REQ-2.md"):
        (at / name).write_text(says)
    return at


def _read(view) -> dict[str, str]:
    return {f.name: f.read_text() for f in view.iterdir()}


@VIEWS
def test_a_copy_that_meets_a_swap_looks_again(tmp_path, monkeypatch, make):
    served, new = tmp_path / "acme--docs", _tree(tmp_path / "new", "new")
    monkeypatch.setattr(workspace.time, "sleep",
                        lambda _s: new.exists() and os.rename(new, served))

    assert _read(make(served, tmp_path / "views")) == {"REQ-1.md": "new", "REQ-2.md": "new"}


@VIEWS
def test_a_copy_a_swap_cuts_in_two_is_made_again(tmp_path, monkeypatch, make):
    served, new = _tree(tmp_path / "acme--docs", "old"), _tree(tmp_path / "new", "new")
    copy2 = shutil.copy2

    def swapped_after_the_first_file(src, dst, **how):
        done = copy2(src, dst, **how)
        if new.exists():
            os.rename(served, tmp_path / "away")
            os.rename(new, served)
        return done

    copytree = shutil.copytree
    monkeypatch.setattr(workspace.shutil, "copytree", lambda *a, **how: copytree(
        *a, **{"copy_function": swapped_after_the_first_file, **how}))

    assert _read(make(served, tmp_path / "views")) == {"REQ-1.md": "new", "REQ-2.md": "new"}


@VIEWS
def test_a_copy_does_not_wait_for_a_sync_that_fetches(tmp_path, monkeypatch, make):
    from beeverforge.adapters.sandbox import worktree

    def held(*_a, **_k):
        raise AssertionError("the cache key's lock was asked for")

    monkeypatch.setattr(worktree, "_cache_key_held", held)
    served = _tree(tmp_path / "acme--docs", "old")

    assert _read(make(served, tmp_path / "views")) == {"REQ-1.md": "old", "REQ-2.md": "old"}


def test_documentation_that_is_not_there_is_still_said(tmp_path):
    made = compose(docs_checkout=tmp_path / "none", sources={}, root=tmp_path / "view")
    assert "does not exist" in made.missing["documentation"]


def test_the_served_path_is_back_before_older_trees_are_deleted(tmp_path, monkeypatch):
    served, master = _tree(tmp_path / "k", "old"), _tree(tmp_path / "master", "new")
    seen: list[str] = []
    monkeypatch.setattr(RepoCache, "_bound_displaced", staticmethod(
        lambda project, trash: seen.append((served / "REQ-1.md").read_text())))

    RepoCache(tmp_path)._publish("k", served, master)

    assert seen == ["new"]
