"""The deploy watch looks inside its green run before it delivers a card (proof at the source).

On the real `DeployWatchWorkflow` in a time-skipping engine: a card whose criteria name an artefact
(`DeployWatchInput.expects`) is settled by what the run published (`run_contents`) — delivered when
it has it, held with exactly what is missing when it does not, held as unknown when nobody could
tell, the activity itself never answering included — and the operators hear that in place of
"green". A watch of a card that names nothing is the watch it always was, and one recorded before
this replays.
"""

from __future__ import annotations

import uuid

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts.run import ExpectedArtefact
from beeverforge.runtime.temporal.io import (
    DeployFailureInput,
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
    RunContentsInput,
)
from beeverforge.runtime.temporal.workflow import _LOOKS_INSIDE_THE_RUN, DeployWatchWorkflow

pytestmark = pytest.mark.owns_its_engine

TQ = "test-the-watch-looks-inside"
URL = "https://ci.example/runs/7"
EXPECTS = [ExpectedArtefact(criterion=1, names=["refunds.json"])]
CONFIRMED = {"ok": True, "note": "Criterion 1 is confirmed.", "told": "", "run": "7",
             "run_url": URL, "stage": ""}
MISSING = {"ok": False, "note": "Criterion 1 is not met.", "told": "the run did not publish it",
           "run": "7", "run_url": URL, "stage": "its run did not publish refunds.json"}

_LOOKED: list[RunContentsInput] = []
_SETTLED: list[HoldSyncInput] = []
_TOLD: list[DeployNotifyInput] = []
_ORDER: list[str] = []
_ANSWER: list = [CONFIRMED]
_STATUS = ["success"]


@pytest.fixture(autouse=True)
def _fresh():
    for kept in (_LOOKED, _SETTLED, _TOLD, _ORDER):
        kept.clear()
    _ANSWER[0], _STATUS[0] = CONFIRMED, "success"


@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


@activity.defn(name="check_deploy_status")
async def _status(inp: DeployStatusInput) -> dict:
    return {"status": _STATUS[0], "run_url": URL}


@activity.defn(name="run_contents")
async def _look(inp: RunContentsInput) -> dict:
    _LOOKED.append(inp)
    _ORDER.append("looked")
    if isinstance(_ANSWER[0], Exception):
        raise _ANSWER[0]
    return _ANSWER[0]


@activity.defn(name="notify_deploy")
async def _notify(inp: DeployNotifyInput) -> None:
    _ORDER.append("told")
    _TOLD.append(inp)


@activity.defn(name="settle_ticket")
async def _settle(inp: HoldSyncInput) -> str:
    _SETTLED.append(inp)
    return inp.state


@activity.defn(name="record_outcome")
async def _record(inp: HoldSyncInput) -> str:
    return inp.state


@activity.defn(name="deploy_failure_detail")
async def _why(inp: DeployFailureInput) -> dict:
    return {"status": "failure", "run": "7", "run_url": URL, "stage": "Deploy"}


@activity.defn(name="notify_coordinator_say")
async def _say(inp) -> None:
    return None


async def _watched(env, *, expects=EXPECTS, delivers=True):
    async with Worker(env.client, task_queue=TQ, workflows=[DeployWatchWorkflow], activities=[
            _status, _look, _notify, _settle, _record, _why, _say]):
        h = await env.client.start_workflow(
            DeployWatchWorkflow.run, DeployWatchInput(
                project="acme", issue="12", pr_url="https://x/pr/1", workflow="deploy.yml",
                env="staging", url="https://stg", delivers=delivers, expects=list(expects)),
            id=f"w-{uuid.uuid4()}", task_queue=TQ)
        await h.result()
        return await h.fetch_history()


async def _replays(history) -> None:
    await Replayer(workflows=[DeployWatchWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


async def test_a_run_that_has_it_delivers_the_card_and_says_what_confirmed_it(env):
    history = await _watched(env)

    [looked], [settled] = _LOOKED, _SETTLED
    assert (looked.run_url, looked.expected) == (URL, EXPECTS)
    assert settled.state == "done" and settled.note.endswith(CONFIRMED["note"])
    assert _ORDER == ["looked", "told"], "somebody was invited before anybody looked"
    assert _TOLD[0].told == ""
    await _replays(history)


async def test_a_green_run_without_it_holds_the_card_and_tells_the_operators(env):
    _ANSWER[0] = MISSING
    history = await _watched(env)

    [settled], [told] = _SETTLED, _TOLD
    assert settled.state == "on_hold" and settled.note == MISSING["note"]
    assert settled.deploy == {"status": "success", "run": "7", "run_url": URL,
                              "stage": "its run did not publish refunds.json"}
    assert told.told == MISSING["told"] and told.note == "", "the settle says it on the card"
    await _replays(history)


async def test_a_look_that_never_answers_is_unknown_and_delivers_nothing(env):
    _ANSWER[0] = RuntimeError("the worker went away")
    await _watched(env)

    [settled], [told] = _SETTLED, _TOLD
    assert settled.state == "on_hold" and "could not be read" in settled.note
    assert "not confirmed" in told.told and "acme#12" in told.told


async def test_a_watch_that_does_not_settle_the_card_still_says_on_it_what_is_missing(env):
    _ANSWER[0] = MISSING
    await _watched(env, delivers=False)

    assert _SETTLED == [] and _TOLD[0].note == MISSING["note"]


@pytest.mark.parametrize("expects, status", [([], "success"), (EXPECTS, "failure")])
async def test_nothing_is_looked_for_where_nothing_is_named_or_the_run_failed(env, expects,
                                                                             status):
    _STATUS[0] = status
    await _watched(env, expects=expects)

    assert _LOOKED == [] and _TOLD[0].told == ""
    assert _SETTLED[0].state == ("done" if status == "success" else "on_hold")


async def test_a_watch_recorded_before_the_look_replays(env, monkeypatch):
    from temporalio import workflow as tw

    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched",
                  lambda name: False if name == _LOOKS_INSIDE_THE_RUN else real(name))
        history = await _watched(env)
    assert _LOOKED == [] and _SETTLED[0].state == "done"
    await _replays(history)
