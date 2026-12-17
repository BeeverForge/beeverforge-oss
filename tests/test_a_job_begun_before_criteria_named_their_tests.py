"""Which jobs name the test of each criterion, and how the names reach a head read again.

A job whose builder was never asked to name its tests must not be held for names: the workflow says
which it is WHERE ITS FIRST RUN STARTS (`workflow._NAMES_ITS_TESTS`). A job whose first run is in
its history without the marker began before the rule, and every later attempt of it — a resume
after the upgrade included — is read per card, as it began. A job that starts now names them, and a
pass at a person's gate that moved a test says where it is: the reading of the new head is handed
the newest name of each criterion.

On the real `JobWorkflow`, with the merge gate's own harness.
"""

from __future__ import annotations

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import NamedTest
from beeverforge.runtime.temporal.io import AdjustInput, RunJobInput
from beeverforge.runtime.temporal.workflow import _NAMES_ITS_TESTS, JobWorkflow

pytestmark = pytest.mark.owns_its_engine

_RUNS: list[RunJobInput] = []


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@pytest.fixture(autouse=True)
def _fresh(_gate_fresh):
    _RUNS.clear()


_gate_fresh = head._fresh


def _first(criterion: int, test: str) -> NamedTest:
    return NamedTest(criterion=criterion, test=test, found=True)


@activity.defn(name="run_job")
async def _run(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    named = [_first(1, "tests/a.py"), _first(2, "tests/b.py")] if inp.names_tests else None
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/12", named_tests=named,
                     validations=head._gates(("test", True)), review=head.READ)


@activity.defn(name="adjust_pr")
async def _adjust(inp: AdjustInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True, validations=head._gates(("test", True)),
                     named_tests=[NamedTest(criterion=2, test="tests/moved.py")])


MOCKS = [*(m for m in head.MOCKS if getattr(m, "__temporal_activity_definition").name
           not in {"run_job", "adjust_pr"}), _run, _adjust]


async def _adjusted_at_the_gate(env):
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        await head._at_the_gate(h)
        await head._one_more_pass(h)
        await head._at_the_gate(h, after=1, of=head._READS)
        await head._discard(h)
    return await h.fetch_history()


async def _replayed(history) -> None:
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_job_that_starts_now_names_its_tests_and_a_moved_one_is_looked_for_where_it_is(env):
    history = await _adjusted_at_the_gate(env)

    assert [r.names_tests for r in _RUNS] == [True]
    [read] = head._READS
    assert [(n["criterion"], n["test"]) for n in read.decided_from["named_tests"]] == [
        (1, "tests/a.py"), (2, "tests/moved.py")]
    await _replayed(history)


async def test_a_job_begun_before_the_rule_names_none_and_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched", lambda name: False if name == _NAMES_ITS_TESTS else real(name))
        history = await _adjusted_at_the_gate(env)

    assert [r.names_tests for r in _RUNS] == [False]
    [read] = head._READS
    assert read.decided_from["named_tests"] is None, (
        "a pass at the gate turned a per-card job into one held for names")
    await _replayed(history)
