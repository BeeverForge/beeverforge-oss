"""While the Tech Lead's session has a stop, nothing beside it calls a person (#1294): not the box
the job ran in, not the watch of the deploy, not the hourly round, whose own line about a floor with
nothing to do is told apart from a queue that waits for a reason.

Seen in use: the round said "nothing running, the queue should be being pulled" every hour of a
weekend, over a queue that waited for a card a person had been asked about.
"""
# ruff: noqa: F811 — the fixtures are imported by name
from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    DeployFailureInput,
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
)
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow
from beeverforge.techlead.watch import HELD_QUEUE, IDLE, FloorState, Parked, watch
from tests.test_the_walk_names_the_commit_its_review_read import (  # noqa: F401
    Reviewer,
    _a_git_that_knows_nobody,
    _job,
    git_bed,
    world,
)

NOON = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

# ── the idle line, for every project ────────────────────────────────────────────────────────────


def _asks(ticket="5", **more) -> Parked:
    """A stop a person was asked about three hours ago, as its job says it: with the moment its job
    ends, which is no moment at which anything goes on."""
    return Parked(**{"ticket": ticket, "hours": 9, "note": "which way?", "kind": "impediment",
                     "parked_at": (NOON - timedelta(hours=1)).isoformat(),
                     "wakes_at": (NOON + timedelta(days=3)).isoformat(), "at_deadline": "ends",
                     **more})


def _floor(**more) -> list[str]:
    state = FloorState(**{"running": 0, "queued": ["6", "7"], "idle_minutes": 60.0, **more})
    return [f.kind for f in watch(state, now=NOON) if f.kind in (IDLE, HELD_QUEUE)]


def test_a_queue_that_waits_for_a_reason_is_not_a_pickup_that_is_broken():
    assert _floor(parked=[_asks()], waiting=["6", "7"]) == []
    keeps = _asks(kind="self_healing", at_deadline="resume",
                  wakes_at=(NOON + timedelta(minutes=5)).isoformat())
    assert _floor(parked=[keeps]) == [], "the factory is at it, in the only place"
    assert _floor(parked=[_asks()], room=False) == [], "other projects hold every place"


def test_a_queue_nobody_pulls_is_still_said_and_only_of_the_cards_nothing_explains():
    state = FloorState(running=0, queued=["6", "7"], idle_minutes=60.0, parked=[_asks()],
                       waiting=["6"])
    [idle] = [f for f in watch(state, now=NOON) if f.kind == IDLE]
    assert "1 in the queue" in idle.detail, idle.detail


def test_the_cards_behind_a_persons_stop_are_said_though_its_job_has_a_last_day():
    from beeverforge.techlead.watch import HELD_QUEUE_CARDS

    held = _asks(holds=HELD_QUEUE_CARDS, behind=[str(n) for n in range(HELD_QUEUE_CARDS)])
    assert _floor(parked=[held], waiting=["6", "7"]) == [HELD_QUEUE]
    assert _floor(parked=[_asks(holds=HELD_QUEUE_CARDS, at_deadline="resume")],
                  waiting=["6", "7"]) == [], "the engine goes on with that one by itself"


def test_a_floor_is_idle_since_the_last_job_stopped_and_not_since_the_oldest_began():
    parked = [_asks(), _asks("8", parked_at=(NOON - timedelta(minutes=5)).isoformat())]
    assert acts._idle_minutes(parked, 0, NOON) == 5
    assert acts._idle_minutes(parked, 1, NOON) == 0 and acts._idle_minutes([], 0, NOON) == 0
    assert acts._idle_minutes([_asks(parked_at="")], 0, NOON) == 9 * 60


# ── the hourly round ────────────────────────────────────────────────────────────────────────────

