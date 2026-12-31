"""A deploy watch that times out after a later green run already delivered the card.

The watch knows nothing of that delivery: its timeout used to write `on_hold` in the card's journal
over it, and nothing reads a delivered card again. The journal now ends at the delivery.

The real watch, settle, journal, card door and `recheck` / `recheck_held` acts run on the local
tracker and board; the doubles are the forge, the pipeline read, the channels and the engine's
listing of watches (the time-skipping engine has none).
"""

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import ActivityEnvironment, WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge import actions, after_merge
from beeverforge.actions import catalog
from beeverforge.api import attention
from beeverforge.contracts import JobState
from beeverforge.contracts.manifest import PostMergeDeploy
from beeverforge.lifecycle import reading, record
from beeverforge.paths import events_file
from beeverforge.product import events
from beeverforge.roles import what_stopped
from beeverforge.runtime.temporal import TASK_QUEUE, view
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    CoordinatorSayInput,
    DeployFailureInput,
    DeployNotifyInput,
    DeployStatusInput,
    DeployWatchInput,
    HoldSyncInput,
    MergedInput,
)
from beeverforge.runtime.temporal.workflow import DeployWatchWorkflow

pytestmark = pytest.mark.owns_its_engine

MERGE = "b7" * 20
PR = "https://forge.example/demo/pull/4"

#: two differently shaped made-up projects
SHAPES = {
    "orchard": dict(language="en", tech_lead="off",
                    deploy=PostMergeDeploy(workflow="release-web.yml", env="qa",
                                           url="https://qa.orchard.example", timeout_minutes=45)),
    "lighthouse": dict(language="pt-BR", tech_lead="session",
                       deploy=PostMergeDeploy(workflow="ship-api.yml", env="sandbox",
                                              url="https://box.lighthouse.example",
                                              timeout_minutes=20)),
}


class _Forge:
    """A pipeline whose runs the test sets, newest first; every green one contains the merge."""

    def __init__(self):
        self.runs: list[dict] = []

    def another_green_run(self, n: int) -> None:
        self.runs.insert(0, {"id": str(n), "sha": f"c{n}", "status": "success",
                             "url": f"https://ci.example/runs/{n}", "at": "2026-01-01T00:00:00Z"})

    def deploy_runs(self, *, workflow, branch, limit=20):
        return list(self.runs)

    def contains(self, *, sha, commit):
        return True

    def deploy_failure(self, *, run):
        return None

    def pr_for_head(self, branch):
        return PR

    def pr_merged(self, *, pr):
        return True

    def merge_commit_sha(self, *, pr):
        return MERGE


@pytest.fixture
async def engine():
    env = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield env
    finally:
        await env.shutdown()


@pytest.fixture(params=sorted(SHAPES))
def card(request, tmp_path, monkeypatch, engine):
    """A card of one made-up project, merged and told, its deploy its last stage."""
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.contracts.tech_lead import TechLeadAuthority
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    name = request.param
    shape = SHAPES[name]
    for key, value in (("REGISTRY", "registry.yaml"), ("BOARD_DB", "board.db"),
                       ("LOG_DIR", "logs"), ("METRICS_DB", "metrics.db")):
        monkeypatch.setenv(f"BEEVERFORGE_{key}", str(tmp_path / value))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    ProjectRegistry().add(Project(
        name=name, repo_path=str(tmp_path), language=shape["language"],
        tracker=ProviderRef(kind="local", repo=name, options={}),
        tech_lead=TechLeadAuthority(mode=shape["tech_lead"])))
    project = ProjectRegistry().get(name)
    LocalBoardSetup().create(project=project, owner="", title=name, token=None)
    forget_board()
    tracker, board = build_tracker(project), build_board(project)
    ref = tracker.create_ticket(title="Show the totals", body="a totals row").lstrip("#")
    board.set_column(issue=ref, issue_url="", name="In review")

    forge = _Forge()
    manifest = SimpleNamespace(post_merge_deploy=shape["deploy"], base_branch="main",
                               environments=None)
    monkeypatch.setattr(catalog, "_forge_and_manifest", lambda _name: (project, manifest, forge))

    async def connect(*_a, **_k):
        return engine.client

    async def first_watch_ended(_client, _project, _issue):
        return [(f"beeverforge-deploy-{name}-{ref}", "completed")]

    monkeypatch.setattr(view, "connect", connect)
    monkeypatch.setattr(catalog, "_watches_of", first_watch_ended)
    monkeypatch.setattr(events, "_tell", lambda project, **kw: True)
    monkeypatch.setattr(events, "_preview_offered", lambda project, card: False)
    yield SimpleNamespace(project=project, name=name, ref=ref, forge=forge, engine=engine,
                          deploy=shape["deploy"], lead_first=shape["tech_lead"] == "session",
                          notices=[])
    forget_board()


