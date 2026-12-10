"""The mocked activities and helpers more than one test file drives `JobWorkflow` with.

NOT A TEST FILE, so no shard owns it: CI splits the unit run by whole test files, and "a shard never
imports a file another shard owns" (CONTRIBUTING.md, "The shard table"). These lived in
`tests/test_temporal_workflow.py` until a second file (#960's
`test_a_job_that_holds_a_lane_and_waits_is_listed_for_attention.py`) needed them, and importing
them from there tied the two files' shards together. Both import them from here now.

The mocks share the real activities' names, so the workflow they run is unmodified.
"""

from __future__ import annotations

import asyncio
import uuid

from temporalio import activity
from temporalio.client import Client

from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal.io import (
    JobParams,
    KnowledgeRefreshInput,
    MergeCheckInput,
    PromoteInput,
    ReleaseInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

TQ = "test-beeverforge-jobs"

# Real-time budget for the query-polling helpers below. These wait for the workflow to REACH a
# state; the environment skips the workflow's timers but our sleeps are wall-clock, so this is a
# bet on machine speed. Each loop breaks the moment the state appears, so a generous budget costs
# nothing when things are fast and only buys slack when they are not. It is deliberately large
# because a flake here BLOCKS THE DEPLOY: infra/deploy.sh runs this suite before rolling out.
_POLL_TRIES = 1500  # × 20ms ≈ 30s
_POLL_SLEEP = 0.02


@activity.defn(name="promote_staging")
async def mock_promote_staging(inp: PromoteInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.AWAITING_PROD_APPROVAL)


@activity.defn(name="release_prod")
async def mock_release_prod(inp: ReleaseInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.DONE)


@activity.defn(name="check_pr_status")
async def mock_status_merged(inp: MergeCheckInput) -> str:
    return "merged"  # merged immediately — promotion may proceed


_STOPPED: list[str] = []


@activity.defn(name="stop_job")
async def mock_stop_job(inp: RunJobInput) -> int:
    _STOPPED.append(inp.issue)
    return 1


@activity.defn(name="run_job")
async def failing_run_job(inp: RunJobInput) -> RunResult:
    raise RuntimeError("boom")


# Every merge path now ends with the post-merge Knowledge Pipeline. Registering it keeps these
# tests on the INTENDED path: without it the activity is simply not found, and each merge test
# silently exercises the swallow-the-failure branch instead (plus pays its failure latency, which
# is exactly the kind of drag that turns a real-time polling assertion flaky).
_REFRESHED: list[str] = []


@activity.defn(name="refresh_knowledge")
async def mock_refresh_knowledge(inp: KnowledgeRefreshInput) -> str:
    _REFRESHED.append(inp.project)
    return "published"


async def _start(client: Client, params: JobParams):
    return await client.start_workflow(
        JobWorkflow.run, params, id=f"wf-{uuid.uuid4()}", task_queue=TQ
    )


async def _wait_parked(h) -> None:
    for _ in range(_POLL_TRIES):
        if await h.query(JobWorkflow.awaiting_action):
            return
        await asyncio.sleep(_POLL_SLEEP)
