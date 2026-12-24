"""The floor's status names every card between its merge and its delivery as a deploy being
watched, since when, and says for each thing in flight whether a restart is safe for it.

THE DEFECT. `beeverforge poller status` said "in flight: nothing" while a merged card's deploy was
still being watched. The job ends at the merge, and the watch (`DeployWatchWorkflow`, ADR-0005) is
a workflow of its own, abandoned by the job: the job list — `JobWorkflow`s — never counts it. An
installation restarted the factory in the middle of a watch; the watch survived and delivered the
card three minutes later, but the rule "install only when nothing is in flight" rested on a status
that did not tell the truth.

THE ONE SOURCE. The watch's own workflow on the engine: running from the merge until it settles the
card (`_the_last_stage`), the workflow the panel already reads for a merged job
(`view._deploy_state`) and the one that delivers the card. It is listed directly
(`view.list_watches`), so a later change's watch (`…-2`) and a card past the job list's newest
fifty are counted too.

What these tests pin:

- the lines, parseable: `in flight: nothing` or `in flight: N job(s)`, then `watching: N
  deploy(s)`, each thing with `restart: safe` or `restart: NOT safe` and why; an unread list is
  UNKNOWN, never nothing;
- on this file's own engine: a card merged and under watch is named by the floor's read and the
  status, since its watch started;
- on the same engine, a restart during the watch: the worker goes away, another starts, the watch
  resumes by itself and the card is delivered — the status said a restart was safe for it, and it
  was;
- the pause, which an operator reads before rolling, names the watches too;
- the watch's id read back: a later change, a Jira key, 0.7's prefix, an id of another shape.

THE ENGINE'S LIST. Temporal's time-skipping test server does not implement the visibility list
(`ListWorkflowExecutions` answers "unimplemented"), so `_Visible` answers it from the workflows the
test started, each DESCRIBED by the engine at the moment it is listed: the status and the start
time are the engine's own. Everything else is the real client.
"""

from __future__ import annotations

import asyncio
import re
import time

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker
from typer.testing import CliRunner

from beeverforge.contracts import JobState
from beeverforge.floor.ladder import FloorInputs
from beeverforge.runtime.temporal.io import (
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
)
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow

TQ = "test-the-status-names-every-deploy-being-watched"
#: The line `in flight` is said on, and the line `watching` is: what an installer parses.
IN_FLIGHT = re.compile(r"^in flight: (nothing|(\d+) job\(s\))$", re.MULTILINE)
WATCHING = re.compile(r"^watching: (\d+) deploy\(s\)$", re.MULTILINE)

JOB_RUNNING = {"project": "routing", "issue": "210", "status": "running", "state": "coding",
               "attention": False}
JOB_PARKED = {"project": "routing", "issue": "211", "status": "running", "state": "on_hold",
              "attention": True}
WATCH = {"project": "routing", "issue": "212", "change": 1, "since": "2026-12-13T10:02:11+00:00",
         "workflow_id": "beeverforge-deploy-routing-212"}


def _said(capsys, jobs, watches, **kw) -> str:
    from beeverforge.cli import _say_flight

    _say_flight(jobs, watches, **kw)
    return capsys.readouterr().out


# ── 1. the lines ─────────────────────────────────────────────────────────────────────────────────

def test_nothing_in_flight_and_a_deploy_watched_are_two_lines(capsys):
    out = _said(capsys, [], [WATCH])

    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert WATCHING.search(out).group(1) == "1", out
    [line] = [x for x in out.splitlines() if "routing #212" in x]
    assert "deploy being watched since 2026-12-13T10:02:11+00:00" in line, line
    assert "restart: safe" in line and "resumes by itself" in line, line


def test_a_running_build_is_not_safe_to_restart_and_a_job_waiting_on_a_person_is(capsys):
    out = _said(capsys, [JOB_RUNNING, JOB_PARKED], [])

    assert IN_FLIGHT.search(out).group(2) == "2", out
    assert WATCHING.search(out).group(1) == "0", out
    [running] = [x for x in out.splitlines() if "routing #210" in x]
    [parked] = [x for x in out.splitlines() if "routing #211" in x]
    assert "restart: NOT safe" in running, running
    assert "restart: safe" in parked and "waits on a person" in parked, parked


def test_an_unread_list_of_watches_is_unknown_never_nothing(capsys):
    out = _said(capsys, [], None)

    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert "watching: UNKNOWN" in out and WATCHING.search(out) is None, out


def test_the_status_command_asks_for_the_watches_and_says_them(monkeypatch):
    from beeverforge.cli import app
    from beeverforge.floor import reading as floor

    asked: list[tuple] = []

    async def gather(client=None, *, want=(), **_kw):
        asked.append(tuple(want))
        return FloorInputs(intake={"known": True, "on": True, "note": ""}, jobs=[],
                           watches=[WATCH], breakdowns=[], turns=[], other=[])

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)

    out = CliRunner().invoke(app, ["poller", "status"]).output

    assert asked and "watches" in asked[0], asked
    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert WATCHING.search(out).group(1) == "1" and "routing #212" in out, out


