"""A card that waits for a person holds no place in its project's lane (ADR-0065).

Measured on three products over ten days, while cards were waiting to be built: the lane of one was
held by a card that waited for a person 40 to 53 per cent of the time, more than it was building.

What is held here, on the REAL `JobWorkflow`, the real activity that gives a place and the real
doors that start a card: the lane counts the jobs that work; a card that does not depend on the
waiting one starts, one that does still waits; whoever is answered takes the next place free, before
new cards, and the lane is never run over; and a job that was already waiting when this was
installed replays and is counted the new way.

The engine is Temporal's time-skipping test server, which keeps no list of what runs, so the list
is `World`'s: the ids it started and the engine says run. Everything asked of a job is asked of it.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from gate_answers import SEAL_CHECK, answer_merge_gate, approve_prod
from temporalio import activity, workflow
from temporalio.client import WorkflowExecutionStatus, WorkflowHistory
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError, ApplicationErrorCategory
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import (
    Interceptor,
    Replayer,
    UnsandboxedWorkflowRunner,
    Worker,
    WorkflowInboundInterceptor,
)

from beeverforge.contracts import DecisionOption, DecisionRequest, JobState, RunResult
from beeverforge.contracts.checks import REPAIR, WAIT, CiDecision
from beeverforge.runtime import lane_places
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    HoldSyncInput,
    MergeCheckInput,
    PrEndingInput,
    PromoteInput,
    PrSeen,
    ReleaseInput,
    RunJobInput,
    StartJobsInput,
)
from beeverforge.runtime.temporal.vocabulary import ASKED, HELD, WAITING
from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow
from tests.a_job_workflow_on_a_test_queue import mock_refresh_knowledge

TQ = "test-a-place-in-the-lane"
FIXTURES = Path(__file__).parent / "fixtures" / "histories_before_a_waiting_job_held_no_place"

#: this file starts its own engine and throws it away (`conftest.OWNS_ITS_ENGINE`)
owns = pytest.mark.owns_its_engine


class World:
    """What runs, what each card's run comes to, and what the factory did, in order."""

    def __init__(self) -> None:
        self.client = None
        self.ids: list[str] = []
        self.ends = {}                                # card → what its run hands back
        self.builds: dict[str, asyncio.Event] = {}    # card → held until set
        self.ci: dict[str, CiDecision] = {}
        self.merged: set[str] = set()
        self.did: list[str] = []

    async def list_workflows(self, query: str):
        for wf_id in self.ids:
            described = await self.client.get_workflow_handle(wf_id).describe()
            if described.status == WorkflowExecutionStatus.RUNNING:
                yield SimpleNamespace(id=wf_id, workflow_type="JobWorkflow")

    def get_workflow_handle(self, wf_id: str, **kw):
        return self.client.get_workflow_handle(wf_id, **kw)

    async def start_workflow(self, name, params, *, id, task_queue, **_kw):  # noqa: A002
        self.ids.append(id)
        return await self.client.start_workflow(JobWorkflow.run, params, id=id, task_queue=TQ)


W = World()


def _pr(card: str) -> str:
    return f"https://forge.example/pr/{card}"


def _card(pr: str) -> str:
    return pr.rsplit("/", 1)[-1]


@activity.defn(name="run_job")
async def runs(inp: RunJobInput) -> RunResult:
    W.did.append(f"build {inp.issue}")
    if inp.issue in W.builds:
        await W.builds[inp.issue].wait()
    ends = W.ends.get(inp.issue)
    if callable(ends):
        ends = ends(inp)
    return ends or RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=_pr(inp.issue))


@activity.defn(name="check_pr_status")
async def status(inp: MergeCheckInput) -> str:
    return "merged" if _card(inp.pr_url) in W.merged else "open"


@activity.defn(name="the_pr_ending")
async def ending(inp: PrEndingInput) -> PrSeen:
    """The real one's bargain: it fails while nothing changed, and the engine asks again."""
    if _card(inp.pr_url) in W.merged:
        return PrSeen(status="merged")
    raise ApplicationError("still open", type="StillTheSame",
                           category=ApplicationErrorCategory.BENIGN)


@activity.defn(name="pr_ended_by")
async def ended_by(inp) -> dict:
    return {"who": "somebody", "by_the_factory": False}


@activity.defn(name="read_ci_checks")
async def checks(inp: MergeCheckInput) -> CiDecision:
    return W.ci.get(_card(inp.pr_url), CiDecision(verdict="success", action=WAIT))


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp: MergeCheckInput) -> str:
    return "blocked"


