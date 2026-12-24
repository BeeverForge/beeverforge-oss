"""#960 — every job that holds a lane and waits on anything but its own pass is listed for attention.

A job whose `run_job` errored past its retries is parked `on_hold` by the workflow, which stays
RUNNING and holds the lane. The journal never learned it (the pass crashed before writing), so
`/api/attention` — which read only the journal — did not list it, while `poller_pause` counted it
in `in_flight`: a deployment waiting for the lanes to drain waited for ever.
"""
import asyncio
from datetime import datetime, timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.floor.ladder import answers_offered, need_kind, waits_on_a_person
from beeverforge.runtime.temporal.io import RunJobInput
from beeverforge.runtime.temporal.vocabulary import ATTENTION_STATES
from beeverforge.runtime.temporal.workflow import JobParams, JobWorkflow
from tests.a_job_workflow_on_a_test_queue import (
    TQ,
    _start,
    _wait_parked,
    failing_run_job,
    mock_promote_staging,
    mock_refresh_knowledge,
    mock_release_prod,
    mock_status_merged,
    mock_stop_job,
)


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


# A SELF-HEAL PARK CARRIES THE TIME IT WAKES — the real one does (see the engine test below), and a
# park with a timer in the future is exactly what the floor could mistake for rung 6, "waiting on a
# clock". So the hand-written row carries one too.
ERRORED = {
    "project": "acme", "issue": "7", "status": "running", "state": "on_hold",
    "attention": True, "wedged": False,
    "action": {"kind": "self_healing", "state": "on_hold", "wakes_at": "2099-12-07T10:05:00+00:00",
               "note": "job errored after retries: push failed: could not freeze the box",
               "parked_at": "2026-12-07T10:00:00+00:00"},
}
ERRORED = {**ERRORED, "need": "impediment", "options": answers_offered(ERRORED)}
RUNNING_PASS = {"project": "acme", "issue": "8", "status": "running", "state": "running",
                "attention": False, "wedged": False, "action": None, "need": None, "options": None}
ARMED_MERGE = {"project": "acme", "issue": "9", "status": "running", "state": "merging",
               "attention": False, "wedged": False, "need": None, "options": None,
               "action": {"kind": "merge_wait", "auto": True, "working": False}}
ROWS = [ERRORED, RUNNING_PASS, ARMED_MERGE]


class Engine:
    def __init__(self, rows):
        self.rows = rows

    async def connect(self):
        return "client"

    async def list_jobs(self, client, namespace, **kwargs):
        return [dict(r) for r in self.rows]


def _is_running_a_pass(row):
    """The one thing a lane may hold without anybody being asked: its own pass, or an armed merge
    the engine clears itself when CI passes."""
    return row["state"] in ("running", "merging", "repairing") and not waits_on_a_person(row)


def _engine(monkeypatch, journal=(), rows=ROWS):
    from beeverforge.api import app

    monkeypatch.setattr(app, "_temporal", lambda: (Engine(rows), "addr", "ns"))
    monkeypatch.setattr(app, "_journal_jobs", lambda _actor: list(journal))
    monkeypatch.setattr(app, "_closed_refs_of", lambda project, refs, timeout: set())
    return app


def _attention(monkeypatch, journal=(), rows=ROWS):
    return asyncio.run(_engine(monkeypatch, journal, rows).attention())


async def _in_flight(monkeypatch, rows):
    from beeverforge.actions.base import Actor
    from beeverforge.actions.catalog import _poller_hold
    from beeverforge.floor import ladder
    from beeverforge.floor import reading as floor_reading
    from beeverforge.runtime.temporal import schedule

    async def _gather(client=None, *, want=(), **_kw):
        return ladder.FloorInputs(jobs=[dict(r) for r in rows], connected=True)

    async def _hold(*, on, note):
        return {"changed": True, "was_on": not on, "note": note}

    monkeypatch.setattr(floor_reading, "gather", _gather)
    monkeypatch.setattr(schedule, "hold_poller", _hold)
    outcome = await _poller_hold(on=False, by=Actor(id="op"), note="rolling")
    return {(j["project"], j["issue"]) for j in outcome.data["in_flight"]}


def test_an_errored_job_parked_on_hold_is_in_attention_with_skip_and_resume(monkeypatch):
    # the journal's last word for it is `running`: the pass crashed before it wrote anything
    out = _attention(monkeypatch, journal=[
        {"project": "acme", "issue": "7", "state": "running", "updated": "t", "events": 3}])
    (entry,) = [j for j in out if j["issue"] == "7"]
    assert [o["key"] for o in entry["options"]] == ["resume", "skip"]
    assert "push failed" in entry["reason"]
    assert [j["issue"] for j in out] == ["7"], "a running pass or an armed merge is not asked"


def test_a_job_the_journal_lists_is_not_listed_twice_and_gains_its_answers(monkeypatch):
    out = _attention(monkeypatch, journal=[
        {"project": "acme", "issue": "7", "state": "on_hold", "updated": "t", "events": 3}])
    assert [j["issue"] for j in out] == ["7"]
    assert [o["key"] for o in out[0]["options"]] == ["resume", "skip"]


