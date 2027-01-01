"""At its merge wait a job always takes at least one of `merge`, `adjust`, `discard`, `skip` and
`stop`, and no refusal names one that refuses.

While a pass worked on the pull request, `merge`, `adjust` and `discard` refused, `skip` had nothing
to skip and `stop` refused too, naming the first three: the lane stayed held until the pass and its
checks ended. Every state of the wait is driven here on the real `JobWorkflow` and a real
(time-skipping) engine, through `actions.perform`.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.client import WorkflowExecutionStatus
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.adapters.forge.base import Arming
from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.contracts.run import MainLine
from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    MergeCheckInput,
    PlaceInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_the_merge_gate_is_heard_on_every_path as gate_beds
from tests.test_a_person_can_always_end_a_job import _Board, _Tracker

#: THIS FILE STARTS ITS OWN ENGINE (`conftest.OWNS_ITS_ENGINE`).
pytestmark = pytest.mark.owns_its_engine

BY = Actor(id="rob", display="Rob", via="panel", admin=True)
PR = "https://x/pr/1"
VERBS = ("merge", "adjust", "discard", "skip", "stop")

GREEN = CiDecision(verdict="success")
PENDING = CiDecision(verdict="pending")

_HOLD: list[asyncio.Event] = []
_PR_STATE = ["open"]
#: whether the lane has no place for a job a person answered
_LANE_FULL = [False]
#: whether a repair finds the main line red, so the card waits for it
_MAIN_IS_RED = [False]
#: the test's own `monkeypatch`, for a state that needs it
_PATCH: list[pytest.MonkeyPatch] = []


@activity.defn(name="check_pr_status")
async def mock_pr_status(inp: MergeCheckInput) -> str:
    return "merged" if gate_beds._MERGED else _PR_STATE[0]


@activity.defn(name="repair_ci")
async def mock_repair(inp: CiRepairInput) -> RunResult:
    gate_beds._REPAIRS.append(inp)
    if _HOLD:
        await _HOLD[0].wait()
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     **({"code_changed": False, "waits_for_main": MainLine(
                         tests=["t"], since="2026-01-01T00:00:00+00:00", commit="abc",
                         base="main")} if _MAIN_IS_RED[0] else {}))


@activity.defn(name="adjust_pr")
async def mock_adjust(inp: AdjustInput) -> RunResult:
    await _HOLD[0].wait()
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url)


@activity.defn(name="take_a_place")
async def mock_place(inp: PlaceInput) -> bool:
    if _LANE_FULL[0]:
        await asyncio.Event().wait()
    return True


@activity.defn(name="the_commit_it_is_at")
async def mock_commit(inp: MergeCheckInput) -> str:
    return "abc"


@activity.defn(name="pr_ended_by")
async def mock_ended_by(inp: MergeCheckInput) -> dict:
    return {"who": "a-person", "by_the_factory": False}


_MINE = [mock_pr_status, mock_repair, mock_adjust, mock_place, mock_commit, mock_ended_by]
_REPLACED = {gate_beds.mock_open, gate_beds.mock_repair}
MOCKS = [m for m in gate_beds.MOCKS if m not in _REPLACED] + _MINE


class _Forge:
    def __init__(self) -> None:
        self.armed, self.withdrawn = None, []

    def auto_merge_armed(self, *, pr: str):
        return self.armed if self.armed is not None else Arming(armed=False)

    def disable_auto_merge(self, *, pr: str) -> None:
        self.withdrawn.append(pr)


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        for held in _HOLD:
            held.set()
        await e.shutdown()


@pytest.fixture(autouse=True)
def _fresh():
    for seen in (gate_beds._REPAIRS, gate_beds._CLOSED, gate_beds._MERGED, _HOLD,
                 gate_beds._HOLD_REPAIR, gate_beds._HOLD_READ):
        seen.clear()
    gate_beds._CI[0], gate_beds._MSTATE[0] = GREEN, "blocked"
    gate_beds._AUTO[0], gate_beds._READS[0] = False, 0
    _PR_STATE[0], _LANE_FULL[0], _MAIN_IS_RED[0] = "open", False, False
    _PATCH.clear()


@pytest.fixture
def world(env, monkeypatch):
    """The action layer over this test's engine, with a card in progress."""
    forge, tracker = _Forge(), _Tracker("in_progress")
    project = SimpleNamespace(name="p", language="en")

    async def connected():
        return env.client, None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(catalog, "_project", lambda name: (project, None))
    monkeypatch.setattr(catalog, "_board_pair",
                        lambda name: (project, tracker, _Board("in_progress", tracker), None))
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda name: (project, None, forge))
    _PATCH.append(monkeypatch)
    return SimpleNamespace(forge=forge, tracker=tracker)