@activity.defn(name="merge_pr_saying_why")
async def merges(inp: MergeCheckInput) -> str:
    W.did.append(f"merge {_card(inp.pr_url)}")
    W.merged.add(_card(inp.pr_url))
    return ""


@activity.defn(name="adjust_pr")
async def adjusts(inp: AdjustInput) -> RunResult:
    W.did.append(f"adjust {inp.issue}")
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False)


@activity.defn(name="repair_ci")
async def repairs(inp: CiRepairInput) -> RunResult:
    W.did.append(f"repair {inp.issue}")
    W.ci[inp.issue] = CiDecision(verdict="success", action=WAIT)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False)


@activity.defn(name="promote_staging")
async def stages(inp: PromoteInput) -> RunResult:
    W.did.append(f"stage {inp.issue}")
    return RunResult(ticket_id=inp.issue, state=JobState.AWAITING_PROD_APPROVAL)


@activity.defn(name="release_prod")
async def releases(inp: ReleaseInput) -> RunResult:
    W.did.append(f"release {inp.issue}")
    return RunResult(ticket_id=inp.issue, state=JobState.DONE)


@activity.defn(name="settle_ticket")
async def settles(inp: HoldSyncInput) -> str:
    W.did.append(f"settle {inp.issue} {inp.state}")
    return inp.state


@activity.defn(name="mark_needs_action")
async def marks(inp: HoldSyncInput) -> str:
    return ""


@activity.defn(name="diagnose_impediment")
async def diagnoses(inp: HoldSyncInput) -> bool:
    return False


@activity.defn(name="fetch_ticket_title")
async def titles(inp) -> str:
    return "a card"


@workflow.defn(name="DeployWatchWorkflow", sandboxed=False)
class NoDeployToWatch:
    """What a merge starts beside the job: one the engine cannot run holds its clock still."""

    @workflow.run
    async def run(self, inp) -> None:
        return None


MOCKS = [SEAL_CHECK, act.take_a_place, runs, status, checks, mergeable, merges, adjusts, repairs,
         stages, releases, settles, marks, diagnoses, titles, ending, ended_by,
         mock_refresh_knowledge]


@pytest.fixture
async def env(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    W.__init__()
    W.client = e.client
    shop = SimpleNamespace(name="shop", lane=1, language="en", adjust_passes=2, tracker=None)
    other = SimpleNamespace(name="other", lane=1, language="en", adjust_passes=2, tracker=None)
    monkeypatch.setattr(act, "engine_client", lambda: W)
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(
        list=lambda: [shop, other], get=lambda name: {"shop": shop, "other": other}[name]))
    monkeypatch.setattr(act, "_resolved_image", lambda *_a, **_kw: "an-image")
    monkeypatch.setattr("beeverforge.runtime.claims.shared_board", lambda project: False)
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "3")
    monkeypatch.setattr(act, "ApplicationError", act.ApplicationError)
    try:
        yield e
    finally:
        await e.shutdown()


def _worker(env, **kw):
    return Worker(env.client, task_queue=TQ, activities=MOCKS, **kw,
                  workflows=[JobWorkflow, KnowledgeRefreshWorkflow, NoDeployToWatch])


async def _picked_up(*cards: str, project: str = "shop") -> list[str]:
    """What one tick of the pickup starts of `cards`: the lane's cut, then the start."""
    let = await act._within_the_projects_lane(project, list(cards))
    return await act.start_jobs(StartJobsInput(project=project, issues=let, sandbox="container"))


def _job(card: str, project: str = "shop"):
    return W.client.get_workflow_handle(f"beeverforge-{project}-{card}")


async def _later(env, minutes: int) -> None:
    """The clock goes on a minute at a time: a pull request is asked about each minute, and a jump
    over many of them outlasts the engine's answer."""
    for _ in range(minutes):
        await env.sleep(timedelta(minutes=1))
        await asyncio.sleep(0.05)


async def _until(what: str, check, tries: int = 300):
    for _ in range(tries):
        if got := await check():
            return got
        await asyncio.sleep(0.05)
    raise AssertionError(f"never saw: {what} — {W.did}")


async def _stands(card: str, place: str, project: str = "shop") -> None:
    async def is_() -> bool:
        return (await _job(card, project).query("place"))["place"] == place
    await _until(f"#{card} {place}", is_)


def _forget_the_places_given() -> None:
    """The three minutes a place just given is kept on file have passed."""
    lane_places._path().unlink(missing_ok=True)