# ── the sequence ──────────────────────────────────────────────────────────────────────────────

async def _merged(card) -> None:
    await ActivityEnvironment().run(acts.settle_ticket, HoldSyncInput(
        project=card.name, issue=card.ref, state=JobState.MERGED.value,
        note=after_merge.delivered_when_deployed(card.deploy)))
    await ActivityEnvironment().run(acts.tell_the_requester_it_merged, MergedInput(
        project=card.name, issue=card.ref, pr_url=PR, stages_follow=True))


def _worker(card, during=None) -> Worker:
    """The watch's worker: the real settle and journal; `during` happens while it still watches."""
    once = [during] if during else []

    @activity.defn(name="check_deploy_status")
    async def pipeline(inp: DeployStatusInput) -> dict:
        if once:
            await once.pop()()
        return {"status": "pending", "run_url": "https://ci.example/runs/1", "sha": MERGE}

    @activity.defn(name="notify_deploy")
    async def notify(inp: DeployNotifyInput) -> None:
        card.notices.append(inp.status)

    @activity.defn(name="deploy_failure_detail")
    async def detail(inp: DeployFailureInput) -> dict:
        return {"status": "timeout"}

    @activity.defn(name="notify_coordinator_say")
    async def say(inp: CoordinatorSayInput) -> None:
        return None

    @activity.defn(name="wake_tech_lead")
    async def wake(project: str) -> str:
        return ""

    return Worker(card.engine.client, task_queue=TASK_QUEUE, workflows=[DeployWatchWorkflow],
                  activities=[pipeline, notify, detail, say, wake, acts.settle_ticket,
                              acts.record_outcome])


async def _the_first_watch_times_out(card) -> None:
    async with _worker(card):
        out = await card.engine.client.execute_workflow(
            DeployWatchWorkflow.run,
            DeployWatchInput(project=card.name, issue=card.ref, pr_url=PR,
                             workflow=card.deploy.workflow, env=card.deploy.env,
                             timeout_minutes=card.deploy.timeout_minutes, delivers=True,
                             lead_first=card.lead_first),
            id=f"beeverforge-deploy-{card.name}-{card.ref}", task_queue=TASK_QUEUE)
    assert out == "timeout"


async def _act(card, name: str, **params):
    by = actions.Actor(id="op", display="op", via="cli", admin=True, scopes=None)
    return await actions.perform(name, by=by, project=card.name, **params)


async def _the_recheck_watch_times_out(card, during=None):
    async with _worker(card, during):
        started = await _act(card, "recheck", issue=card.ref)
        assert started.ok and not started.data.get("delivered"), started.message
        watch = f"beeverforge-deploy-{card.name}-{card.ref}-recheck-{catalog._one_per(PR)}"
        # a handle looked up by id does not move the engine's clock: the test does
        await card.engine.sleep(timedelta(minutes=card.deploy.timeout_minutes + 1))
        handle = card.engine.client.get_workflow_handle(watch)
        assert await handle.result() == "timeout"
        return await handle.fetch_history()


