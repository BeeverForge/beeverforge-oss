"""A card of code and a record files its record whichever road its pull request merges by.

THE ROAD THAT WAS MISSING (review of the step). The record travels with the job and is filed when
the pull request merges, and the filing sat inside the arm that runs the builder. A merge the
forge refused, cleared by a person and resumed (`resume_into_merge`) returned from the watch
MERGED and never reached it, so the code was merged, the card read Done, and the record the card
also delivers was dropped with the workflow.

Driven through the same engine and the same doubles as `test_a_resume_re_enters_the_merge`, with
a builder that hands a record back.
"""

# ruff: noqa: F811 — `env` is a fixture, imported by name

from __future__ import annotations

import pytest
from gate_answers import answer_merge_gate
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.run import DeliveredDocument
from beeverforge.runtime.temporal.io import FiledDocuments, FileDocumentsInput, RunJobInput
from tests import test_a_resume_re_enters_the_merge as merge
from tests.test_a_resume_re_enters_the_merge import _a_fresh_forge  # noqa: F401 — a fixture

pytestmark = pytest.mark.owns_its_engine


@pytest.fixture
async def env():
    """THIS FILE'S OWN ENGINE: an ephemeral server on a free port, started for the test and shut down
    with it. The marker above lifts the barrier only for a file that does this itself."""
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()

RECORD = DeliveredDocument(path="design-records/0004-the-history-is-kept-a-week.md",
                           text="# ADR-0004: The history is kept a week\n")
_FILINGS: list[FileDocumentsInput] = []


@merge.activity.defn(name="run_job")
async def a_builder_with_a_record(inp: RunJobInput) -> RunResult:
    merge._RUNS.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url="https://x/pr/1",
                     branch="beeverforge/87", delivers="both", documents=[RECORD])


@merge.activity.defn(name="file_documents")
async def file_documents(inp: FileDocumentsInput) -> FiledDocuments:
    _FILINGS.append(inp)
    return FiledDocuments(ok=True, repo="acme/shop-context", commit="c0ffee" * 6 + "c0ff",
                          paths=[d.path for d in inp.documents],
                          links=["/p/x" for _ in inp.documents])


MOCKS = [a for a in merge.MOCKS if a is not merge.mock_run_job] + [a_builder_with_a_record,
                                                                    file_documents]


@pytest.fixture(autouse=True)
def _no_filings():
    _FILINGS.clear()
    yield


async def test_the_record_is_filed_when_a_refused_merge_is_cleared_and_resumed(env):
    merge._SAYS.append("error: Your local changes to 'app.py' would be overwritten by merge.")
    async with merge.Worker(env.client, task_queue=merge.TQ, workflows=[merge.JobWorkflow],
                            activities=MOCKS):
        h = await merge._start(env.client)
        await merge._wait_for_gate(h, env)
        await answer_merge_gate(h, "merge", "", "a-person")
        await merge._wait_for_park(h, env)
        await h.signal(merge.JobWorkflow.act_on_impediment, args=["resume", ""])
        await merge._wait_for_gate(h, env)
        await answer_merge_gate(h, "merge", "", "a-person")
        result = await h.result()

    assert result.state == JobState.MERGED
    assert len(merge._RUNS) == 1, "the resume ran the builder again"
    assert [f.documents for f in _FILINGS] == [[RECORD]], (
        "the code was merged and the record the card also delivers was never filed")
