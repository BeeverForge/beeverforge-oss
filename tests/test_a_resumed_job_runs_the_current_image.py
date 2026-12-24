"""A job that waited runs in the image this deployment uses now, and says so (#694).

MEASURED ON A DEPLOYMENT. A job parked because its box lacked two tools. Its deployment was given a
box image that has both, the image was proven with every gate green, and the job was resumed: it ran
a whole new pipeline in the image it had been launched with, failed the same gates, and parked
again. Nothing said which image the pass had used.

THE RULE. The image is stamped on the job at its launch. A pass that starts after the job waited, or
that builds a later change of its card, asks again, in the activity that runs it and never in the
workflow body: what the deployment's configuration answers is what the pass runs in. When it is not
the stamped one, the pass's one line about its box names both.

The box is a stand-in and the environment is injected; git is real where a pass runs. The job's loop
is the real `JobWorkflow` on Temporal's time-skipping test server.
"""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from temporalio import activity
from temporalio.worker import Worker

from beeverforge.adapters.sandbox.base import BranchHeldElsewhere
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import JobState, Manifest, RunResult
from beeverforge.contracts.decision import DecisionOption, DecisionRequest
from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator import JobRunner
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.temporal.io import CoordinatorItem, JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself as ended
from tests import the_git_bed
from tests.test_a_box_the_daemon_is_slow_to_remove_is_named import _DOORS, _ticket
from tests.test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself import (  # noqa: F401
    env,
    world,
)
from tests.test_walking_skeleton import FakeReviewer, FakeTracker, _runner

git_bed = the_git_bed.git_bed
#: `world`, which this imports for the engine's tests, is put on every test here and answers a
#: project with its bare name: the registry's own read, for the tests that register one
_READ = ProjectRegistry.get

OLD, NEW, DECLARED = "registry.example/box:1", "registry.example/box:2", "registry.example/own:7"


# ── the activity decides, from this deployment's configuration ──────────────────────────────────

@pytest.fixture
def launched(git_bed, tmp_path, monkeypatch):
    """Run one pass of a registered project's job, up to its runner; answers that runner."""
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setattr(ProjectRegistry, "get", _READ)
    repo = the_git_bed.a_hosted_door(git_bed, tmp_path / "door") / "myapp"
    (repo / "beeverforge.yaml").write_text("validate:\n  test: 'true'\n")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", OLD)
    built: list[JobRunner] = []

    def run(self, ticket_ref, **_kw):
        built.append(self)
        return RunResult(ticket_id=ticket_ref, state=JobState.PR_OPEN)

    monkeypatch.setattr(JobRunner, "run", run)

    def one_pass(*, sandbox: str = "container", box: BoxConfig | None = None, **inp) -> JobRunner:
        ProjectRegistry().add(Project(
            name="acme", repo_path=str(repo), language="en", box=box,
            manifest_path=str(repo / "beeverforge.yaml"),
            tracker=ProviderRef(kind="local", repo="acme", options={})))
        acts._do_run_job(RunJobInput(project="acme", issue="1", sandbox=sandbox,  # noqa: SLF001
                                     image=OLD, review=False, **inp))
        return built[-1]

    return one_pass


