"""`resume`, `skip`, `merge`, what closes a card and the panel say the same about what a job waits
for (#574).

Seen on a deployment: `resume` answered that a job "is not parked waiting for anybody" while
`card_close` refused to close its card because "its job is waiting on a person's merge". Both were
asked about the same job in the same minute, and only `merge` would have moved it.

The real `JobWorkflow` in a time-skipping engine, asked through the actions themselves. Only what
the job runs is faked.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.actions import catalog
from beeverforge.actions.base import CONFLICT, Actor
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import FinishedChange, ValidationResult
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import JobParams, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

PR = "https://x/pr/1"
ANA = Actor(id="ana", display="Ana", via="api", admin=True)
_RUNS: list[RunJobInput] = []
_RED = [False]


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    opened = RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                       branch="beeverforge/12", auto_merge=False)
    if not _RED[0]:
        return opened
    return RunResult(  # what the runner hands back for a rebase whose gates were red
        ticket_id=inp.issue, state=JobState.ON_HOLD, pr_url=PR, branch="beeverforge/12",
        note="PR rebased but validations then failed — needs a human",
        validations=[ValidationResult(name="test", command="true", exit_code=1, passed=False)],
        finished=FinishedChange(head="a" * 40, card="c", body="b", result=opened))


@activity.defn(name="notify_coordinator")
async def mock_notify(inp) -> None:
    return None


@activity.defn(name="tell_the_requester")
async def mock_tell(inp) -> None:
    return None


MOCKS = [*(m for m in gate.MOCKS if getattr(m, "__temporal_activity_definition").name != "run_job"),
         mock_run_job, mock_notify, mock_tell]


@pytest.fixture
async def env(monkeypatch):
    gate._REPAIRS.clear(), gate._CLOSED.clear(), gate._MERGED.clear(), gate._FORCED.clear()
    gate._CI[0], gate._MSTATE[0] = CiDecision(verdict="pending", action=WAIT), "blocked"
    _RUNS.clear()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)

    async def connected():
        return e.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda p: (SimpleNamespace(name="p"), None))
    try:
        yield e
    finally:
        await e.shutdown()


async def _job(env, query):
    h = await env.client.start_workflow(
        JobWorkflow.run,
        JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                  impediment_deadline_days=1),
        id=tv.job_handle(env.client, "p", "12").id, task_queue=gate.TQ)

    async def waits():
        return await h.query(query)
    await gate._until("the job waiting on a person", waits)
    return h


async def _ask(action: str):
    """The action's own row, past the queue's doors: a live job holds this card."""
    if action == "merge":
        return await catalog._merge(project="p", issue="12", by=ANA)
    return await catalog._signal_parked(project="p", issue="12", by=ANA, action=action)


async def _panel(env, h):
    """What the panel's own reader (`view._domain_state`) says about this live job."""
    from temporalio.client import WorkflowExecutionStatus

    wf = SimpleNamespace(id=h.id, run_id=(await h.describe()).run_id,
                         status=WorkflowExecutionStatus.RUNNING)
    return await tv._domain_state(env.client, wf)


async def test_a_job_only_a_merge_moves_is_never_said_to_be_not_parked(env):
    _RED[0] = False
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _job(env, JobWorkflow.awaiting_merge)
        on_the_card = await catalog._live_on_the_card("p", "12")  # what `card_close` is told
        state, panel_action, live = await _panel(env, h)
        assert (state, live) == ("awaiting_your_merge", True), state
        assert panel_action and panel_action["kind"] == tv.MERGE_WAIT, panel_action

        for action in ("resume", "skip"):
            said = await _ask(action)
            assert not said.ok and said.code == CONFLICT
            assert "not parked" not in said.message, said.message
            assert on_the_card["waiting_on"] in said.message, said.message
            assert said.message == (f"#12 has nothing to {action} — it is waiting on a person's "
                                    f"merge. Answer it with `merge`, `adjust` or `discard`.")
        assert await h.query(JobWorkflow.awaiting_merge), "a refused answer moved the job"
        await h.terminate()


async def test_a_job_parked_on_red_gates_takes_the_resume_and_merge_names_it(env):
    _RED[0] = True
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await _job(env, JobWorkflow.awaiting_action)
        on_the_card = await catalog._live_on_the_card("p", "12")
        state, panel_action, live = await _panel(env, h)
        assert (state, live) == ("on_hold", True), state
        assert panel_action and panel_action.get("kind") == "impediment", panel_action

        said = await _ask("merge")
        assert not said.ok and said.code == CONFLICT, said.message
        assert on_the_card["waiting_on"] == "a person's decision", on_the_card
        assert "`test` failed" in said.message, said.message
        assert "`resume` runs them again" in said.message, said.message

        assert (await _ask("resume")).ok

        async def ran_again():
            return len(_RUNS) == 2
        await gate._until("the resume", ran_again)
        assert _RUNS[1].finished is not None, "the resume runs no gate without the change"
        await h.terminate()


async def test_a_job_that_waits_for_nobody_is_still_said_to_be_not_parked(env):
    class _Runs:
        async def query(self, _):
            return None

        async def describe(self):
            return SimpleNamespace(status=1)

    env.client.get_workflow_handle = lambda *_a, **_k: _Runs()
    said = await _ask("resume")
    assert said.code == CONFLICT and "is not parked waiting for anybody" in said.message
