"""#1297 — the restart report names what a worker is running besides jobs, breakdowns and turns.

A tech lead's turn, a periodic round, a document ingestion or a card's comment being answered ran
with "in flight: nothing" over them. Each running activity is now listed with whether a restart is
safe for it, read from the try that is running.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity, workflow
from temporalio.common import RetryPolicy
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import UnsandboxedWorkflowRunner, Worker

from beeverforge.cli import _say_flight
from beeverforge.runtime.temporal import attempts, view

pytestmark = pytest.mark.owns_its_engine

_ONE = RetryPolicy(maximum_attempts=1)
_TWO = RetryPolicy(maximum_attempts=2)


@activity.defn(name="diagnose_impediment")
async def posts() -> None:
    await asyncio.sleep(30)


@activity.defn(name="techlead_session_turn")
async def turns_of_the_lead() -> None:
    await asyncio.sleep(30)


@workflow.defn(name="SomeOtherWorkflow")
class Other:
    @workflow.run
    async def run(self) -> None:
        await asyncio.gather(
            workflow.execute_activity(posts, start_to_close_timeout=timedelta(minutes=5),
                                      retry_policy=_ONE),
            workflow.execute_activity(turns_of_the_lead,
                                      start_to_close_timeout=timedelta(minutes=5),
                                      retry_policy=_TWO))


async def test_each_running_activity_is_listed_with_what_a_restart_does_to_it():
    async with await WorkflowEnvironment.start_local() as env:
        async with Worker(env.client, task_queue="q", workflows=[Other],
                          activities=[posts, turns_of_the_lead],
                          workflow_runner=UnsandboxedWorkflowRunner(),
                          graceful_shutdown_timeout=timedelta(0)):
            h = await env.client.start_workflow(Other.run, id="other-1", task_queue="q")
            rows: list[dict] = []
            for _ in range(200):
                rows = await view.list_other_work(env.client)
                if len(rows) == 2 and all(r["since"] for r in rows):
                    break
                await asyncio.sleep(0.05)
            await h.terminate()

    safe = {r["activity"]: r["safe"] for r in rows}
    assert safe == {"diagnose_impediment": False, "techlead_session_turn": True}, rows
    assert all(r["workflow_id"] == "other-1" for r in rows), rows


@pytest.mark.parametrize("read", [view._working, view._answering])
@pytest.mark.parametrize("status", [RPCStatusCode.NOT_FOUND, RPCStatusCode.UNAVAILABLE])
async def test_a_workflow_gone_since_it_was_listed_runs_nothing_and_an_unread_one_is_said(
        read, status):
    async def describe():
        raise RPCError("no", status, b"")

    client = SimpleNamespace(get_workflow_handle=lambda _id: SimpleNamespace(describe=describe))
    if status == RPCStatusCode.NOT_FOUND:
        assert await read(client, ["w"]) == []
    else:
        with pytest.raises(RPCError):
            await read(client, ["w"])


def test_a_round_on_its_only_try_is_safe_because_the_next_one_does_it():
    assert attempts.after_a_restart("product_sweep", 1, 1)[0]
    assert attempts.after_a_restart("techlead_writes_cards", 1, 1)[0]    # its workflow does
    assert attempts.after_a_restart("look_at_authorised_merge", 1, 1)[0]
    assert not attempts.after_a_restart("onboard_product", 1, 1)[0]
    safe, why = attempts.after_a_restart("work_out_card_comment", 1, 1)
    assert not safe and "runs it again" in why and "only try" not in why, why
    assert not attempts.after_a_restart("techlead_session_turn", 2, 2)[0]


def test_only_what_a_restart_ends_is_in_flight_and_unread_is_never_nothing(capsys):
    row = {"workflow_id": "w", "activity": "onboard_product", "since": "t", "attempt": 1,
           "safe": False, "why": "y"}
    for other, first in (([], "nothing"), ([row], "1 other task(s)"),
                         ([{**row, "safe": True}], "nothing"), (None, "UNKNOWN")):
        _say_flight([], [], [], [], other)
        said = capsys.readouterr().out
        line = said.splitlines()[0]
        assert line.startswith(f"in flight: {first}"), said
        assert ("restart: " in said) == bool(other), said
        counted = [x for x in said.splitlines() if x.startswith("other work: ")]
        assert len(counted) == 1, said
        assert counted[0].split()[2] == ("UNKNOWN" if other is None else str(len(other))), said
