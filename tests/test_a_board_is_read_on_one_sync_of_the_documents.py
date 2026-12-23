"""A checkout is brought up once for those who wait for it together, and once for one board.

Each card of a board asked the documents' repository again, and every reader of the board queued on
the same lock: with ten of them the last waited 103 seconds.
"""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from beeverforge.runtime import repo_cache
from beeverforge.runtime.repo_cache import OneRead, RepoCache
from beeverforge.util import joined
from beeverforge.util.joined import Joined


@pytest.fixture
def cache(tmp_path, monkeypatch):
    """The real cache and its real lock; the git work itself is counted, and can be held."""
    monkeypatch.setattr(repo_cache, "_SYNCS", Joined())
    cache = RepoCache(tmp_path)
    cache.began, cache.go = [], threading.Event()
    cache.inside = threading.Event()

    def sync(self, project, clone_url, base_branch):
        cache.began.append(base_branch)
        cache.inside.set()
        assert cache.go.wait(20)
        (tmp_path / project).mkdir(exist_ok=True)
        return tmp_path / project

    monkeypatch.setattr(RepoCache, "_sync", sync)
    return cache


def test_those_who_wait_together_share_one_sync(cache, monkeypatch):
    waiting = threading.Semaphore(0)
    real = joined.time.monotonic

    def asked() -> float:
        waiting.release()
        return real()

    monkeypatch.setattr(joined, "time", SimpleNamespace(monotonic=asked))
    got = []
    ask = [threading.Thread(target=lambda: got.append(cache.sync("acme", "url", "main")))
           for _ in range(9)]
    ask[0].start()
    assert cache.inside.wait(20)
    for one in ask[1:]:
        one.start()
    for _ in range(len(ask) + 1):     # each one's question, and the beginning of the first's sync
        assert waiting.acquire(timeout=20)
    cache.go.set()
    for one in ask:
        one.join(20)

    assert len(got) == 9 and len(set(got)) == 1
    assert len(cache.began) == 2, "the one that ran, and ONE for the eight that asked meanwhile"


def test_one_that_asks_later_is_given_a_fresh_one(cache):
    cache.go.set()
    for branch in ("main", "main", "next"):
        cache.sync("acme", "url", branch)
    assert cache.began == ["main", "main", "next"]


def test_one_reading_brings_each_checkout_up_once(cache):
    cache.go.set()
    read = OneRead(cache)
    for _card in range(50):
        assert read.sync("acme-docs", "url") == read.sync("acme-docs", "url", "")
        read.sync("acme", "url", "main")
    assert cache.began == ["", "main"]


def test_a_read_that_fails_is_its_own_askers_and_the_next_reads_for_itself():
    boards = Joined()
    with pytest.raises(OSError):
        boards.read("acme", lambda: (_ for _ in ()).throw(OSError("the board did not answer")))
    assert boards.read("acme", lambda: "read") == "read"
