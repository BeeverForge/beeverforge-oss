"""A project's rounds have a switch of their own, independent of its pickup.

A deployment that only adds capacity to a project another deployment also runs should work cards
and nothing else. The rounds — the tech-lead watch, the knowledge refresh, the card-question sweep
and the product sweep — follow `rounds`; pickup follows `enabled`, and neither reads the other.

The engine is faked: a client that records the schedules it holds. No server, no clock.
"""

from __future__ import annotations

import asyncio

import pytest

PROJECT = "acme"
ACTOR = dict(id="t", via="test", admin=True)


class _Listed:
    def __init__(self, sid):
        self.id = sid


class _Engine:
    namespace = "default"

    def __init__(self):
        self.existing: set[str] = set()

    async def create_schedule(self, sid, _schedule):
        from temporalio.client import ScheduleAlreadyRunningError

        if sid in self.existing:
            raise ScheduleAlreadyRunningError()
        self.existing.add(sid)

    async def list_schedules(self, *_a, **_k):
        listed = [_Listed(sid) for sid in sorted(self.existing)]

        async def _iterate():
            for item in listed:
                yield item

        return _iterate()

    def get_schedule_handle(self, sid):
        engine = self

        class _Handle:
            async def delete(self, *_a, **_k):
                if sid not in engine.existing:
                    from temporalio.service import RPCError, RPCStatusCode

                    raise RPCError("not found", RPCStatusCode.NOT_FOUND, b"")
                engine.existing.discard(sid)

            async def update(self, fn, *_a, **_k):
                return None

        return _Handle()


def _three(name: str = PROJECT) -> set[str]:
    from beeverforge.runtime.temporal import schedule as s

    return {f"{p}-{name}" for p in (
        s.WATCH_SCHEDULE_PREFIX, s.OKF_SCHEDULE_PREFIX, s.CARD_QUESTION_SCHEDULE_PREFIX)}


def _product(name: str = PROJECT) -> set[str]:
    from beeverforge.runtime.temporal import schedule as s

    return {f"{s.PRODUCT_SCHEDULE_PREFIX}-{name}"}


def _register(tmp_path, monkeypatch, *, name: str = PROJECT, product: bool = False, **extra):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    more = {"product": ProductConfig(docs_repo="acme/requirements")} if product else {}
    ProjectRegistry().add(Project(name=name, repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo=name, options={}),
                                  **more, **extra))