def _worker(env):
    return Worker(env.client, task_queue=gate_beds.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _start(env, **params):
    from beeverforge.runtime.temporal.io import JobParams

    return await env.client.start_workflow(
        JobWorkflow.run,
        JobParams(project="p", issue="12", promote=False, merge_deadline_days=3650,
                  impediment_deadline_days=1, **params),
        id=view.job_id("p", "12"), task_queue=gate_beds.TQ)


async def _wait_for(h, what: str, holds) -> dict:
    async def look():
        wait = await h.query(JobWorkflow.awaiting_merge)
        return wait if wait and holds(wait) else None
    return await gate_beds._until(what, look)


def _working(wait: dict) -> bool:
    return bool(wait.get("working"))


def _resting(wait: dict) -> bool:
    return not wait.get("working")


# ── the states of a merge wait ──────────────────────────────────────────────────────────────────

async def waiting_for_a_person(env):
    h = await _start(env)
    await _wait_for(h, "the merge wait", _resting)
    return h


async def automatic_merge_pending(env):
    gate_beds._AUTO[0], gate_beds._CI[0] = True, PENDING
    h = await _start(env)
    await _wait_for(h, "the automatic merge", lambda w: w.get("auto") and _resting(w))
    return h


async def a_repair_pass_working(env):
    gate_beds._CI[0] = gate_beds.RED
    _HOLD.append(asyncio.Event())
    h = await _start(env)
    await _wait_for(h, "the repair pass", _working)
    return h


async def an_adjust_pass_working(env):
    _HOLD.append(asyncio.Event())
    h = await waiting_for_a_person(env)
    assert (await _do("adjust")).ok
    await _wait_for(h, "the adjust pass", _working)
    return h


async def the_tech_leads_hand_on_it(env):
    h = await waiting_for_a_person(env)
    await h.signal(JobWorkflow.a_hand_is_on_the_change, "abc")
    await _wait_for(h, "the hand", _working)
    return h


async def waiting_for_a_place_in_the_lane(env):
    _LANE_FULL[0] = True
    h = await waiting_for_a_person(env)
    assert (await _do("adjust")).ok
    await _wait_for(h, "the wait for a place", lambda w: "cannot_hear" in w)
    return h


async def the_checks_after_a_pass(env):
    gate_beds._CI[0] = gate_beds.RED
    h = await _start(env)

    async def look():
        wait = await h.query(JobWorkflow.awaiting_merge)
        return gate_beds._REPAIRS and wait and _resting(wait)
    await gate_beds._until("the pass being over", look)
    return h


async def an_answer_refused(env):
    h = await waiting_for_a_person(env)
    await h.signal(JobWorkflow.human_merge_gate, args=["merge", "", "somebody"])
    await _wait_for(h, "the refused answer", lambda w: w.get("refused"))
    return h


async def the_extra_passes_spent(env):
    h = await _start(env, adjust_passes=0)
    await _wait_for(h, "the merge wait", _resting)
    return h


async def waiting_for_the_main_line(env):
    gate_beds._CI[0], _MAIN_IS_RED[0] = gate_beds.RED, True
    h = await _start(env)
    await _wait_for(h, "the wait for main", lambda w: w.get("waits_for_main"))
    return h


async def a_wait_that_reads_no_answer_while_the_checks_are_red(env):
    """A job that was in the watch before an answer could be heard there."""
    gate_beds._patched_as(_PATCH[0], False)
    gate_beds._CI[0] = gate_beds.RED
    h = await _start(env)

    async def look():
        wait = await h.query(JobWorkflow.awaiting_merge)
        return gate_beds._REPAIRS and wait and _resting(wait) and "cannot_hear" in wait
    await gate_beds._until("the watch that hears nothing", look)
    return h


#: what each state takes; every other action of the five is refused in it
TAKES = {
    waiting_for_a_person: {"merge", "adjust", "discard"},
    automatic_merge_pending: {"merge", "adjust", "discard"},
    a_repair_pass_working: {"stop"},
    an_adjust_pass_working: {"stop"},
    the_tech_leads_hand_on_it: {"stop"},
    waiting_for_a_place_in_the_lane: {"skip", "stop"},
    the_checks_after_a_pass: {"merge", "adjust", "discard"},
    an_answer_refused: {"merge", "adjust", "discard"},
    the_extra_passes_spent: {"merge", "discard"},
    waiting_for_the_main_line: {"merge", "adjust", "discard"},
    a_wait_that_reads_no_answer_while_the_checks_are_red: {"stop"},
}


async def _do(verb: str):
    said = {"instruction": "put the button on the right"} if verb == "adjust" else {}
    return await actions.perform(verb, by=BY, project="p", issue="12", **said)


@pytest.mark.parametrize("verb", VERBS)
@pytest.mark.parametrize("state", TAKES, ids=lambda s: s.__name__)
async def test_each_state_of_the_merge_wait_takes_its_actions_and_names_no_other(
        env, world, state, verb):
    async with _worker(env):
        await state(env)
        outcome = await _do(verb)

    assert outcome.ok is (verb in TAKES[state]), outcome.message
    if not outcome.ok:
        named = set(re.findall(r"`(merge|adjust|discard|skip|stop|resume)`", outcome.message))
        # a refusal may say what its own verb is for; every other one it names must be taken
        assert named - {verb} <= TAKES[state], (
            f"the refusal names what refuses here: {outcome.message}")


# ── what a stop does there ──────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("state", [a_repair_pass_working, an_adjust_pass_working],
                         ids=lambda s: s.__name__)
