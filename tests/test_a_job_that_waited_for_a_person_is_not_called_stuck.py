"""A job that waits for a person, or releases what a person approved, is not called stuck.

WHAT WAS WRONG: the stuck hours were counted from the run's start, and `view.is_wedged` told a
waiting job from a stuck one by `action is None`. The production approval gate carries no action, so
a release that waited past the hours was marked Stuck. Once it was approved, or once a parked job
was answered, the job ran with all its waiting counted against it: its card offered Stop as the only
answer, and `stop` ended the release or the run.

WHAT IS HELD HERE, on the real `JobWorkflow` on a time-skipping engine, its row read as the panel
reads it (`view._enriched`) and the real `stop`:
  · a job at the production gate is never stuck, as one at its merge is not;
  · an approved release is not stuck while it runs within the hours, and `stop` refuses it; past
    them it is stuck and `stop` ends it, so a release that hangs has a way out;
  · a job answered after a long stop is counted from when it went on;
  · the tech lead's rounds count the same hours;
  · a job the code before this recorded says when it went back to work, on its replay.

The engine's clock skips the waits. It does not go on while an activity runs, so the hours an
activity runs for are added to the clock the rule reads.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from gate_answers import approve_prod
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.worker import Worker

from beeverforge.actions import catalog
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal import connection
from beeverforge.runtime.temporal import view as tv
from beeverforge.runtime.temporal.io import PromoteInput, ReleaseInput
from beeverforge.runtime.temporal.vocabulary import MERGE_WAIT, WAITING
from beeverforge.runtime.temporal.workflow import JobWorkflow, KnowledgeRefreshWorkflow
from beeverforge.techlead.watch import STUCK_AFTER_ENV
from tests import test_a_card_that_waits_for_a_person_holds_no_place as lane
from tests import test_a_person_can_always_end_a_job as always
from tests import test_nobody_else_speaks_of_a_stop_the_tech_lead_has as rounds

env = lane.env
the_round = rounds.the_round


def _ago(hours: float) -> str:
    return (datetime.now(UTC) - timedelta(hours=hours)).isoformat()


# ── the rule ────────────────────────────────────────────────────────────────────────────────────

def test_a_job_at_either_gate_is_never_stuck_whatever_its_age():
    old = {"start_time": _ago(24 * 30), "action": None, "state": "running"}
    assert tv.is_wedged(old, live=True) is True
    at_production = {**old, "state": "awaiting_prod_approval"}
    at_its_merge = {**old, "state": "awaiting_your_merge", "action": {"kind": MERGE_WAIT}}
    assert tv.is_wedged(at_production, live=True) is False
    assert tv.is_wedged(at_its_merge, live=True) is False


class _Says:
    """A job's handle, asked since when it works and nothing else."""

    def __init__(self, answer) -> None:
        self.answer = answer

    async def query(self, name):
        assert name == "working"
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


# HOURS, NOT TIMESTAMPS, IN THE PARAMETERS: a value of them can be a test's name, and every worker
# of `-n auto` has to collect the same names
@pytest.mark.parametrize("answer, hours", [
    (1, None),                                   # it went back to work an hour ago
    (12, 12),
    ({"since": ""}, 48),                         # it never waited: from its start
    (None, 48),                                  # a worker older than the question
    (RuntimeError("unknown query"), 48),         # it fails the question: its Stop stays
    (tv.JobSilent("no answer"), None),           # it could not be asked
])
async def test_the_stuck_hours_are_counted_from_when_the_job_went_back_to_work(answer, hours):
    if isinstance(answer, int):
        answer = {"since": _ago(answer)}
    row = {"start_time": _ago(48), "action": None, "state": "running"}
    got = await tv.wedged_hours(_Says(answer), row, live=True)
    assert got is None if hours is None else got == pytest.approx(hours, abs=0.1)