@pytest.fixture
def engine(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal import schedule

    fake = _Engine()

    async def _connect(*_a, **_k):
        return fake

    monkeypatch.setattr(schedule, "connect", _connect)
    return fake


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _set_rounds(value: str, project: str = PROJECT):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    return _run(actions.perform("project_set_rounds", by=Actor(**ACTOR), project=project,
                                rounds=value))


def _boot():
    from beeverforge.runtime.temporal import schedule

    return _run(schedule.ensure_all())


# ── the registry field ─────────────────────────────────────────────────────────────────────────

def test_rounds_default_to_on(tmp_path, monkeypatch):
    _register(tmp_path, monkeypatch)
    from beeverforge.registry import ProjectRegistry

    assert ProjectRegistry().get(PROJECT).rounds == "on"


def test_the_switch_is_written_to_the_registry_and_read_back(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch)
    from beeverforge.registry import ProjectRegistry

    assert _set_rounds("off").ok
    assert ProjectRegistry().get(PROJECT).rounds == "off"
    assert _set_rounds("on").ok
    assert ProjectRegistry().get(PROJECT).rounds == "on"


def test_a_value_that_is_not_on_or_off_is_refused_and_nothing_is_written(tmp_path, monkeypatch,
                                                                         engine):
    _register(tmp_path, monkeypatch)
    from beeverforge.registry import ProjectRegistry

    outcome = _set_rounds("sometimes")
    assert not outcome.ok
    assert ProjectRegistry().get(PROJECT).rounds == "on"


def test_an_unknown_project_is_refused(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch)
    assert not _set_rounds("off", project="nope").ok


def test_the_yaml_spelling_of_on_and_off_reads_back_as_on_and_off(tmp_path):
    # YAML 1.1 reads a bare `off` as false; a hand-edited registry must still mean off
    from beeverforge.contracts.project import Project

    assert Project(name="x", repo_path=str(tmp_path), rounds=False).rounds == "off"
    assert Project(name="x", repo_path=str(tmp_path), rounds=True).rounds == "on"


# ── the schedules, before and after each switch ────────────────────────────────────────────────

def test_switching_rounds_off_retires_all_four_and_on_creates_them_again(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True)
    _boot()
    assert engine.existing >= _three() | _product()

    assert _set_rounds("off").ok
    assert engine.existing.isdisjoint(_three() | _product())

    assert _set_rounds("on").ok
    assert _three() | _product() <= engine.existing


def test_the_product_sweep_exists_only_where_a_product_role_is_declared(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch)
    assert _set_rounds("off").ok
    assert _set_rounds("on").ok
    assert _three() <= engine.existing
    assert engine.existing.isdisjoint(_product())


def test_a_boot_creates_none_of_them_for_a_project_with_rounds_off(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True, rounds="off")
    _register(tmp_path, monkeypatch, name="other", product=True)
    _boot()
    assert engine.existing.isdisjoint(_three() | _product())
    assert _three("other") | _product("other") <= engine.existing


def test_a_boot_retires_the_rounds_a_project_with_rounds_off_still_holds(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True, rounds="off")
    engine.existing |= _three() | _product() | {"beeverforge-poller"}
    _boot()
    assert engine.existing.isdisjoint(_three() | _product())
    assert "beeverforge-poller" in engine.existing


def test_each_ensure_creates_none_for_a_project_with_rounds_off(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True, rounds="off")
    from beeverforge.runtime.temporal import schedule as s

    for ensure in (s.ensure_techlead_watch, s.ensure_okf_refresh, s.ensure_card_question_sweeps,
                   s.ensure_product_sweeps):
        _run(ensure())
    assert engine.existing == set()


def test_schedule_project_rounds_creates_none_for_a_project_with_rounds_off(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True, rounds="off")
    from beeverforge.runtime.temporal import schedule as s

    assert _run(s.schedule_project_rounds(PROJECT)) == []
    assert engine.existing == set()


def test_rounds_off_leaves_another_project_s_schedules_alone(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, product=True)
    _register(tmp_path, monkeypatch, name="other", product=True)
    _boot()
    assert _set_rounds("off").ok
    assert _three("other") | _product("other") <= engine.existing


def test_a_disabled_project_with_rounds_on_keeps_all_four_rounds(
        tmp_path, monkeypatch, engine):
    # its three rounds were left out until 2026-12-13, against this file's own rule that neither
    # switch reads the other: a held card of a project whose pickup is off was never answered
    _register(tmp_path, monkeypatch, product=True, enabled=False)
    _boot()
    assert _three() | _product() <= engine.existing


def test_an_engine_that_is_down_does_not_undo_the_switch_and_says_so(tmp_path, monkeypatch):
    _register(tmp_path, monkeypatch)
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import schedule

    async def _down(*_a, **_k):
        raise ConnectionError("engine unreachable")

    monkeypatch.setattr(schedule, "connect", _down)
    outcome = _set_rounds("off")
    assert ProjectRegistry().get(PROJECT).rounds == "off"
    assert "next worker boot" in outcome.message


# ── pickup is not the rounds' ──────────────────────────────────────────────────────────────────

def test_rounds_off_with_pickup_on_still_starts_a_job(tmp_path, monkeypatch, engine):
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.io import ScanInput

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    _register(tmp_path, monkeypatch, rounds="off", enabled=True)
    project = ProjectRegistry().get(PROJECT)
    LocalBoardSetup().create(project=project, owner="", title=PROJECT, token=None)
    tracker, board = build_tracker(project), build_board(project)
    queue = board.pickup_column()
    ref = tracker.create_ticket(title="One", body="x")
    assert board.set_column(issue=ref.lstrip("#"), issue_url="", name=queue) is True

    async def free():
        return 3

    monkeypatch.setattr(acts, "_floor_free", free)
    started = _run(acts.scan_todo(ScanInput(project=PROJECT, board_owner="", board_number="",
                                            pickup_status=queue)))
    assert started == [ref.lstrip("#")]


# ── what is reported ───────────────────────────────────────────────────────────────────────────

def test_the_projects_list_reports_rounds_per_project(tmp_path, monkeypatch):
    _register(tmp_path, monkeypatch, rounds="off")
    _register(tmp_path, monkeypatch, name="other")
    from beeverforge.api import app as app_module

    rows = {r["name"]: r for r in app_module.list_projects()}
    assert rows[PROJECT]["rounds"] == "off"
    assert rows["other"]["rounds"] == "on"


def test_the_doctor_says_what_the_rounds_are():
    from types import SimpleNamespace

    from beeverforge import doctor

    for value in ("off", "on"):
        finding = doctor._rounds(SimpleNamespace(rounds=lambda v=value: v))
        assert finding.check == "rounds" and finding.ok
        assert f"rounds are {value}" in finding.message


def test_rounds_on_for_a_disabled_project_creates_all_four(
        tmp_path, monkeypatch, engine):
    # only the product sweep until 2026-12-13: the rounds follow `rounds`, whatever the pickup
    _register(tmp_path, monkeypatch, product=True, enabled=False, rounds="off")
    assert _set_rounds("on").ok
    assert engine.existing == _three() | _product()


def test_the_rest_route_reports_the_value_that_was_stored_not_the_spelling_sent(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch)
    from fastapi.testclient import TestClient

    from beeverforge.api import app as app_module
    from beeverforge.registry import ProjectRegistry

    reply = TestClient(app_module.app).post(f"/api/projects/{PROJECT}/rounds",
                                            json={"rounds": " OFF "})
    assert reply.status_code == 200, reply.text
    assert reply.json()["rounds"] == "off"
    assert ProjectRegistry().get(PROJECT).rounds == "off"


# THE PICKUP PATH READS THE LANE, WHICH COUNTS THE ENGINE'S JOBS: this file does not care about the engine
pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")
