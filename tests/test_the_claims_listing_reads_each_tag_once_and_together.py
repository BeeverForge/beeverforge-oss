"""`GitHubForge.claims_held` on a shared board: the listing already names each claim's tag object,
so each claim costs one tag read, not a ref read and a tag read — and the tag reads run together,
up to a fixed bound, so the time of the claims line does not grow one claim after another."""

from __future__ import annotations

import contextvars
import json
import threading
import time

import pytest

from beeverforge.adapters.forge import github as github_module
from beeverforge.adapters.forge.base import ClaimFailed, Released, claim_card, release_card
from tests.test_a_card_is_claimed_once_on_every_forge import _cp
from tests.test_a_claim_is_released_on_every_forge import A, GitHubReleasing

CARDS = [str(n) for n in range(1, 21)]


def _held(n: int = len(CARDS)) -> GitHubReleasing:
    repo = GitHubReleasing()
    for card in CARDS[:n]:
        claim_card(repo.github(), card, A)
    repo.calls.clear()
    return repo


def test_a_listing_that_gave_the_tag_object_does_not_read_the_ref_again():
    repo = _held(3)

    held = repo.github().claims_held()

    assert sorted(k for k, _ in held) == ["1", "2", "3"]
    assert not [c for c in repo.calls if any("/git/ref/" in a for a in c)], repo.calls
    tags = [c for c in repo.calls if any("/git/tags/" in a for a in c)]
    assert len(tags) == 3


def test_the_tag_reads_run_concurrently_up_to_a_fixed_bound(monkeypatch: pytest.MonkeyPatch):
    repo = _held()
    forge = repo.github()
    real = repo.gh
    lock = threading.Lock()
    state = {"now": 0, "peak": 0}

    def slow(args, timeout=120, *, stdin=None):
        if not any("/git/tags/" in a for a in args):
            return real(args, timeout, stdin=stdin)
        with lock:
            state["now"] += 1
            state["peak"] = max(state["peak"], state["now"])
        time.sleep(0.05)
        try:
            return real(args, timeout, stdin=stdin)
        finally:
            with lock:
                state["now"] -= 1

    monkeypatch.setattr(forge, "_gh", slow)
    held = forge.claims_held()

    assert len(held) == len(CARDS)
    assert 1 < state["peak"] <= github_module.CLAIM_READS_AT_ONCE
    assert len(CARDS) > github_module.CLAIM_READS_AT_ONCE


def test_one_unreadable_claim_still_makes_the_listing_raise(monkeypatch: pytest.MonkeyPatch):
    repo = _held(5)
    forge = repo.github()
    real = repo.gh
    victim = repo.refs["refs/beeverforge/claims/3"]

    def one_fails(args, timeout=120, *, stdin=None):
        if any(a.endswith(f"/git/tags/{victim}") for a in args):
            return _cp(returncode=1, stderr="gh: Forbidden (HTTP 403)\n")
        return real(args, timeout, stdin=stdin)

    monkeypatch.setattr(forge, "_gh", one_fails)
    with pytest.raises(ClaimFailed):
        forge.claims_held()


def test_a_release_still_deletes_only_the_claim_it_read():
    repo = _held(1)
    read_at = repo.refs["refs/beeverforge/claims/1"]
    repo.calls.clear()

    assert release_card(repo.github(), "1", A) == Released(holder=A)

    asked = [dict(a.split("=", 1) for a in c if "=" in a) for c in repo.calls if "graphql" in c]
    assert [f["before"] for f in asked] == [read_at]


def test_a_listed_ref_that_is_not_an_annotated_tag_makes_the_listing_raise(
        monkeypatch: pytest.MonkeyPatch):
    repo = _held(3)
    forge = repo.github()
    real = repo.gh

    def one_points_at_a_commit(args, timeout=120, *, stdin=None):
        answered = real(args, timeout, stdin=stdin)
        if not any("/git/matching-refs/" in a for a in args):
            return answered
        rows = json.loads(answered.stdout)
        rows[1]["object"]["type"] = "commit"
        return _cp(stdout=json.dumps(rows))

    monkeypatch.setattr(forge, "_gh", one_points_at_a_commit)
    with pytest.raises(ClaimFailed, match="is not an annotated tag"):
        forge.claims_held()


def test_the_reads_together_see_what_the_run_that_asked_remembers(
        monkeypatch: pytest.MonkeyPatch):
    """What a doctor's run remembers, its token among them, follows the context: a thread without
    it signs in for itself."""
    run = contextvars.ContextVar("run", default="none")
    repo = _held(5)
    forge = repo.github()
    real = repo.gh
    seen: list[str] = []

    def noting(args, timeout=120, *, stdin=None):
        if any("/git/tags/" in a for a in args):
            seen.append(run.get())
        return real(args, timeout, stdin=stdin)

    monkeypatch.setattr(forge, "_gh", noting)
    mark = run.set("this run")
    try:
        forge.claims_held()
    finally:
        run.reset(mark)

    assert seen == ["this run"] * 5
