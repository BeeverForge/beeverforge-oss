"""Whoever approves a release is told, by the reads a screen draws the gate from, which stage was
verified and where to look at it.

The card's comment and the journal already said both. The jobs list, the job's detail and the inbox
said neither: at this gate they carry no `action`, and the inbox's `note` was empty.

Proven on a real engine and the real `JobWorkflow`, the promotion run by the real `PromotionRunner`
over a manifest, and read through the HTTP routes.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from temporalio import activity

from beeverforge.contracts import Environment, JobState, RunResult
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import MergeCheckInput, PromoteInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_not_yet_at_the_last_gate_is_another_pass import (
    _HOLD,
    _RUNS,
    TQ,
    _activities,
    _params,
    _until,
)
from tests.test_somebody_is_asked_to_look_at_what_shipped import _manifest, _run

pytestmark = pytest.mark.owns_its_engine

QA = "https://qa.acme.example/app?tab=releases"
WF = "beeverforge-p-10"

WITH_STAGING = {"environments": {"staging": Environment(deploy_ref="staging", url=QA),
                                 "prod": Environment(deploy_ref="prod")}}
NO_STAGING = {"environments": {"prod": Environment(deploy_ref="prod")}}
#: production is gated, and the chain observes no stage before it: `qa` is only where one looks
ONLY_A_PLACE_TO_LOOK = {"environments": {"qa": Environment(url=QA),
                                         "prod": Environment(deploy_ref="prod")}}


class _Promotion:
    """What the promotion's box answers: the real runner over `manifest`."""

    manifest: dict = WITH_STAGING
    #: answer as a run recorded before the result said whether the stage was verified
    before: bool = False
    merged: bool = True


@activity.defn(name="promote_staging")
async def _promoted(inp: PromoteInput) -> RunResult:
    result = _run(_manifest(**_Promotion.manifest))[0]
    result = result.model_copy(update={"ticket_id": inp.issue})
    if _Promotion.before:
        return RunResult.model_validate(result.model_dump(mode="json", exclude={"look_verified"}))
    return result


@activity.defn(name="check_pr_status")
async def _merge_status(inp: MergeCheckInput) -> str:
    return "merged" if _Promotion.merged else "open"


@pytest.fixture
async def env(tmp_path, monkeypatch):
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment

    from beeverforge.api import app as api
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    ProjectRegistry().add(Project(name="p", repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo="p", options={})))
    for name, value in (("manifest", WITH_STAGING), ("before", False), ("merged", True)):
        monkeypatch.setattr(_Promotion, name, value)
    _RUNS.clear()
    _HOLD.clear()
    async with await WorkflowEnvironment.start_local(
            data_converter=pydantic_data_converter) as e:

        async def connect():
            return e.client

        monkeypatch.setattr(tv, "connect", connect)
        monkeypatch.setattr(api, "_temporal", lambda: (tv, "", "default"))
        yield e
    tv.forget_jobs()


def _worker(env):
    from temporalio.worker import Worker

    doubled = [a for a in _activities() if a.__name__ not in ("_staged", "_merged")]
    return Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                  activities=[*doubled, _promoted, _merge_status])


async def _start(env):
    return await env.client.start_workflow(
        JobWorkflow.run, _params(), id=WF, task_queue=TQ, result_type=RunResult)


async def _parked(env):
    handle = await _start(env)
    await _until(lambda: handle.query(JobWorkflow.awaiting_approval))
    return handle


async def _get(path: str):
    import httpx

    from beeverforge.api import app as api

    tv.forget_jobs()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app),
                                 base_url="http://panel") as panel:
        answered = await panel.get(path)
    assert answered.status_code == 200, answered.text
    return answered.json()


async def _reads() -> tuple[dict, dict, dict | None]:
    """The job in the list, in its detail, and in the inbox (None when it is not there)."""
    jobs = (await _get("/api/v1/temporal/jobs"))["jobs"]
    detail = await _get("/api/v1/jobs/p/10/detail")
    inbox = await _get("/api/v1/inbox")
    items = inbox["items"] if isinstance(inbox, dict) else inbox
    [row] = [j for j in jobs if j["workflow_id"] == WF]
    return row, detail, next((i for i in items if i["issue"] == "10"), None)


