"""A review is handed what people told the run on the card, whichever runner makes it: the worker
reads it off the card and gives it to the runner of a re-review or of a repair (a local box), or to
the variable a remote box reads (`BEEVERFORGE_SAID_SINCE`), which the box's entry points give on.
Removing any of these hands leaves a re-review that calls what a person asked for unrequested
scope (BOSS-171)."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import CiRepairInput, ReviewPassInput

SAID = [{"author": "ana", "body": "Newest booking first.", "standing": "requester"}]


@pytest.fixture
def worker_side(monkeypatch):
    """A local worker's activities; what each runner's pass was asked is kept."""
    asked: dict[str, dict] = {}
    project = SimpleNamespace(name="p", knowledge_experiment=False)
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(act, "_ref_repo", lambda _p, _i: ("acme/x", ""))
    monkeypatch.setattr(act, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(act, "_resolved_image", lambda _p, sandbox: "")
    monkeypatch.setattr(act, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))
    monkeypatch.setattr(act, "_said_since", lambda *_a: list(SAID))
    monkeypatch.setattr(act, "threads", SimpleNamespace(
        beside=lambda *_a, **_k: SimpleNamespace(words="red", given=())))
    monkeypatch.setattr(act, "_nothing_to_repair", lambda *_a: (None, "red"))
    monkeypatch.setattr(act, "carries_findings", lambda _e: True)
    monkeypatch.setattr(act, "_rerun_after_a_pass_that_changed_nothing",
                        lambda _f, _i, passed, **_k: passed)

    def record(name):
        def passed(issue, *_a, **kw):
            asked[name] = kw
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)
        return passed

    monkeypatch.setattr(act, "build_runner", lambda *_a, **_k: SimpleNamespace(
        review_pr=record("review"), repair_ci=record("repair"), tracker=object()))
    return asked


def test_a_re_review_on_a_runner_of_its_own_is_given_what_people_said(worker_side):
    act._run_review_pass(ReviewPassInput(  # noqa: SLF001
        project="p", issue="12", pr_url="https://x/pr/2", sandbox="worktree"))

    assert worker_side["review"]["said_since"] == SAID


def test_a_repair_on_a_runner_of_its_own_is_given_what_people_said(worker_side):
    act._run_ci_repair(CiRepairInput(  # noqa: SLF001
        project="p", issue="12", pr_url="https://x/pr/2", sandbox="worktree"),
        ci_log="use the new time")

    assert worker_side["repair"]["said_since"] == SAID


def test_nothing_said_adds_nothing_to_either_pass(worker_side, monkeypatch):
    monkeypatch.setattr(act, "_said_since", lambda *_a: [])

    act._run_review_pass(ReviewPassInput(  # noqa: SLF001
        project="p", issue="12", pr_url="https://x/pr/2", sandbox="worktree"))

    assert "said_since" not in worker_side["review"]


def test_a_remote_box_is_handed_what_people_said_and_gives_it_to_its_review_and_repair(
        monkeypatch):
    from beeverforge.runtime.boxed_job import config_from_env

    launched: list[dict] = []
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(kind="k", options={}),
                              forge=None)
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(act, "_ref_repo", lambda _p, _i: ("acme/x", ""))
    monkeypatch.setattr(act, "installed_box_traits", lambda _s: SimpleNamespace(remote=True))
    monkeypatch.setattr(act, "_said_since", lambda *_a: list(SAID))
    monkeypatch.setattr(act, "_tracker_for_the_card", lambda *_a: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *_a: os.devnull)
    monkeypatch.setattr(act, "_nothing_to_repair", lambda *_a: (None, "red"))
    monkeypatch.setattr(act, "carries_findings", lambda _e: True)
    monkeypatch.setattr(act, "_remote_launch", lambda *_a, extra_env, **_k: (
        launched.append(extra_env) or RunResult(ticket_id="12", state=JobState.PR_OPEN)))
    monkeypatch.setattr(act, "_rerun_after_a_pass_that_changed_nothing",
                        lambda _f, _i, passed, **_k: passed)
    pr = {"project": "p", "issue": "12", "pr_url": "https://x/pr/2", "sandbox": "far"}

    act._run_review_pass(ReviewPassInput(**pr))  # noqa: SLF001
    act._run_ci_repair(CiRepairInput(**pr))  # noqa: SLF001

    assert len(launched) == 2
    for env in launched:
        box = config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "12",
                               "BEEVERFORGE_REPO": "o/a", **env})
        assert [c["body"] for c in box.said_since] == ["Newest booking first."]


def test_the_box_entry_points_of_a_review_and_a_repair_give_the_runner_what_was_said(
        monkeypatch, tmp_path):
    from beeverforge.runtime import boxed_job as box
    from beeverforge.runtime.boxed_job import BoxConfig

    asked: dict[str, dict] = {}

    def record(name):
        def passed(issue, *_a, **kw):
            asked[name] = kw
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN)
        return passed

    monkeypatch.setattr(box, "_register", lambda *_a, **_k: SimpleNamespace(name="p"))
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *_a, **_k: SimpleNamespace(
        review_pr=record("review"), repair_ci=record("repair")))
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *_a: os.devnull)
    monkeypatch.setattr("beeverforge.runtime.repairable.what_to_repair",
                        lambda *_a, **_k: (None, "red"))
    monkeypatch.setattr("beeverforge.review.threads.beside",
                        lambda *_a, **_k: SimpleNamespace(words="red", given=()))
    monkeypatch.setattr(box, "_told_the_declared_checks", lambda *_a: None)
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.runtime.pass_room.around_a_pass", lambda *_a: None)
    cfg = BoxConfig(project="p", issue="12", repo="o/a", said_since=list(SAID))

    box.run_review_pass(cfg, workdir=tmp_path, token=None)
    box.run_ci_repair(cfg, workdir=tmp_path, token=None)

    assert asked["review"]["said_since"] == SAID and asked["repair"]["said_since"] == SAID
