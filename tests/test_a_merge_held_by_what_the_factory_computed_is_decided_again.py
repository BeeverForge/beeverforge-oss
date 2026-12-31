"""A merge the factory holds on its own computed verdict, and what happens when the reason goes.

The end of a job holds the merge when a test named for a criterion is "there, and no gate that
passed runs it": computed by fixed code, from the project's declared list of its tests
(`test_inventory`). The job then waits for a person. The wait reads the pull request and its checks
and never computes that verdict again.

WHAT IS ASKED OF IT: when what the merge was decided with changes (the project's declaration, the
product's version), the factory decides it again by itself, on the review that stands, once for
each change; it lifts nothing of the people's and no judgement.

DRIVEN HERE: the real `JobWorkflow` on a time-skipping engine, whose `run_job` and `review_pr` run
the real `JobRunner` on a real git repository and the real worktree box. Doubled: the forge, the
tracker, the builder, the reviewer, the factory's pass at the merge (it pushes nothing) and the
watch's other activities. No model, no network.
"""

from __future__ import annotations

import asyncio
import subprocess
import threading
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

import beeverforge
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCheck,
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
)
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.project import Project as Declared
from beeverforge.orchestrator.merge_policy import decided_with, hold_of, plan_of
from beeverforge.review.plan import NAMED_NOT_RUN
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import (
    CiRepairInput,
    MergeCheckInput,
    PrEndingInput,
    PrSeen,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import the_git_bed
from tests.test_walking_skeleton import FakeForge, FakeTracker, _runner

pytestmark = pytest.mark.owns_its_engine

git_bed = the_git_bed.git_bed

PR = "https://forge/pr/1"
CRITERION = "the rooms are listed"


@dataclass(frozen=True)
class Shape:
    """One kind of project: its files, its gate, the test a builder names and its declared list."""

    before: dict
    change: dict
    named: str
    gates: dict
    short_list: str     # names files, and not the named test's
    full_list: str      # …and with it


SHAPES = {
    "python": Shape(
        before={"rooms.py": "ROOMS = []\n",
                "tests/test_other.py": "def test_other():\n    assert True\n"},
        change={"rooms.py": "ROOMS = ['blue']\n",
                "tests/test_rooms.py": "def test_lists_rooms():\n    assert True\n"},
        named="tests/test_rooms.py::test_lists_rooms",
        gates={"test": "true # pytest"},
        short_list="printf '%s\\n' tests/test_other.py",
        full_list="printf '%s\\n' tests/test_other.py tests/test_rooms.py"),
    "javascript": Shape(
        before={"src/rooms.ts": "export const rooms = [];\n",
                "src/other.test.ts": "it('other', () => {});\n"},
        change={"src/rooms.ts": "export const rooms = ['blue'];\n",
                "src/rooms.test.ts": "it('lists rooms', () => {});\n"},
        named="src/rooms.test.ts::lists rooms",
        # the platform's floor asks every project for a `test` gate; here the tests run in `web`
        gates={"test": "true # npx tsc --noEmit", "web": "true # npx vitest run"},
        short_list="printf '%s\\n' src/other.test.ts",
        full_list="printf '%s\\n' src/other.test.ts src/rooms.test.ts"),
}


class Builder:
    """Writes the change, and names the test that proves the criterion."""

    def __init__(self, shape: Shape) -> None:
        self.shape = shape

    def _write(self, workspace) -> AgentRunResult:
        for name, text in self.shape.change.items():
            target = workspace.path / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text)
        said = f'done\n\n```json\n{{"proven_by": {{"1": "{self.shape.named}"}}}}\n```'
        return AgentRunResult(ok=True, summary=said, cost_usd=0.0)

    def execute(self, *, sandbox, workspace, context):
        return self._write(workspace)

    def repair(self, *, sandbox, workspace, context, failure_log):
        return self._write(workspace)   # the one proof repair finds nothing to add


