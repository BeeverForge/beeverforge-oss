"""A job parked because its pull request's last gates were red refuses a `merge`, naming them, and
takes one that says it is an override (#574).

Seen twice on a deployment: the gates failed after a rebase, and the only action that moved the job
was a `merge` that did not say the last validations had failed. The park it has now took `resume`
and `skip` alone, and answered a merge with "not waiting on a merge".

The real `JobWorkflow` in a time-skipping engine, answered through the action itself and its seal.
Only what the job runs is faked.
"""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import seal_checks_done
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.actions import catalog
from beeverforge.actions.base import CONFLICT, DENIED, Actor
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import FinishedChange, ValidationResult
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

MARKER = "a-park-on-red-gates-hears-a-merge"
PR = "https://x/pr/1"
ANA = Actor(id="ana", display="Ana", via="api", admin=True)
_RUNS: list[RunJobInput] = []
_RED = [True]


@pytest.fixture
async def env(monkeypatch):
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)

    async def connected():
        return e.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda p: (SimpleNamespace(name="p"), None))
    try:
        yield e
    finally:
        await e.shutdown()


def _gates(red: bool) -> list[ValidationResult]:
    return [ValidationResult(name=n, command="true", exit_code=int(not ok), passed=ok, advisory=adv)
            for n, ok, adv in (("lint", True, False), ("test", not red, False),
                               ("type", False, True))]


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    """What the runner hands back for a rebase whose gates were red (`_with_its_red_gates`)."""
    _RUNS.append(inp)
    opened = RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                       branch="beeverforge/12", auto_merge=True, post_merge_deploy=None)
    return RunResult(
        ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=PR, branch="beeverforge/12",
        note="PR rebased but validations then failed — needs a human", validations=_gates(_RED[0]),
        finished=FinishedChange(head="a" * 40, card="c", body="b", result=opened))


@activity.defn(name="notify_coordinator")
async def mock_notify(inp) -> None:
    return None


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    return None


MOCKS = [*(m for m in gate.MOCKS if getattr(m, "__temporal_activity_definition").name != "run_job"),
         mock_run_job, mock_notify, mock_tell]


@pytest.fixture(autouse=True)
def _fresh():
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear(), gate._FORCED.clear()
    gate._HOLD_REPAIR.clear(), gate._HOLD_READ.clear()
    gate._READS[0] = 0
    gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="pending", action=WAIT), "blocked"
    _RUNS.clear()
    _RED[0] = True


async def _parked(env, *, runs: int = 1):
    h = tv.job_handle(env.client, "p", "12")
    if not _RUNS:
        h = await env.client.start_workflow(
            JobWorkflow.run,
            JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                      impediment_deadline_days=1),
            id=h.id, task_queue=gate.TQ)

    async def look():
        return len(_RUNS) >= runs and await h.query(JobWorkflow.awaiting_action)
    return h, await gate._until(f"the park after run {runs}", look)


def _worker(env) -> Worker:
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _merged():
    """Bounded, in real time: a job that does not merge must fail the test, not wait for it."""
    async def done():
        return bool(gate._MERGED)
    await gate._until("the pull request merged", done)


async def _merge(by=ANA, **more):
    return await catalog._merge(project="p", issue="12", by=by, **more)


async def test_a_merge_is_refused_naming_the_gate_and_every_action_agrees_on_the_park(env):
    async with _worker(env):
        h, parked = await _parked(env)
        assert parked["red_gates"] == ["test"], "an advisory gate is not what holds it"

        said = await _merge()

        assert not said.ok and said.code == CONFLICT and said.data["red_gates"] == ["test"]
        assert "`test` failed" in said.message and "override=yes" in said.message
        assert "`resume` runs them again" in said.message
        assert gate._MERGED == [] and await h.query(JobWorkflow.awaiting_action) == parked
        # what `card_close`, `stop` and a refused `skip` say of it is what takes it on
        assert await catalog._what_it_is_waiting_on(h) == ("a person's decision", "resume` or `skip")
        assert (await catalog._resume(project="p", issue="12", by=ANA)).ok
        _, again = await _parked(env, runs=2)
        assert again["hears_merge"] is True and _RUNS[1].finished is not None
        await h.terminate()


