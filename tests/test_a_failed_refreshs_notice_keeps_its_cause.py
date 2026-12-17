"""The notice of a code map that could not be refreshed names the cause the tries ended with, and
says when a restart interrupted the last one.

SEEN ON A LIVE CHECK: a refresh failed its three tries, and the operators were told that "the worker
that ran it stopped answering". The worker had been restarted during the third try; the two before
it had failed for a reason of their own, and nobody heard it. The engine ran the tries
(`_REFRESH_RETRY` on the activity), and only the LAST try's failure reaches the workflow.

THE RULE, held here: each try is the workflow's own, under the same policy, and its cause is kept.
The notice names the last real cause seen across the tries — a heartbeat that stopped is an
interruption, not a cause — and says so when the last try was interrupted, with the step it was
on. A history recorded before this replays as it ran (`_EACH_TRY_KEEPS_ITS_CAUSE`).

Runs the REAL `KnowledgeRefreshWorkflow` on Temporal's time-skipping test server, with mocked
activities (`tests/test_the_lane_is_freed_at_the_merge.py`).
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, UnsandboxedWorkflowRunner, Worker

from beeverforge.runtime import ready
from beeverforge.runtime.temporal import workflow as wf
from beeverforge.runtime.temporal.io import KnowledgeRefreshInput
from beeverforge.runtime.temporal.workflow import KnowledgeRefreshWorkflow
from tests.test_the_lane_is_freed_at_the_merge import (  # noqa: F401 — fixtures
    FAILS,
    FLOWS,
    MOCKS,
    SEEN,
    TOLD,
    TQ,
    _fresh,
    refresh,
)

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    """Temporal's time-skipping test server, this file's own, gone with the test."""
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()

STEP = "describing 3 changed module(s)"


def _with(tries: list):
    """A refresh whose tries end as `tries` says: a string is the failure it raises, `"restart"`
    a worker that stops answering on the step `STEP`."""
    @activity.defn(name="refresh_knowledge")
    async def scripted(inp: KnowledgeRefreshInput) -> str:
        SEEN.append("refresh")
        said = tries.pop(0) if tries else ""
        if said == "restart":
            activity.heartbeat(STEP)
            for _ in range(60):            # silent until the engine gives the try up
                await asyncio.sleep(0.05)
            return "too late"
        if said:
            raise ApplicationError(said)
        return "published"

    return scripted


async def _ran(env, monkeypatch, tries: list) -> str:
    monkeypatch.setattr(wf, "KNOWLEDGE_ROUND_HEARTBEAT", timedelta(seconds=1))
    # unsandboxed: the sandbox imports the workflow's module afresh, with the timeout it ships
    async with Worker(env.client, task_queue=TQ, workflows=FLOWS,
                      workflow_runner=UnsandboxedWorkflowRunner(),
                      activities=[_with(tries), *[m for m in MOCKS if m is not refresh]]):
        return await env.client.execute_workflow(
            KnowledgeRefreshWorkflow.run, args=["p", "10"], id=f"k-{uuid.uuid4()}", task_queue=TQ)


async def test_THE_CHECK_a_restart_in_the_last_try_never_hides_the_cause_before_it(env,
                                                                                  monkeypatch):
    said = await _ran(env, monkeypatch, ["the push was refused", "the forge did not answer",
                                         "restart"])
    assert said.startswith("failed"), said
    [one] = TOLD
    assert one.tries == SEEN.count("refresh") == 3
    assert "the forge did not answer" in one.why, one.why
    assert "stopped answering" not in one.why, "the restart was said as the cause"
    assert one.interrupted and one.step == STEP


async def test_the_last_real_cause_is_the_one_said(env, monkeypatch):
    await _ran(env, monkeypatch, ["the push was refused", "restart", "the clone timed out"])
    [one] = TOLD
    assert "the clone timed out" in one.why and not one.interrupted, one


async def test_tries_that_were_all_interrupted_say_so(env, monkeypatch):
    await _ran(env, monkeypatch, ["restart", "restart", "restart"])
    [one] = TOLD
    assert one.why == "" and one.interrupted and one.step == STEP, one


async def test_a_try_that_succeeds_after_a_restart_tells_nobody(env, monkeypatch):
    said = await _ran(env, monkeypatch, ["restart", ""])
    assert said == "published" and TOLD == []


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_operators_read_the_cause_and_the_interruption(language):
    project = SimpleNamespace(name="acme", language=language)
    said = ready.map_behind_said(project, issue="10", why="the forge did not answer", tries=3,
                                 interrupted=True, step=STEP)
    assert "the forge did not answer" in said and f"`{STEP}`" in said and "#10" in said
    plain = ready.map_behind_said(project, issue="", why="the forge did not answer", tries=3)
    assert f"`{STEP}`" not in plain and plain == ready.map_behind_said(
        project, issue="", why="the forge did not answer", tries=3, interrupted=False)
    none = ready.map_behind_said(project, issue="", why="", tries=3, interrupted=True, step=STEP)
    assert ": ." not in none and "  " not in none, none
    if language == "pt-BR":
        assert "reiniciado" in said or "reinício" in said, said
    else:
        assert "restart" in said, said


async def test_a_refresh_recorded_before_each_try_was_the_workflows_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    FAILS.extend(["the push was refused"] * 9)
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == wf._EACH_TRY_KEEPS_ITS_CAUSE
                  else real(name))
        async with Worker(env.client, task_queue=TQ, workflows=FLOWS, activities=MOCKS):
            h = await env.client.start_workflow(KnowledgeRefreshWorkflow.run, args=["p", "10"],
                                                id=f"k-{uuid.uuid4()}", task_queue=TQ)
            assert (await h.result()).startswith("failed")
        history = await h.fetch_history()
    assert len(TOLD) == 1 and SEEN.count("refresh 10") == 3, "not the old arm's three tries"
    await Replayer(workflows=FLOWS,
                   data_converter=pydantic_data_converter).replay_workflow(history)
    monkeypatch.setattr(tw, "patched", lambda name: True if name == wf._EACH_TRY_KEEPS_ITS_CAUSE
                        else real(name))
    with pytest.raises(Exception, match="(?i)determinis|TMPRL1100"):
        await Replayer(workflows=FLOWS,
                       data_converter=pydantic_data_converter).replay_workflow(history)