class Mends(Builder):
    """Its repair pass writes one more file, so the pull request moves."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "mended.txt").write_text("the build is mended\n")
        return AgentRunResult(ok=True, summary="mended the build", cost_usd=0.0)


class Approves:
    def review(self, *, sandbox, workspace, review_input):
        return ReviewResult(decision="approved", score=90, summary="read", acceptance=[
            AcceptanceCheck(criterion=f"1. {CRITERION}", status="passed", evidence="read")])


class Rejects:
    def review(self, *, sandbox, workspace, review_input):
        return ReviewResult(decision="rejected", score=20, summary="not this")


class JudgesNothing:
    def review(self, *, sandbox, workspace, review_input):
        return ReviewResult(decision="rejected", score=0, summary="the review did not complete",
                            did_not_complete=True)


class Project:
    """The made-up project as the worker finds it: its repository and its declared list, which is
    read afresh by every activity, as a manifest is."""

    def __init__(self, shape: Shape, tmp: Path, bed) -> None:
        self.shape, self.tmp = shape, tmp
        self.repo = the_git_bed.a_repository_with_files(bed, tmp / "repo", shape.before)
        for args in (("clone", "-q", "--bare", str(self.repo), str(tmp / "origin.git")),
                     ("-C", str(self.repo), "remote", "add", "origin", str(tmp / "origin.git"))):
            subprocess.run(["git", *args], check=True, capture_output=True)
        self.inventory = shape.short_list
        self.setup: list[str] = []
        self.policy, self.mode, self.reviewer = "auto", "blocking", Approves()
        #: what the end of the run records it was decided with, when a test unsays it
        self.from_before = False
        #: …and a job from before a run recorded the commit its review read
        self.names_no_commit = False
        self.meanwhile = None       # done between the run and its wait
        self.older_box = False      # its re-reads answer as a box built before this would
        self.reviews = 0
        self.ran: list[str] = []
        self.first: RunResult | None = None
        self.again: list[RunResult] = []
        self.repairs: list[RunResult] = []

    def manifest(self) -> Manifest:
        """Its declaration as it stands now."""
        return Manifest(merge_policy=self.policy, review_mode=self.mode, setup=self.setup,
                        validate=self.shape.gates, test_inventory=self.inventory)

    def runner(self):
        ran, project = self.ran, self

        class Counted:
            def review(self, **kw):
                project.reviews += 1
                return project.reviewer.review(**kw)

        class Box(WorktreeSandbox):
            def run(self, *, workspace, command, timeout, **kw):
                ran.append(command)
                return super().run(workspace=workspace, command=command, timeout=timeout, **kw)

        runner = _runner(
            self.repo,
            FakeTracker(Ticket(
                id="#12", title="List the rooms", objective="list them", repo="o/rooms",
                acceptance_criteria=[AcceptanceCriterion(text=CRITERION, verified_by="test")])),
            self.manifest(),
            self.tmp, reviewer=Counted(), forge=FakeForge(), agent=Builder(self.shape),
            sandbox=Box(root=self.tmp / "wt"))
        runner.a_watch_follows = True
        return runner


_PROJECT: list[Project] = []


@activity.defn(name="run_job")
async def real_run_job(inp: RunJobInput) -> RunResult:
    project = _PROJECT[0]
    project.first = await asyncio.to_thread(project.runner().run, "#12",
                                            names_tests=inp.names_tests)
    if project.from_before:
        project.first = project.first.model_copy(update={"decided_with": ""})
    if project.names_no_commit:
        project.first = project.first.model_copy(update={"read_commit": None})
    if project.meanwhile:
        project.meanwhile()
    return project.first


@activity.defn(name="read_ci_checks")
async def checks_that_say_the_declaration(inp: MergeCheckInput) -> CiDecision:
    """The checks as the gate's double reads them, saying what the project declares now."""
    project = _PROJECT[0]
    read = await gate.mock_red(inp)
    return read.model_copy(update={
        "decided_with": decided_with(project.manifest(), project_dir=project.repo)})


@activity.defn(name="review_pr")
async def real_review_pr(inp: ReviewPassInput) -> RunResult:
    project = _PROJECT[0]
    got = await asyncio.to_thread(
        project.runner().review_pr, "#12", pr_url=inp.pr_url, decided_from=inp.decided_from,
        asked=inp.asked,
        **({"kept": inp.kept, "kept_commit": inp.kept_commit} if inp.kept else {}))
    if project.older_box:
        got = got.model_copy(update={"decided_with": ""})
    project.again.append(got)
    return got


GREEN = CiDecision(verdict="success", verified_on_the_forge=True)


