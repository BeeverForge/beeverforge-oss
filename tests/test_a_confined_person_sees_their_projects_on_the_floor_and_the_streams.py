"""A confined caller sees the floor, budget, costs and streams for their projects only."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from beeverforge.api import app as app_module
from beeverforge.floor import reading as reading_module
from beeverforge.identity.people import KIND, PeopleStore
from beeverforge.identity.people import PROJECT as PEOPLE_PROJECT
from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
from beeverforge.paths import events_file
from beeverforge.registry import ProjectRegistry
from beeverforge.runtime.temporal.schedule import (
    PRODUCT_SCHEDULE_PREFIX,
    SCHEDULE_ID,
    WATCH_SCHEDULE_PREFIX,
)
from tests.test_a_confined_person_sees_their_projects_in_every_list import _parked
from tests.test_a_credential_is_confined_to_projects import GOOD, _write_registry
from tests.the_engine_double import Engine
from tests.the_stream_driver import Stream

PROJECTS = ("alpha", "beta", "gamma")
CONFINED_PROJECT = "beta"
CONFINED = "confined@acme.example"
OPEN = "open@acme.example"


def _write_rows(db, rows):
    sink = SqliteMetricsSink(db)
    for row in rows:
        assert sink.record(row)


def _replace_groups(db, ident, groups):
    """Write a new registration row for `ident` with `groups` — the store folds the last one."""
    store = PeopleStore()
    person = store.snapshot().people[ident]
    stamp = datetime.now(UTC).isoformat()
    assert SqliteMetricsSink(db).record(MetricRecord(
        project=PEOPLE_PROJECT, kind=KIND, role="registered",
        ticket=f"registered.{time.time_ns()}", ts=stamp,
        extra={"event": "registered", "id": person.id, "display": person.display,
               "password_hash": person.password_hash, "groups": list(groups),
               "by": person.invited_by, "registered_at": stamp, "token_hash": ""}))


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    registry = tmp_path / "registry.yaml"
    _write_registry(registry, PROJECTS, tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    db = tmp_path / "metrics.db"
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(db))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    for name in (
        "BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
        "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_BOARD_TOKEN",
        "BEEVERFORGE_BOARD_TOKENS", "BEEVERFORGE_PREVIEW_DOMAIN",
        "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(app_module, "_box_health",
                        lambda project: {"state": "proven", "gate": "", "detail": ""})
    monkeypatch.setattr("beeverforge.box_prove.health",
                        lambda project: {"state": "proven", "gate": "", "detail": ""})

    store = PeopleStore()
    confined_token, _ = store.invite(CONFINED, display="Confined Person",
                                     groups=(f"project:{CONFINED_PROJECT}",), by="root")
    assert not isinstance(store.register(token=confined_token, display="Confined Person",
                                         password=GOOD), str)
    confined_session = store.login(CONFINED, GOOD)
    open_token, _ = store.invite(OPEN, display="Open Person", by="root")
    assert not isinstance(store.register(token=open_token, display="Open Person",
                                         password=GOOD), str)
    open_session = store.login(OPEN, GOOD)

    for n, name in enumerate(PROJECTS, start=7):
        path = events_file(ProjectRegistry().get(name), str(n))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"ts": "2026-12-10T08:00:00Z", "kind": "state", '
                        '"message": "on_hold"}\n', encoding="utf-8")

    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker

    for name in PROJECTS:
        project = ProjectRegistry().get(name)
        LocalBoardSetup().create(project=project, owner="", title=name, token=None)
        ref = build_tracker(project).create_ticket(title=f"Card for {name}",
                                                   body="## Objective\nX\n")
        build_board(project).set_column(issue=ref, issue_url="", name="TO-DO")

    _write_rows(db, [
        MetricRecord(project=name, kind="agent_run", role="executor", ticket="7",
                     ts=f"2026-12-10T08:0{n}:00+00:00", model="opus", harness="claude",
                     cost_usd=float(n), num_turns=2, input_tokens=100, output_tokens=10)
        for n, name in enumerate(PROJECTS)
    ])

    engine = Engine()
    _parked(engine, "alpha", "7")
    engine.job("beeverforge-beta-8", title="Job 8")
    engine.job("beeverforge-gamma-9", title="Job 9", result={"state": "merged"})
    engine.schedule(SCHEDULE_ID, fired_ago=timedelta(seconds=5))
    for name in PROJECTS:
        engine.schedule(f"{WATCH_SCHEDULE_PREFIX}-{name}", every=timedelta(hours=1))
        engine.schedule(f"{PRODUCT_SCHEDULE_PREFIX}-{name}", every=timedelta(hours=1))
    state = SimpleNamespace(
        engine=engine,
        budgets=[
            {"kind": "local", "projects": [CONFINED_PROJECT, "gamma"], "state": "ok",
             "vendor": "local", "resource": "API", "remaining": 100, "limit": 200,
             "reset_epoch": 0, "floor": 10, "reset_at": ""},
            {"kind": "local", "projects": ["alpha"], "state": "ok", "vendor": "local",
             "resource": "API", "remaining": 50, "limit": 200, "reset_epoch": 0,
             "floor": 10, "reset_at": ""},
        ],
        db=db,
    )

    async def connect(*_a, **_kw):
        return engine

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", connect)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.temporal_config",
                        lambda: ("localhost:7233", "default"))
    monkeypatch.setattr("beeverforge.runtime.temporal.view.ui_base", lambda: "")
    monkeypatch.setattr(reading_module, "budgets", lambda projects=None: [
        {**row, "projects": list(row["projects"])} for row in state.budgets])
    reading_module.forget_intake()
    from beeverforge.runtime.temporal import view as tv

    tv.forget_jobs()

    from beeverforge.api.app import app

    client = TestClient(app)
    return SimpleNamespace(
        client=client, state=state, db=db, store=store,
        confined={"authorization": f"Bearer {confined_session}"},
        unconfined={"authorization": f"Bearer {open_session}"},
        confined_session=confined_session, open_session=open_session)


def _projects_in(frame: dict) -> list[str]:
    rows = frame.get("projects") or []
    return sorted(row.get("name") for row in rows if isinstance(row, dict))


def _names_in_body(body: object) -> str:
    return json.dumps(body, sort_keys=True)


# ── HTTP: floor, budget, costs ──────────────────────────────────────────────────────────────────

def test_the_floor_judges_and_counts_only_the_confined_projects(deployment):
    confined = deployment.client.get("/api/v1/floor", headers=deployment.confined)
    open_ = deployment.client.get("/api/v1/floor", headers=deployment.unconfined)

    assert confined.status_code == 200, confined.text
    body = confined.json()
    assert body["confined_to"] == [CONFINED_PROJECT]
    assert body["scope"] == ""
    assert body["census"]["total"] == 1 and list(body["per_project"]) == [CONFINED_PROJECT]
    assert body["cause"] == "running" and CONFINED_PROJECT in body["clause"]
    assert "alpha" not in _names_in_body(body) and "gamma" not in _names_in_body(body), body

    assert open_.status_code == 200 and "confined_to" not in open_.text
    whole = open_.json()
    assert whole["census"]["total"] == 3
    assert set(whole["per_project"]) == set(PROJECTS)
    assert whole["cause"] == "needs_you" and "alpha" in whole["clause"]


def test_causes_that_hold_everywhere_stay_for_a_confined_caller(deployment, monkeypatch):
    deployment.state.engine.schedule(SCHEDULE_ID, paused=True, note="paused for all",
                                     fired_ago=timedelta(seconds=5))
    reading_module.forget_intake()
    off = deployment.client.get("/api/v1/floor", headers=deployment.confined).json()
    # the cause holds for everybody; the pause note is free text that may name any project
    assert off["cause"] == "poller_paused" and "paused for all" not in str(off)
    assert off["confined_to"] == [CONFINED_PROJECT]
    one = deployment.client.get(f"/api/v1/floor/{CONFINED_PROJECT}", headers=deployment.confined)
    assert one.json()["cause"] == "poller_paused" and "paused for all" not in one.text
    whole = deployment.client.get(f"/api/v1/floor/{CONFINED_PROJECT}",
                                  headers=deployment.unconfined)
    assert "paused for all" in whole.text

    async def down(*_a, **_kw):
        raise RuntimeError("the engine did not answer")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", down)
    engine = deployment.client.get("/api/v1/floor", headers=deployment.confined).json()
    assert engine["cause"] == "engine_down"
    assert engine["confined_to"] == [CONFINED_PROJECT]

    monkeypatch.setattr("beeverforge.namespace.build_agreement",
                        lambda: {"agree": False, "stamp": "a", "others": {"worker": "b"}})
    reading_module.forget_intake()
    split = deployment.client.get("/api/v1/floor", headers=deployment.confined).json()
    assert split["cause"] == "builds_disagree"
    assert split["confined_to"] == [CONFINED_PROJECT]


def test_the_budget_lists_only_credentials_serving_a_confined_project_with_cut_projects(
        deployment):
    confined = deployment.client.get("/api/v1/budget", headers=deployment.confined)
    open_ = deployment.client.get("/api/v1/budget", headers=deployment.unconfined)

    assert confined.status_code == 200, confined.text
    body = confined.json()
    assert body["confined_to"] == [CONFINED_PROJECT]
    assert [row["projects"] for row in body["rows"]] == [[CONFINED_PROJECT]]
    whole = open_.json()
    shared = next(row for row in whole["rows"] if CONFINED_PROJECT in row["projects"])
    for key in ("state", "kind", "vendor", "resource", "remaining", "limit", "reset_epoch",
                "floor", "reset_at"):
        assert body["rows"][0].get(key) == shared.get(key), key
    assert "confined_to" not in open_.text
    assert {row["kind"] for row in body["rows"]} == {"local"}


def test_the_costs_fall_back_to_the_first_confined_project(deployment):
    confined = deployment.client.get("/api/v1/metrics", headers=deployment.confined)
    open_ = deployment.client.get("/api/v1/metrics", headers=deployment.unconfined)

    assert confined.status_code == 200, confined.text
    body = confined.json()
    assert body["confined_to"] == [CONFINED_PROJECT]
    assert body["project"] == CONFINED_PROJECT
    assert body["projects"] == [CONFINED_PROJECT]
    assert body["totals"]["cost_usd"] == 1.0

    assert open_.status_code == 200 and "confined_to" not in open_.text
    whole = open_.json()
    assert whole["project"] == "alpha"
    assert whole["projects"] == sorted(PROJECTS)
    assert whole["totals"]["cost_usd"] == 0.0


def test_an_unreadable_engine_and_tracker_keep_their_markers_under_confinement(
        deployment, monkeypatch):
    async def down(*_a, **_kw):
        raise RuntimeError("the engine did not answer")

    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", down)
    engine = deployment.client.get("/api/v1/floor", headers=deployment.confined).json()
    assert engine["cause"] == "engine_down" and engine["confined_to"] == [CONFINED_PROJECT]

    deployment.state.budgets = [
        {"kind": "local", "projects": [CONFINED_PROJECT, "gamma"], "state": "unread",
         "error": "tracker refused", "reset_at": ""},
    ]
    budget = deployment.client.get("/api/v1/budget", headers=deployment.confined).json()
    assert budget["confined_to"] == [CONFINED_PROJECT]
    assert [row["state"] for row in budget["rows"]] == ["unread"]
    assert budget["rows"][0]["projects"] == [CONFINED_PROJECT]
    assert budget["summary"]["state"] == "unread"


# ── the streams ─────────────────────────────────────────────────────────────────────────────────

def test_the_live_socket_opens_for_the_confined_projects_and_marks_the_answer(deployment):
    with deployment.client.websocket_connect(f"/api/stream?token={deployment.confined_session}") as ws:
        hello = ws.receive_json()
        first = ws.receive_json()
    assert hello["kind"] == "hello" and hello["confined_to"] == [CONFINED_PROJECT]
    assert first["kind"] == "update"
    assert _projects_in(first) == [CONFINED_PROJECT]

    with deployment.client.websocket_connect(f"/api/stream?token={deployment.open_session}") as ws:
        open_hello = ws.receive_json()
        open_first = ws.receive_json()
    assert open_hello == {"kind": "hello", "tick": hello["tick"]}
    assert "confined_to" not in open_first
    assert _projects_in(open_first) == sorted(PROJECTS)


@pytest.mark.asyncio
async def test_the_temporal_stream_sends_only_confined_jobs_and_schedules_and_marks_it(deployment):
    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.confined_session) as stream:
        chunks = await stream.read(2)
    frame = json.loads(chunks[0][len("data: "):])
    assert frame["confined_to"] == [CONFINED_PROJECT]
    assert {job["project"] for job in frame["jobs"]} == {CONFINED_PROJECT}
    assert {sid.rsplit("-", 1)[-1] for sid in frame["intake"]["watchers"]} == {CONFINED_PROJECT}

    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.open_session) as stream:
        chunks = await stream.read(2)
    whole = json.loads(chunks[0][len("data: "):])
    assert "confined_to" not in whole
    assert {job["project"] for job in whole["jobs"]} == set(PROJECTS)
    assert {sid.rsplit("-", 1)[-1] for sid in whole["intake"]["watchers"]} == set(PROJECTS)


def test_the_unconfined_http_answers_are_the_ones_the_routes_compute_without_confinement(
        deployment, monkeypatch):
    from fastapi.routing import request_response

    for at in ("/api/v1/floor", "/api/v1/budget", "/api/v1/metrics"):
        route = next(r for r in app_module.app.routes if getattr(r, "path", "") == at)
        with monkeypatch.context() as m:
            m.setattr(route, "response_model", None)
            m.setattr(route, "response_field", None)
            m.setattr(route, "app", request_response(route.get_route_handler()))
            undeclared = deployment.client.get(at, headers=deployment.unconfined)
        declared = deployment.client.get(at, headers=deployment.unconfined)
        assert declared.status_code == undeclared.status_code == 200, at
        as_sent = lambda text: json.loads(text, parse_float=lambda value: ("float", value))  # noqa: E731
        assert as_sent(declared.text) == as_sent(undeclared.text), at
        assert "confined_to" not in declared.text, at


def test_a_confinement_narrowed_while_open_answers_its_remaining_projects_only(deployment):
    _replace_groups(deployment.db, CONFINED, ("project:",))
    floor = deployment.client.get("/api/v1/floor", headers=deployment.confined)
    assert floor.status_code == 200, floor.text
    assert floor.json()["confined_to"] == []
    assert floor.json()["census"]["total"] == 0

    budget = deployment.client.get("/api/v1/budget", headers=deployment.confined).json()
    assert budget["confined_to"] == [] and budget["rows"] == []

    with deployment.client.websocket_connect(f"/api/stream?token={deployment.confined_session}") as ws:
        hello = ws.receive_json()
        first = ws.receive_json()
    assert hello["confined_to"] == []
    assert _projects_in(first) == []

@pytest.mark.asyncio
async def test_a_confined_stream_keeps_its_jobs_behind_other_projects_newer_ones(deployment):
    for n in range(60):
        _parked(deployment.state.engine, "alpha", str(100 + n))
    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.confined_session) as stream:
        chunks = await stream.read(1)
    frame = json.loads(chunks[0][len("data: "):])
    assert [job["issue"] for job in frame["jobs"]] == ["8"]


def test_the_openapi_description_declares_confined_to_on_each_of_these_reads():
    described = json.loads(
        (Path(__file__).resolve().parents[1] / "docs/reference/openapi.json").read_text()
    )["components"]["schemas"]
    for name in ("FloorRead", "BudgetRead", "MetricsRead", "EngineJobsRead"):
        assert "confined_to" in described[name]["properties"], name


@pytest.mark.asyncio
async def test_an_open_temporal_stream_drops_a_removed_project_at_the_next_recheck(
        deployment, monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(app_module, "_stream_clock", lambda: clock["now"])
    real_sleep = asyncio.sleep

    async def _tick(_seconds):
        await real_sleep(0.002)

    monkeypatch.setattr(app_module.asyncio, "sleep", _tick)
    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.confined_session) as stream:
        chunks = await stream.read(2)
        first = json.loads(chunks[0][len("data: "):])
        assert first["confined_to"] == [CONFINED_PROJECT]
        _replace_groups(deployment.db, CONFINED, ("project:",))
        clock["now"] += app_module._STREAM_RECHECK_S + 1
        for _ in range(40):
            chunk = await stream.chunk()
            if isinstance(chunk, str) and chunk.startswith("data: "):
                narrowed = json.loads(chunk[len("data: "):])
                if narrowed.get("confined_to") == []:
                    break
        else:
            raise AssertionError("the stream never sent a frame after the confinement narrowed")
    assert narrowed["confined_to"] == []
    assert narrowed["jobs"] == []
    assert narrowed["intake"]["watchers"] == {}

def test_the_costs_pick_the_first_confined_project_even_when_it_has_no_rows(
        deployment):
    import sqlite3

    _replace_groups(deployment.db, CONFINED, (f"project:{CONFINED_PROJECT}", "project:gamma"))
    with sqlite3.connect(deployment.db) as conn:
        conn.execute("DELETE FROM metrics WHERE pk = ?", (CONFINED_PROJECT,))
    answer = deployment.client.get("/api/v1/metrics", headers=deployment.confined).json()
    assert answer["confined_to"] == [CONFINED_PROJECT, "gamma"]
    assert answer["project"] == CONFINED_PROJECT
    assert answer["projects"] == ["gamma"]



def _quick_stream(monkeypatch) -> dict:
    """The stream's clock under the test's hand, and its ticks quick."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(app_module, "_stream_clock", lambda: clock["now"])
    real_sleep = asyncio.sleep

    async def _tick(_seconds):
        await real_sleep(0.002)

    monkeypatch.setattr(app_module.asyncio, "sleep", _tick)
    return clock