@pytest.mark.parametrize("worked, started, taken", [
    (1, 48, False),
    (12, 48, True),
    (None, 48, True),        # it names no moment: from its start, as the button counts
    (None, 1, False),
])
def test_stop_counts_a_running_release_as_the_button_does(monkeypatch, worked, started, taken):
    engine, _ = always._world(monkeypatch, "running", "in_progress")
    monkeypatch.setattr(catalog, "_journal_the_stop", lambda *a, **k: None)
    since = "" if worked is None else _ago(worked)

    async def described(self):
        return SimpleNamespace(status=tv.WorkflowExecutionStatus.RUNNING, raw_description=None,
                               start_time=datetime.fromisoformat(_ago(started)))

    async def query(self, name):
        return {"since": since, "releasing": True} if name == "working" else None

    monkeypatch.setattr(always._Handle, "describe", described)
    monkeypatch.setattr(always._Handle, "query", query)

    out = always._do("stop")

    assert out.ok is taken, out.message
    assert engine.ended is taken, engine.told


class _ParkedBoard:
    """The card where a job at its production gate leaves it, and through its release."""

    def __init__(self, card: str) -> None:
        self.card = card

    def columns(self):
        return {self.card: "Needs Tech Intervention"}


def _move_the_card(monkeypatch, card: str):
    """The real `card_move` of a card parked on the board, back to the backlog."""
    proj = SimpleNamespace(name="shop", language="en", shared_board=False)
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (
        proj, always._Tracker("in_progress"), _ParkedBoard(card), None))
    monkeypatch.setattr(connection, "address", lambda: "the-test-engine")
    return catalog._card_move(project="shop", issue=card, column="Backlog", by=always.BY)


@pytest.mark.parametrize("worked, names_stop", [(1, False), (12, True)])
def test_a_card_move_names_stop_over_a_release_only_once_stop_takes_it(
        monkeypatch, worked, names_stop):
    always._world(monkeypatch, "running", "in_progress")
    since = _ago(worked)

    async def query(self, name):
        return {"since": since, "releasing": True} if name == "working" else None

    monkeypatch.setattr(always._Handle, "query", query)

    out = asyncio.run(_move_the_card(monkeypatch, "87"))

    assert not out.ok and ("`stop`" in out.message) is names_stop, out.message


# ── the real job ────────────────────────────────────────────────────────────────────────────────

async def _row(env, monkeypatch, card: str, *, ran_for: timedelta = timedelta()) -> dict:
    """The card's row as the job list builds it, its hours read on the engine's clock."""
    now = await env.get_current_time() + ran_for
    monkeypatch.setattr(tv, "_hours_since", lambda when: (
        (now - datetime.fromisoformat(str(when))).total_seconds() / 3600 if when else 0.0))
    return await tv._enriched(lane.W.client, await lane._job(card).describe(), "default", ["shop"])


@pytest.fixture
def stop(monkeypatch):
    """The real `stop`, with the card's tracker and board doubled."""
    tracker = always._Tracker("in_progress")
    proj = SimpleNamespace(name="shop", language="en", shared_board=False)

    async def connected():
        return lane.W.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_board_pair", lambda name: (
        proj, tracker, always._Board("in_progress", tracker), None))
    monkeypatch.setattr(catalog, "_journal_the_stop", lambda *a, **k: None)

    async def run(card: str):
        return await catalog._stop(project="shop", issue=card, by=always.BY)
    return run


class _Release:
    """A production release that runs until it is told to end."""

    def __init__(self) -> None:
        self.may_end = asyncio.Event()

        @activity.defn(name="release_prod")
        async def release(inp: ReleaseInput) -> RunResult:
            lane.W.did.append(f"release {inp.issue}")
            await self.may_end.wait()
            return RunResult(ticket_id=inp.issue, state=JobState.DONE)

        self.activity = release


