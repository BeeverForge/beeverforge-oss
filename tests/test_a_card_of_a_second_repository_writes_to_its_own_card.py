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


def test_a_job_driven_through_the_machine_writes_only_its_own_repository(tmp_path, gh_calls):
    """The real machine, not a hand-written list of writes: a job on `acme/web#1` that the floor
    refuses (no validation declared) moves, labels and comments its card, all in `acme/web`."""
    from beeverforge.contracts.manifest import Manifest

    runner = _runner(tmp_path, "acme/web#1")
    runner.manifest = Manifest(validate={})
    try:
        runner.run("#1")
    except Exception:  # what the run ends with is not under test, where it wrote is
        pass
    seen = _repos_and_numbers(gh_calls)
    assert seen, gh_calls
    assert seen == {("acme/web", "1")}, gh_calls


def _limited(monkeypatch, tmp_path):
    """`gh` answers a rate limit to every write until `lifted`; then it answers and records."""
    from beeverforge.adapters.rate_limit import RateLimited

    state = {"limited": True, "calls": []}

    def run(argv, **kwargs):
        argv = list(argv)[1:]
        if state["limited"]:
            raise RateLimited("rate limit", reset_at=1.0)
        state["calls"].append(argv)
        return subprocess.CompletedProcess(argv, 0, stdout="{}", stderr="")

    monkeypatch.setattr("beeverforge.adapters.tracker.github.subprocess.run", run)
    return state


def test_a_queued_write_lands_on_the_cards_repository_whoever_drains_it(
        tmp_path, monkeypatch):
    from beeverforge import factory
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    state = _limited(monkeypatch, tmp_path)
    product = Project(name="acme", repo_path=str(tmp_path / "acme" / "api"),
                      tracker=ProviderRef(kind="github", repo="acme/api"))
    job = factory.deferring_tracker(product, build_tracker(product), clock=lambda: 0.0,
                                    card="acme/web#1")
    job.set_state("#1", JobState.VALIDATING)
    state["limited"] = False
    # a second-repository job's tracker (another card), then the hourly drain (no card)
    other = factory.deferring_tracker(product, build_tracker(product), clock=lambda: 10.0,
                                      card="acme/web#2")
    other.flush()
    assert {(a[a.index("--repo") + 1], a[2]) for a in state["calls"]
            if a[:1] == ["issue"]} == {("acme/web", "1")}, state["calls"]


def test_the_hourly_drain_applies_a_queued_write_to_the_cards_repository(
        tmp_path, monkeypatch):
    from beeverforge import factory
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    state = _limited(monkeypatch, tmp_path)
    product = Project(name="acme", repo_path=str(tmp_path / "acme" / "api"),
                      tracker=ProviderRef(kind="github", repo="acme/api"))
    factory.deferring_tracker(product, build_tracker(product), clock=lambda: 0.0,
                              card="acme/web#1").set_state("#1", JobState.VALIDATING)
    state["limited"] = False
    applied = factory.drain_queued_effects(product, tracker_for=build_tracker,
                                           clock=lambda: 10.0)
    assert applied == 1
    edits = [a for a in state["calls"] if a[:2] == ["issue", "edit"]]
    assert edits and all(a[2] == "1" and a[a.index("--repo") + 1] == "acme/web" for a in edits)


def test_the_allowlist_covers_every_ref_taking_method_of_the_tracker_port():
    import inspect

    from beeverforge.adapters.tracker.base import TrackerAdapter
    from beeverforge.adapters.tracker.card_scoped import _REF_METHODS

    # `person(ref)` takes a provider's person ref, not a ticket's
    not_a_ticket = {"person"}
    taking = {n for n, f in inspect.getmembers(TrackerAdapter, inspect.isfunction)
              if not n.startswith("_") and n not in not_a_ticket
              and set(inspect.signature(f).parameters) & {"ref", "parent_ref", "child_ref"}}
    assert taking <= _REF_METHODS, f"unqualified: {sorted(taking - _REF_METHODS)}"


def test_a_ref_is_qualified_however_it_is_passed():
    from beeverforge.adapters.tracker.card_scoped import CardScopedTracker

    seen = []

    class Inner:
        def comment(self, ref, body):
            seen.append(ref)

        def link_child(self, parent_ref, child_ref):
            seen.append((parent_ref, child_ref))

    t = CardScopedTracker(Inner(), "acme/web#1")
    t.comment("#1", "x")
    t.comment(ref="#1", body="x")
    t.link_child("#1", "#2")
    t.link_child(parent_ref="#1", child_ref="#1")
    assert seen == ["acme/web#1", "acme/web#1", ("acme/web#1", "#2"),
                    ("acme/web#1", "acme/web#1")]