@pytest.mark.asyncio
async def test_a_change_in_an_outside_project_sends_a_confined_stream_only_heartbeats(
        deployment, monkeypatch):
    _quick_stream(monkeypatch)
    published = []
    monkeypatch.setattr(app_module.event_feed.feed(), "publish_temporal",
                        lambda frame, **_kw: published.append(frame))
    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.confined_session) as stream:
        await stream.read(1)
        deployment.state.engine.runs[2].title = "changed outside"
        from beeverforge.runtime.temporal import view as tv

        tv.forget_jobs()
        for _ in range(5):
            assert (await stream.chunk()).startswith(": hb")
    assert published == [], "a confined reader's cut frame reached the shared event feed"


@pytest.mark.asyncio
async def test_a_confined_stream_ends_when_its_session_is_revoked(deployment, monkeypatch):
    clock = _quick_stream(monkeypatch)
    async with Stream(app_module.app, "/api/temporal/stream",
                      cookie=deployment.confined_session) as stream:
        await stream.read(1)
        assert deployment.store.revoke(deployment.confined_session)
        clock["now"] += app_module._STREAM_RECHECK_S + 1
        deployment.state.engine.runs[0].title = "after the revocation"
        from beeverforge.runtime.temporal import view as tv

        tv.forget_jobs()
        seen = []
        for _ in range(40):
            chunk = await stream.chunk()
            seen.append(chunk)
            if chunk.startswith(f"event: {app_module.STREAM_ENDED_EVENT}"):
                break
        else:
            raise AssertionError(f"the stream never ended: {seen[-3:]}")
    assert "after the revocation" not in "".join(seen)