async def test_stop_during_a_pass_ends_the_job_and_leaves_the_pull_request_open(env, world, state):
    async with _worker(env):
        h = await state(env)
        outcome = await _do("stop")
        ended = (await h.describe()).status

    assert outcome.ok, outcome.message
    assert ended == WorkflowExecutionStatus.TERMINATED, "the job still holds its lane"
    assert gate_beds._CLOSED == [] and gate_beds._MERGED == []
    assert PR in outcome.message and "stays open" in outcome.message
    assert outcome.data["pr_url"] == PR
    assert world.forge.withdrawn == []


async def test_stop_withdraws_the_automatic_merge_the_platform_armed(env, world):
    world.forge.armed = Arming(armed=True, ours=True)
    async with _worker(env):
        await a_repair_pass_working(env)
        outcome = await _do("stop")

    assert world.forge.withdrawn == [PR] and "withdrawn" in outcome.message, outcome.message


async def test_stop_leaves_an_automatic_merge_somebody_else_armed_and_says_so(env, world):
    world.forge.armed = Arming(armed=True, ours=False, by="Sam")
    async with _worker(env):
        await a_repair_pass_working(env)
        outcome = await _do("stop")

    assert world.forge.withdrawn == [] and "Sam" in outcome.message, outcome.message


async def test_stop_is_refused_where_the_merge_wait_can_hear_an_answer(env, world):
    async with _worker(env):
        h = await waiting_for_a_person(env)
        outcome = await _do("stop")
        still = (await h.describe()).status

    assert not outcome.ok and still == WorkflowExecutionStatus.RUNNING
    assert "`merge`" in outcome.message and "`discard`" in outcome.message


# ── a pull request a person closes during a pass ────────────────────────────────────────────────

async def test_a_pull_request_closed_during_a_pass_ends_the_job_when_the_pass_ends(env, world):
    async with _worker(env):
        h = await a_repair_pass_working(env)
        _PR_STATE[0] = "closed"
        _HOLD[0].set()
        result = await h.result()

    assert result.state == JobState.SKIPPED
    assert "closed without merging" in result.note, result.note
    assert len(gate_beds._REPAIRS) == 1
