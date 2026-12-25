"""The person who asked hears of a delivery when the deploy watch next looks at the deploy.

SEEN IN A REHEARSAL: six changes, each with its own deploy, were told to the person who asked 19 to
64 seconds after their deploy had ended. The watch looked once a minute, so the wait for its next
look alone could be a minute, before the session said a word.

THE CLAIM: a deploy that has ended is seen, and its outcome handed on, within twenty seconds.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.worker import Worker

from beeverforge.runtime.temporal.io import DeployNotifyInput, DeployStatusInput, DeployWatchInput
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow
from tests.test_a_deploy_watch_never_dies_without_a_verdict import (  # noqa: F401
    _record_outcome,
    _say,
    _settle_ticket,
    wenv,
)

pytestmark = pytest.mark.owns_its_engine

TQ = "test-a-deploy-that-ended-is-seen"


@pytest.mark.parametrize("ends_after", [65, 5, 119])
async def test_a_deploy_that_ended_is_handed_on_within_twenty_seconds(wenv, ends_after):  # noqa: F811
    began = await wenv.get_current_time()
    ended = began + timedelta(seconds=ends_after)
    told: list = []

    @activity.defn(name="check_deploy_status")
    async def read(inp: DeployStatusInput) -> dict:
        over = await wenv.get_current_time() >= ended
        return {"status": "success" if over else "pending", "run_url": "u/7"}

    @activity.defn(name="notify_deploy")
    async def notify(inp: DeployNotifyInput) -> None:
        told.append(await wenv.get_current_time())

    async with Worker(wenv.client, task_queue=TQ, workflows=[DeployWatchWorkflow],
                      activities=[read, notify, _settle_ticket, _record_outcome, _say]):
        out = await wenv.client.execute_workflow(
            DeployWatchWorkflow.run,
            DeployWatchInput(project="acme", issue="12", pr_url="https://x/pr/1",
                             workflow="deploy.yml"),
            id=f"dw-{uuid.uuid4()}", task_queue=TQ)

    assert out == "success" and len(told) == 1
    assert timedelta(0) <= told[0] - ended <= timedelta(seconds=20), told[0] - ended