def _worker(env, release: _Release) -> Worker:
    """NOTHING IS KEPT BETWEEN TWO TASKS, as by a worker installed while the job ran: every answer
    is read off a replay."""
    mocks = [release.activity if m is lane.releases else m for m in lane.MOCKS]
    return Worker(env.client, task_queue=lane.TQ, activities=mocks, max_cached_workflows=0,
                  workflows=[JobWorkflow, KnowledgeRefreshWorkflow, lane.NoDeployToWatch])


async def _at_the_production_gate(env) -> None:
    lane.W.ends["1"] = lambda inp: RunResult(
        ticket_id="1", state=JobState.MERGED, pr_url=lane._pr("1"),
        environments=["staging", "prod"])
    lane.W.merged.add("1")
    await lane._picked_up("1")
    await lane._later(env, 10)       # its last steps before the gate
    await lane._stands("1", WAITING)


@lane.owns
async def test_a_release_is_not_stuck_while_it_waits_nor_while_it_runs(env, monkeypatch, stop):
    release = _Release()
    async with _worker(env, release):
        await _at_the_production_gate(env)
        await env.sleep(timedelta(hours=12))
        row = await _row(env, monkeypatch, "1")
        assert (row["state"], row["wedged"], row["need"]) == (
            "awaiting_prod_approval", False, "approval"), row

        await approve_prod(lane._job("1"), "1.0", "somebody")
        await lane._until("the release", lane._said("release 1"))
        row = await _row(env, monkeypatch, "1")
        assert (row["state"], row["wedged"], row["need"]) == ("running", False, None), row

        refused = await stop("1")
        assert not refused.ok and "its approved release is running" in refused.message, refused
        # …and the card's move does not send the person to the act that just refused
        moved = await _move_the_card(monkeypatch, "1")
        assert not moved.ok and "approved release" in moved.message, moved
        assert "`stop`" not in moved.message, moved
        described = await lane._job("1").describe()
        assert described.status == WorkflowExecutionStatus.RUNNING

        release.may_end.set()
        done = await lane._job("1").result()
    assert done["state"] == "done", done


@lane.owns
async def test_a_release_that_outlasts_the_hours_is_stuck_and_stop_ends_it(env, monkeypatch, stop):
    release = _Release()
    async with _worker(env, release):
        await _at_the_production_gate(env)
        await approve_prod(lane._job("1"), "1.0", "somebody")
        await lane._until("the release", lane._said("release 1"))

        row = await _row(env, monkeypatch, "1", ran_for=timedelta(hours=11))
        assert (row["wedged"], row["need"]) == (True, "wedged"), row
        stopped = await stop("1")
        assert stopped.ok, stopped.message
        described = await lane._job("1").describe()
        assert described.status == WorkflowExecutionStatus.TERMINATED
        release.may_end.set()


@lane.owns
async def test_a_job_answered_after_a_long_stop_is_counted_from_when_it_went_on(env, monkeypatch):
    lane.W.ends["1"] = lane._stopped
    async with lane._worker(env):
        await lane._picked_up("1")
        await lane._stands("1", WAITING)
        await env.sleep(timedelta(hours=12))
        lane.W.builds["1"] = asyncio.Event()
        await lane._job("1").signal("act_on_impediment", args=["resume", "a"])

        async def built_again() -> bool:
            return lane.W.did.count("build 1") == 2
        await lane._until("the second run", built_again)

        row = await _row(env, monkeypatch, "1")
        assert (row["state"], row["wedged"], row["need"]) == ("running", False, None), row
        row = await _row(env, monkeypatch, "1", ran_for=timedelta(hours=11))
        assert (row["wedged"], row["need"]) == (True, "wedged"), "a run that hangs has no way out"
        lane.W.builds["1"].set()


