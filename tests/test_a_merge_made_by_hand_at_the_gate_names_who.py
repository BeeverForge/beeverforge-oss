"""A pull request a person merged by hand while the job waited for one is said so, and by whom,
whichever look of the job saw the merge first.

Seen on a deployment: a project's policy held the merge for a person, a person completed the pull
request on the forge, and the job's own poll saw the merge before its ending watch did. The job went
on correctly, but the record said "the workflow" and "the policy allowed it" of it, and nothing read
who the forge said ended it. Two readers of one ending, and only one of them asked who.

Runs the REAL `JobWorkflow` on Temporal's time-skipping test server with mocked activities. The
ending watch's own question is made to say "open", so the job's poll is the look that sees it.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    HoldSyncInput,
    KnowledgeRefreshInput,
    MergeCheckInput,
    MergedInput,
    PreflightInput,
    PreflightVerdict,
    PrEndingInput,
    PrSeen,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine

TQ = "test-merged-by-hand-at-the-gate"
PR = "https://github.com/acme/app/pull/31"

FORGE: dict = {}
SETTLED: list[HoldSyncInput] = []
TOLD: list[MergedInput] = []


@pytest.fixture(autouse=True)
def _fresh():
    FORGE.clear()
    FORGE.update(status="open", by="", mine=None, fails=False, auto=False)
    SETTLED.clear()
    TOLD.clear()


@activity.defn(name="run_job")
async def opens_its_pull_request(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                     auto_merge=bool(FORGE["auto"]))


@activity.defn(name="check_pr_status")
async def forge_status(inp: MergeCheckInput) -> str:
    return FORGE["status"]


@activity.defn(name="the_pr_ending")
async def the_ending_watch_sees_nothing(inp: PrEndingInput) -> PrSeen:
    # by default the separate watch never wins: the loop's own poll is the look that sees the merge
    if FORGE.get("watch") == "merged" and FORGE["status"] == "merged":
        return PrSeen(status="merged")
    raise RuntimeError("still open")


@activity.defn(name="pr_ended_by")
async def forge_ended_by(inp: MergeCheckInput) -> dict:
    if FORGE["fails"]:
        raise RuntimeError("the forge did not answer")
    return {"who": FORGE["by"], "by_the_factory": FORGE["mine"]}


@activity.defn(name="settle_ticket")
async def spy_settle(inp: HoldSyncInput) -> str:
    SETTLED.append(inp)
    return inp.state


@activity.defn(name="tell_the_requester_it_merged")
async def spy_told(inp: MergedInput) -> bool:
    TOLD.append(inp)
    return True


@activity.defn(name="mark_needs_action")
async def spy_mark(inp: HoldSyncInput) -> str:
    return ""


@activity.defn(name="preflight_check")
async def fits(inp: PreflightInput) -> PreflightVerdict:
    return PreflightVerdict(verdict="fit")


@activity.defn(name="notify_coordinator_say")
async def quiet(inp: CoordinatorSayInput) -> None:
    return None


@activity.defn(name="fetch_ticket_title")
async def a_title(inp) -> str:
    return "the card"


@activity.defn(name="record_outcome")
async def journalled(inp: HoldSyncInput) -> str:
    return "ok"


@activity.defn(name="refresh_knowledge")
async def refreshed(inp: KnowledgeRefreshInput) -> str:
    return "published"


@activity.defn(name="read_ci_checks")
async def green(inp: MergeCheckInput) -> CiDecision:
    return CiDecision(verdict="success")


@activity.defn(name="pr_mergeable_state")
async def blocked(inp: MergeCheckInput) -> str:
    return "blocked"


@activity.defn(name="tell_the_requester")
async def told_to_come(inp) -> bool:
    return True


@activity.defn(name="stop_job")
async def stopped(inp: RunJobInput) -> int:
    return 1


QUIET = [opens_its_pull_request, forge_status, the_ending_watch_sees_nothing, forge_ended_by,
         spy_settle, spy_told, spy_mark, fits, quiet, a_title, journalled, refreshed, green,
         blocked, told_to_come, stopped]


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _run(env, language: str = "") -> RunResult:
    from beeverforge.runtime.temporal.io import JobParams

    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow], activities=QUIET):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="10", promote=False, language=language),
            id=tv.job_id("p", "10"), task_queue=TQ)
        await env.sleep(timedelta(minutes=5))       # the job waits at its gate
        FORGE["status"] = "merged"                  # …and somebody merges it on the forge
        return await h.result()


async def test_THE_DEFECT_the_polls_own_look_names_who_merged_it_by_hand(env):
    FORGE.update(by="Rui Costa", mine=False)

    result = await _run(env)

    assert result.state == JobState.MERGED
    assert "Rui Costa" in result.note and "outside this job" in result.note, result.note
    assert result.merged_by == "Rui Costa" and result.merged_by_hand
    assert [t.merged_by for t in TOLD] == ["Rui Costa"], TOLD
    assert all("Rui Costa" in s.note for s in SETTLED), SETTLED  # the settle says who, first
    why = tv._why("merged", result.model_dump())
    assert "Rui Costa" in why and "outside this job" in why and "policy allowed" not in why, why


async def test_the_jobs_own_merge_is_still_said_to_be_the_workflows(env):
    FORGE.update(auto=True, by="Rui Costa", mine=False)

    result = await _run(env)

    assert result.state == JobState.MERGED
    assert not result.merged_by_hand and result.merged_by == ""
    assert [t.merged_by for t in TOLD] == [""], TOLD
    assert all(s.merged_by == "" for s in SETTLED), SETTLED
    assert "policy allowed it" in tv._why("merged", result.model_dump())


@pytest.mark.parametrize("fails", [True, False], ids=["the-read-fails", "the-forge-names-nobody"])
async def test_a_forge_that_cannot_say_who_leaves_it_to_somebody_it_could_not_name(env, fails):
    FORGE.update(by="", mine=None, fails=fails)

    result = await _run(env)

    assert result.state == JobState.MERGED and result.merged_by_hand and result.merged_by == ""
    assert "somebody it could not name" in result.note, result.note
    assert [t.merged_by for t in TOLD] == ["somebody the forge did not name"], TOLD
    why = tv._why("merged", result.model_dump())
    assert "somebody the forge did not name" in why and "policy allowed" not in why, why


async def test_the_ending_watch_winning_the_race_names_who_too(env):
    """The other reader of the same ending: the answer is the same whichever sees it first."""
    FORGE.update(by="Rui Costa", mine=False, watch="merged")

    result = await _run(env)

    assert result.state == JobState.MERGED
    assert result.merged_by == "Rui Costa" and result.merged_by_hand, result
    assert [t.merged_by for t in TOLD] == ["Rui Costa"], TOLD
