"""A deploy watch that cannot finish never leaves its card in nobody's sight.

SEEN ON A DEPLOYMENT: a card's pull request merged, and a minute later its deploy watch FAILED on a
read that the network cut ("could not be reached: Connection reset by peer"). Nothing ran it again,
the card's record ended at its merge, and the card stayed "merged, delivery still to come" for 27
hours — while the pipeline went green on later runs that contained the merge. The hourly round
read only the cards the watch had parked, and the blockers list the same.

THE CLAIMS:
  1. a read of the pipeline that failed is asked again, with backoff, for a transient failure, and
     a refusal is not;
  2. a watch whose read fails goes on to a verdict (its own time bound is unchanged);
  3. a watch that never got an answer leaves the card's row saying the delivery could not be
     confirmed and why (its own failure to end is by `settle_ticket`, as a timeout is);
  4. a card merged and never confirmed is in the blockers list once no watch can still be on it,
     and the hourly round delivers it when a green run contains the merge — and never on a red run.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

import urllib.error
import uuid

import pytest
from temporalio import activity
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.adapters import azure_devops as ado
from beeverforge.contracts import JobState
from beeverforge.runtime.temporal.io import (
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
)
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow
from tests import test_a_merged_change_is_delivered_by_a_later_green_deploy as later
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    DEPLOY,
    ROOM,
    _asked_for,
    _history,
    _settle,
    _the_job_tells_it_merged,
    _where,
    board,
    deployment,
    told,
    tracker,
)

pytestmark = pytest.mark.owns_its_engine

TQ = "test-a-deploy-watch-never-dies"


# ── 1. a read that the network cut is asked again ──────────────────────────────────────────────

class _Answer:
    def __init__(self, body: bytes = b'{"value": []}'):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.body


def _client(monkeypatch, script):
    sent: list[str] = []

    def urlopen(req, timeout=None):
        sent.append(req.get_method())
        step = script[min(len(sent) - 1, len(script) - 1)]
        if isinstance(step, BaseException):
            raise step
        return step

    monkeypatch.setattr(ado.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(ado.time, "sleep", lambda s: None)
    client = ado.AzureDevOpsClient(organization="org", project="p", token="t")
    return client, sent


def test_a_read_that_was_reset_is_asked_again(monkeypatch):
    reset = urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
    client, sent = _client(monkeypatch, [reset, reset, _Answer()])
    assert client.values("build/definitions") == []
    assert len(sent) == 3


def test_a_reset_that_cuts_the_body_is_asked_again_too(monkeypatch):
    client, sent = _client(monkeypatch, [ConnectionResetError(104, "reset"), _Answer()])
    assert client.values("build/definitions") == []
    assert len(sent) == 2


def test_a_busy_or_broken_server_is_asked_again_and_a_refusal_is_not(monkeypatch):
    def http(code):
        return urllib.error.HTTPError("https://x", code, "no", {}, None)

    client, sent = _client(monkeypatch, [http(503), http(429), _Answer()])
    assert client.values("build/builds") == []
    assert len(sent) == 3
    client, sent = _client(monkeypatch, [http(403), _Answer()])
    with pytest.raises(ado.AzureDevOpsError):
        client.values("build/builds")
    assert len(sent) == 1, "a refusal is the answer"


def test_a_write_is_never_sent_twice(monkeypatch):
    reset = urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
    client, sent = _client(monkeypatch, [reset, _Answer()])
    with pytest.raises(ado.AzureDevOpsError):
        client.call("POST", "git/repositories/r/pullrequests", body={})
    assert sent == ["POST"]


def test_a_read_that_never_answers_gives_up(monkeypatch):
    reset = urllib.error.URLError(ConnectionResetError(104, "Connection reset by peer"))
    client, sent = _client(monkeypatch, [reset])
    with pytest.raises(ado.AzureDevOpsError, match="could not be reached"):
        client.values("build/definitions")
    assert len(sent) == ado._READ_TRIES


# ── 2 and 3. the watch ─────────────────────────────────────────────────────────────────────────

_NOTIFIED: list[str] = []
_SETTLED: list[HoldSyncInput] = []


@activity.defn(name="notify_deploy")
async def _notify(inp: DeployNotifyInput) -> None:
    _NOTIFIED.append(inp.status)


@activity.defn(name="settle_ticket")
async def _settle_ticket(inp: HoldSyncInput) -> None:
    _SETTLED.append(inp)


@activity.defn(name="record_outcome")
async def _record_outcome(inp: HoldSyncInput) -> None:
    return None


@activity.defn(name="notify_coordinator_say")
async def _say(inp) -> None:
    return None


def _reads(script: list):
    """A `check_deploy_status` whose reads fail or answer as scripted, the last one held."""
    calls = {"n": 0}

    @activity.defn(name="check_deploy_status")
    async def read(inp: DeployStatusInput) -> dict:
        step = script[min(calls["n"], len(script) - 1)]
        calls["n"] += 1
        if isinstance(step, Exception):
            raise step
        return step

    return read


@pytest.fixture
async def wenv():
    from temporalio.contrib.pydantic import pydantic_data_converter

    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


def _reset():
    return ApplicationError("GET build/definitions could not be reached: <urlopen error "
                            "[Errno 104] Connection reset by peer>", non_retryable=True)


async def _watch(wenv, script, **kw):
    _NOTIFIED.clear()
    _SETTLED.clear()
    from beeverforge.runtime.temporal import activities as acts  # noqa: F401

    async with Worker(wenv.client, task_queue=TQ, workflows=[DeployWatchWorkflow],
                      activities=[_reads(script), _notify, _settle_ticket, _record_outcome,
                                  _say]):
        return await wenv.client.execute_workflow(
            DeployWatchWorkflow.run,
            DeployWatchInput(project="acme", issue="12", pr_url="https://x/pr/1",
                             workflow="deploy.yml", **kw),
            id=f"dw-{uuid.uuid4()}", task_queue=TQ)


async def test_a_watch_survives_a_failed_first_read_and_goes_on_to_a_verdict(wenv):
    out = await _watch(wenv, [_reset(), {"status": "pending", "run_url": "u/7"},
                              {"status": "success", "run_url": "u/7"}])
    assert out == "success" and _NOTIFIED == ["success"]


async def test_a_watch_whose_reads_never_answer_ends_by_its_own_bound_with_a_row(wenv):
    out = await _watch(wenv, [_reset()], timeout_minutes=5, delivers=True, env="staging")
    assert out == "timeout" and _NOTIFIED == ["timeout"]
    [parked] = _SETTLED
    assert parked.state == JobState.ON_HOLD.value, parked


async def test_a_watch_that_never_got_an_answer_says_why_on_the_card(wenv):
    await _watch(wenv, [_reset()], timeout_minutes=5, delivers=True, env="staging")
    [row] = _SETTLED
    assert "could not be confirmed" in row.note and "Connection reset by peer" in row.note, row.note


async def test_a_read_that_answered_since_is_not_the_reason_the_watch_gave_up(wenv):
    await _watch(wenv, [_reset(), {"status": "pending", "run_url": "u/7"}], timeout_minutes=5,
                 delivers=True, env="staging")
    [row] = _SETTLED
    assert "could not be confirmed" not in row.note and "not seen to finish" in row.note, row.note


# ── 4. the card, in the record, the list and the round ─────────────────────────────────────────

@pytest.fixture
def stuck(deployment, tracker, board, told, monkeypatch):
    """A card merged, its job's telling said, and its watch gone without a row: the record ends at
    the merge. The forge is the double of the later-run tests."""
    from types import SimpleNamespace

    from beeverforge import after_merge
    from beeverforge.actions import catalog

    ref = _asked_for(deployment, tracker, board)
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"
    _the_job_tells_it_merged(ref)
    state = SimpleNamespace(forge=None)

    def forge_and_manifest(name):
        return deployment, SimpleNamespace(post_merge_deploy=DEPLOY, base_branch="main",
                                           environments=None), state.forge

    monkeypatch.setattr(catalog, "_forge_and_manifest", forge_and_manifest)
    return SimpleNamespace(ref=ref, state=state, project=deployment)


def test_a_merged_card_with_no_verdict_is_read_from_its_record_alone(stuck):
    from beeverforge.lifecycle import reading

    history = _history(stuck.ref)
    assert not reading.held_by_its_deploy(history)
    assert reading.merged_unconfirmed(history)


def test_the_round_delivers_a_merged_card_no_watch_parked_when_a_green_run_has_it(stuck):
    stuck.state.forge = later._Forge([later._run(4, "c4", "success")],
                                     contains={(later.MERGE, "c4"): True})
    out = _round()
    assert out.ok and out.data["delivered"] == [stuck.ref], out.message
    latest = _history(stuck.ref).latest_move
    assert latest.event == "delivered"
    assert latest.facts["deploy"]["run"] == "4" and latest.facts["deploy"]["merge_sha"] == later.MERGE
    assert _where(stuck.ref)[0] == "closed"
    from beeverforge.lifecycle import reading

    assert not reading.merged_unconfirmed(_history(stuck.ref)), "a delivered card waits no more"
    assert _round().data["delivered"] == []


def test_a_red_run_delivers_nothing(stuck):
    stuck.state.forge = later._Forge([later._run(4, "c4", "failure")],
                                     contains={(later.MERGE, "c4"): True})
    out = _round()
    assert out.ok and out.data["delivered"] == []
    assert _where(stuck.ref)[0] == "open"
    assert _history(stuck.ref).latest_move.event == "merged"


def test_a_run_the_forge_cannot_place_delivers_nothing(stuck):
    stuck.state.forge = later._Forge([later._run(4, "c4", "success")], contains={})
    assert _round().data["delivered"] == []


def _round():
    import asyncio

    from beeverforge import actions

    by = actions.Actor(id="techlead", display="the Tech Lead", via="techlead", admin=True,
                       scopes=None)
    return asyncio.run(actions.perform("recheck_held", by=by, project=ROOM))


def _items(project):
    from beeverforge.product import blockers

    return [b for b in blockers.of(project, jobs=[]).items if b.source == "deploys"]


def test_a_merged_card_no_watch_can_still_be_on_is_in_the_blockers_list(stuck, monkeypatch):
    from beeverforge.product import blockers

    assert _items(stuck.project) == [], "a fresh merge is a watch at work"
    monkeypatch.setattr(blockers, "_WATCH_ENDS_BY", -1)
    [item] = _items(stuck.project)
    assert item.card == stuck.ref and "nothing confirmed its deploy" in item.what, item


def test_a_card_the_watch_parked_with_its_reason_is_in_the_list_and_in_the_round(
        stuck, monkeypatch):
    from beeverforge import after_merge

    note = after_merge.not_confirmed("staging", "Connection reset by peer", project=ROOM,
                                     issue=stuck.ref)
    assert _settle(stuck.ref, JobState.ON_HOLD, note) == "on_hold"
    [item] = _items(stuck.project)
    assert item.card == stuck.ref
    stuck.state.forge = later._Forge([later._run(4, "c4", "success")],
                                     contains={(later.MERGE, "c4"): True})
    assert _round().data["delivered"] == [stuck.ref]
