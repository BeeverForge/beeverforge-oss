"""A project's rounds follow their own setting, `rounds`, whatever its pickup (`enabled`) says.

THE CHECK (a sandbox project, 2026-12-13). The project's pickup was off and its rounds were on. The
engine held no `beeverforge-techlead-watch-<project>` schedule for it, only the product sweep:
`schedule_project_rounds`, `ensure_techlead_watch`, `ensure_okf_refresh` and
`ensure_card_question_sweeps` each skipped a project whose pickup was off, the boot retired the
rounds such a project still held, and turning pickup off deleted them. So a person's comment on a
held card of that project was never answered, and the card questions were never swept, although
the registry said the project's rounds were on — the field's own definition says they run
"whatever `enabled` says about pickup".

NOW every door that creates, updates or removes a project's rounds reads `rounds` alone: the boot
(`ensure_all`), the pickup switch (`enable`), the rounds switch (`project_set_rounds`) and the
panel's registration. The card read promises an answer to a comment wherever the rounds are on
(`comments.answered_here`), and the watch does not report an idle floor as a broken pickup where
the pickup is off by choice.

The engine is faked: a client that records the schedules it holds. No server, no clock.
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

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
        self.updated: list[str] = []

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
                engine.updated.append(sid)

        return _Handle()


def _watch(name: str = PROJECT) -> str:
    from beeverforge.runtime.temporal import schedule as s

    return f"{s.WATCH_SCHEDULE_PREFIX}-{name}"


def _three(name: str = PROJECT) -> set[str]:
    from beeverforge.runtime.temporal import schedule as s

    return {f"{p}-{name}" for p in (
        s.WATCH_SCHEDULE_PREFIX, s.OKF_SCHEDULE_PREFIX, s.CARD_QUESTION_SCHEDULE_PREFIX)}


def _product(name: str = PROJECT) -> set[str]:
    from beeverforge.runtime.temporal import schedule as s

    return {f"{s.PRODUCT_SCHEDULE_PREFIX}-{name}"}


def _register(tmp_path, monkeypatch, *, name: str = PROJECT, product: bool = True, **extra):
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    more = {"product": ProductConfig(docs_repo="acme/requirements")} if product else {}
    ProjectRegistry().add(Project(name=name, repo_path=str(tmp_path), language="en",
                                  tracker=ProviderRef(kind="local", repo=name, options={}),
                                  **more, **extra))


@pytest.fixture
def engine(monkeypatch):
    from beeverforge.runtime.temporal import schedule

    fake = _Engine()

    async def _connect(*_a, **_k):
        return fake

    monkeypatch.setattr(schedule, "connect", _connect)
    return fake


def _run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


def _perform(name: str, **params):
    from beeverforge import actions
    from beeverforge.actions.base import Actor

    return _run(actions.perform(name, by=Actor(**ACTOR), project=PROJECT, **params))


# ── the check: pickup off, rounds on ──────────────────────────────────────────────────────────

def test_THE_CHECK_a_boot_schedules_the_watch_of_a_project_whose_pickup_is_off_and_rounds_on(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule

    _register(tmp_path, monkeypatch, enabled=False, rounds="on")

    said = _run(schedule.ensure_all())

    assert _watch() in engine.existing, engine.existing
    assert _three() | _product() <= engine.existing
    assert f"created {_watch()}" in said


def test_a_boot_updates_the_watch_a_project_whose_pickup_is_off_already_holds(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule

    _register(tmp_path, monkeypatch, enabled=False)
    engine.existing |= _three() | _product()

    said = _run(schedule.ensure_all())

    assert _three() | _product() <= engine.existing, "the boot retired a project's rounds"
    assert f"updated {_watch()}" in said
    assert not [line for line in said if PROJECT in line and line.startswith("retired")], said


def test_each_ensure_schedules_its_round_for_a_project_whose_pickup_is_off(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule as s

    _register(tmp_path, monkeypatch, enabled=False)

    for ensure in (s.ensure_techlead_watch, s.ensure_okf_refresh, s.ensure_card_question_sweeps,
                   s.ensure_product_sweeps):
        _run(ensure())

    assert engine.existing == _three() | _product()


def test_schedule_project_rounds_creates_the_watch_of_a_project_whose_pickup_is_off(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule as s

    _register(tmp_path, monkeypatch, enabled=False)

    made = _run(s.schedule_project_rounds(PROJECT))

    assert engine.existing == _three() | _product()
    assert f"created {_watch()}" in made


def test_turning_pickup_off_keeps_the_projects_rounds(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=True)
    engine.existing |= _three() | _product() | {"beeverforge-poller"}

    outcome = _perform("enable", enabled=False)

    assert outcome.ok, outcome.message
    assert _three() | _product() <= engine.existing, "turning pickup off removed the rounds"
    assert "rounds" in outcome.message and "keep" in outcome.message, outcome.message


def test_turning_pickup_on_schedules_the_rounds_a_project_lacks(tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=False)

    assert _perform("enable", enabled=True).ok

    assert _three() | _product() <= engine.existing


def test_turning_pickup_on_or_off_schedules_nothing_for_a_project_whose_rounds_are_off(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=False, rounds="off")

    assert _perform("enable", enabled=True).ok
    assert engine.existing == set()
    assert _perform("enable", enabled=False).ok
    assert engine.existing == set()


def test_turning_rounds_on_for_a_project_whose_pickup_is_off_creates_all_four(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=False, rounds="off")

    assert _perform("project_set_rounds", rounds="on").ok

    assert engine.existing == _three() | _product()


def test_turning_rounds_off_for_a_project_whose_pickup_is_off_retires_all_four(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=False)
    engine.existing |= _three() | _product()

    assert _perform("project_set_rounds", rounds="off").ok

    assert engine.existing.isdisjoint(_three() | _product())


def test_turning_rounds_off_where_they_are_already_gone_is_not_an_error(
        tmp_path, monkeypatch, engine):
    _register(tmp_path, monkeypatch, enabled=False)

    outcome = _perform("project_set_rounds", rounds="off")

    assert outcome.ok and "could not be changed" not in outcome.message, outcome.message


def test_a_boot_still_retires_the_rounds_of_a_project_whose_rounds_are_off(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import schedule

    _register(tmp_path, monkeypatch, enabled=False, rounds="off")
    engine.existing |= _three() | _product()

    _run(schedule.ensure_all())

    assert engine.existing.isdisjoint(_three() | _product())


# ── what is said about it ─────────────────────────────────────────────────────────────────────

def test_a_comment_on_a_card_is_answered_where_the_rounds_are_on_whatever_the_pickup():
    from beeverforge.techlead.comments import answered_here

    assert answered_here(SimpleNamespace(enabled=False, rounds="on")) is True
    assert answered_here(SimpleNamespace(enabled=True, rounds="on")) is True
    assert answered_here(SimpleNamespace(enabled=True, rounds="off")) is False
    assert answered_here(SimpleNamespace(enabled=False, rounds="off")) is False


def test_an_idle_floor_whose_pickup_is_off_is_not_reported_as_a_broken_pickup():
    from beeverforge.techlead.watch import IDLE, FloorState, watch

    idle = dict(parked=[], running=0, queued=["7", "8"], idle_minutes=600.0)

    off = watch(FloorState(**idle, pickup_on=False), language="en")
    on = watch(FloorState(**idle), language="en")

    assert not [f for f in off if f.kind == IDLE], off
    assert [f for f in on if f.kind == IDLE], "the idle finding stopped firing where pickup is on"


def test_the_watch_round_reads_whether_the_projects_pickup_is_on(tmp_path, monkeypatch, engine):
    """The live round builds the floor state with the project's own pickup switch, so the idle
    finding above is reached from production, not only from a hand-built state."""
    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.techlead import watch as watch_module

    _register(tmp_path, monkeypatch, enabled=False)
    seen: list = []
    real = watch_module.watch

    def spying(state, **kw):
        seen.append(state)
        return real(state, **kw)

    class _Client:
        def list_workflows(self, *_a, **_k):
            async def _none():
                return
                yield  # pragma: no cover

            return _none()

    monkeypatch.setattr(watch_module, "watch", spying)
    monkeypatch.setattr(acts, "engine_client", lambda: _Client())
    for quiet in ("_land_product_proposals", "_repoint_product_orphans",
                  "_converge_card_transitions", "_pull_requests_waiting"):
        monkeypatch.setattr(acts, quiet, lambda *a, **k: None)

    async def _nothing(*_a, **_k):
        return None

    monkeypatch.setattr(acts, "_the_rounds_deliveries", _nothing)
    merged_looked_at: list[str] = []

    async def _merged(project):
        merged_looked_at.append(project.name)

    monkeypatch.setattr(acts, "_the_rounds_strandings", _merged)
    monkeypatch.setattr(acts, "_offer_the_release_to_the_client", _nothing)
    monkeypatch.setattr(acts, "_queued_tickets", lambda project: ["7"])
    monkeypatch.setattr(acts, "_recent_causes", lambda name: {})
    monkeypatch.setattr(acts, "_queued_cards_that_will_stop", lambda project: [])

    _run(acts.techlead_watch(PROJECT))

    assert seen and seen[0].pickup_on is False, seen
    assert merged_looked_at == [PROJECT], "the hourly round never looked at the merged cards"


def test_the_panel_schedules_the_rounds_of_a_project_registered_with_pickup_off(
        tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from beeverforge.api.app import app as api
    from beeverforge.runtime.temporal import schedule
    from tests import one_machine as om

    asked: list[str] = []

    async def schedule_project_rounds(name: str, **_k) -> list[str]:
        asked.append(name)
        return [f"created {name}"]

    monkeypatch.setattr(schedule, "schedule_project_rounds", schedule_project_rounds)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "")
    om.a_deployment(tmp_path, monkeypatch=monkeypatch)
    panel = TestClient(api)
    repo = om.a_repository(tmp_path)
    assert panel.post("/api/projects", json={"name": "myapp", "repo_path": str(repo)}
                      ).status_code == 200
    assert panel.post("/api/projects/myapp/enabled", json={"enabled": False}).status_code == 200
    asked.clear()

    answer = panel.post("/api/projects", json={"name": "myapp", "repo_path": str(repo)}).json()

    steps = {s["step"]: s for s in answer["steps"]}
    assert asked == ["myapp"], answer
    assert steps["schedules"]["state"] == "done", steps["schedules"]


def test_turning_rounds_off_ends_by_its_deadline_when_the_engine_answers_nothing(
        tmp_path, monkeypatch, engine):
    from beeverforge.runtime.temporal import deadlines, schedule

    async def silent(*_a, **_k):
        await asyncio.Event().wait()

    monkeypatch.setattr(schedule, "retire_project_rounds", silent)
    monkeypatch.setattr(deadlines, "read_deadline", lambda: 0.05)
    _register(tmp_path, monkeypatch, enabled=False)

    outcome = _perform("project_set_rounds", rounds="off")

    assert outcome.ok and "could not be changed" in outcome.message, outcome.message
    assert "did not answer within" in outcome.message, outcome.message


def test_turning_pickup_on_stands_when_the_scheduling_code_cannot_be_imported(
        tmp_path, monkeypatch, engine):
    import sys

    import beeverforge.runtime.temporal as package
    from beeverforge.runtime.temporal import schedule  # noqa: F401 — there to be taken away

    _register(tmp_path, monkeypatch, enabled=False)
    monkeypatch.delattr(package, "schedule")
    monkeypatch.setitem(sys.modules, "beeverforge.runtime.temporal.schedule", None)

    outcome = _perform("enable", enabled=True)

    assert outcome.ok and "could not be scheduled now" in outcome.message, outcome.message