async def test_an_override_merges_the_pull_request_and_is_recorded(env):
    async with _worker(env):
        h, _ = await _parked(env)

        said = await _merge(override="yes")

        assert said.ok and said.data["over_red_gates"] == ["test"], said
        assert "over gates that failed: `test`" in said.message and "Ana" in said.message
        await _merged()
        result = await h.result()
        history = await h.fetch_history()
    assert result.state is JobState.MERGED and gate._MERGED == [PR] and len(_RUNS) == 1
    assert any(b"over red gates: test" in e.SerializeToString() for e in history.events), (
        "the job's own history does not say it")
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_the_tech_lead_may_not_override(env):
    async with _worker(env):
        h, parked = await _parked(env)
        lead = Actor(id="techlead", display="Ana, through the Tech Lead", via="api", admin=True)

        said = await _merge(by=lead, override="yes")

        assert not said.ok and said.code == DENIED
        assert await h.query(JobWorkflow.awaiting_action) == parked
        await h.terminate()


async def test_an_override_nobody_sealed_leaves_the_job_parked(env):
    """Sent straight to the engine: dropped where the job is parked, and not taken to a merge gate
    with its red gates behind it. The person's own override after it is still heard."""
    async with _worker(env):
        h, parked = await _parked(env)

        await h.signal(JobWorkflow.human_merge_gate, args=["merge", "over red gates: test", "mallory"])

        async def judged():
            return await seal_checks_done(h) >= 1 and await h.query(JobWorkflow.awaiting_action)
        await gate._until("the unsealed answer being checked", judged)
        again = await h.query(JobWorkflow.awaiting_action)
        assert {**again, "parked_at": None} == {**parked, "parked_at": None}, "the park changed"
        assert await h.query(JobWorkflow.awaiting_merge) is None and gate._MERGED == []

        assert (await _merge(override="yes")).ok
        await _merged()
        result = await h.result()
    assert result.state is JobState.MERGED and gate._MERGED == [PR] and len(_RUNS) == 1


async def test_a_park_whose_gates_are_green_hears_no_merge(env):
    """Stopped for something else (a conflict, a merge the forge refused): as it was."""
    _RED[0] = False
    async with _worker(env):
        h, parked = await _parked(env)
        assert "hears_merge" not in parked
        said = await _merge(override="yes")
        assert not said.ok and "not waiting on a merge" in said.message
        await h.terminate()


async def test_the_deadline_of_the_park_merges_nothing(env):
    async with _worker(env):
        h, _ = await _parked(env)
        await env.sleep(timedelta(days=2))
        result = await h.result()
    assert result.state is JobState.ON_HOLD and gate._MERGED == []


async def test_an_answer_nobody_sealed_does_not_move_the_deadline_of_the_park(env):
    """A signal anybody can send must not hold a lane past the day the project gave it."""
    from temporalio.client import WorkflowExecutionStatus

    async with _worker(env):
        h, _ = await _parked(env)               # one day
        await env.sleep(timedelta(hours=23))
        await h.signal(JobWorkflow.human_merge_gate, args=["merge", "over red gates: test", "x"])

        async def judged():
            return await seal_checks_done(h) >= 1
        await gate._until("the unsealed answer being checked", judged)
        await env.sleep(timedelta(hours=2))

        async def ended():
            return (await h.describe()).status is WorkflowExecutionStatus.COMPLETED
        await gate._until("the park's own deadline", ended, tries=60)
        result = await h.result()
    assert result.state is JobState.ON_HOLD and gate._MERGED == []


async def test_a_job_parked_before_this_replays_and_stays_refused(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == MARKER else real(name))
        async with _worker(env):
            h, parked = await _parked(env)
            assert "hears_merge" not in parked
            assert "not waiting on a merge" in (await _merge(override="yes")).message
            await h.signal(JobWorkflow.act_on_impediment, args=["skip", ""])
            await h.result()
        history = await h.fetch_history()
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