@lane.owns
async def test_a_pause_on_a_usage_limit_is_not_in_the_stuck_hours(env, monkeypatch):
    """A PAUSE KEEPS THE JOB'S PLACE, so nothing but the end of its wait moves the clock."""
    until = (datetime.now(UTC) + timedelta(hours=12)).isoformat()
    lane.W.ends["1"] = lambda inp: RunResult(
        ticket_id="1", state=JobState.PAUSED, note="usage limit", retry_at=until)
    async with lane._worker(env):
        await lane._picked_up("1")

        async def paused():
            return await lane._job("1").query("awaiting_action")
        await lane._until("the pause", paused)
        await env.sleep(timedelta(hours=11))
        lane.W.builds["1"] = asyncio.Event()
        await lane._job("1").signal("act_on_impediment", args=["resume", ""])

        async def built_again() -> bool:
            return lane.W.did.count("build 1") == 2
        await lane._until("the second run", built_again)

        row = await _row(env, monkeypatch, "1")
        assert (row["state"], row["wedged"], row["need"]) == ("running", False, None), row
        lane.W.builds["1"].set()


@lane.owns
async def test_the_watch_of_a_merge_is_not_in_the_stuck_hours(env, monkeypatch):
    """AN ARMED MERGE NEVER GIVES THE JOB'S PLACE UP, so only the end of the watch moves the clock.
    The stuck hours are six minutes here, and the build of the merge is waited for ten."""
    monkeypatch.setenv(STUCK_AFTER_ENV, "0.1")
    staging = asyncio.Event()

    @activity.defn(name="promote_staging")
    async def promoting(inp: PromoteInput) -> RunResult:
        lane.W.did.append(f"stage {inp.issue}")
        await staging.wait()
        return RunResult(ticket_id=inp.issue, state=JobState.DONE)

    lane.W.ends["1"] = lambda inp: RunResult(
        ticket_id="1", state=JobState.PR_OPEN, pr_url=lane._pr("1"), auto_merge=True,
        environments=["staging"])
    lane.W.ci["1"] = CiDecision(verdict="pending", action=WAIT)
    mocks = [promoting if m is lane.stages else m for m in lane.MOCKS]
    async with Worker(env.client, task_queue=lane.TQ, activities=mocks,
                      workflows=[JobWorkflow, KnowledgeRefreshWorkflow, lane.NoDeployToWatch]):
        await lane._picked_up("1")

        async def watching():
            return await lane._job("1").query("awaiting_merge")
        await lane._until("the watch of the merge", watching)
        await lane._later(env, 10)
        lane.W.merged.add("1")
        await lane._later(env, 1)
        await lane._until("the promotion", lane._said("stage 1"))

        row = await _row(env, monkeypatch, "1")
        assert (row["state"], row["wedged"]) == ("running", False), row
        staging.set()


# ── the tech lead's rounds ──────────────────────────────────────────────────────────────────────

ARMED = {"pr_url": "https://f/1", "auto": True}


@pytest.mark.parametrize("gate", [None, ARMED], ids=["at no gate", "waiting for its build"])
@pytest.mark.parametrize("worked, said", [(1, False), (12, True)])
def test_the_rounds_count_the_hours_since_the_job_went_back_to_work(
        the_round, monkeypatch, gate, worked, said):
    class Handle:
        async def query(self, name, *a, **k):
            if name == "working":
                return {"since": _ago(worked), "releasing": False}
            return gate if name == "awaiting_merge" else None

    class Client:
        def list_workflows(self, *_a, **_k):
            async def rows():
                yield SimpleNamespace(id="beeverforge-acme-5", run_id="r", execution_timeout=None,
                                      start_time=datetime(2020, 1, 1, tzinfo=UTC))
            return rows()

        def get_workflow_handle(self, *_a, **_k):
            return Handle()

    monkeypatch.setattr(acts, "engine_client", lambda: Client())
    the_round.run("off")
    assert bool(the_round.said) is said, the_round.said


# ── the jobs that run when this is installed ────────────────────────────────────────────────────

@pytest.mark.parametrize("name", ["an_unknown_stop_answered_and_merged",
                                  "its_merge_adjusted_and_merged"])
async def test_a_job_the_code_before_this_recorded_says_when_it_went_back_to_work(name):
    job = await lane._replayed(lane.FIXTURES / f"{name}.json")
    assert job.working()["since"], job.working()