@activity.defn(name="repair_ci")
async def real_repair_ci(inp: CiRepairInput) -> RunResult:
    """A repair pass of the factory's own on the waiting pull request: the real runner, whose
    builder writes one more file and pushes it. The checks are green from there."""
    project = _PROJECT[0]
    runner = project.runner()
    runner.agent = Mends(project.shape)
    got = await asyncio.to_thread(runner.repair_ci, "#12", gate.RED.evidence, pr_url=inp.pr_url)
    gate._CI[0] = GREEN
    project.repairs.append(got)
    return got


_MERGE_ASKED: list[MergeCheckInput] = []


@activity.defn(name="merge_pr_saying_why")
async def a_merge_that_keeps_what_it_was_asked(inp: MergeCheckInput) -> str:
    _MERGE_ASKED.append(inp)
    return await gate.mock_merge(inp)


_SAID_WHO_ACTS: list = []


@activity.defn(name="say_who_acts")
async def mock_who_acts(inp) -> bool:
    _SAID_WHO_ACTS.append(inp)
    return True


@activity.defn(name="the_pr_ending")
async def mock_still_open(inp: PrEndingInput) -> PrSeen:
    if gate._MERGED:
        return PrSeen(status="merged")
    raise ApplicationError("still open", type="StillTheSame",
                           category=ApplicationErrorCategory.BENIGN)


@activity.defn(name="record_job_metrics")
async def mock_metrics(inp) -> None:
    return None


_OURS = {"run_job", "review_pr", "read_ci_checks", "repair_ci", "merge_pr_saying_why"}
MOCKS = [*(m for m in head.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _OURS),
         real_run_job, real_review_pr, checks_that_say_the_declaration, real_repair_ci,
         a_merge_that_keeps_what_it_was_asked, mock_who_acts, mock_still_open, mock_metrics]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture(params=sorted(SHAPES))
def project(request, tmp_path, git_bed):  # noqa: F811 — the fixture's name
    gate._MERGED.clear(), gate._CLOSED.clear(), gate._REPAIRS.clear(), gate._FORCED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear(), gate._UPDATES.clear(), gate._AT.clear()
    gate._READS[0], gate._AUTO[0] = 0, False
    # nothing outside the job holds it: the checks are green and the forge would take the merge
    gate._CI[0] = GREEN
    gate._MSTATE[0] = "clean"
    _MERGE_ASKED.clear()
    head._ADJUSTS.clear(), head._SAID.clear(), head._PUSHED.__setitem__(0, False)
    _PROJECT[:] = [Project(SHAPES[request.param], tmp_path, git_bed)]
    yield _PROJECT[0]
    head._PUSHED[0] = True


def _worker(env):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _held_for_a_person(h) -> dict:
    async def look():
        g = await h.query(JobWorkflow.awaiting_merge)
        return g if g and g.get("gate_live") and not g.get("working") else None

    return await gate._until("the merge gate open", look, tries=1200)


async def _woken_over_hours(env, h) -> int:
    """Three hours on the engine's clock: how many times the wait read the checks meanwhile."""
    before = gate._READS[0]
    for _ in range(18):     # one call each: hours in one outlive the call on a busy machine
        await env.sleep(timedelta(minutes=10))
    return gate._READS[0] - before


# ── (a) the hold ────────────────────────────────────────────────────────────────────────────────