@pytest.fixture()
def the_round(tmp_path, monkeypatch):
    """The real activity over one parked job, with its housekeeping named as it is called."""
    from beeverforge.registry import ProjectRegistry
    from tests.test_a_project_s_rounds_run_whatever_its_pickup_says import _register

    _register(tmp_path, monkeypatch, enabled=True)
    seen = SimpleNamespace(kept=[], signals=[], said=[], looked=[], gate=None, gates=[])
    park = {"kind": "impediment", "note": "API rate limit exceeded", "state": "on_hold",
            "parked_at": "2020-01-01T00:00:00+00:00", "at_deadline": "resume",
            "wakes_at": "2020-01-01T00:10:00+00:00"}

    class Handle:
        async def query(self, name, *a, **k):
            if seen.gate is not None:
                return seen.gate if name == "awaiting_merge" else None
            return dict(park) if name == "awaiting_action" else None

        async def signal(self, *a, **k):
            seen.signals.append((a, k))

    class Client:
        def list_workflows(self, *_a, **_k):
            async def rows():
                yield SimpleNamespace(id="beeverforge-acme-5", run_id="r", start_time=datetime(
                    2020, 1, 1, tzinfo=UTC), execution_timeout=None)
            return rows()

        def get_workflow_handle(self, ident, **k):
            return Handle()

    def quiet(name):
        async def step(*a, **k):
            seen.kept.append(name)
        return step

    for name in ("_land_product_proposals", "_repoint_product_orphans", "_close_unfiled_of_retired",
                 "_settle_waits_by_the_platform", "_converge_card_transitions",
                 "_pull_requests_waiting"):
        monkeypatch.setattr(acts, name, lambda *a, _n=name, **k: seen.kept.append(_n))
    monkeypatch.setattr(acts, "_pull_requests_waiting", lambda project, gates: (
        seen.kept.append("_pull_requests_waiting"), seen.gates.extend(gates)))
    for name in ("_the_rounds_strandings", "_the_rounds_deliveries", "_what_the_engine_ended",
                 "_what_the_engine_ends", "_offer_the_release_to_the_client"):
        monkeypatch.setattr(acts, name, quiet(name))

    async def look(name):
        seen.looked.append(name)
        return ""

    monkeypatch.setattr(acts, "wake_tech_lead", look)
    monkeypatch.setattr(acts, "engine_client", lambda: Client())
    monkeypatch.setattr(acts, "_queued_tickets", lambda project: ["7"])
    monkeypatch.setattr(acts, "_recent_causes", lambda name: {})
    monkeypatch.setattr(acts, "_queued_cards_that_will_stop", lambda project: [])
    monkeypatch.setattr("beeverforge.adapters.channel.build_channel", lambda project:
                        SimpleNamespace(say=lambda **k: seen.said.append(k["text"]) or True))
    registry = ProjectRegistry()

    def run(mode: str) -> str:
        project = registry.get("acme")
        registry.remove("acme")
        registry.add(project.model_copy(update={"tech_lead": type(project.tech_lead)(mode=mode)}))
        return asyncio.run(acts.techlead_watch("acme"))

    seen.run = run
    return seen


def test_on_a_session_project_the_round_keeps_house_and_neither_resumes_nor_speaks(the_round):
    assert the_round.run("session") == "housekeeping"
    for step in ("_land_product_proposals", "_settle_waits_by_the_platform",
                 "_the_rounds_strandings", "_the_rounds_deliveries", "_what_the_engine_ends",
                 "_pull_requests_waiting"):
        assert step in the_round.kept, step
    assert the_round.signals == [] and the_round.said == []
    assert the_round.looked == ["acme"], "the hour runs out also where nothing else looks"


@pytest.mark.parametrize("lead, told", [("has_it", []), ("gave_up", [("5", "https://f/1")])])
def test_a_merge_the_session_has_is_put_to_no_requester_by_the_round(the_round, lead, told):
    the_round.gate = {"pr_url": "https://f/1", "auto": False, "lead": lead}
    the_round.run("session")
    assert the_round.gates == told


def test_on_any_other_project_it_resumes_and_speaks_as_it_did(the_round):
    said = the_round.run("off")
    assert said.startswith("reported:") and len(the_round.signals) == 1 and the_round.said
    assert the_round.looked == []


# ── the watch of a deploy ───────────────────────────────────────────────────────────────────────

@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _watched(env, status: str, **more) -> list[tuple[str, object]]:
    did: list[tuple[str, object]] = []

    @activity.defn(name="check_deploy_status")
    async def reads(inp: DeployStatusInput) -> dict:
        return {"status": status, "run_url": "https://ci/7"}

    @activity.defn(name="notify_deploy")
    async def tells(inp: DeployNotifyInput) -> None:
        did.append(("people", inp.status))

    @activity.defn(name="notify_coordinator_say")
    async def says(inp) -> None:
        did.append(("channel", inp))

    @activity.defn(name="deploy_failure_detail")
    async def why(inp: DeployFailureInput) -> dict:
        return {"status": "failure", "run": "7", "stage": "deploy"}

    @activity.defn(name="settle_ticket")
    async def settles(inp: HoldSyncInput) -> str:
        did.append(("card", inp))
        return inp.state

    @activity.defn(name="record_outcome")
    async def records(inp: HoldSyncInput) -> None:
        did.append(("journal", inp.state))

    @activity.defn(name="wake_tech_lead")
    async def wakes(project: str) -> str:
        did.append(("woken", project))
        return ""

    tq = f"tq-{uuid.uuid4().hex[:8]}"
    async with Worker(env.client, task_queue=tq, workflows=[DeployWatchWorkflow],
                      activities=[reads, tells, says, why, settles, records, wakes]):
        await env.client.execute_workflow(
            DeployWatchWorkflow.run, DeployWatchInput(**{
                "project": "p", "issue": "10", "pr_url": "https://x/pr/1", "timeout_minutes": 5,
                "workflow": "deploy.yml", "delivers": True, **more}),
            id=f"dw-{uuid.uuid4()}", task_queue=tq)
    return did


@pytest.mark.owns_its_engine
@pytest.mark.parametrize("status", ["failure", "pending"])
async def test_a_deploy_that_did_not_go_green_wakes_the_session_and_tells_nobody(env, status):
    did = await _watched(env, status, lead_first=True)
    assert [what for what, _ in did] == ["card", "journal", "woken"], did
    card = dict(did)["card"]
    assert card.lead is True and card.state == "on_hold" and card.deploy["stage"] == "deploy"


