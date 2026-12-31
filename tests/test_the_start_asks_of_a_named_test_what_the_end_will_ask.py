"""The check before a card starts asks of each named test what the end of its run will ask.

The end counts a named test only if a gate that passed runs the kind of file it is, and if the
project's own list of its tests, where it names files of that kind, names it. What of that is known
before the run is asked at the start, by the same rule: the gates at the door, and the list at the
base once a workspace has read it, before the builder is launched.

Real parts: `rehearsal.verify`, the door before the lane, and the real runner on a real git
repository and the worktree box; the forge, the tracker, the builder and the model are doubles.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, replace
from pathlib import Path

import a_job_workflow_on_a_test_queue as engine
import pytest
import test_a_card_is_rehearsed_before_the_lane as lane
import test_a_merge_held_by_what_the_factory_computed_is_decided_again as beds
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import (
    AcceptanceCriterion,
    JobState,
    Manifest,
    RunResult,
    Ticket,
    refinement,
)
from beeverforge.contracts import stop as stops
from beeverforge.orchestrator.merge_policy import plan_of
from beeverforge.product import contract
from beeverforge.review.plan import NAMED_NOT_RUN
from beeverforge.runtime import ready, rehearsal
from beeverforge.runtime.temporal import activities
from beeverforge.runtime.temporal.io import JobParams, PreflightInput, PreflightVerdict, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import the_git_bed
from tests.a_product_with_its_context import a_runner

pytestmark = pytest.mark.the_door
git_bed = the_git_bed.git_bed
world = lane.world

#: Two stacks: each with its own runner, and a test of the other's kind that nothing runs.
STACKS = {
    "python": (("test: pytest -q",), "tests/test_rooms.py", "web/rooms.spec.ts"),
    "javascript": (("web: npx vitest run",), "src/rooms.test.ts", "checks/test_rooms.py"),
}


def _card(proof: str = "test") -> Ticket:
    return Ticket(id="#12", title="List the rooms", objective="list them", repo="o/rooms",
                  acceptance_criteria=[AcceptanceCriterion(text="the rooms are listed",
                                                           verified_by=proof)])


def _verified(card: Ticket, check: str, gates) -> rehearsal.Verified:
    plan = rehearsal.parse({"plan": [{"criterion": 1, "creates": [], "changes": [], "reads": [],
                                      "check": check}], "missing": []})
    reach = contract.Reach(code=lambda p: True, code_commit="c0ffee", gates=gates)
    return rehearsal.verify(plan, card, reach)


@pytest.mark.parametrize("stack", sorted(STACKS))
def test_a_test_the_plan_names_that_no_gate_runs_is_the_factorys(stack):
    gates, runnable, unrun = STACKS[stack]

    held = _verified(_card(), f"new test: {unrun}", gates)

    assert not held.ok
    assert [(m.kind, m.criterion, m.cause, m.who) for m in held.missing] == [
        (contract.NEED_TEST_NOT_RUN, 1, *rehearsal.ITS_OWN)]
    assert all(rehearsal.its_own(m) for m in held.routed)
    assert _verified(_card(), f"new test: {runnable}", gates).ok


@pytest.mark.parametrize("stack", sorted(STACKS))
def test_a_test_the_card_names_that_no_gate_runs_is_the_cards_need(stack):
    gates, runnable, unrun = STACKS[stack]

    held = _verified(_card(f"new test: {unrun}"), f"new test: {unrun}", gates)

    assert [(m.kind, m.cause, m.who) for m in held.missing] == [
        (contract.NEED_TEST_NOT_RUN, refinement.CARD_CONTENT, contract.TECH_LEAD)]
    assert unrun in contract.said(held.missing[0], "pt-BR")
    assert _verified(_card(f"new test: {runnable}"), f"new test: {runnable}", gates).ok


def test_a_gate_that_hides_its_runner_may_run_any_kind():
    assert _verified(_card(), "new test: web/rooms.spec.ts", ("test: make check",)).ok


def _unseen(held: rehearsal.Verified) -> list[str]:
    return [m.kind for m in held.missing if m.kind in contract.UNSEEN_TESTS]


@pytest.mark.parametrize("written", [
    "tests/test_rooms.py, tests/test_halls.py",     # a list: the comma follows the path
    "tests/test_rooms.py.",                         # the full stop of a sentence
    "tests/rooms",                                  # a folder: the kind of file cannot be told
    "tests/rooms/",
])
def test_what_follows_a_path_in_the_cards_words_is_no_kind_of_file(written):
    gates = STACKS["python"][0]

    held = _verified(_card(f"new test: {written}"), "new test: tests/test_rooms.py", gates)

    assert _unseen(held) == []


def test_a_test_no_gate_runs_is_named_without_what_follows_it():
    gates = STACKS["python"][0]

    held = _verified(_card("new test: web/rooms.spec.ts, web/halls.spec.ts"),
                     "new test: tests/test_rooms.py", gates)

    assert _unseen(held) == [contract.NEED_TEST_NOT_RUN]
    [item] = [m for m in held.missing if m.kind in contract.UNSEEN_TESTS]
    assert dict(item.what)["test"] == "web/rooms.spec.ts"


# ── the door ────────────────────────────────────────────────────────────────────────────────────

UNRUN = "web/rounding.spec.ts"


def test_a_card_whose_plan_names_a_test_no_gate_runs_does_not_take_the_lane(world):
    world.project = world.project.model_copy(update={"door": "gate"})
    world.model.answer = lane.answer(lane.step(creates=[UNRUN], check=f"new test: {UNRUN}"))
    ref = lane.queued(world)

    lane.door(world, ref)

    verdict = ready.latest(world.project, ref)
    assert not verdict.ready and verdict.cause == refinement.PLATFORM_CAPABILITY
    assert [m["kind"] for m in verdict.missing] == [contract.NEED_TEST_NOT_RUN]
    assert not world.asked, "the factory's own is never put to the product owner"


def test_a_test_the_card_names_is_refused_at_the_door_in_shadow_too_with_no_model(world):
    ref = lane.queued(world, front=f'---\nproves_with: ["new test: {UNRUN}"]\n---\n\n')

    out = lane.door(world, ref)

    verdict = ready.latest(world.project, ref)
    assert not out.ok and not world.model.prompts
    assert not verdict.ready and verdict.cause == refinement.CARD_CONTENT
    assert [m["kind"] for m in verdict.missing] == [contract.NEED_TEST_NOT_RUN]


# ── the run: what needs the list at the base ────────────────────────────────────────────────────

LEFT_OUT = {"python": "tests/test_left_out.py", "javascript": "src/left_out.test.ts"}


class Counted(beds.Builder):
    launched = 0

    def execute(self, **given):
        self.launched += 1
        return super().execute(**given)


@pytest.fixture(params=sorted(beds.SHAPES))
def project(request, tmp_path, git_bed):  # noqa: F811 — the fixture's name
    shape = beds.SHAPES[request.param]
    left_out = LEFT_OUT[request.param]
    made = beds.Project(replace(shape, before={**shape.before, left_out: "// here already\n"}),
                        tmp_path, git_bed)
    made.left_out = left_out
    return made


def _job(project, proof: str = "test"):
    runner = project.runner()
    runner.agent = Counted(project.shape)
    runner.forge.pr_for_head = lambda head, repo="": ""
    runner.tracker.ticket = runner.tracker.ticket.model_copy(update={
        "acceptance_criteria": [AcceptanceCriterion(text=beds.CRITERION, verified_by=proof)]})
    return runner, runner.run("#12", names_tests=True)


def test_a_test_already_there_that_the_list_leaves_out_stops_before_the_builder(project):
    runner, result = _job(project, f"new test: {project.left_out}")

    assert runner.agent.launched == 0 and not result.pr_url
    assert result.state is JobState.NEEDS_REFINEMENT
    assert result.refinement_cause == refinement.CARD_CONTENT
    assert result.stop.code == stops.NOT_READY and project.left_out in result.note


def test_a_test_the_card_names_that_no_gate_runs_stops_a_card_already_past_its_door(project):
    unrun = "checks/rooms.feature"
    project.shape = replace(project.shape, gates={"test": "true # pytest"} if "rooms.py" in
                            project.shape.before else {"test": "true # npx vitest run"})

    runner, result = _job(project, f"new test: tests/{unrun}")

    assert runner.agent.launched == 0 and result.state is JobState.NEEDS_REFINEMENT


def test_a_test_the_run_will_write_is_not_held_at_the_start(project):
    """The list names files of that kind and not the one to come: only the run can answer."""
    runner, result = _job(project)

    assert runner.agent.launched == 1 and result.pr_url
    assert plan_of(result).not_proven == ((0, NAMED_NOT_RUN),), "the end answers as it did"


def test_a_list_that_names_no_file_of_the_kind_holds_nothing_at_either_end(project):
    project.inventory = "printf '%s\\n' notes/other.feature"

    runner, result = _job(project)

    assert runner.agent.launched == 1 and result.state is JobState.DONE and runner.forge.merged


def test_a_project_with_no_list_starts_as_before(project):
    project.inventory = None

    runner, result = _job(project, f"new test: {project.left_out}")

    assert runner.agent.launched == 1 and result.pr_url


# ── a test only the plan names: the factory's own, found in the run ──────────────────────────────

#: Two shapes of a project: a test already there that its list leaves out, and how it lists.
SHAPES = {
    "python": ("tests/test_rounding_1.py", "tests/test_other.py", "true # pytest"),
    "javascript": ("src/rounding_1.test.ts", "src/other.test.ts", "true # npx vitest run"),
}
LIST = "tests/listed.txt"


@dataclass
class Planned:
    """A card queued on a made-up project whose plan names a test already in the tree as the check
    of its criterion, run by the real runner and ended the way its worker ends it."""

    world: object
    named: str
    gate: str
    tmp: Path
    ref: str = ""
    builder: object = None
    runs: int = 0

    def door(self):
        lane._board(self.world).set_column(issue=f"#{self.ref}", issue_url="", name="TO-DO")
        return lane.door(self.world, self.ref)

    def run(self):
        class Built(lane._Builder):
            launched = 0

            def execute(self, **given):
                self.launched += 1
                return super().execute(**given)

        self.runs += 1
        self.builder = Built()
        ticket = lane._tracker(self.world).get_ticket(self.ref)
        runner = a_runner(self.world.code, ticket, self.builder, self.tmp / str(self.runs),
                          project=self.world.project)
        runner.tracker = lane._tracker(self.world)
        runner.manifest = Manifest(validate={"test": self.gate}, test_inventory=f"cat {LIST}")
        result = runner.run(ticket.id)
        name, event = self.world.project.name, f"run-{self.runs}"
        return activities._refused_as_a_start(name, self.ref, activities._the_worker_applies(
            name, self.ref, event, result))


def _planned(world, tmp_path, monkeypatch, shape: str, *, door: str = "gate", **step) -> Planned:
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    named, other, gate = SHAPES[shape]
    lane._commit(world.code, named, "", "a test file")
    lane._commit(world.code, LIST, other + "\n", "the list")
    if shape == "javascript":
        lane._commit(world.code, ".beeverforge/project.yaml",
                     "version: 1\nbase_branch: main\nvalidate:\n  test: npx vitest run\n", "js")
    lane._git(world.code, "clone", "-q", "--bare", str(world.code), str(tmp_path / "origin.git"))
    lane._git(world.code, "remote", "add", "origin", str(tmp_path / "origin.git"))
    world.project = world.project.model_copy(update={"door": door})
    made = {"creates": ["src/invoices/rounding.py"], "check": f"new test: {named}", **step}
    world.model.answer = lane.answer(lane.step(**made))
    planned = Planned(world, named, gate, tmp_path / "runs")
    planned.ref = lane.queued(world)
    assert planned.door().ok
    return planned


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_the_factorys_own_found_in_the_run_ends_the_job_as_a_start_refused(
        world, tmp_path, monkeypatch, shape):
    planned = _planned(world, tmp_path, monkeypatch, shape)

    result = planned.run()

    assert planned.builder.launched == 0 and not result.pr_url
    assert result.state is JobState.SKIPPED and result.stop.code == stops.NOT_READY, result.note
    assert lane._column(world, planned.ref) == "backlog", lane.comments(world, planned.ref)
    verdict = ready.latest(world.project, planned.ref)
    assert not verdict.ready and verdict.cause == refinement.PLATFORM_CAPABILITY
    assert [m["kind"] for m in verdict.missing] == [contract.NEED_TEST_NOT_LISTED]
    assert not world.asked, "the factory's own is never put to the product owner"
    asked_the_model = len(world.model.prompts)

    again = planned.door()

    assert not again.ok and len(world.model.prompts) == asked_the_model
    assert len([t for t in world.told if planned.named in t]) == 1, world.told

    lane._commit(world.code, LIST, planned.named + "\n", "the list names it now")

    assert planned.door().ok
    assert planned.run().state is not JobState.SKIPPED and planned.builder.launched == 1


@pytest.mark.parametrize("shape", sorted(SHAPES))
@pytest.mark.parametrize("written", ["the test", "the declaration", "the list"])
def test_what_the_run_may_change_is_not_held_at_the_start(
        world, tmp_path, monkeypatch, shape, written):
    named = SHAPES[shape][0]
    path = {"the test": named, "the declaration": ".beeverforge/project.yaml", "the list": LIST}
    planned = _planned(world, tmp_path, monkeypatch, shape,
                       changes=["src/invoices/totals.py", path[written]])

    result = planned.run()

    assert planned.builder.launched == 1, result.note
    assert ready.latest(world.project, planned.ref).ready


@pytest.mark.parametrize("shape", sorted(SHAPES))
def test_shadow_holds_nothing_of_a_test_only_the_plan_names(world, tmp_path, monkeypatch, shape):
    planned = _planned(world, tmp_path, monkeypatch, shape, door="shadow")

    planned.run()

    assert planned.builder.launched == 1


def test_a_card_an_admin_started_as_it_is_is_not_refused_in_its_run(world, tmp_path, monkeypatch):
    planned = _planned(world, tmp_path, monkeypatch, "python")
    ready.record(world.project, replace(ready.latest(world.project, planned.ref),
                                        kind=ready.FORCED, at=""))

    planned.run()

    assert planned.builder.launched == 1


@pytest.mark.owns_its_engine
async def test_a_job_its_run_refused_as_a_start_ends_without_parking():
    """The lane is the next card's: the job completes, and nothing waits for a person."""

    @activity.defn(name="run_job")
    async def refused(inp: RunJobInput) -> RunResult:
        return RunResult(ticket_id=inp.issue, state=JobState.SKIPPED,
                         stop=stops.of(stops.NOT_READY),
                         not_ready_missing=[{"needed": "a test the end can count"}])

    @activity.defn(name="preflight_check")
    async def fit(inp: PreflightInput) -> PreflightVerdict:
        return PreflightVerdict(verdict="fit")

    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        async with Worker(env.client, task_queue=engine.TQ, workflows=[JobWorkflow],
                          activities=[fit, refused, engine.mock_stop_job]):
            handle = await engine._start(env.client,
                                         JobParams(project="p", issue="12", promote=False))
            result = await asyncio.wait_for(handle.result(), timeout=60)
    finally:
        await env.shutdown()

    assert result.state is JobState.SKIPPED and result.not_ready_missing