async def test_the_three_reads_give_the_verified_stage_and_its_address(env):
    async with _worker(env):
        await _parked(env)
        row, detail, item = await _reads()

    looked = {"stage": "staging", "url": QA, "verified": True}
    for read in (row, detail, item):
        assert read["state"] == "awaiting_prod_approval"
        assert read["look"] == looked
    assert "staging" in item["note"] and QA in item["note"]


async def test_a_project_with_no_staging_is_told_nothing_was_verified(env, monkeypatch):
    monkeypatch.setattr(_Promotion, "manifest", NO_STAGING)
    async with _worker(env):
        await _parked(env)
        row, detail, item = await _reads()

    for read in (row, detail, item):
        assert read["look"] == {"stage": "", "url": "", "verified": False}
    assert "no stage was verified" in item["note"]


async def test_a_place_to_look_that_nothing_observed_is_not_called_verified(env, monkeypatch):
    monkeypatch.setattr(_Promotion, "manifest", ONLY_A_PLACE_TO_LOOK)
    async with _worker(env):
        await _parked(env)
        row, detail, item = await _reads()

    for read in (row, detail, item):
        assert read["look"] == {"stage": "qa", "url": QA, "verified": False}
    assert "no stage was verified" in item["note"] and QA in item["note"]


async def test_a_job_parked_by_an_earlier_version_says_where_and_not_whether(env, monkeypatch):
    monkeypatch.setattr(_Promotion, "before", True)
    async with _worker(env):
        await _parked(env)
        row, detail, item = await _reads()

    for read in (row, detail, item):
        assert read["look"] == {"stage": "staging", "url": QA, "verified": None}
    assert QA in item["note"] and "verified" not in item["note"]


@pytest.mark.parametrize("declared, told", [
    ("https://bot:s3cretword@qa.acme.example/app", "https://qa.acme.example/app"),
    ("https://qa.acme.example/app?access_token=Abc123def456ghi", "https://qa.acme.example/app"),
])
async def test_the_address_leaves_without_a_credential(env, monkeypatch, declared, told):
    monkeypatch.setattr(_Promotion, "manifest", {"environments": {
        "staging": Environment(deploy_ref="staging", url=declared),
        "prod": Environment(deploy_ref="prod")}})
    async with _worker(env):
        await _parked(env)
        reads = await _reads()

    for read in reads:
        assert read["look"]["url"] == told
    assert "s3cretword" not in str(reads[2]) and "Abc123def456ghi" not in str(reads[2])


async def test_a_job_that_is_still_building_answers_null(env):
    held = asyncio.Event()
    _HOLD.append(held)
    async with _worker(env):
        await _start(env)
        row, detail, item = await _reads()
        held.set()

    assert row["state"] == "running"
    assert row["look"] is None and detail["look"] is None and item is None


async def test_a_job_at_its_merge_answers_null(env, monkeypatch):
    monkeypatch.setattr(_Promotion, "merged", False)
    async with _worker(env):
        handle = await _start(env)
        await _until(lambda: handle.query(JobWorkflow.awaiting_merge))
        row, detail, item = await _reads()

    assert row["state"] != "awaiting_prod_approval"
    assert row["look"] is None and detail["look"] is None
    assert item is None or item.get("look") is None


async def test_a_released_job_answers_null_and_its_history_replays(env):
    from gate_answers import approve_prod
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.worker import Replayer

    async with _worker(env):
        handle = await _parked(env)
        await approve_prod(handle, f"1.0.{uuid.uuid4().int % 1000}", "ana", "")
        assert (await handle.result()).state == JobState.DONE
        row, detail, item = await _reads()
        history = await handle.fetch_history()

    assert row["look"] is None and detail["look"] is None and item is None
    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