def test_the_pause_names_the_deploys_being_watched(monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import schedule

    async def gather(client=None, *, want=(), **_kw):
        return FloorInputs(jobs=[], watches=[WATCH] if "watches" in want else None,
                           breakdowns=[], turns=[], other=[])

    async def hold_poller(*, on, note):
        return {"changed": True, "was_on": True, "note": note}

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr(schedule, "hold_poller", hold_poller)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)

    out = asyncio.run(catalog._poller_hold(on=False, by=Actor(id="rob"), note="rolling"))

    assert out.ok, out.message
    assert out.data["watching"] == [WATCH], out.data
    assert "Nothing is in flight" in out.message and "1 deploy" in out.message, out.message
    assert "resumes by itself" in out.message, out.message


# ── 2. the watch's id, read back ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("wf_id, read", [
    ("beeverforge-deploy-routing-212", ("routing", "212", 1)),
    ("beeverforge-deploy-routing-212-2", ("routing", "212", 2)),
    ("beeverforge-deploy-routing-CONT-412", ("routing", "CONT-412", 1)),
    ("beeverforge-deploy-routing-CONT-412-3", ("routing", "CONT-412", 3)),
    ("beeverforge-deploy-demo-api-7", ("demo-api", "7", 1)),
    ("openfactory-deploy-routing-212", ("routing", "212", 1)),
    ("dw-6c1f", (None, None, 0)),
])
def test_a_watchs_id_names_its_card_and_its_change(wf_id, read):
    from beeverforge.runtime.temporal.view import parse_watch_id

    assert parse_watch_id(wf_id, known_projects=["routing", "demo", "demo-api"]) == read


# ── 3. on the engine ─────────────────────────────────────────────────────────────────────────────

#: The deploy's status, probe by probe — the last one held — and what the watch did.
PROBES: list[str] = []
PROBED: list[str] = []
SETTLED: list[str] = []


@activity.defn(name="check_deploy_status")
async def _probe(inp: DeployStatusInput) -> dict:
    status = PROBES[min(len(PROBED), len(PROBES) - 1)]
    PROBED.append(status)
    return {"status": status, "run_url": "u/7"}


@activity.defn(name="notify_deploy")
async def _notified(inp: DeployNotifyInput) -> None:
    return None


@activity.defn(name="notify_coordinator_say")
async def _narrated(inp) -> None:
    return None


@activity.defn(name="settle_ticket")
async def _settle(inp: HoldSyncInput) -> str:
    SETTLED.append(inp.state)
    return "settled"


@activity.defn(name="record_outcome")
async def _journal(inp: HoldSyncInput) -> str:
    return "recorded"


def _worker(env) -> Worker:
    """A worker of the factory. IT KEEPS NO WORKFLOW IN MEMORY (`max_cached_workflows=0`), so every
    step of a watch is replayed from the engine's history, as the worker started after a restart
    replays it — and no task is left on a dead worker's sticky queue, which the test server's
    skipped clock would wait on for ever."""
    return Worker(env.client, task_queue=TQ, workflows=[DeployWatchWorkflow],
                  activities=[_probe, _notified, _narrated, _settle, _journal],
                  max_cached_workflows=0)


class _Visible:
    """The engine's client, with the visibility list the test server does not implement answered
    from the workflows this test started, each described by the engine as it is listed."""

    def __init__(self, client, started: dict[str, str]) -> None:
        self._client, self._started = client, started

    def __getattr__(self, name):
        return getattr(self._client, name)

    def list_workflows(self, query: str):
        async def listed():
            for wf_id, kind in self._started.items():
                if f'"{kind}"' not in query:
                    continue
                described = await self._client.get_workflow_handle(wf_id).describe()
                if ('ExecutionStatus = "Running"' in query
                        and described.status != WorkflowExecutionStatus.RUNNING):
                    continue
                yield described

        return listed()


@pytest.fixture
async def env(monkeypatch):
    """This file's own ephemeral engine (`conftest.OWNS_ITS_ENGINE`)."""
    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    PROBES.clear(), PROBED.clear(), SETTLED.clear()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _until(what, why: str, *, within: float = 20.0) -> None:
    deadline = time.monotonic() + within
    while not what():
        if time.monotonic() > deadline:
            raise AssertionError(f"waited {within}s: {why}")
        await asyncio.sleep(0.02)


async def _a_card_merged_and_watched(env, issue: str):
    """The watch the job starts at the merge, with its id and its input (`_spawn_deploy_watch`),
    on a deploy still pending — and the floor that can see it."""
    wf_id = f"beeverforge-deploy-routing-{issue}"
    handle = await env.client.start_workflow(
        DeployWatchWorkflow.run,
        DeployWatchInput(project="routing", issue=issue, pr_url="https://x/pr/1",
                         workflow="deploy.yml", env="dev", timeout_minutes=45, delivers=True),
        id=wf_id, task_queue=TQ)
    await _until(lambda: PROBED, "the watch never looked at the deploy")
    # THE JOB ENDED AT THE MERGE: nothing but the watch is left on the engine for this card
    return handle, _Visible(env.client, {wf_id: "DeployWatchWorkflow"})