def _another_card_takes_the_lane() -> None:
    """#2 begins: its place is written down as it starts. No job of it runs, because the engine's
    clock does not go on while a build does."""
    assert lane_places.take("beeverforge-shop-2", "shop", "2", allowed=lambda _given: "") == ""


def _stopped(inp: RunJobInput) -> RunResult:
    """A card's first run stops on a question a person decides; the next one opens its change."""
    if inp.attempt:
        return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=_pr(inp.issue))
    return RunResult(ticket_id=inp.issue, state=JobState.BLOCKED, note="which way?",
                     decision=DecisionRequest(stage="plan", question="which way?", options=[
                         DecisionOption(key="a", label="this way"),
                         DecisionOption(key="b", label="that way")]))


# ── the lane goes on past a card that waits ─────────────────────────────────────────────────────

@owns
async def test_a_card_held_at_its_merge_leaves_the_lane_to_the_next(env):
    async with _worker(env):
        assert await _picked_up("1", "2") == ["1"], "a lane of one starts one card"
        await _stands("1", WAITING)
        _forget_the_places_given()
        assert await _picked_up("2", "3") == ["2"]
        W.builds["3"] = asyncio.Event()
        await _stands("2", WAITING)


@owns
async def test_a_card_stopped_for_a_decision_leaves_the_lane_to_the_next(env):
    W.ends["1"] = _stopped
    async with _worker(env):
        assert await _picked_up("1") == ["1"]
        await _stands("1", WAITING)
        _forget_the_places_given()
        assert await _picked_up("2") == ["2"]


@owns
async def test_a_card_at_work_holds_the_lane_and_so_does_one_whose_checks_still_run(env):
    W.builds["1"] = asyncio.Event()
    W.ci["1"] = CiDecision(verdict="pending", action=WAIT)
    async with _worker(env):
        await _picked_up("1")
        await _until("the build", _said("build 1"))
        _forget_the_places_given()
        assert await _picked_up("2") == []
        W.builds["1"].set()

        async def at_the_gate():
            return await _job("1").query("awaiting_merge")
        await _until("the merge gate", at_the_gate)
        assert (await _job("1").query("place"))["place"] == HELD
        assert await _picked_up("2") == []


def _said(what: str):
    async def is_() -> bool:
        return what in W.did
    return is_


# ── whoever is answered takes the next place, before new cards, and never beyond the lane ───────

@owns
async def test_an_answered_card_waits_for_the_place_and_takes_it_before_a_new_one(env):
    W.ends["1"] = _stopped
    W.builds["2"] = asyncio.Event()
    async with _worker(env):
        await _picked_up("1")
        await _stands("1", WAITING)
        _forget_the_places_given()
        await _picked_up("2")
        await _until("#2 being built", _said("build 2"))
        _forget_the_places_given()

        await _job("1").signal("act_on_impediment", args=["resume", "a"])
        await _stands("1", ASKED)
        said = await _job("1").query("awaiting_action")
        assert said["kind"] == "waiting_its_turn" and said["acting"]["who"] == "factory", said
        assert W.did.count("build 1") == 1, "it went back to work beside the card in the lane"

        # #2 comes to its merge and gives the place up: a new card does not take it
        W.builds["2"].set()
        await _stands("2", WAITING)
        assert await act._within_the_projects_lane("shop", ["3"]) == []
        assert await act.start_jobs(StartJobsInput(
            project="shop", issues=["3"], sandbox="container")) == []
        await _later(env, 2)
        await _until("#1 going back to work", _twice("build 1"))


def _twice(what: str):
    async def is_() -> bool:
        return W.did.count(what) == 2
    return is_


@owns
async def test_a_merge_a_person_orders_asks_for_no_place(env):
    W.builds["2"] = asyncio.Event()
    async with _worker(env):
        await _picked_up("1")
        await _stands("1", WAITING)
        _forget_the_places_given()
        await _picked_up("2")
        await _until("#2 being built", _said("build 2"))
        await answer_merge_gate(_job("1"), "merge", "", "somebody")
        await _until("the merge", _said("merge 1"))


