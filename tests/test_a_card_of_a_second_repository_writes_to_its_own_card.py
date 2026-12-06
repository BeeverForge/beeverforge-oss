"""A job for a card in a product's second repository writes to THAT card (#725).

`card_repo._runner_view` keeps the product's tracker (C-18), so the runner's tracker is scoped to the
default repository, and the machine writes with the ticket's bare id (`#1`). A job on `acme/web#1`
ran `issue edit 1 --repo acme/api`: labels, state, assignees and comments landed on `acme/api#1`.

Real `_runner_view`, real `build_runner`, real GitHub tracker; only `gh` is stubbed.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState


@pytest.fixture
def gh_calls(monkeypatch, tmp_path):
    calls: list[list[str]] = []

    def run(argv, **kwargs):
        calls.append(list(argv)[1:])
        return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

    monkeypatch.setattr("beeverforge.adapters.tracker.github.subprocess.run", run)
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "no-registry.json"))
    monkeypatch.setattr("beeverforge.loader.load_manifest", lambda *a, **k: SimpleNamespace(
        environments={}, post_merge_deploy=None, base_branch="main", setup=[], validation={}))
    return calls


def _runner(tmp_path, card):
    from beeverforge import factory
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.runtime.card_repo import _runner_view

    product = Project(name="acme", repo_path=str(tmp_path / "acme" / "api"),
                      tracker=ProviderRef(kind="github", repo="acme/api"))
    view, key = _runner_view(product, card)
    return factory.build_runner(view, card, sandbox="worktree", image="", review=False,
                                repo_key=key)


def _write_everything(runner):
    t = runner.tracker
    t.comment("#1", "said")
    t.add_label("#1", "beeverforge:working")
    t.remove_label("#1", "beeverforge:working")
    t.set_assignees("#1", ["bot"])
    t.set_state("#1", JobState.VALIDATING)


def _repos_and_numbers(calls):
    """Every `gh issue <verb> <number> --repo <repo>` the stub saw."""
    seen = set()
    for argv in calls:
        if argv[:1] == ["issue"] and "--repo" in argv:
            seen.add((argv[argv.index("--repo") + 1], argv[2]))
    return seen


def test_a_card_of_a_second_repository_writes_to_its_own_repository(tmp_path, gh_calls):
    _write_everything(_runner(tmp_path, "acme/web#1"))
    seen = _repos_and_numbers(gh_calls)
    assert seen == {("acme/web", "1")}, gh_calls


def test_a_card_of_the_default_repository_behaves_as_before(tmp_path, gh_calls):
    runner = _runner(tmp_path, "#1")
    _write_everything(runner)
    assert _repos_and_numbers(gh_calls) == {("acme/api", "1")}
    gh_calls.clear()
    _write_everything(_runner(tmp_path, "acme/api#1"))
    assert _repos_and_numbers(gh_calls) == {("acme/api", "1")}


def test_another_card_of_the_default_repository_stays_bare(tmp_path, gh_calls):
    _runner(tmp_path, "acme/web#1").tracker.comment("#2", "about another card")
    assert _repos_and_numbers(gh_calls) == {("acme/api", "2")}
