"""A card whose change is open and ready, with no job behind it, can be started: its job takes the
change to the merge gate. It was turned away as unchanged, and `merge` said the card was not
waiting on a merge, so the only way left was to merge on the forge, outside the platform.
"""

from __future__ import annotations

import asyncio
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.contracts import stop as stops
from beeverforge.lifecycle import CardEvent, transition
from beeverforge.runtime import endings, job_branch, ready
from beeverforge.runtime.temporal import activities as acts
from tests import the_git_bed
from tests.test_a_card_set_aside_starts_again_once_what_stopped_it_is_gone import Forge
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (
    _admitted,
    _queued,
    _refined,
    _requeued,
    _start,
    _tracker,
    deployment,  # noqa: F401 — the fixture
    engine,  # noqa: F401 — the fixture
)

git_bed = the_git_bed.git_bed


@pytest.fixture
def forge(monkeypatch):
    double = Forge(mergeable="clean", checks="success")
    monkeypatch.setattr(job_branch, "_forge_of", lambda project: double)
    monkeypatch.setattr(ready, "branch_tip_time", lambda project, ticket: "")

    double.rehearsed = []

    def rehearsal(inp):     # recorded: the door catches what a rehearsal raises
        double.rehearsed.append(inp)
        raise RuntimeError("rehearsed")

    monkeypatch.setattr(acts, "_do_preflight", rehearsal)
    return double


def _left_open(project, stop: str = stops.AGENT_STOPPED) -> str:
    """A card whose job opened a pull request and was then set aside."""
    ref = _queued(project)
    tracker = _tracker(project)
    transition(project, ref, CardEvent.PR_OPENED, by="w", tracker=tracker, event_id="opened",
               facts={job_branch.BRANCH: f"beeverforge/{ref}"})
    stamp = endings.stamp_for(project, ref, tracker=tracker, outcome=endings.SKIPPED,
                              reason="set aside", stop=stop)
    transition(project, ref, CardEvent.SKIPPED, by="a", tracker=tracker, event_id="set-aside",
               facts={endings.ENDED: stamp})
    _requeued(project, ref)
    return ref


@pytest.mark.parametrize("stop", [stops.AGENT_STOPPED, stops.SET_ASIDE, stops.CONFLICT,
                                  stops.WORKSPACE_UNPREPARED])
def test_a_start_by_name_admits_it_with_no_rehearsal_and_its_job_finds_it_verified(
        deployment, engine, forge, stop):  # noqa: F811
    ref = _left_open(deployment, stop)

    out = _start(ref, by=actions.SYSTEM)

    assert out.ok, out.message
    assert [wf for wf, _ in engine.launched] == [f"beeverforge-acme-{ref}"]
    assert ready.in_the_job("acme", ref).verdict == "fit"
    assert forge.rehearsed == []


def test_the_pickup_takes_it_and_holds_it_while_it_is_not_ready(deployment, forge):  # noqa: F811
    ref = _left_open(deployment)
    for forge.mergeable, forge.checks in (("dirty", "success"), ("clean", "failure"),
                                          ("clean", "pending")):
        assert _admitted(deployment, [ref]) == []
        _requeued(deployment, ref)
    forge.mergeable, forge.checks = "clean", "success"
    assert _admitted(deployment, [ref]) == [ref]


@pytest.mark.parametrize("stop", [
    stops.GATES_RED, stops.SECRET_ON_THE_FORGE, stops.SUPPRESSION_ADDED, stops.CHECKS_WEAKENED,
    stops.SCOPE_TOO_WIDE, stops.DOCUMENTS_UNPROVEN, stops.REVIEW_UNFINISHED, "a-stop-added-later"])
def test_what_was_found_in_the_change_is_not_gone_because_the_forge_is_green(
        deployment, forge, stop):  # noqa: F811
    ref = _left_open(deployment, stop)

    assert _admitted(deployment, [ref]) == []
    assert "unless what stopped it was found in the change" in _start(ref, by=actions.SYSTEM).message


def test_the_job_it_starts_builds_nothing_and_stands_at_the_merge_of_the_open_change(
        git_bed, tmp_path):  # noqa: F811
    """The job's own half: no agent, no gate, nothing pushed or merged, and what the merge gate and
    the delivery watch read is the project's, as for any pull request a job finds open."""
    from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, Ticket
    from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

    class Open(FakeForge):
        def pr_for_head(self, head, *, repo=""):
            return "https://forge/pr/7"

    class Nobody:
        def __getattr__(self, name):
            raise AssertionError(f"the job asked an agent to {name}")

    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "work")
    tracker, forge = FakeTracker(Ticket(
        id="#7", title="Export", objective="Export the list", repo="o/app",
        acceptance_criteria=[AcceptanceCriterion(text="it exports")])), Open()

    def on_the_origin() -> str:
        return subprocess.run(["git", "ls-remote", "origin"], cwd=repo, check=True,
                              capture_output=True, text=True).stdout

    before = on_the_origin()
    assert before

    result = _runner(repo, tracker, Manifest(merge_policy="auto", validate={"test": "false"},
                                             post_merge_deploy={"workflow": "deploy.yml"}),
                     tmp_path, agent=Nobody(), forge=forge).run("#7")

    assert (result.state, result.pr_url) == (JobState.PR_OPEN, "https://forge/pr/7")
    assert result.no_decision and result.post_merge_deploy.workflow == "deploy.yml"
    assert forge.opened is None and not forge.merged
    assert on_the_origin() == before


def test_a_card_that_waits_for_refinement_is_not_started_by_its_open_change(
        deployment, forge):  # noqa: F811
    ref = _left_open(deployment)
    assert _refined(deployment, ref)
    _requeued(deployment, ref)

    assert _admitted(deployment, [ref]) == []


@pytest.mark.parametrize("status,said", [("COMPLETED", True), ("RUNNING", False)])
def test_merge_on_a_card_with_no_job_says_that_starting_it_takes_the_change_to_its_merge(
        deployment, engine, forge, monkeypatch, status, said):  # noqa: F811
    from beeverforge.runtime.temporal import view as tv

    async def not_at_the_gate(*_a, **_kw):
        raise RuntimeError("this job is not waiting on a merge")

    async def describe():
        return SimpleNamespace(status=SimpleNamespace(name=status))

    monkeypatch.setattr(tv, "answer_merge_gate", not_at_the_gate)
    monkeypatch.setattr(tv, "job_handle", lambda *_a: SimpleNamespace(describe=describe))
    ref = _left_open(deployment)

    out = asyncio.run(actions.perform("merge", by=actions.Actor(id="rob", via="panel", admin=True),
                                      project="acme", issue=ref))

    assert out.code == actions.CONFLICT
    assert ("start the card again" in out.message) is said, out.message
    assert ("conflicts with nothing and no check of it is failing" in out.message) is said