@owns
@pytest.mark.parametrize("what", ["adjust", "repair"])
async def test_a_pass_on_a_waiting_pull_request_waits_for_a_place_too(env, what):
    async with _worker(env):
        await _picked_up("1")
        await _stands("1", WAITING)
        _forget_the_places_given()
        _another_card_takes_the_lane()
        if what == "adjust":
            await answer_merge_gate(_job("1"), "adjust", "say it shorter", "somebody")
        else:
            W.ci["1"] = CiDecision(verdict="failure", action=REPAIR, checks=["build"])
            await _later(env, 3)
        await _stands("1", ASKED)
        gate = await _job("1").query("awaiting_merge")
        assert "waits for a place" in gate["cannot_hear"] and f"{what} 1" not in W.did

        _forget_the_places_given()
        await _later(env, 2)
        await _until(f"the {what}", _said(f"{what} 1"))
        await _later(env, 5)
        await _stands("1", WAITING)


@owns
async def test_a_release_gives_the_lane_back_while_it_waits_and_takes_a_place_to_go_out(env):
    W.ends["1"] = lambda inp: RunResult(ticket_id="1", state=JobState.MERGED, pr_url=_pr("1"),
                                        environments=["staging", "prod"])
    W.merged.add("1")
    async with _worker(env):
        await _picked_up("1")
        await _later(env, 10)       # its last steps before the gate
        await _stands("1", WAITING)
        _forget_the_places_given()
        assert await act._within_the_projects_lane("shop", ["2"]) == ["2"]
        _another_card_takes_the_lane()
        await approve_prod(_job("1"), "1.0", "somebody")
        await _stands("1", ASKED)
        assert "release 1" not in W.did
        _forget_the_places_given()
        await _later(env, 2)
        await _until("the release", _said("release 1"))


@owns
async def test_a_card_set_aside_while_it_waits_for_its_turn_is_not_built(env):
    W.ends["1"] = _stopped
    W.builds["2"] = asyncio.Event()
    async with _worker(env):
        await _picked_up("1")
        await _stands("1", WAITING)
        _forget_the_places_given()
        await _picked_up("2")
        await _until("#2 being built", _said("build 2"))
        _forget_the_places_given()
        await _job("1").signal("act_on_impediment", args=["resume", "a"])
        await _stands("1", ASKED)
        await _job("1").signal("act_on_impediment", args=["skip", ""])
        done = await _job("1").result()
    assert done["state"] == "skipped" and W.did.count("build 1") == 1, done


@owns
async def test_a_pull_request_that_ends_while_its_pass_waits_ends_the_job(env):
    async with _worker(env):
        await _picked_up("1")
        await _stands("1", WAITING)
        _forget_the_places_given()
        _another_card_takes_the_lane()
        await answer_merge_gate(_job("1"), "adjust", "say it shorter", "somebody")
        await _stands("1", ASKED)
        W.merged.add("1")
        await _later(env, 2)
        done = await _job("1").result()
    assert done["state"] == "merged" and "adjust 1" not in W.did, done


# ── the jobs that run when this is installed ────────────────────────────────────────────────────

RECORDED = sorted(FIXTURES.glob("*.json"))


async def _replayed(path: Path) -> JobWorkflow:
    """The job of a history the code BEFORE this recorded, as this code leaves it at its end."""
    kept: list[JobWorkflow] = []

    class Keeps(WorkflowInboundInterceptor):
        async def execute_workflow(self, input):  # noqa: A002
            kept.append(workflow.instance())
            return await super().execute_workflow(input)

    class Kept(Interceptor):
        def workflow_interceptor_class(self, input):  # noqa: A002
            return Keeps

    await Replayer(workflows=[JobWorkflow], interceptors=[Kept()],
                   workflow_runner=UnsandboxedWorkflowRunner(),
                   data_converter=pydantic_data_converter).replay_workflow(
        WorkflowHistory.from_json(path.stem, path.read_text()))
    return kept[-1]


def test_the_recorded_histories_are_there():
    """Recorded by the code before this, on this file's fakes: jobs still waiting at each gate, and
    jobs that were answered or ran out of time under the old rules."""
    assert [p.stem for p in RECORDED] == [
        "a_question_still_waits", "a_release_ran_out_of_its_window", "a_release_still_waits",
        "an_unknown_stop_answered_and_merged", "its_merge_adjusted_and_merged",
        "its_merge_still_waits", "nobody_answered_for_three_days"]


@pytest.mark.parametrize("path", RECORDED, ids=[p.stem for p in RECORDED])
async def test_a_job_the_code_before_this_recorded_replays(path):
    await _replayed(path)


@pytest.mark.parametrize("name", ["a_question_still_waits", "a_release_still_waits",
                                  "its_merge_still_waits"])
async def test_a_job_already_waiting_is_counted_the_new_way_with_no_command(name):
    job = await _replayed(FIXTURES / f"{name}.json")
    assert job.place()["place"] == WAITING