def test_every_job_in_flight_that_is_not_running_a_pass_is_in_attention(monkeypatch):
    in_flight = asyncio.run(_in_flight(monkeypatch, ROWS))
    assert ("acme", "7") in in_flight

    listed = {(j["project"], j["issue"]) for j in _attention(monkeypatch, journal=[
        {"project": "acme", "issue": "7", "state": "running", "updated": "t", "events": 3}])}
    running_a_pass = {(j["project"], j["issue"]) for j in ROWS if _is_running_a_pass(j)}
    assert in_flight - running_a_pass <= listed
    assert ("acme", "8") not in listed  # the pass that is running is not a question
    # AN ARMED AUTO-MERGE HOLDS A LANE AND IS LEFT OUT ON PURPOSE: it merges itself when CI passes,
    # so no answer a person could give clears it (the release note says so)
    assert ("acme", "9") in in_flight and ("acme", "9") not in listed


def test_an_errored_self_heal_park_is_rung_5_needs_you():
    from beeverforge.floor import ladder

    one = ladder.state(ladder.FloorInputs(jobs=[dict(ERRORED)], connected=True))
    assert one.rung == 5 and one.cause == "needs_you"
    assert "acme #7" in one.clause


def test_a_full_page_of_running_runs_still_lists_the_errored_job_and_says_it_may_be_partial(
        monkeypatch):
    from beeverforge.api import app

    page = [{"project": "p", "issue": str(n), "status": "running", "state": "running",
             "attention": False, "wedged": False, "action": None, "need": None, "options": None}
            for n in range(app._RUNNING_PAGE - 1)] + [ERRORED]
    out = _attention(monkeypatch, journal=[
        {"project": "acme", "issue": "7", "state": "running", "updated": "t", "events": 3}],
        rows=page)
    (entry,) = [j for j in out if j["issue"] == "7"]
    assert [o["key"] for o in entry["options"]] == ["resume", "skip"]
    assert "may be missing" in entry["note"]


def test_the_engine_is_read_once_per_request(monkeypatch):
    reads = []

    class Counting(Engine):
        async def list_jobs(self, client, namespace, **kwargs):
            reads.append(1)
            return await super().list_jobs(client, namespace, **kwargs)

    from beeverforge.api import app

    _engine(monkeypatch, journal=[
        {"project": "acme", "issue": "7", "state": "on_hold", "updated": "t", "events": 3}])
    monkeypatch.setattr(app, "_temporal", lambda: (Counting(ROWS), "addr", "ns"))
    asyncio.run(app.attention())
    assert len(reads) == 1


@activity.defn(name="run_job")
async def a_run_job_that_loses_its_connection(inp: RunJobInput) -> RunResult:
    # the classifier reads this as transient, so the workflow parks it as a SELF-HEAL wait with a
    # timer, not as an impediment — the shape of the push failure #960 was reported on
    raise RuntimeError("push failed: connection reset by peer")


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("run_job, kind", [
    (failing_run_job, "impediment"),
    (a_run_job_that_loses_its_connection, "self_healing"),
], ids=["an_operator_wait", "a_self_heal_wait"])
async def test_an_errored_job_parks_and_skip_frees_its_lane(
        env: WorkflowEnvironment, monkeypatch, run_job, kind):
    worker = Worker(
        env.client, task_queue=TQ, workflows=[JobWorkflow],
        activities=[run_job, mock_status_merged, mock_stop_job, mock_refresh_knowledge,
                    mock_promote_staging, mock_release_prod],
    )
    async with worker:
        h = await _start(env.client, JobParams(project="p", issue="960", promote=False,
                                               impediment_deadline_days=30))
        await _wait_parked(h)
        if kind == "impediment":    # run once more by the factory first (ADR-0065)
            await env.sleep(timedelta(minutes=12))
            await _wait_parked(h)
        act = await h.query(JobWorkflow.awaiting_action)
        assert act["state"] == JobState.ON_HOLD.value and "errored" in act["note"]
        # BOTH PARKS CARRY A TIMER IN THE FUTURE (the self-heal's nap, the operator wait's
        # deadline), which is what could put them on rung 6 instead of 5
        assert act["kind"] == kind
        assert datetime.fromisoformat(act["wakes_at"]) > await env.get_current_time()
        # the row the engine's own listing builds for this park (`view._enriched`), from the real
        # park's own `kind`, `wakes_at` and `note` — nothing about it written by hand
        row = {"project": "p", "issue": "960", "status": "running", "state": act["state"],
               "action": act, "wedged": False,
               "attention": act["state"] in ATTENTION_STATES}
        row = {**row, "need": need_kind(row), "options": answers_offered(row)}
        assert waits_on_a_person(row)
        assert [o["key"] for o in answers_offered(row)] == ["resume", "skip"]
        out = await _engine(monkeypatch, rows=[row], journal=[
            {"project": "p", "issue": "960", "state": "running", "updated": "t", "events": 1}
        ]).attention()
        (entry,) = [j for j in out if j["issue"] == "960"]
        assert [o["key"] for o in entry["options"]] == ["resume", "skip"]
        assert entry["reason"] == act["note"]
        assert ("p", "960") in await _in_flight(monkeypatch, [row])
        from beeverforge.floor import ladder
        floor = ladder.state(ladder.FloorInputs(jobs=[row], connected=True))
        assert (floor.rung, floor.cause) == (5, "needs_you"), (
            f"the real {kind} park is on rung {floor.rung} ({floor.cause}), not Needs you")
        await h.signal(JobWorkflow.act_on_impediment, args=["skip"])
        result = await h.result()
    assert result.state == JobState.SKIPPED