async def test_the_end_of_the_job_holds_the_merge_on_its_own_computed_verdict(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        waits = await _held_for_a_person(h)
        first = project.first

        assert first.state is JobState.PR_OPEN
        assert first.validations and all(v.passed for v in first.validations)
        assert first.review.decision == "approved"
        assert [(n.test, n.found, n.collected) for n in first.named_tests] == [
            (project.shape.named, True, False)]
        assert plan_of(first).not_proven == ((0, NAMED_NOT_RUN),)
        assert first.auto_merge is False
        held = hold_of(project.runner().manifest, first)
        assert held is not None and held.kind == "not-proven"
        assert waits["auto"] is False and gate._MERGED == []
        await answer_merge_gate(h, "discard", "", "ana")
        await h.result()


# ── (b) the reason goes away ────────────────────────────────────────────────────────────────────

async def _discarded(h) -> None:
    await answer_merge_gate(h, "discard", "", "ana")
    await h.result()


async def test_the_corrected_list_is_read_by_the_waiting_job_and_no_reviewer_is_called(
        env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list
        ran_before = len(project.ran)

        done = await asyncio.wait_for(h.result(), timeout=60)

    assert project.shape.full_list in project.ran[ran_before:]
    [again] = project.again
    assert [(n.found, n.collected) for n in again.named_tests] == [(True, True)]
    assert again.auto_merge is True and again.agent_passes == [] and not again.total_cost_usd
    assert project.reviews == 1, "the reviewer was called again"
    assert done.state is JobState.MERGED and gate._MERGED == [PR]
    [said] = head._SAID
    assert said.decided_again and said.merges


async def test_a_job_whose_reason_went_away_merges_with_no_persons_answer(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list

        done = await asyncio.wait_for(h.result(), timeout=120)

    assert done.state is JobState.MERGED and gate._MERGED == [PR]
    assert len(project.again) == 1


async def test_a_list_still_wrong_is_read_once_for_each_change_and_says_nothing(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        assert await _woken_over_hours(env, h) >= 10 and project.again == []

        project.inventory = project.shape.short_list + " && true"
        woken = await _woken_over_hours(env, h)

        assert woken >= 10, f"the wait was woken only {woken} times"
        [again] = project.again
        assert again.auto_merge is False and again.held_by.kind == "not-proven"
        assert head._SAID == [] and gate._MERGED == [] and project.reviews == 1
        assert (await h.query(JobWorkflow.awaiting_merge))["auto"] is False
        await _discarded(h)


async def test_a_new_version_of_the_product_decides_again(env, project, monkeypatch):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)

        monkeypatch.setattr(beeverforge, "__version__", "99.0.0")
        await _woken_over_hours(env, h)

        assert len(project.again) == 1 and gate._MERGED == [] and project.reviews == 1
        await _discarded(h)


async def test_a_job_waiting_since_before_is_decided_at_its_first_look(env, project):
    project.from_before = True
    project.meanwhile = lambda: setattr(project, "inventory", project.shape.full_list)
    async with _worker(env):
        h = await gate._start(env.client)
        done = await asyncio.wait_for(h.result(), timeout=60)

    assert len(project.again) == 1 and project.reviews == 1
    assert done.state is JobState.MERGED and gate._MERGED == [PR]


async def test_a_job_waiting_since_before_and_still_held_is_decided_once(env, project):
    project.from_before = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        await _woken_over_hours(env, h)

        assert len(project.again) == 1 and gate._MERGED == [] and head._SAID == []
        await _discarded(h)


@pytest.mark.parametrize("declared", ["a rejecting review", "merges are a person's"])
async def test_a_judgement_and_the_peoples_rule_are_never_decided_again(env, project, declared):
    if declared == "a rejecting review":
        project.reviewer, project.mode = Rejects(), "advisory"
    else:
        project.policy = "human"
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list
        ran_before = len(project.ran)

        assert await _woken_over_hours(env, h) >= 10

        assert project.ran[ran_before:] == [] and project.again == [] and gate._MERGED == []
        await _discarded(h)


async def test_a_list_that_cannot_be_read_lifts_nothing(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = "false"
        await _woken_over_hours(env, h)

        [again] = project.again
        assert again.auto_merge is False and gate._MERGED == [] and head._SAID == []
        await _discarded(h)


async def test_a_setup_that_fails_now_lifts_nothing(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.setup, project.inventory = ["false"], project.shape.full_list
        await _woken_over_hours(env, h)

        [again] = project.again
        assert again.auto_merge is False and gate._MERGED == [] and head._SAID == []
        assert project.shape.full_list not in project.ran, "the list was read past a failed setup"
        await _discarded(h)


async def test_a_merge_held_after_a_pass_of_the_factory_is_never_decided_again(env, project):
    """A red check gave the waiting pull request a repair pass, which pushed. From there its merge
    is a person's, whatever the project corrects afterwards."""
    gate._CI[0] = gate.RED
    async with _worker(env):
        h = await gate._start(env.client)
        for _ in range(400):    # the watch rests after a pass: the engine's clock is let run
            g = await h.query(JobWorkflow.awaiting_merge)
            if project.again and g and g.get("gate_live") and not g.get("working"):
                break
            await env.sleep(timedelta(seconds=30))
        [repair], [read] = project.repairs, project.again
        assert repair.code_changed and read.read_commit != project.first.read_commit
        # the reading of the repaired head read the list, and names what it found: the pass is
        # what keeps the merge a person's all the same
        held = (await h.query(JobWorkflow.verdict) or {}).get("held_by") or {}
        assert held.get("kind") == "not-proven" and read.auto_merge is False
        project.inventory = project.shape.full_list
        ran_before = len(project.ran)

        assert await _woken_over_hours(env, h) >= 10

        assert project.ran[ran_before:] == [] and len(project.again) == 1 and gate._MERGED == []
        await _discarded(h)


async def test_a_merge_decided_again_names_the_commit_its_review_read(env, project):
    """Where the forge's merge takes the branch as it stands, a push made after the decision would
    go in unread: the merge is asked for at the commit that was looked at, and at no other."""
    project.from_before = project.names_no_commit = True
    project.meanwhile = lambda: setattr(project, "inventory", project.shape.full_list)
    async with _worker(env):
        h = await gate._start(env.client)
        done = await asyncio.wait_for(h.result(), timeout=60)

    [again] = project.again
    assert done.state is JobState.MERGED and again.read_commit
    assert [(asked.pr_url, asked.head) for asked in _MERGE_ASKED] == [(PR, again.read_commit)]


async def test_a_job_that_decided_again_replays_its_own_history(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list
        done = await asyncio.wait_for(h.result(), timeout=60)
    history = await h.fetch_history()

    assert done.state is JobState.MERGED and len(project.again) == 1
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_the_answer_of_a_box_from_before_this_is_not_believed(env, project):
    """A remote box built before this ignores the review it is handed and says nothing of what it
    decided with. Whatever it answers, nothing is merged on it."""
    project.older_box = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list
        await _woken_over_hours(env, h)

        [again] = project.again
        assert again.auto_merge is True and not again.decided_with
        assert gate._MERGED == [] and head._SAID == []
        await _held_for_a_person(h)
        await _discarded(h)


async def test_a_push_nobody_read_is_not_merged(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        branch = project.first.branch
        other = project.tmp / "other"
        for args in (("clone", "-q", "-b", branch, str(project.tmp / "origin.git"), str(other)),
                     ("-C", str(other), "-c", "user.email=a@b", "-c", "user.name=ana", "commit",
                      "-q", "--allow-empty", "-m", "mine"),
                     ("-C", str(other), "push", "-q", "origin", branch)):
            subprocess.run(["git", *args], check=True, capture_output=True)
        project.inventory = project.shape.full_list
        await _woken_over_hours(env, h)

        [again] = project.again
        assert again.auto_merge is False and gate._MERGED == [] and project.reviews == 1
        await _discarded(h)


async def test_a_merge_a_person_took_up_at_its_gate_is_not_decided_again(env, project):
    """A person asked for a review at the gate and the merge is still held: from there it is
    theirs, and a change of the declaration decides nothing by itself."""
    project.shape = replace(project.shape, named=project.shape.named.replace("rooms", "gone"))
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        await answer_merge_gate(h, "review", "", "ana")

        async def read_again():
            return len(project.again) == 1

        await gate._until("the review a person asked for", read_again, tries=1200)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list

        assert await _woken_over_hours(env, h) >= 10

        assert len(project.again) == 1 and gate._MERGED == []
        await _discarded(h)


async def test_a_review_at_the_gate_that_judged_nothing_is_never_decided_again(env, project):
    """A review asked for at the gate that did not complete is no verdict to keep: the merge stays
    held on it, and a change of the declaration decides nothing."""
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.reviewer = JudgesNothing()
        await answer_merge_gate(h, "review", "", "ana")

        async def read_again():
            return len(project.again) == 1

        await gate._until("the review a person asked for", read_again, tries=1200)
        await _held_for_a_person(h)
        assert project.again[0].review.did_not_complete and not project.again[0].auto_merge
        project.inventory = project.shape.full_list
        ran_before = len(project.ran)

        assert await _woken_over_hours(env, h) >= 10

        assert project.ran[ran_before:] == [] and len(project.again) == 1 and gate._MERGED == []
        await _discarded(h)


def _no_declaration_read_yet(monkeypatch) -> None:
    monkeypatch.setattr(activities, "_DECLARED", {})
    monkeypatch.setattr(activities, "_DECLARATIONS_BEING_READ", set())


async def test_a_look_never_waits_for_the_declaration(monkeypatch):
    """The same look reads the checks a merge waits for. A declaration that is slow to read is not
    said at this look, is read by one thread however many jobs look, and is said once it is in."""
    in_now, reads = threading.Event(), []

    def slow(project, pr):
        reads.append(project)
        in_now.wait(30)
        return "as declared"

    _no_declaration_read_yet(monkeypatch)
    monkeypatch.setattr(activities, "_the_declaration_now", slow)
    monkeypatch.setattr(activities, "_DECLARED_IN", 0.05)

    assert await activities._the_declaration_at_a_look("rooms", PR) == ""
    assert await activities._the_declaration_at_a_look("rooms", PR) == ""
    assert reads == ["rooms"]

    in_now.set()

    async def said():
        return await activities._the_declaration_at_a_look("rooms", PR)

    assert await gate._until("the declaration read", said, tries=200) == "as declared"
    assert reads == ["rooms"]


async def test_the_looks_of_a_project_share_one_read_until_it_is_old(monkeypatch):
    declared = iter(["one", "two"])
    _no_declaration_read_yet(monkeypatch)
    monkeypatch.setattr(activities, "_the_declaration_now", lambda project, pr: next(declared))

    async def look() -> str:
        return await activities._the_declaration_at_a_look("rooms", PR)

    assert [await look(), await look()] == ["one", "one"]
    monkeypatch.setattr(activities, "_DECLARED_FOR", 0.0)
    assert await look() == "two"


async def test_a_read_given_up_before_it_began_does_not_silence_the_looks_after_it(monkeypatch):
    """With every thread of the worker busy, the read is still waiting for one when the look stops
    waiting: it is taken out of the queue and never runs. The next look reads."""
    reads = []

    async def never_given_a_thread(read, *args):
        await asyncio.sleep(3600)

    def declared(project, pr):
        reads.append(project)
        return "as declared"

    _no_declaration_read_yet(monkeypatch)
    monkeypatch.setattr(activities, "_the_declaration_now", declared)
    monkeypatch.setattr(activities, "_DECLARED_IN", 0.05)
    with monkeypatch.context() as busy:
        busy.setattr(activities.asyncio, "to_thread", never_given_a_thread)
        assert await activities._the_declaration_at_a_look("rooms", PR) == ""
        assert reads == []

    assert await activities._the_declaration_at_a_look("rooms", PR) == "as declared"
    assert reads == ["rooms"]


async def test_a_look_that_is_cancelled_before_its_read_began_leaves_no_mark(monkeypatch):
    async def never_given_a_thread(read, *args):
        await asyncio.sleep(3600)

    _no_declaration_read_yet(monkeypatch)
    monkeypatch.setattr(activities, "_the_declaration_now", lambda project, pr: "as declared")
    with monkeypatch.context() as busy:
        busy.setattr(activities.asyncio, "to_thread", never_given_a_thread)
        look = asyncio.ensure_future(activities._the_declaration_at_a_look("rooms", PR))
        await asyncio.sleep(0.05)
        look.cancel()
        with pytest.raises(asyncio.CancelledError):
            await look

    assert await activities._the_declaration_at_a_look("rooms", PR) == "as declared"


async def test_the_real_look_says_what_the_project_declares_now(tmp_path, monkeypatch):
    """THE ACTIVITY ITSELF, on a forge that is a directory: every look carries the digest of the
    declaration, which is what a waiting job is decided again on."""
    from beeverforge.adapters.forge.local import LocalForge

    local = LocalForge("rooms", str(tmp_path), db_path=tmp_path / "board.db")
    _no_declaration_read_yet(monkeypatch)
    monkeypatch.setattr(activities, "ProjectRegistry", lambda: SimpleNamespace(get=lambda n: n))
    monkeypatch.setattr(activities, "_forge_for", lambda project: local)
    monkeypatch.setattr(activities, "_the_declaration_now", lambda project, pr: "as declared")

    got = await activities.read_ci_checks(MergeCheckInput(project="rooms", pr_url="1"))

    assert got.decided_with == "as declared" and got.verdict == "none"


async def test_the_look_reads_the_manifest_as_it_is_on_disk_now(tmp_path, monkeypatch):
    manifest = tmp_path / ".beeverforge" / "project.yaml"
    manifest.parent.mkdir()
    declared = Declared(name="rooms", repo_path=str(tmp_path), tracker={"kind": "github"})
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda _name: declared))
    monkeypatch.setattr(activities, "_forge_for", lambda _project: FakeForge())

    async def look(listed: str) -> str:
        manifest.write_text(f"validate:\n  test: 'true'\ntest_inventory: {listed}\n")
        return await asyncio.to_thread(activities._the_declaration_now, "rooms", PR)

    one = await look("ls")
    assert one and await look("ls") == one
    assert await look("ls tests") not in ("", one)


def test_the_digest_is_of_the_declaration_and_the_version(monkeypatch):
    declared = Manifest(merge_policy="auto", validate={"test": "true"}, test_inventory="ls")
    same = Manifest(merge_policy="auto", validate={"test": "true"}, test_inventory="ls")
    one = decided_with(declared)

    assert one and decided_with(same) == one
    assert decided_with(declared.model_copy(update={"test_inventory": "ls t"})) != one
    monkeypatch.setattr(beeverforge, "__version__", "99.0.0")
    assert decided_with(declared) != one


# ── (c) the person's way out ────────────────────────────────────────────────────────────────────

async def test_a_persons_review_answer_decides_again_and_the_factory_merges(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = project.shape.full_list
        assert gate._MERGED == []

        await answer_merge_gate(h, "review", "", "ana")
        done = await asyncio.wait_for(h.result(), timeout=60)

    [read] = project.again
    assert read.auto_merge is True
    assert done.state is JobState.MERGED and gate._MERGED == [PR]


async def _read_again_by_a_person(env, project, h) -> RunResult:
    """A person asks for a review at the gate: what the reading came to."""
    await answer_merge_gate(h, "review", "", "ana")

    async def read():
        return len(project.again) == 1

    await gate._until("the review a person asked for", read, tries=1200)
    return project.again[0]


async def test_the_re_read_reads_the_declared_list_and_the_merge_stays_held(env, project):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        ran_before = len(project.ran)

        read = await _read_again_by_a_person(env, project, h)

        assert project.shape.short_list in project.ran[ran_before:]
        assert [(n.found, n.collected) for n in read.named_tests] == [(True, False)]
        assert read.auto_merge is False and read.held_by.kind == "not-proven"
        assert project.reviews == 2 and gate._MERGED == []
        await _held_for_a_person(h)
        await _discarded(h)


async def test_a_project_with_no_declared_list_is_read_again_without_its_setup(env, project):
    """With nothing to look a test up in, a re-read prepares nothing and merges on what it finds."""
    project.policy, project.inventory = "human", None
    project.setup = ["true # prepared"]
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.policy = "auto"
        ran_before = len(project.ran)

        await answer_merge_gate(h, "review", "", "ana")
        done = await asyncio.wait_for(h.result(), timeout=60)

    assert "true # prepared" not in project.ran[ran_before:]
    [read] = project.again
    assert [(n.found, n.collected) for n in read.named_tests] == [(True, None)]
    assert done.state is JobState.MERGED and gate._MERGED == [PR]


async def test_a_setup_that_moves_the_checkout_gets_nothing_read_again(env, project):
    """Preparing the checkout may not move it off the commit a person asked about: a verdict would
    be published on a commit nobody read. No reviewer is called and nothing is decided."""
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.setup = ["git -c user.name=setup -c user.email=setup@example.invalid "
                         "commit -q --allow-empty -m moved-by-the-setup"]
        reviews = project.reviews

        read = await _read_again_by_a_person(env, project, h)

        assert project.reviews == reviews, "the reviewer was called on a commit the setup made"
        assert read.review is None and read.code_changed is False and not read.auto_merge
        assert read.named_tests is None and gate._MERGED == []
        await _held_for_a_person(h)
        await _discarded(h)


@pytest.mark.parametrize("broken", ["the list's command", "the setup"])
async def test_a_list_a_re_read_cannot_read_holds_and_no_test_counts_as_run(env, project, broken):
    async with _worker(env):
        h = await gate._start(env.client)
        await _held_for_a_person(h)
        project.inventory = "false" if broken == "the list's command" else project.shape.full_list
        project.setup = ["false"] if broken == "the setup" else []

        read = await _read_again_by_a_person(env, project, h)

        assert [(n.found, n.collected) for n in read.named_tests] == [(None, None)]
        assert plan_of(read.model_copy(update={"proofs": project.first.proofs})).proven == ()
        assert read.auto_merge is False and read.held_by.kind == "not-proven"
        assert read.review.decision == "approved" and project.reviews == 2 and gate._MERGED == []
        await _held_for_a_person(h)
        await _discarded(h)
