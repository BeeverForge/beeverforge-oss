"""Two deployments on two namespaces share no floor and collide on no schedule; Temporal Cloud is
a tested engine target when its credentials are supplied.

`WorkflowEnvironment.start_local` starts a real self-hosted Temporal dev server for this module,
with two namespaces of its own (`alpha`, `beta`). The workflow rows use its real client and the
real `_free_slots`; the schedule rows create the same fixed id in each namespace. The Cloud row
uses `connection.connect()` with `TEST_TEMPORAL_CLOUD_*` when a deployment supplies them, and skips
naming what is missing where nobody did.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import timedelta

import pytest
from temporalio import workflow
from temporalio.client import Client
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.listeners import ENGINE
from beeverforge.runtime.temporal import activities as act
from beeverforge.runtime.temporal import connection, schedule
from beeverforge.runtime.temporal.io import JobParams

pytestmark = [pytest.mark.owns_its_engine, pytest.mark.network]

CLOUD_VARS = ("TEST_TEMPORAL_CLOUD_ENDPOINT", "TEST_TEMPORAL_CLOUD_NAMESPACE",
              "TEST_TEMPORAL_CLOUD_API_KEY")


@workflow.defn(name="CloudEngineProbe")
class CloudEngineProbe:
    @workflow.run
    async def run(self) -> str:
        return "ok"


@pytest.fixture
async def two_namespaces():
    env = await WorkflowEnvironment.start_local(
        data_converter=pydantic_data_converter,
        dev_server_extra_args=["-n", "alpha", "-n", "beta"])
    try:
        target = env.client.service_client.config.target_host
        alpha = await Client.connect(target, namespace="alpha",
                                     data_converter=pydantic_data_converter)
        beta = await Client.connect(target, namespace="beta",
                                    data_converter=pydantic_data_converter)
        yield alpha, beta
    finally:
        await env.shutdown()


async def test_each_deployment_creates_its_own_schedule_in_its_own_namespace(
        two_namespaces, monkeypatch):
    alpha, beta = two_namespaces
    target = alpha.service_client.config.target_host
    for name in ENGINE.reach_vars:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(ENGINE.reach_vars[0], target)

    async with asyncio.timeout(120):
        for space in ("alpha", "beta"):
            monkeypatch.setenv("TEMPORAL_NAMESPACE", space)
            connection.forget()
            await schedule.ensure_poller()
        connection.forget()

        described = await alpha.get_schedule_handle(schedule.SCHEDULE_ID).describe()
        assert described.schedule.spec.intervals[0].every == timedelta(minutes=3)
        await beta.get_schedule_handle(schedule.SCHEDULE_ID).describe()
        await alpha.get_schedule_handle(schedule.SCHEDULE_ID).delete()
        await beta.get_schedule_handle(schedule.SCHEDULE_ID).describe()


async def test_two_deployments_on_two_namespaces_share_no_floor(two_namespaces, monkeypatch):
    alpha, beta = two_namespaces
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "1")
    monkeypatch.setenv("TEMPORAL_NAMESPACE", "alpha")
    for name in ENGINE.reach_vars:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(ENGINE.reach_vars[0], alpha.service_client.config.target_host)

    async with asyncio.timeout(120):
        running = await alpha.start_workflow(
            "JobWorkflow", JobParams(project="p", issue="1"), id="floor-is-one",
            task_queue="floor-probe")
        try:
            # THE ENGINE LISTS A JOB A MOMENT AFTER IT STARTS IT: measured, up to a second later
            while not [job async for job in alpha.list_workflows("WorkflowId = 'floor-is-one'")]:
                await asyncio.sleep(0.05)
            assert await act._free_slots(alpha) == 0, "the job in alpha did not fill alpha's floor"
            assert await act._free_slots(beta) == 1, "alpha's job took a slot on beta's floor"
        finally:
            await running.terminate("done")
        assert connection.namespace() == "alpha"


async def test_temporal_cloud_is_a_tested_engine_target(monkeypatch):
    missing = [name for name in CLOUD_VARS if not os.environ.get(name)]
    if missing:
        pytest.skip("Temporal Cloud target is opt-in; set " + ", ".join(missing))
    endpoint = os.environ[CLOUD_VARS[0]]
    namespace = os.environ[CLOUD_VARS[1]]
    api_key = os.environ[CLOUD_VARS[2]]

    for name in ENGINE.reach_vars:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv(ENGINE.reach_vars[0], endpoint)
    monkeypatch.setenv("TEMPORAL_NAMESPACE", namespace)
    monkeypatch.setenv("TEMPORAL_API_KEY", api_key)
    connection.forget()
    try:
        client = await connection.connect(within=30)
        assert getattr(client, "api_key", None), "the Cloud connection did not present its API key"
        queue = f"cloud-probe-{uuid.uuid4().hex[:8]}"
        async with Worker(client, task_queue=queue, workflows=[CloudEngineProbe]):
            result = await client.execute_workflow(
                CloudEngineProbe.run, id=f"cloud-probe-{uuid.uuid4().hex[:12]}",
                task_queue=queue, execution_timeout=timedelta(seconds=60))
        assert result == "ok"
    finally:
        connection.forget()