async def _status(client, capsys) -> str:
    from beeverforge.cli import _say_flight
    from beeverforge.floor import reading as floor

    got = await floor.gather(client, want=("jobs", "watches"))
    _say_flight(got.jobs, got.watches)
    return capsys.readouterr().out


@pytest.mark.owns_its_engine
async def test_a_card_merged_and_under_watch_is_named_by_the_status(env, capsys):
    PROBES[:] = ["pending"]
    async with _worker(env):
        handle, visible = await _a_card_merged_and_watched(env, "55")
        started = (await handle.describe()).start_time

        out = await _status(visible, capsys)

    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert WATCHING.search(out).group(1) == "1", out
    [line] = [x for x in out.splitlines() if "routing #55" in x]
    assert f"deploy being watched since {started.isoformat()}" in line, line
    assert "restart: safe" in line, line


@pytest.mark.owns_its_engine
async def test_a_restart_during_the_watch_still_delivers_the_card(env, capsys):
    PROBES[:] = ["pending", "pending", "success"]
    async with _worker(env):
        handle, visible = await _a_card_merged_and_watched(env, "56")
    # THE RESTART: the worker that ran the watch is gone, and no other runs yet

    out = await _status(visible, capsys)
    assert WATCHING.search(out).group(1) == "1" and "routing #56" in out, out
    assert "restart: safe" in out, out

    async with _worker(env):
        assert await handle.result() == "success"

    assert SETTLED == [JobState.DONE.value], "the card was not delivered after the restart"
    assert len(PROBED) == 3, PROBED
    assert WATCHING.search(await _status(visible, capsys)).group(1) == "0"


# ── 4. the floor's read, and the pause, when the list cannot be read ────────────────────────────

class _Listing:
    """An engine whose visibility list answers `wfs` — or raises, as one that is down does."""

    def __init__(self, wfs=(), *, raises: Exception | None = None) -> None:
        self.wfs, self.raises, self.asked = list(wfs), raises, []

    def list_workflows(self, query: str):
        self.asked.append(query)

        async def listed():
            if self.raises is not None:
                raise self.raises
            for wf in self.wfs:
                yield wf

        return listed()


async def test_the_floor_reads_the_watches_when_only_they_are_asked(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import view

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")
    # THE REGISTERED NAMES a watch's id is split by, as a job's is (`parse_job_id`)
    monkeypatch.setattr(view, "_registered_projects", lambda: ["routing"])
    since = datetime(2026, 12, 13, 10, 2, 11, tzinfo=UTC)
    engine = _Listing([SimpleNamespace(id="beeverforge-deploy-routing-212-2", start_time=since)])

    got = await floor.gather(engine, want=("watches",))

    assert got.watches == [{"workflow_id": "beeverforge-deploy-routing-212-2",
                            "project": "routing", "issue": "212", "change": 2,
                            "since": since.isoformat()}], got.watches
    assert engine.asked and '"DeployWatchWorkflow"' in engine.asked[0], engine.asked
    assert 'ExecutionStatus = "Running"' in engine.asked[0], engine.asked


async def test_a_list_of_watches_the_engine_did_not_give_is_unread_not_empty(monkeypatch):
    from beeverforge.floor import reading as floor

    monkeypatch.setenv("TEMPORAL_ADDRESS", "localhost:7233")

    got = await floor.gather(_Listing(raises=RuntimeError("visibility is down")),
                             want=("watches",))

    assert got.watches is None


def test_the_pause_command_prints_the_watching_line(monkeypatch):
    from beeverforge.cli import app
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import schedule

    async def gather(client=None, *, want=(), **_kw):
        return FloorInputs(jobs=[], watches=[WATCH] if "watches" in want else None,
                           breakdowns=[], turns=[], other=[])

    async def hold_poller(*, on, note):
        return {"changed": True, "was_on": True, "note": note}

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr(schedule, "hold_poller", hold_poller)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)

    out = CliRunner().invoke(app, ["poller", "pause", "--note", "rolling"]).output

    assert IN_FLIGHT.search(out).group(1) == "nothing", out
    assert WATCHING.search(out).group(1) == "1" and "routing #212" in out, out


def test_a_pause_that_could_not_read_the_watches_says_so(monkeypatch):
    from beeverforge.actions import catalog
    from beeverforge.actions.base import Actor
    from beeverforge.floor import reading as floor
    from beeverforge.runtime.temporal import schedule

    async def gather(client=None, *, want=(), **_kw):
        return FloorInputs(jobs=[], watches=None, breakdowns=[], turns=[], other=[])

    async def hold_poller(*, on, note):
        return {"changed": True, "was_on": True, "note": note}

    monkeypatch.setattr(floor, "gather", gather)
    monkeypatch.setattr(schedule, "hold_poller", hold_poller)
    monkeypatch.setattr("beeverforge.runtime.host.the_client", lambda: True)

    out = asyncio.run(catalog._poller_hold(on=False, by=Actor(id="rob"), note="rolling"))

    assert out.data["watching"] is None, out.data
    assert "deploy watches could not be read" in out.message, out.message