def test_a_probe_s_error_text_is_not_given_to_a_confined_caller(deployment):
    deployment.state.budgets[0] = {**deployment.state.budgets[0], "state": "unread",
                                   "error": "404 for repos/org/gamma"}
    for path in ("/api/v1/budget", "/api/v1/floor"):
        reading_module.forget_intake()
        confined = deployment.client.get(path, headers=deployment.confined)
        assert confined.status_code == 200, confined.text
        assert "repos/org" not in confined.text, path


@pytest.mark.parametrize("path", (
    "/api/v1/floor", "/api/v1/budget", "/api/v1/metrics", "/api/temporal/stream",
))
def test_an_unreadable_registry_refuses_a_confined_figure_or_stream(deployment, monkeypatch,
                                                                    path):
    def unreadable(self):
        raise OSError("registry file is unreadable")

    monkeypatch.setattr(ProjectRegistry, "list", unreadable)
    answer = deployment.client.get(path, headers=deployment.confined)

    assert answer.status_code == 503, (path, answer.text)
    assert "registry" in answer.json()["detail"]


@pytest.mark.asyncio
async def test_a_line_told_once_survives_a_change_of_the_readers_projects():
    """Project beta stays the reader's while another is taken away: its log loses no line."""
    asked = iter((False, True, False, False, False, False))

    class Watch:
        projects = frozenset({"alpha", "beta"})

        def due(self):
            return next(asked, False)

        async def ended(self):
            self.projects = frozenset({"beta"})

    async def lines():
        yield "one"
        yield "two"

    async def told(**kwargs):
        return [f async for f in app_module._while_the_credential_holds(
            None, lines(), Watch(), **kwargs)]

    assert await told() == ["one", "two"]
    asked = iter((False, True, False, False, False, False))
    assert await told(cut=True) == ["two"], "a frame made for the projects before is not sent"


@pytest.mark.asyncio
async def test_a_stalled_subscriber_that_changes_project_still_hears_the_goodbye():
    queue = asyncio.Queue(maxsize=2)
    app_module._tell_subscriber(queue, ("beta", {}))
    app_module._tell_subscriber(queue, (app_module._CREDENTIAL_ENDED, {"why": "ended"}))
    for _ in range(3):
        app_module._tell_subscriber(queue, (app_module._RECHECKED, None))

    assert queue.get_nowait()[0] is app_module._CREDENTIAL_ENDED, "the next thing it is told"