@pytest.mark.owns_its_engine
async def test_a_green_one_is_told_as_ever_and_wakes_nobody(env):
    did = await _watched(env, "success", lead_first=True)
    assert [what for what, _ in did] == ["people", "channel", "card", "journal"], did
    assert dict(did)["card"].lead is False


@pytest.mark.owns_its_engine
async def test_every_other_project_is_told_of_a_red_one_as_it_was(env):
    did = await _watched(env, "failure")
    assert [what for what, _ in did] == ["people", "channel", "card", "journal"], did
    assert dict(did)["card"].lead is False


@pytest.mark.owns_its_engine
async def test_a_deploy_that_is_not_the_cards_last_stage_is_told_as_it_was(env):
    did = await _watched(env, "failure", lead_first=True, delivers=False)
    assert [what for what, _ in did] == ["people", "channel"], did


# ── the box ─────────────────────────────────────────────────────────────────────────────────────

def _project(mode: str) -> Project:
    return Project(name="acme", repo_path="", tracker=ProviderRef(kind="github", repo="o/app"),
                   tech_lead={"mode": mode})


class _Called:
    def __init__(self) -> None:
        self.said: list[str] = []

    def notify(self, *, message: str, level: str = "info") -> None:
        self.said.append(level)


def _walk(tmp_path, world, mode: str, *, in_a_job: bool = True, decision: str = "rejected",
          policy: str = "auto"):
    runner, _box, forge, tracker, _origin = _job(tmp_path, world, reviewer=Reviewer(),
                                                 takes=False)
    runner.project, runner.notifier = _project(mode), _Called()
    runner.manifest = runner.manifest.model_copy(update={"merge_policy": policy,
                                                         "reviewers": ["ana"]})
    forge.asked = []
    forge.request_reviewers = lambda *, pr, reviewers: forge.asked.append(reviewers)
    monkey = runner.reviewer.review
    if decision == "rejected":
        runner.manifest = runner.manifest.model_copy(update={"review_mode": "blocking"})
        runner.reviewer.review = lambda **k: monkey(**k).model_copy(
            update={"decision": "rejected"})
    result = runner.run("#41", **({"tried_once": []} if in_a_job else {}))
    return runner, forge, tracker, result


def _needs(result) -> list[bool | None]:
    return [back.needs_person for back in result.handed_back
            if back.state == JobState.PR_OPEN]


def test_the_box_asks_nobody_about_a_merge_the_session_looks_at_first(tmp_path, world):
    runner, forge, tracker, result = _walk(tmp_path, world, "session")
    assert result.state is JobState.PR_OPEN and result.held_by.kind == "rejected", result.note
    assert _needs(result) == [False] and forge.asked == []
    assert "action_required" not in runner.notifier.said and "info" not in runner.notifier.said
    assert any("the Tech Lead looks at it first" in " ".join(c.split()) for c in tracker.comments)
    assert not any("A person completes it" in c for c in tracker.comments)


@pytest.mark.parametrize("how", [{"mode": "off"}, {"mode": "session", "in_a_job": False},
                                 {"mode": "session", "policy": "human"}])
def test_the_box_asks_the_people_where_the_merge_is_theirs_or_no_session_is_told(
        tmp_path, world, how):
    runner, forge, tracker, result = _walk(tmp_path, world, **how)
    assert _needs(result) == [True] and forge.asked == [["ana"]]
    assert any("A person completes it" in " ".join(c.split()) for c in tracker.comments)


def _held(mode: str, in_a_job: bool = True, **more) -> list[str]:
    did: list[str] = []
    runner = SimpleNamespace(
        project=_project(mode), _around_it_is_a_job=in_a_job, manifest=SimpleNamespace(),
        _the_job_tries_again=lambda *a, **k: False,
        _call_a_person=lambda *a, **k: did.append("a person"),
        _emit=lambda ticket, kind, said, **k: did.append(said),
        _the_outbox_carried=lambda ws: {}, _charged=lambda result: result)
    for name in ("_the_tech_lead_first", "_its_lead_is_a_session"):
        setattr(runner, name, getattr(JobRunner, name).__get__(runner))
    said = {"reason": "the branch is in use", "state": JobState.ON_HOLD, **more}
    JobRunner._hold(runner, SimpleNamespace(id="#4"), "ana", said.pop("reason"),
                    said.pop("state"), **said)
    return did


def test_the_box_calls_nobody_about_a_stop_its_job_tells_the_session_of():
    [said] = _held("session")
    assert "the Tech Lead looks at it first" in said
    assert _held("off") == _held("on") == ["a person"]
    assert _held("session", in_a_job=False) == ["a person"], "no job is there to tell it"


def test_a_card_that_needs_refinement_is_the_product_owners_as_it_was():
    refine = {"state": JobState.NEEDS_REFINEMENT, "reason": "the spec is unclear"}
    assert _held("session", **refine) == ["a person"]
    assert "a person" not in _held("session", refinement_cause="environment", **refine)