def test_a_resume_after_the_image_changed_runs_in_the_new_one_and_names_both(
        launched, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", NEW)
    runner = launched(resumed=True, attempt=1)
    assert runner.sandbox.image == NEW, "the resumed pass ran in the image of the launch"
    assert (runner.box_image, runner.launched_with) == (NEW, OLD)


def test_the_projects_own_image_wins_at_a_resume_as_it_does_at_a_launch(launched, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", NEW)
    runner = launched(resumed=True, attempt=1, box=BoxConfig(image=DECLARED))
    assert runner.sandbox.image == runner.box_image == DECLARED


def test_a_resume_with_no_change_is_what_it_was(launched):
    runner = launched(resumed=True, attempt=1)
    assert runner.sandbox.image == runner.box_image == OLD
    assert runner.launched_with in ("", OLD)


def test_the_pass_that_follows_the_launch_runs_what_the_launch_decided(launched, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", NEW)
    runner = launched()
    assert runner.sandbox.image == runner.box_image == OLD


def test_an_image_the_box_cannot_honour_stops_the_resume_and_is_not_tried_again(
        launched, monkeypatch):
    """What a launch refuses, a resume refuses: the declaration was made while the job waited."""
    from temporalio.exceptions import ApplicationError

    with pytest.raises(ApplicationError) as refused:
        launched(resumed=True, attempt=1, sandbox="worktree", box=BoxConfig(image=DECLARED))
    said = str(refused.value)
    assert refused.value.non_retryable and "declares a box.image" in said and DECLARED not in said


def test_a_box_that_runs_no_image_claims_none(launched):
    assert launched(sandbox="worktree").box_image == ""


# ── the pass says which image it runs in ────────────────────────────────────────────────────────

class _Held(WorktreeSandbox):
    """A fake box: a person has its branch out, so each door ends where it would start the box."""

    def prepare(self, **_kw):
        raise BranchHeldElsewhere("the branch is checked out elsewhere",
                                  branch="beeverforge/12", path="/a/review/tree")

    prepare_tip = prepare


def _pass(git_bed, tmp_path: Path, door: str = "run", *, box=None, **of_the_box) -> list:
    repo = the_git_bed.a_hosted_door(git_bed, tmp_path / "door") / "myapp"
    sink = InMemoryEventSink()
    runner = _runner(repo, FakeTracker(_ticket(), assignees=["alice"]),
                     Manifest(validate={"test": "true"}), tmp_path, reviewer=FakeReviewer(),
                     events=sink, sandbox=box)
    for name, value in of_the_box.items():
        setattr(runner, name, value)
    _DOORS[door](runner)
    return [e for e in sink.events if "box image" in e.message]


@pytest.mark.parametrize("door", sorted(_DOORS))
def test_each_pass_records_the_image_it_runs_in_once(git_bed, tmp_path, door):
    [event] = _pass(git_bed, tmp_path, door, box=_Held(root=tmp_path / "wt"), box_image=OLD)
    assert event.kind == "note" and event.data == {"image": OLD}
    assert event.message == f"box image: `{OLD}`"


def test_a_whole_pass_says_it_once(git_bed, tmp_path):
    assert len(_pass(git_bed, tmp_path, box_image=OLD)) == 1


def test_an_image_that_changed_is_said_in_one_line_that_names_both(git_bed, tmp_path):
    [event] = _pass(git_bed, tmp_path, box_image=NEW, launched_with=OLD)
    assert NEW in event.message and OLD in event.message and "\n" not in event.message
    assert event.message.index(NEW) < event.message.index(OLD), "the one it runs in comes first"
    assert event.data == {"image": NEW, "launched_with": OLD}


def test_an_image_that_did_not_change_names_no_other(git_bed, tmp_path):
    [event] = _pass(git_bed, tmp_path, box_image=OLD, launched_with=OLD)
    assert event.message == f"box image: `{OLD}`"


def test_a_pass_with_no_image_says_nothing_of_one(git_bed, tmp_path):
    assert _pass(git_bed, tmp_path) == []


# ── the job tells its activity that it waited ───────────────────────────────────────────────────

@activity.defn(name="notify_coordinator")
async def _asked(item: CoordinatorItem) -> None:
    return None


async def _inputs_of(env, params: JobParams, *, pauses: int = 0, ends=None, resumes=()
                     ) -> list[RunJobInput]:
    """What each pass of a job was handed, when its first `pauses` passes hit a usage limit. `ends`
    says how every pass ends instead; each of `resumes` is called with the park's reason once the
    job is parked, by a person who does not wait for its own next try."""
    seen: list[RunJobInput] = []

    @activity.defn(name="run_job")
    async def ran(inp: RunJobInput) -> RunResult:
        seen.append(inp)
        if ends is not None and (held := ends(inp)) is not None:
            return held
        if len(seen) <= pauses:
            return RunResult(ticket_id=inp.issue, state=JobState.PAUSED, note="usage limit")
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=ended.PR)

    def name(fn) -> str:
        return getattr(fn, "__temporal_activity_definition").name

    others = [m for m in ended.MOCKS if name(m) != "run_job"]
    async with Worker(env.client, task_queue=ended.TQ, workflows=ended.FLOWS,
                      activities=[*others, ran, _asked]):
        handle = await env.client.start_workflow(
            JobWorkflow.run, params, id=f"job-{params.issue}-{uuid.uuid4()}", task_queue=ended.TQ)

        async def waits() -> bool:
            return ((await handle.query(JobWorkflow.awaiting_action)) or {}
                    ).get("kind") in ("impediment", "self_healing")

        for passes, change in enumerate(resumes, start=1):
            await ended._until(waits, f"park {passes}, for a person")  # noqa: SLF001
            change((await handle.query(JobWorkflow.awaiting_action))["note"])
            await handle.signal(JobWorkflow.act_on_impediment, args=["resume", "a"])
            await ended._until(lambda n=passes: len(seen) > n, "the pass it resumed")  # noqa: SLF001
        await ended._hours(env, 2 * pauses)  # noqa: SLF001
        await ended._until(lambda: len(seen) > pauses, "the pass after the wait")  # noqa: SLF001
        await handle.terminate()
    return seen


def _of_the_job(box: BoxConfig | None = None) -> Project:
    return Project(name="p", repo_path="/nowhere", language="en", box=box,
                   manifest_path="/nowhere/beeverforge.yaml",
                   tracker=ProviderRef(kind="local", repo="p", options={}))


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("asks", [False, True], ids=["an impediment", "a question"])
async def test_a_job_held_for_a_person_is_resumed_into_the_image_used_now(
        env, world, monkeypatch, asks):
    """THE ISSUE'S OWN CASE: the box lacks a tool, the job parks, the deployment is given an image
    that has it, and a person resumes."""
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", OLD)
    ran_in: list[str] = []
    question = DecisionRequest(stage="build", question="which tool?", options=[
        DecisionOption(key="a", label="the new one"), DecisionOption(key="b", label="none")])

    def ends(inp: RunJobInput) -> RunResult | None:
        ran_in.append(acts._image_of_the_pass(_of_the_job(), inp))  # noqa: SLF001
        return None if ran_in[-1] == NEW else RunResult(
            ticket_id=inp.issue, state=JobState.ON_HOLD, note="the box has no `terraform`",
            decision=question if asks else None)

    seen = await _inputs_of(
        env, JobParams(project="p", issue="10", image=OLD, sandbox="container"), ends=ends,
        resumes=[lambda _why: monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", NEW)])
    assert [i.resumed for i in seen] == [False, True]
    assert ran_in == [OLD, NEW]


@pytest.mark.owns_its_engine
async def test_a_resume_the_box_refuses_parks_again_with_the_reason(env, world, monkeypatch):
    """The refusal ends no job: it waits for a person again, who corrects the declaration."""
    from beeverforge.runtime.temporal import activities as acts

    monkeypatch.setenv("BEEVERFORGE_SANDBOX_IMAGE", OLD)
    project, reasons = [_of_the_job()], []

    def ends(inp: RunJobInput) -> RunResult | None:
        acts._image_of_the_pass(project[-1], inp)  # noqa: SLF001
        return None if inp.resumed else RunResult(
            ticket_id=inp.issue, state=JobState.ON_HOLD, note="the box has no `terraform`")

    def declares(box: BoxConfig | None):
        def change(why: str) -> None:
            reasons.append(why)
            project.append(_of_the_job(box))
        return change

    seen = await _inputs_of(
        env, JobParams(project="p", issue="10", image=OLD, sandbox="worktree"), ends=ends,
        resumes=[declares(BoxConfig(image=DECLARED)), declares(None)])
    assert len(seen) == 3, "the refused pass was tried again by itself, or never resumed"
    assert "declares a box.image" in reasons[1] and DECLARED not in reasons[1]
    assert "terraform" not in reasons[1]


@pytest.mark.owns_its_engine
async def test_only_a_pass_after_a_wait_is_told_the_job_resumed(env, world):
    seen = await _inputs_of(env, JobParams(project="p", issue="10", image=OLD), pauses=1)
    assert [i.resumed for i in seen[:2]] == [False, True]
    assert {i.image for i in seen} == {OLD}, "the stamp of the launch is what the pass compares with"


@pytest.mark.owns_its_engine
async def test_a_later_change_of_the_card_is_a_pass_after_a_wait(env, world):
    """It is built days after the launch, by a job that continued as new with the same stamp."""
    seen = await _inputs_of(env, JobParams(project="p", issue="10", image=OLD, change=1,
                                           another_pass="the total is still wrong"), pauses=0)
    assert seen[0].resumed
