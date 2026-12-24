"""The engine double the confined-person tests read through is held to a real engine (#1176, #1177).

Every test here asks `runtime/temporal/view.py` the same question twice: once over the double
(`tests/the_engine_double.py`), and once over this file's own dev server holding the same jobs,
coordinator and schedules. Both must give the one answer written here, so the double cannot drift
from what the engine lists, what a query answers or what a schedule says of itself.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from temporalio import workflow
from temporalio.client import (
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleIntervalSpec,
    ScheduleSpec,
    ScheduleState,
    WorkflowExecutionStatus,
    WorkflowQueryFailedError,
)
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.schedule import (
    PRODUCT_SCHEDULE_PREFIX,
    SCHEDULE_ID,
    WATCH_SCHEDULE_PREFIX,
)
from beeverforge.runtime.temporal.workflow import CoordinatorWorkflow, JobWorkflow
from tests.test_a_credential_is_confined_to_projects import _write_registry
from tests.the_engine_double import COORDINATOR_QUERIES, JOB_QUERIES, Engine

#: Long, so no schedule fires while the engine half of a test reads it.
EVERY = timedelta(days=1000)
PARKED = {"state": "on_hold", "note": "needs a person", "parked_at": "2026-12-10T08:00:00Z"}
VERDICT = {"verdict": "approved", "findings": []}
MESSAGES = [{"id": 1, "text": "picked up", "kind": "pickup"}]

#: workflow id → (memo title, result that closes it, what it answers)
JOBS = {
    "beeverforge-alpha-1": ("Parked", None, {"awaiting_action": PARKED, "verdict": VERDICT}),
    "beeverforge-alpha-2": ("Merge", None, {"awaiting_merge": {"auto": True, "url": "u"}}),
    "beeverforge-beta-3": ("Approve", None, {"awaiting_approval": True}),
    "beeverforge-beta-4": ("", None, {}),
    "beeverforge-beta-5": ("Done", {"state": "merged"}, {}),
    "stray-6": ("", None, {}),
}


@workflow.defn(name="JobWorkflow")
class _Job:
    """Answers each query with what it was started with."""

    @workflow.run
    async def run(self, seed: dict) -> dict:
        self.seed = seed
        if seed["result"] is None:
            await workflow.wait_condition(lambda: False)
        return seed["result"]

    @workflow.query
    def awaiting_action(self) -> dict | None:
        return self.seed["answers"]["awaiting_action"]

    @workflow.query
    def awaiting_merge(self) -> dict | None:
        return self.seed["answers"]["awaiting_merge"]

    @workflow.query
    def awaiting_approval(self) -> bool:
        return self.seed["answers"]["awaiting_approval"]

    @workflow.query
    def verdict(self) -> dict | None:
        return self.seed["answers"]["verdict"]

    @workflow.query
    def gate_refused(self) -> str:
        return self.seed["answers"]["gate_refused"]

    @workflow.query
    def place(self) -> dict:
        return self.seed["answers"]["place"]


@workflow.defn(name="CoordinatorWorkflow")
class _Coordinator:
    @workflow.run
    async def run(self, messages: list) -> None:
        self.messages = messages
        await workflow.wait_condition(lambda: False)

    @workflow.query
    def recent(self) -> list:
        return self.messages


def _double() -> Engine:
    engine = Engine()
    for wf_id, (title, result, answers) in JOBS.items():
        engine.job(wf_id, title=title, result=result, **answers)
    engine.coordinator("beeverforge-coordinator-alpha", MESSAGES)
    engine.schedule(SCHEDULE_ID, every=EVERY)
    engine.schedule(f"{WATCH_SCHEDULE_PREFIX}-alpha", paused=True, note="held",
                    every=EVERY)
    return engine


async def _seed(client) -> None:
    for wf_id, (title, result, answers) in JOBS.items():
        await client.start_workflow(
            "JobWorkflow", {"result": result, "answers": {**JOB_QUERIES, **answers}}, id=wf_id,
            task_queue="q", memo={"title": title} if title else None)
    await client.start_workflow("CoordinatorWorkflow", MESSAGES,
                                id="beeverforge-coordinator-alpha", task_queue="q")
    for sid, every, state in (
            (SCHEDULE_ID, EVERY, ScheduleState()),
            (f"{WATCH_SCHEDULE_PREFIX}-alpha", EVERY,
             ScheduleState(paused=True, note="held"))):
        await client.create_schedule(sid, Schedule(
            action=ScheduleActionStartWorkflow("Tick", id=f"tick-{sid}", task_queue="nobody"),
            spec=ScheduleSpec(intervals=[ScheduleIntervalSpec(every=every)]), state=state))
    # the engine lists a workflow a moment after it starts it, and closes one a moment after that
    async with asyncio.timeout(60):
        while True:
            listed = [wf async for wf in client.list_workflows('WorkflowType = "JobWorkflow"')]
            done = [wf for wf in listed if wf.status == WorkflowExecutionStatus.COMPLETED]
            coordinators = [wf async for wf in client.list_workflows(
                "WorkflowType = 'CoordinatorWorkflow'")]
            if len(listed) == len(JOBS) and done and coordinators:
                return
            await asyncio.sleep(0.05)


@pytest.fixture(params=["double", pytest.param("engine", marks=pytest.mark.owns_its_engine)])
async def client(request, tmp_path, monkeypatch):
    registry = tmp_path / "registry.yaml"
    _write_registry(registry, ("alpha", "beta"), tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    view.forget_jobs()
    if request.param == "double":
        yield _double()
        return
    async with await WorkflowEnvironment.start_local() as env:
        async with Worker(env.client, task_queue="q", workflows=[_Job, _Coordinator],
                          workflow_runner=UnsandboxedWorkflowRunner()):
            await _seed(env.client)
            yield env.client


def _told(rows: list[dict]) -> dict[str, tuple]:
    return {row["workflow_id"]: (row["project"], row["issue"], row["title"], row["status"],
                                 row["state"], row["attention"], row["place"]) for row in rows}


WHOLE = {
    "beeverforge-alpha-1": ("alpha", "1", "Parked", "running", "on_hold", True, "held"),
    "beeverforge-alpha-2": ("alpha", "2", "Merge", "running", "merging", False, "held"),
    "beeverforge-beta-3": ("beta", "3", "Approve", "running", "awaiting_prod_approval", True,
                           "held"),
    "beeverforge-beta-4": ("beta", "4", "", "running", "running", False, "held"),
    "beeverforge-beta-5": ("beta", "5", "Done", "completed", "merged", False, None),
    "stray-6": (None, None, "", "running", "running", False, "held"),
}


async def test_the_job_list_and_the_running_one(client):
    rows = await view.list_jobs(client, "default")
    assert _told(rows) == WHOLE
    assert [row["start_time"] for row in rows] == sorted(
        (row["start_time"] for row in rows), reverse=True)
    by_id = {row["workflow_id"]: row for row in rows}
    assert by_id["beeverforge-alpha-1"]["action"] == PARKED
    assert by_id["beeverforge-alpha-2"]["action"] == {"kind": view.MERGE_WAIT, "auto": True,
                                                      "url": "u"}
    assert by_id["beeverforge-beta-5"]["close_time"] and by_id["beeverforge-beta-5"]["deploy"] is None

    running = await view.list_jobs(client, "default", query='ExecutionStatus = "Running"')
    assert set(_told(running)) == set(WHOLE) - {"beeverforge-beta-5"}


async def test_a_confined_job_list_is_asked_of_the_engine_and_not_sifted_from_all_of_it(
        client, monkeypatch):
    """A reader whose projects never fill the limit would otherwise read the whole history."""
    handed, listing = [], client.list_workflows

    def _counted(query):
        async def _iterate():
            async for wf in listing(query):
                handed.append(wf.id)
                yield wf
        return _iterate()

    monkeypatch.setattr(client, "list_workflows", _counted)
    alpha = {"beeverforge-alpha-1", "beeverforge-alpha-2"}

    rows = await view.list_jobs(client, "default", projects=frozenset({"alpha"}))
    assert _told(rows) == {wf_id: WHOLE[wf_id] for wf_id in alpha}
    assert set(handed) == alpha

    running = await view.list_jobs(client, "default", query='ExecutionStatus = "Running"',
                                   projects=frozenset({"alpha", "beta"}))
    assert set(_told(running)) == alpha | {"beeverforge-beta-3", "beeverforge-beta-4"}
    handed.clear()
    assert await view.list_jobs(client, "default", projects=frozenset()) == [] and not handed


async def test_the_verdicts_and_the_coordinators_messages(client):
    jobs = [{"workflow_id": "beeverforge-alpha-1"}, {"workflow_id": "beeverforge-beta-4"},
            {"workflow_id": "beeverforge-beta-404"}]
    # a job with no review answers {}, one the engine does not hold is unread
    assert await view.review_verdicts(client, jobs) == {
        "beeverforge-alpha-1": VERDICT, "beeverforge-beta-4": {}, "beeverforge-beta-404": None}
    assert await view.coordinator_messages(client) == [{"project": "alpha", **MESSAGES[0]}]


async def test_the_schedules(client):
    read = await view.intake(client)
    watchers = read.pop("watchers")
    assert (read["known"], read["on"], read["note"], read["every_s"], read["num_actions"],
            read["running_now"]) == (True, True, "", EVERY.total_seconds(), 0, 0)
    assert read["fired_ago_s"] is None and 0 < read["next_in_s"] <= EVERY.total_seconds()
    assert read["created_ago_s"] >= 0

    held = watchers[f"{WATCH_SCHEDULE_PREFIX}-alpha"]
    assert (held["known"], held["on"], held["note"], held["every_s"]) == (
        True, False, "held", EVERY.total_seconds())
    never = watchers[f"{WATCH_SCHEDULE_PREFIX}-beta"]
    assert (never["known"], never["on"], never["state"]) == (False, None, "not_created")
    sweep = watchers[f"{PRODUCT_SCHEDULE_PREFIX}-alpha"]
    assert sweep["known"] is False and "state" not in sweep


async def test_a_schedule_that_fired(client):
    """The floor reads a poller that ticks by when it fired last and how often it did."""
    if isinstance(client, Engine):
        client.schedule(SCHEDULE_ID, every=EVERY, fired_ago=timedelta(seconds=1))
    else:
        await client.get_schedule_handle(SCHEDULE_ID).trigger()

    async with asyncio.timeout(30):
        while (read := await view.intake(client))["num_actions"] != 1:
            await asyncio.sleep(0.05)  # the engine counts a tick a moment after it fires it

    assert (read["known"], read["on"]) == (True, True)
    assert 0 <= read["fired_ago_s"] < 30 and read["fired_at"]
    assert 0 < read["next_in_s"] <= EVERY.total_seconds()


async def test_what_is_not_there_is_refused(client):
    absent = client.get_workflow_handle("beeverforge-beta-404")
    for ask in (absent.describe, lambda: absent.query("recent"),
                client.get_schedule_handle("beeverforge-nothing").describe):
        with pytest.raises(RPCError) as refused:
            await ask()
        assert refused.value.status == RPCStatusCode.NOT_FOUND
    with pytest.raises(WorkflowQueryFailedError):
        await client.get_workflow_handle("beeverforge-beta-4").query("no_such_query")


@pytest.mark.parametrize("real, answered", ((JobWorkflow, JOB_QUERIES),
                                            (CoordinatorWorkflow, COORDINATOR_QUERIES)))
def test_the_double_answers_no_query_the_workflow_does_not_register(real, answered):
    assert set(answered) <= set(workflow._Definition.must_from_class(real).queries)
