"""A job whose own correction a restart cut comes back, finds its pull request open, and calls nobody
before the new review has read (ADR-0003, "Who is told").

MEASURED ON A TRIAL, TWICE. The worker was restarted in the middle of a repair. The job came back
fifteen minutes later, its walk found the pull request open, and in the same second whoever asked for
the card was told "it is ready for you to check"; the review that reads the correction ended a minute
later, approved it, and it went in with nobody. The job had said nothing: the walk hands back "a pull
request that waits for a person", and the card's door tells its requester of every one of those. It
is told once for each pull request, so the telling that was due after the reading had none left.

WHY NO TEST SAW IT: the job's tests stand in for the walk, and the walk's never go through the door.
Here the real walk is taken through the real door. That the job says a pass of its own is out is
pinned beside the rest of its road, `test_the_job_says_to_its_walk_that_a_pass_of_its_own_is_out`.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import THE_PULL_REQUEST_WAS_ALREADY_OPEN
from beeverforge.lifecycle import handed_back
from beeverforge.runtime import boxed_job
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import RunJobInput
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)
from tests.test_the_requester_hears_the_change_is_theirs_to_try import (  # noqa: F401
    _defect,
    ledger,
    registry,
    told,
)
from tests.test_the_walk_names_the_commit_its_review_read import Reviewer, _job

PR = "https://forge/pr/1"


def _found_open(tmp_path, world, **said) -> RunResult:
    runner, _, forge, _, _ = _job(tmp_path, world, reviewer=Reviewer())
    forge.pr_for_head = lambda head, **kw: PR
    result = runner.run("#41", **said)
    assert result.pushed_after_review == THE_PULL_REQUEST_WAS_ALREADY_OPEN
    return result


class _Board:
    """The card the door reads, and where it puts it."""

    def __init__(self) -> None:
        self.columns: list = []

    def get_ticket(self, ref):
        return SimpleNamespace(title="Monthly report", raw="", state="open")

    def set_state(self, ref, state, reason=None, *, needs_person=None) -> bool:
        self.columns.append((state, needs_person))
        return True

    def comment(self, ref, body) -> None:
        pass


@pytest.mark.parametrize("said, heard", [({}, 1), ({"a_pass_is_out": False}, 1),
                                         ({"a_pass_is_out": True}, 0)],
                         ids=["a run nothing is said to", "no pass is out", "a pass is out"])
def test_who_asked_hears_of_it_at_once_only_when_no_pass_of_the_factorys_is_out(
        tmp_path, world, registry, ledger, told, said, heard):
    """The other two are as they always were: the pull request waits for them, and they hear it."""
    ledger.rows.append(_defect("41"))
    result = _found_open(tmp_path, world, **said)

    handed_back.apply(registry, "41", result, event_id="run-1", tracker=_Board())

    assert len(told) == heard, told


def test_the_telling_that_is_due_after_the_reading_is_still_to_be_made(
        tmp_path, world, registry, ledger, told):
    """The door tells a pull request once: the early one had spent it."""
    ledger.rows.append(_defect("41"))
    result = _found_open(tmp_path, world, a_pass_is_out=True)
    handed_back.apply(registry, "41", result, event_id="run-1", tracker=_Board())
    assert told == []

    acts._ready_to_try(registry, "41", PR, by="the job", tracker=_Board())
    assert len(told) == 1, "a merge that is theirs after the reading was told to nobody"


class _Runner:
    """What a run was handed, whoever built its runner."""

    tracker = None

    def __init__(self) -> None:
        self.handed: dict = {}

    def run(self, issue, **kw):
        self.handed = kw
        return SimpleNamespace(knowledge=None)

    def knowledge_arm(self):
        return None


@pytest.mark.parametrize("out", [True, False])
def test_the_step_hands_it_to_the_run_beside_the_worker(registry, monkeypatch, out):
    runner = _Runner()
    monkeypatch.setattr(acts, "build_runner", lambda *a, **kw: runner)
    monkeypatch.setattr(acts, "_a_job_started", lambda *a: [])

    acts._do_run_job(RunJobInput(project=registry.name, issue="41", sandbox="worktree",
                                 a_pass_is_out=out))

    assert runner.handed.get("a_pass_is_out", False) is out


@pytest.mark.parametrize("out", [True, False])
def test_a_run_in_a_box_of_its_own_is_handed_it_too(registry, monkeypatch, tmp_path, out):
    """The worker says it in a variable, the box reads it, and hands it to its runner."""
    launched: dict = {}
    monkeypatch.setattr(acts, "_remote_launch", lambda *a, **kw: launched.update(kw))
    monkeypatch.setattr(acts, "_tracker_for_the_card", lambda *a: None)
    acts._run_remote(RunJobInput(project=registry.name, issue="41", a_pass_is_out=out))
    assert ("BEEVERFORGE_A_PASS_IS_OUT" in launched["extra_env"]) is out

    box = boxed_job.config_from_env({"BEEVERFORGE_PROJECT": "books", "BEEVERFORGE_ISSUE": "41",
                                     "BEEVERFORGE_REPO": "a/b", **launched["extra_env"]})
    runner = _Runner()
    monkeypatch.setattr(boxed_job, "_clone", lambda *a: None)
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *a, **kw: runner)
    (tmp_path / "box").mkdir()
    boxed_job.run_boxed(box, workdir=tmp_path / "box", token=None)
    assert runner.handed.get("a_pass_is_out", False) is out


def test_a_card_that_never_opened_one_is_not_touched_by_it(tmp_path, world):
    """Only a pull request found open is quiet: one this walk opens for a person is theirs."""
    runner, _, _, _, _ = _job(tmp_path, world, reviewer=Reviewer())
    runner.manifest = runner.manifest.model_copy(update={"merge_policy": "human"})
    result = runner.run("#41", a_pass_is_out=True)
    assert [b.needs_person for b in result.handed_back if b.state is JobState.PR_OPEN] == [True]
