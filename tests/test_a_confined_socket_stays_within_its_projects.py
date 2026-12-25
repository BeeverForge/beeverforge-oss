"""A confined caller's sockets open for their projects and refuse another project."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from types import SimpleNamespace

import anyio
import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from beeverforge.api import app as app_module
from beeverforge.identity.people import KIND, PeopleStore
from beeverforge.identity.people import PROJECT as PEOPLE_PROJECT
from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

PROJECTS = ("alpha", "beta", "gamma")
CONFINED_PROJECT = "beta"
OTHER_PRODUCT = "gamma"
CONFINED = "confined@acme.example"
OPEN = "open@acme.example"
GOOD = "correct horse battery staple"


def _registry(path):
    path.write_text(yaml.safe_dump({"projects": {
        name: {
            "name": name, "repo_path": str(path.parent), "enabled": True,
            "tracker": {"kind": "local", "repo": name},
            "forge": {"kind": "local", "repo": name},
            "ci": {"kind": "none", "repo": name},
            **({"product": {"docs_repo": f"{name}/docs"}}
               if name in (CONFINED_PROJECT, OTHER_PRODUCT) else {}),
        }
        for name in PROJECTS
    }}))


def _replace_groups(db, ident, groups):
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
    _registry(registry)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    db = tmp_path / "people.db"
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(db))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    for name in (
        "BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
        "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_BOARD_TOKEN",
        "BEEVERFORGE_BOARD_TOKENS", "BEEVERFORGE_PREVIEW_DOMAIN",
        "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
    ):
        monkeypatch.delenv(name, raising=False)
    store = PeopleStore()
    invited, _ = store.invite(CONFINED, display="Confined Person",
                              groups=(f"project:{CONFINED_PROJECT}",), by="root")
    assert not isinstance(store.register(token=invited, display="Confined Person",
                                         password=GOOD), str)
    confined_session = store.login(CONFINED, GOOD)
    invited, _ = store.invite(OPEN, display="Open Person", by="root")
    assert not isinstance(store.register(token=invited, display="Open Person", password=GOOD), str)
    open_session = store.login(OPEN, GOOD)

    clock = {"now": 1000.0}
    monkeypatch.setattr(app_module, "_stream_clock", lambda: clock["now"])
    real_sleep = asyncio.sleep

    async def _tick(_seconds):
        await real_sleep(0.002)

    monkeypatch.setattr(app_module.asyncio, "sleep", _tick)
    from beeverforge.product import door

    async def _no_engine():
        raise RuntimeError("no engine in this test")

    monkeypatch.setattr(door, "_engine", _no_engine)

    from beeverforge.api.app import app

    return SimpleNamespace(
        client=TestClient(app), db=db, clock=clock,
        interval=app_module._STREAM_RECHECK_S,
        confined={"authorization": f"Bearer {confined_session}"},
        unconfined={"authorization": f"Bearer {open_session}"},
        confined_session=confined_session, open_session=open_session)


def _next(ws, within: float = 5.0) -> dict:
    async def _get():
        with anyio.fail_after(within):
            return await ws._send_rx.receive()

    message = ws.portal.call(_get)
    ws._raise_on_close(message)
    return json.loads(message["text"])


def _until(ws, wanted, *, within: float = 8.0) -> list[dict]:
    seen: list[dict] = []
    deadline = time.monotonic() + within
    while True:
        left = deadline - time.monotonic()
        if left <= 0:
            raise AssertionError(f"waited {within}s and it never came; saw {seen}")
        try:
            frame = _next(ws, left)
        except TimeoutError:
            raise AssertionError(f"waited {within}s and it never came; saw {seen}") from None
        seen.append(frame)
        if wanted(frame):
            return seen


def _subscribe_product(ws, project: str) -> list[dict]:
    assert _next(ws)["kind"] == "hello"
    ws.send_json({"kind": "subscribe", "project": project})
    return _until(ws, lambda f: f["kind"] in ("history", "refused"))


def _refusal_for(project: str) -> str:
    return f"there is no product role to talk to on {project!r}."


# ── the floor socket ────────────────────────────────────────────────────────────────────────────

def test_the_floor_socket_opens_inside_the_confinement_and_refuses_outside_as_unregistered(
        deployment):
    client = deployment.client
    with client.websocket_connect(f"/api/stream?token={deployment.confined_session}&project="
                                  f"{CONFINED_PROJECT}") as ws:
        hello = _next(ws)
        first = _until(ws, lambda f: f["kind"] == "update")[-1]
    assert hello["kind"] == "hello" and hello["confined_to"] == [CONFINED_PROJECT]
    assert first["project"] == CONFINED_PROJECT
    assert [row["name"] for row in first["projects"]] == [CONFINED_PROJECT]

    outside = {}
    for name in (OTHER_PRODUCT, "ghost"):
        with pytest.raises(WebSocketDisconnect) as gone:
            with client.websocket_connect(
                    f"/api/stream?token={deployment.confined_session}&project={name}") as ws:
                ws.receive_json()
        outside[name] = (gone.value.code, gone.value.reason)
    assert outside[OTHER_PRODUCT] == outside["ghost"] == (1008, "not_allowed"), outside


def test_a_floor_resubscription_outside_is_refused_as_unregistered_and_stays_put(deployment):
    client = deployment.client
    with client.websocket_connect(f"/api/stream?token={deployment.confined_session}") as ws:
        hello = _next(ws)
        first = _until(ws, lambda f: f["kind"] == "update")[-1]
        assert hello["confined_to"] == [CONFINED_PROJECT]
        assert [row["name"] for row in first["projects"]] == [CONFINED_PROJECT]

        ws.send_json({"project": OTHER_PRODUCT})
        refused = _until(ws, lambda f: f["kind"] == "refused")[-1]
        ws.send_json({"project": "ghost"})
        unknown = _until(ws, lambda f: f["kind"] == "refused")[-1]
        assert refused["why"] == f"no project named {OTHER_PRODUCT!r} in this deployment"
        assert unknown["why"] == "no project named 'ghost' in this deployment"
        assert set(refused) == set(unknown) == {"kind", "why"}

        ws.send_json({"project": CONFINED_PROJECT})
        inside = _until(ws, lambda f: f["kind"] == "update"
                        and f.get("project") == CONFINED_PROJECT)[-1]
        assert [row["name"] for row in inside["projects"]] == [CONFINED_PROJECT]


def test_a_project_somebody_already_watches_is_shown_whole_to_who_turns_to_it(deployment):
    """Nothing changes in it, so the shared reader publishes nothing: the socket is told anyway."""
    client, token = deployment.client, deployment.confined_session
    with client.websocket_connect(f"/api/stream?token={token}&project={CONFINED_PROJECT}") as one:
        _until(one, lambda f: f["kind"] == "update")
        deadline = time.monotonic() + 8
        while not app_module._broadcast._seen.get(CONFINED_PROJECT):
            assert time.monotonic() < deadline
            time.sleep(0.02)
        with client.websocket_connect(f"/api/stream?token={token}") as other:
            _until(other, lambda f: f["kind"] == "update")
            other.send_json({"project": CONFINED_PROJECT})
            told = _until(other, lambda f: f["kind"] == "update"
                          and f.get("project") == CONFINED_PROJECT)[-1]
    assert [row["name"] for row in told["projects"]] == [CONFINED_PROJECT] and "chat" in told


def test_a_narrowed_confinement_closes_a_floor_socket_on_the_removed_project(deployment):
    client = deployment.client
    with client.websocket_connect(f"/api/stream?token={deployment.confined_session}&project="
                                  f"{CONFINED_PROJECT}") as ws:
        assert _next(ws)["confined_to"] == [CONFINED_PROJECT]
        _until(ws, lambda f: f["kind"] == "update")
        _replace_groups(deployment.db, CONFINED, ("project:",))
        deployment.clock["now"] += deployment.interval + 1
        bye = _until(ws, lambda f: f["kind"] == "bye")[-1]
        assert bye["ended"]["why"] == "not_allowed", bye
        with pytest.raises(WebSocketDisconnect) as gone:
            _next(ws)
        assert gone.value.code == 1008

    with client.websocket_connect(f"/api/stream?token={deployment.confined_session}") as ws:
        assert _next(ws)["confined_to"] == []
        with pytest.raises(WebSocketDisconnect) as gone:
            with client.websocket_connect(f"/api/stream?token={deployment.confined_session}"
                                          f"&project={CONFINED_PROJECT}") as refused:
                refused.receive_json()
        assert gone.value.code == 1008


def test_an_unconfined_floor_socket_is_unchanged(deployment):
    client = deployment.client
    with client.websocket_connect(f"/api/stream?token={deployment.open_session}"
                                  f"&project={OTHER_PRODUCT}") as ws:
        hello = _next(ws)
        first = _until(ws, lambda f: f["kind"] == "update")[-1]
    assert hello == {"kind": "hello", "tick": app_module._STREAM_TICK}
    assert "confined_to" not in first and first["project"] == OTHER_PRODUCT
    assert {row["name"] for row in first["projects"]} == set(PROJECTS)


# ── the product owner's socket ──────────────────────────────────────────────────────────────────

def test_the_product_socket_handshake_is_admitted_and_marks_the_opening_frame(deployment):
    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        hello = _next(ws)
        assert hello == {"kind": "hello", "confined_to": [CONFINED_PROJECT]}

    with client.websocket_connect("/api/product/stream", headers=deployment.unconfined) as ws:
        assert _next(ws) == {"kind": "hello"}


def test_the_product_socket_refuses_outside_exactly_as_an_unknown_project(deployment):
    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        frames = _subscribe_product(ws, OTHER_PRODUCT)
        assert frames[-1] == {"kind": "refused", "why": _refusal_for(OTHER_PRODUCT)}, frames

    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        frames = _subscribe_product(ws, "ghost")
        assert frames[-1] == {"kind": "refused", "why": _refusal_for("ghost")}, frames

    with client.websocket_connect("/api/product/stream", headers=deployment.unconfined) as ws:
        frames = _subscribe_product(ws, OTHER_PRODUCT)
        assert any(f["kind"] == "subscribed" and f["project"] == OTHER_PRODUCT for f in frames)


def test_a_catch_up_that_cannot_be_read_leaves_no_subscription_holding_frames(
        deployment, monkeypatch):
    from beeverforge.api import product_chat

    read = product_chat._history
    failing = {"left": 1}

    def history(*args, **kwargs):
        if failing["left"]:
            failing["left"] -= 1
            raise RuntimeError("the store could not be read")
        return read(*args, **kwargs)

    monkeypatch.setattr(product_chat, "_history", history)
    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.unconfined) as ws:
        refused = _subscribe_product(ws, CONFINED_PROJECT)[-1]
        assert refused["kind"] == "refused" and "try again" in refused["why"]
        assert not any(h._subs for h in product_chat._hubs.values()), \
            "nothing is left subscribed, holding what comes"
        ws.send_json({"kind": "say", "id": "m1", "text": "hello"})
        ack = _until(ws, lambda f: f["kind"] == "ack")[-1]
        assert ack["ok"] is False, "a page that is not subscribed is told so, not acknowledged"
        ws.send_json({"kind": "subscribe", "project": CONFINED_PROJECT})
        assert _until(ws, lambda f: f["kind"] in ("history", "refused"))[-1]["kind"] == "history"


def test_a_subscription_that_fails_before_its_first_frame_is_sent_does_not_end_the_socket(
        deployment, monkeypatch):
    """The order a busy machine gives by chance, made certain: the reader fails whole before the
    sender takes the frame that said `subscribed`."""
    import asyncio
    from types import SimpleNamespace

    from beeverforge.api import product_chat

    read, failing = product_chat._history, {"left": 1}

    def history(*args, **kwargs):
        if failing["left"]:
            failing["left"] -= 1
            raise RuntimeError("the store could not be read")
        return read(*args, **kwargs)

    async def at_once(func, *args, **kwargs):
        return func(*args, **kwargs)

    monkeypatch.setattr(product_chat, "_history", history)
    monkeypatch.setattr(product_chat, "asyncio",
                        SimpleNamespace(**{**vars(asyncio), "to_thread": at_once}))
    with deployment.client.websocket_connect("/api/product/stream",
                                             headers=deployment.unconfined) as ws:
        assert _subscribe_product(ws, CONFINED_PROJECT)[-1]["kind"] == "refused"
        ws.send_json({"kind": "subscribe", "project": CONFINED_PROJECT})
        assert _until(ws, lambda f: f["kind"] in ("history", "refused"))[-1]["kind"] == "history"


def test_a_later_product_subscription_outside_is_refused_and_the_socket_stays_put(deployment):
    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        inside = _subscribe_product(ws, CONFINED_PROJECT)
        assert any(f["kind"] == "subscribed" and f["project"] == CONFINED_PROJECT
                   for f in inside)
        ws.send_json({"kind": "subscribe", "project": OTHER_PRODUCT})
        refused = _until(ws, lambda f: f["kind"] == "refused")[-1]
        assert refused == {"kind": "refused", "why": _refusal_for(OTHER_PRODUCT)}, refused
        ws.send_json({"kind": "earlier"})
        earlier = _until(ws, lambda f: f["kind"] == "earlier")[-1]
        assert earlier["kind"] == "earlier"


def test_a_product_frame_is_refused_when_the_registry_cannot_be_read(deployment, monkeypatch):
    from beeverforge.registry import ProjectRegistry

    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        assert _next(ws)["confined_to"] == [CONFINED_PROJECT]
        with monkeypatch.context() as m:
            def unreadable(self, name):
                raise OSError("registry file is unreadable")

            m.setattr(ProjectRegistry, "get", unreadable)
            ws.send_json({"kind": "subscribe", "project": CONFINED_PROJECT})
            refused = _until(ws, lambda f: f["kind"] == "refused")[-1]
        assert "registry could not be read" in refused["why"].lower(), refused
        assert "subscribed" not in refused["kind"] and "history" not in refused

        ws.send_json({"kind": "subscribe", "project": CONFINED_PROJECT})
        after = _until(ws, lambda f: f["kind"] in ("history", "refused"))
        assert any(f["kind"] == "subscribed" for f in after), after


def test_a_narrowed_confinement_closes_a_product_socket_on_the_removed_project(deployment):
    client = deployment.client
    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        _subscribe_product(ws, CONFINED_PROJECT)
        _replace_groups(deployment.db, CONFINED, ("project:",))
        deployment.clock["now"] += deployment.interval + 1
        bye = _until(ws, lambda f: f["kind"] == "bye")[-1]
        assert bye["ended"]["why"] == "not_allowed", bye
        with pytest.raises(WebSocketDisconnect) as gone:
            _next(ws)
        assert gone.value.code == 1008

    with client.websocket_connect("/api/product/stream", headers=deployment.confined) as ws:
        assert _next(ws) == {"kind": "hello", "confined_to": []}
        ws.send_json({"kind": "subscribe", "project": CONFINED_PROJECT})
        refused = _until(ws, lambda f: f["kind"] == "refused")[-1]
        assert refused == {"kind": "refused", "why": _refusal_for(CONFINED_PROJECT)}, refused


def test_the_route_table_classes_both_sockets_as_naming_a_project_in_a_frame():
    from beeverforge.api.app import _ROUTE_CLASSES

    assert _ROUTE_CLASSES[("WS", "/api/stream")] == app_module.ROUTE_NAMES_PROJECT_IN_FRAME
    assert (_ROUTE_CLASSES[("WS", "/api/product/stream")]
            == app_module.ROUTE_NAMES_PROJECT_IN_FRAME)

def test_a_narrowed_confinement_removes_a_project_from_an_open_floors_updates(deployment):
    client = deployment.client
    with client.websocket_connect(f"/api/stream?token={deployment.confined_session}") as ws:
        assert _next(ws)["confined_to"] == [CONFINED_PROJECT]
        first = _until(ws, lambda f: f["kind"] == "update")[-1]
        assert [row["name"] for row in first["projects"]] == [CONFINED_PROJECT]
        _replace_groups(deployment.db, CONFINED, ("project:",))
        deployment.clock["now"] += deployment.interval + 1
        after = _until(ws, lambda f: f["kind"] == "update" and f["projects"] == [])[-1]
        assert after["projects"] == []

