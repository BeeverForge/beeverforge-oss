"""The documentation a turn reads is copied from a checkout the repository cache swaps by renaming
it away: the copy waits for the swap to end, and never finds nothing there (#1336)."""

from __future__ import annotations

import os
import threading

import pytest

from beeverforge.product.workspace import compose, turn_view
from beeverforge.runtime.repo_cache import RepoCache, served_lock


@pytest.mark.parametrize("make", [
    lambda docs, into: compose(docs_checkout=docs, sources={}, root=into).docs,
    lambda docs, into: turn_view(into, docs=docs)], ids=["the shared view", "a turn's own"])
def test_a_copy_that_meets_a_swap_waits_for_it(tmp_path, make):
    served = tmp_path / "acme--docs"
    served.mkdir()
    (served / "REQ.md").write_text("the page shows the balance")
    (tmp_path / ".locks").mkdir()
    (tmp_path / ".locks" / "acme--docs.lock").touch()
    made: list = []
    failed: list = []

    def turn():
        try:
            made.append(make(served, tmp_path / "views"))
        except Exception as exc:  # noqa: BLE001 — what the turn met, for the assertion below
            failed.append(exc)

    lock = served_lock(served)
    lock.acquire(timeout=5)
    try:
        os.rename(served, tmp_path / "away")
        reader = threading.Thread(target=turn)
        reader.start()
        reader.join(0.5)
        assert reader.is_alive(), (made, failed)
        os.rename(tmp_path / "away", served)
    finally:
        lock.release()
    reader.join(30)

    assert not failed
    assert (made[0] / "REQ.md").read_text() == "the page shows the balance"


def test_the_served_path_is_back_before_older_trees_are_deleted(tmp_path, monkeypatch):
    served, master = tmp_path / "k", tmp_path / "master"
    for tree in (served, master):
        tree.mkdir()
        (tree / "a.md").write_text(tree.name)
    seen: list[str] = []
    monkeypatch.setattr(RepoCache, "_bound_displaced", staticmethod(
        lambda project, trash: seen.append((served / "a.md").read_text())))

    RepoCache(tmp_path)._publish("k", served, master)

    assert seen == ["master"]