def _the_attention_list_looks(card) -> str | None:
    return attention.end_closed({"project": card.name, "issue": card.ref, "pr_url": PR},
                                project=card.project, pr_status=lambda _p, _u: "merged")


def _a_later_green_run_delivers(card):
    async def happens() -> None:
        card.forge.another_green_run(2)
        out = await _act(card, "recheck_held")
        assert out.data["delivered"] == [card.ref], out.message
        assert _journal(card)[-1][0] == "done"
        assert _the_attention_list_looks(card) == "merged"

    return happens


# ── what is read back ─────────────────────────────────────────────────────────────────────────

def _journal(card) -> list[tuple[str, str]]:
    """`(state, by)` of every ending line of the card's journal."""
    lines = events_file(card.project, card.ref).read_text().splitlines()
    return [(e["message"], e["data"]["by"]) for e in map(json.loads, lines)
            if e.get("kind") == "state" and "by" in (e.get("data") or {})]


def _record(card):
    return record.read(record.keyed_sink(), card.name, card.ref)


def _on_the_board(card) -> tuple[str, str]:
    from beeverforge.adapters.board_db import connect

    with connect() as conn:
        return tuple(conn.execute(
            "SELECT state, column_key FROM cards WHERE project = ? AND ref = ?",
            (card.name, int(card.ref))).fetchone())


# ── (a) the delivery first, then the timeout ──────────────────────────────────────────────────

async def test_the_timeout_after_the_delivery_leaves_the_journal_at_the_delivery(card):
    await _merged(card)
    await _the_first_watch_times_out(card)

    await _the_recheck_watch_times_out(card, during=_a_later_green_run_delivers(card))

    assert _record(card).latest_move.event == "delivered"
    assert _on_the_board(card)[0] == "closed"
    # the park was refused by the card's door, and the journal says nothing over the delivery
    assert [r.facts.get("event") for r in _record(card).rows
            if r.event == "move_refused"] == ["parked"]
    assert [state for state, _by in _journal(card)] == ["on_hold", "done", "merged"]
    # the session is told of no stop of this card
    assert what_stopped.red_deploys(card.project, {card.ref: None}, [], lambda _c: False) == []


# ── (b) the control ───────────────────────────────────────────────────────────────────────────

async def test_a_timeout_with_no_delivery_holds_the_card_and_a_later_run_frees_it(card):
    await _merged(card)
    await _the_first_watch_times_out(card)
    await _the_recheck_watch_times_out(card)

    assert reading.held_by_its_deploy(_record(card))
    assert _on_the_board(card)[0] == "open"
    assert [state for state, _by in _journal(card)] == ["on_hold", "on_hold"]
    # a person-first project's people are told of each timeout; a session's are not
    assert card.notices == ([] if card.lead_first else ["timeout", "timeout"])

    card.forge.another_green_run(2)
    assert (await _act(card, "recheck_held")).data["delivered"] == [card.ref]
    assert _journal(card)[-1][0] == "done"


# ── (c) a record that cannot be read ──────────────────────────────────────────────────────────

async def test_a_record_that_cannot_be_read_is_not_a_delivery(card, monkeypatch):
    await _merged(card)
    await _the_first_watch_times_out(card)
    deliver = _a_later_green_run_delivers(card)

    async def delivered_and_then_unreadable() -> None:
        await deliver()

        def unread(*_a, **_k):
            raise OSError("the store is away")

        monkeypatch.setattr(record, "read", unread)

    await _the_recheck_watch_times_out(card, during=delivered_and_then_unreadable)

    assert _journal(card)[-1] == ("on_hold", "the workflow")


# ── the watch's own history ───────────────────────────────────────────────────────────────────

async def test_the_history_of_a_watch_that_ended_after_the_delivery_replays(card):
    await _merged(card)
    await _the_first_watch_times_out(card)
    history = await _the_recheck_watch_times_out(card, during=_a_later_green_run_delivers(card))

    await Replayer(workflows=[DeployWatchWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
