"""A credential can be confined to named projects: acts and reads stay within them, and nothing
outside them can be told from a project nobody registered.

THE PROBLEM. A credential was narrowed to an area (`floor` or `product`), never to projects, and
every grant from it held on every project of the deployment. Several teams or products can share
one deployment; a deployment can confine a credential to named projects with `project:<name>`
groups. A subject with no such group is unconfined, exactly as today.

WHAT THIS HOLDS, over the real HTTP app:
  · `_projects_of`, `Actor.projects` and `Actor.may_touch`, and the OIDC map's one-to-many rows;
  · `people_invite` taking `projects`, and `/api/v1/whoami` answering `projects`;
  · `perform` refusing a project outside the confinement, a project-less row and an installation
    row before any role decides, with the audit line and no roster in the sentence;
  · the gate reading the project from the route, classing every gated route, and refusing figures,
    streams and sockets fail-closed with one line that names no project;
  · the shell and unconfined subjects behaving as before, and an unreadable registry refusing a
    confined project path with 503.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.api import app as app_module
from beeverforge.identity import people
from beeverforge.identity import oidc
from beeverforge.identity.base import Subject
from beeverforge.identity.local import (
    PEOPLE_ENV,
    PRODUCT_PEOPLE_ENV,
    LocalIdentity,
)
from beeverforge.identity.people import PeopleStore

from tests.test_sso_is_a_row_the_core_ships import CLIENT, Issuer

GOOD = "correct horse battery staple"
PROJECTS = ("alpha", "beta", "gamma")


class Rows:
    """The people store's sink in memory, as its fold reads it back."""

    def __init__(self) -> None:
        self.rows: list[dict] = []

    def read(self) -> list[dict]:
        return list(self.rows)

    def write(self, event: str, extra: dict, *, expires_at: int | None = None,
              kind: str = people.KIND) -> bool:
        self.rows.append({"kind": kind, "role": event, "expires_at": expires_at,
                          "extra": {"event": event, **extra}})
        return True


def _write_registry(path: Path, names: tuple[str, ...], tmp_path: Path) -> None:
    path.write_text(yaml.safe_dump({"projects": {
        name: {
            "name": name, "repo_path": str(tmp_path), "enabled": True,
            "tracker": {"kind": "local", "repo": name},
            "forge": {"kind": "local", "repo": name},
            "ci": {"kind": "none", "repo": name},
            "product": {"docs_repo": f"{name}/docs"},
        }
        for name in names
    }}))


@pytest.fixture(autouse=True)
def _fresh_oidc_cache():
    oidc.reset_cache()
    yield
    oidc.reset_cache()


@pytest.fixture
def deployment(tmp_path, monkeypatch):
    """A real registry of three projects and a real people store with two invitations: one
    confined to `alpha`, one unconfined. The app runs over HTTP."""
    registry = tmp_path / "registry.yaml"
    _write_registry(registry, PROJECTS, tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    for name in (
        "BEEVERFORGE_IDENTITY", "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
        "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_BOARD_TOKEN",
        "BEEVERFORGE_BOARD_TOKENS", "BEEVERFORGE_PREVIEW_DOMAIN",
        "BEEVERFORGE_PROD_APPROVERS", "BEEVERFORGE_APPROVERS",
    ):
        monkeypatch.delenv(name, raising=False)
    rows = Rows()
    monkeypatch.setattr(people, "_read_rows", rows.read)
    monkeypatch.setattr(people, "_write_row", rows.write)
    monkeypatch.setattr(people, "sink_is_durable", lambda: "")
    monkeypatch.setattr(app_module, "_box_health",
                        lambda project: {"state": "proven", "gate": "", "detail": ""})

    def make(ident: str, projects: tuple[str, ...] = ()) -> str:
        groups = tuple(f"project:{name}" for name in projects)
        store = PeopleStore()
        token, _ = store.invite(ident, display=ident.title(), groups=groups, by="root")
        person = store.register(token=token, display=ident.title(), password=GOOD)
        assert not isinstance(person, str), person
        session = store.login(ident, GOOD)
        assert session, "the person could not sign in"
        return session

    confined = make("confined@acme.example", ("alpha",))
    unconfined = make("open@acme.example")
    from beeverforge.api.app import app

    client = TestClient(app)
    return SimpleNamespace(client=client, confined=confined, unconfined=unconfined,
                           make=make, registry=registry, tmp_path=tmp_path)


def _headers(token: str) -> dict[str, str]:
    return {"authorization": f"Bearer {token}"}


@pytest.fixture
def oidc_panel(tmp_path, monkeypatch):
    """The panel as an SSO deployment over a real registry, the issuer replaced by signed claims."""
    from beeverforge.api.app import app

    registry = tmp_path / "registry.yaml"
    _write_registry(registry, PROJECTS, tmp_path)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(registry))
    for name in (
        "BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS", "BEEVERFORGE_PRODUCT_TOKEN",
        "BEEVERFORGE_PRODUCT_TOKENS", "BEEVERFORGE_BOARD_TOKEN", "BEEVERFORGE_BOARD_TOKENS",
        "BEEVERFORGE_PREVIEW_DOMAIN",
    ):
        monkeypatch.delenv(name, raising=False)
    issuer = Issuer()
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "oidc")
    monkeypatch.setenv(oidc.ISSUER_ENV, issuer.issuer)
    monkeypatch.setenv(oidc.CLIENT_ID_ENV, CLIENT)
    for name in (oidc.CLIENT_SECRET_ENV, oidc.REDIRECT_ENV, oidc.GROUPS_ENV):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(oidc, "_http_json", issuer.fetch)
    monkeypatch.setattr(oidc, "_http_post_form", issuer.post)
    return SimpleNamespace(client=TestClient(app), issuer=issuer, monkeypatch=monkeypatch)


# ── the groups, `_projects_of`, and the actor ───────────────────────────────────────────────────

def test_projects_of_reads_the_project_groups_a_subject_asserts():
    assert app_module._projects_of(Subject(id="ana", groups=())) is None
    assert app_module._projects_of(Subject(id="ana", groups=("finance", "everyone"))) is None
    assert app_module._projects_of(
        Subject(id="ana", groups=("project:alpha", "project:beta", "product"))
    ) == frozenset({"alpha", "beta"})


def test_an_actor_may_touch_only_the_projects_it_is_confined_to():
    assert Actor(id="ana").may_touch("alpha") is True
    assert Actor(id="ana", projects=frozenset({"alpha"})).may_touch("alpha") is True
    assert Actor(id="ana", projects=frozenset({"alpha"})).may_touch("beta") is False
    assert Actor(id="ana", projects=frozenset()).may_touch("alpha") is False


def test_the_oidc_map_reads_an_existing_one_to_one_map_as_before_and_a_one_to_many_row_now():
    one_to_one = oidc._group_map("BF-BA=product, BF-Ops=floor")
    assert one_to_one == {"BF-BA": ("product",), "BF-Ops": ("floor",)}

    one_to_many = oidc._group_map("eng=operator, eng=project:alpha, eng=project:beta")
    assert one_to_many["eng"] == ("operator", "project:alpha", "project:beta")


def test_an_oidc_identity_from_signed_claims_is_confined_by_its_mapped_groups(oidc_panel):
    oidc_panel.monkeypatch.setenv(oidc.GROUPS_ENV, "eng=operator,eng=project:alpha,eng=project:beta")
    token = oidc_panel.issuer.token(groups=["eng"])

    answer = oidc_panel.client.get("/api/v1/whoami", headers=_headers(token))

    assert answer.status_code == 200, answer.text
    assert answer.json()["projects"] == ["alpha", "beta"]
    assert answer.json()["roles"] == ["operator"]


def test_a_provider_group_that_names_itself_a_project_is_dropped_and_logged(
        oidc_panel, caplog):
    token = oidc_panel.issuer.token(groups=["project:alpha"])

    with caplog.at_level("WARNING", logger="beeverforge.identity"):
        answer = oidc_panel.client.get("/api/v1/whoami", headers=_headers(token))

    assert answer.status_code == 200, answer.text
    assert answer.json()["projects"] is None, "a provider group confined its holder by itself"
    assert "project:alpha" in caplog.text and "dropped" in caplog.text


def test_the_oidc_map_keeps_reading_a_one_to_one_map_as_before(oidc_panel):
    oidc_panel.monkeypatch.setenv(oidc.GROUPS_ENV, "BF-BA=product,BF-Ops=floor")
    ba = oidc_panel.issuer.token(groups=["BF-BA"], email="bia@acme.example")
    ops = oidc_panel.issuer.token(groups=["BF-Ops"], email="leo@acme.example")

    assert oidc_panel.client.get(
        "/api/v1/whoami", headers=_headers(ba)).json()["roles"] == ["requester"]
    assert oidc_panel.client.get(
        "/api/v1/whoami", headers=_headers(ops)).json()["roles"] == ["operator"]


def test_local_token_rows_are_unchanged_and_name_no_project():
    who = LocalIdentity(env={PEOPLE_ENV: "tok:ana:Ana", PRODUCT_PEOPLE_ENV: "ptok:bia:Bia"}
                        ).identify(credential="tok")

    assert who is not None and app_module._projects_of(who) is None


# ── people_invite and whoami ────────────────────────────────────────────────────────────────────

def test_people_invite_takes_projects_and_confines_the_invitee(deployment):
    answer = deployment.client.post(
        "/api/act/people_invite", headers=_headers(deployment.unconfined),
        json={"params": {"person": "new@acme.example", "projects": "alpha, beta"}})

    assert answer.status_code == 200, answer.text
    link = answer.json()["data"]["link"]
    token = link.split("invite=")[1]
    invitation = PeopleStore().invitation_for(token)
    assert invitation.groups == ("project:alpha", "project:beta")

    person = PeopleStore().register(token=token, display="New", password=GOOD)
    assert not isinstance(person, str), person
    session = PeopleStore().login("new@acme.example", GOOD)
    who = LocalIdentity(env={}, store=PeopleStore()).identify(credential=session)
    assert app_module._projects_of(who) == frozenset({"alpha", "beta"})
    assert who.roles == ("admin",), "a project group does not take away the invitation's role"


def test_people_invite_without_projects_stays_unconfined(deployment):
    answer = deployment.client.post(
        "/api/act/people_invite", headers=_headers(deployment.unconfined),
        json={"params": {"person": "plain@acme.example"}})

    assert answer.status_code == 200, answer.text
    token = answer.json()["data"]["link"].split("invite=")[1]
    invitation = PeopleStore().invitation_for(token)
    assert invitation.groups == ()
    assert PeopleStore().register(token=token, display="Plain", password=GOOD)
    session = PeopleStore().login("plain@acme.example", GOOD)
    who = LocalIdentity(env={}, store=PeopleStore()).identify(credential=session)
    assert app_module._projects_of(who) is None


def test_whoami_answers_projects_the_projects_a_credential_is_confined_to(deployment):
    confined = deployment.client.get("/api/v1/whoami", headers=_headers(deployment.confined))
    open_ = deployment.client.get("/api/v1/whoami", headers=_headers(deployment.unconfined))

    assert confined.status_code == 200, confined.text
    assert confined.json()["projects"] == ["alpha"]
    assert open_.status_code == 200, open_.text
    assert open_.json()["projects"] is None


# ── perform ─────────────────────────────────────────────────────────────────────────────────────

def test_an_act_inside_the_confinement_runs_and_outside_is_refused_as_unregistered(
        deployment, caplog):
    client = deployment.client
    inside = client.post("/api/act/pickup_priority", headers=_headers(deployment.confined),
                         json={"params": {"project": "alpha"}})
    assert inside.status_code == 200, inside.text

    with caplog.at_level("INFO", logger="beeverforge.actions"):
        outside = client.post("/api/act/pickup_priority", headers=_headers(deployment.confined),
                              json={"params": {"project": "beta"}})

    assert outside.status_code == 404, outside.text
    body = outside.json()
    assert body["ok"] is False and body["code"] == "not_found"
    assert body["data"]["reason"] == "no_such_project"
    assert body["message"] == app_module._no_such_project("beta").detail

    lines = [r.getMessage() for r in caplog.records if r.name == "beeverforge.actions"]
    assert any("action=pickup_priority by=" in line and "ok=False code=not_found" in line
               for line in lines), lines
    assert all("beta" not in line for line in lines), "the audit line named the project"


def test_a_project_less_row_and_an_installation_row_are_refused_to_a_confined_caller(deployment):
    client = deployment.client
    for row, params in (("env_read", {"target": "x"}),
                        ("people_invite", {"person": "new@acme.example"})):
        answer = client.post(f"/api/act/{row}", headers=_headers(deployment.confined),
                             json={"params": params})

        assert answer.status_code == 404, (row, answer.text)
        body = answer.json()
        assert body["ok"] is False and body["code"] == "not_found", (row, body)
        assert body["data"]["reason"] == "no_such_project", (row, body)


def test_the_rows_that_name_no_project_are_the_ones_the_catalogue_holds():
    projectless = {name for name, spec in actions.CATALOG.items()
                   if "project" not in spec.parameters}
    assert projectless == {
        "env_context", "env_read", "preview_proposal", "people_invite", "people_name",
        "people_revoke", "poller_pause", "poller_resume",
    }


# ── the gate reads the project from the route ───────────────────────────────────────────────────

def test_a_path_project_outside_the_confinement_is_the_unregistered_404(deployment):
    client = deployment.client
    outside = client.get("/api/v1/product/beta/attachments", headers=_headers(deployment.confined))
    unknown = client.get("/api/v1/product/ghost/attachments", headers=_headers(deployment.confined))

    assert outside.status_code == 404 and unknown.status_code == 404
    assert outside.json() == {"detail": "no project named 'beta' in this deployment"}
    assert unknown.json() == {"detail": "no project named 'ghost' in this deployment"}
    assert client.get(
        "/api/v1/product/beta/attachments", headers=_headers(deployment.unconfined)
    ).status_code == 200


def test_a_query_project_outside_the_confinement_is_refused_as_unregistered(deployment):
    client = deployment.client
    for name in ("beta", "ghost"):
        answer = client.get(f"/api/v1/metrics?project={name}", headers=_headers(deployment.confined))

        assert answer.status_code == 404, (name, answer.text)
        assert answer.json() == {"detail": f"no project named {name!r} in this deployment"}

    inside = client.get("/api/v1/metrics?project=alpha", headers=_headers(deployment.confined))
    assert inside.status_code == 200, inside.text


@pytest.mark.parametrize(("outside", "unknown"), [
    ("/p/beta", "/p/ghost"),
    ("/product/beta", "/product/ghost"),
    ("/logs/beta", "/logs/ghost"),
])
def test_the_shell_serves_the_same_page_for_outside_and_unregistered_projects(
        deployment, outside, unknown):
    client = deployment.client
    a = client.get(outside, headers=_headers(deployment.confined))
    b = client.get(unknown, headers=_headers(deployment.confined))

    assert a.status_code == b.status_code == 200
    assert a.text == b.text
    assert client.get("/", headers=_headers(deployment.confined)).status_code == 200


def test_a_figure_a_stream_and_a_socket_answer_confined_and_log_without_the_project(
        deployment, caplog):
    client = deployment.client
    with caplog.at_level("WARNING", logger="beeverforge.api"):
        figure = client.get("/api/v1/budget", headers=_headers(deployment.confined))
        stream = client.get("/api/temporal/stream", headers=_headers(deployment.confined))
        with pytest.raises(WebSocketDisconnect) as gone:
            with client.websocket_connect(f"/api/stream?token={deployment.confined}") as ws:
                ws.receive_json()

    for answer in (figure, stream):
        assert answer.status_code == 403, answer.text
        assert "confined" in answer.json()["detail"].lower(), answer.json()
    assert gone.value.code == 1008 and gone.value.reason == "not_allowed"

    lines = [r.getMessage() for r in caplog.records if r.name == "beeverforge.api"]
    assert any("confined route=/api/v1/budget by=" in line and "status=403" in line
               for line in lines), lines
    assert any("confined route=/api/temporal/stream by=" in line and "status=403" in line
               for line in lines), lines
    assert any("confined route=/api/stream by=" in line and "status=403" in line
               for line in lines), lines
    assert deployment.confined not in caplog.text
    assert "beta" not in caplog.text


def test_an_unconfined_credential_is_answered_as_today(deployment):
    client = deployment.client
    headers = _headers(deployment.unconfined)

    assert client.get("/api/v1/whoami", headers=headers).json()["projects"] is None
    assert client.get("/api/v1/product/beta/attachments", headers=headers).status_code == 200
    assert client.get("/api/v1/budget", headers=headers).status_code == 200


def test_a_preview_host_outside_the_confinement_answers_as_an_unknown_preview(
        deployment, monkeypatch):
    from beeverforge import preview
    from beeverforge.api.app import app

    monkeypatch.setenv("BEEVERFORGE_PREVIEW_DOMAIN", "previews.example")
    record = SimpleNamespace(project="beta", expires_at=9_999_999_999, services={"web": 8000})

    def serving(host, projects):
        return (record, 8000) if host.slug == "beta" else None

    monkeypatch.setattr(preview, "serving", serving)
    outside = TestClient(app, base_url="http://web--beta--12.previews.example").get(
        "/", headers=_headers(deployment.confined))
    unknown = TestClient(app, base_url="http://web--ghost--12.previews.example").get("/")

    assert outside.status_code == unknown.status_code == 404
    assert outside.text == unknown.text
    assert "This preview is not running" in outside.text


# ── failure, retry and cleanup ──────────────────────────────────────────────────────────────────

def test_a_confinement_to_an_unregistered_project_reaches_nothing_until_it_is_registered(
        deployment):
    client = deployment.client
    session = deployment.make("delta@acme.example", ("delta",))
    headers = _headers(session)

    assert client.get("/api/v1/product/alpha/attachments", headers=headers).status_code == 404
    before = client.get("/api/v1/product/delta/attachments", headers=headers)
    assert before.status_code == 404
    assert before.json() == {"detail": "no project named 'delta' in this deployment"}

    _write_registry(deployment.registry, (*PROJECTS, "delta"), deployment.tmp_path)
    after = client.get("/api/v1/product/delta/attachments", headers=headers)
    assert after.status_code == 200, after.text


def test_a_registry_that_cannot_be_read_refuses_a_confined_project_path_with_503(
        deployment, monkeypatch):
    from beeverforge.registry import ProjectRegistry

    def unreadable(self):
        raise OSError("registry file is unreadable")

    monkeypatch.setattr(ProjectRegistry, "list", unreadable)
    answer = deployment.client.get(
        "/api/v1/product/alpha/attachments", headers=_headers(deployment.confined))

    assert answer.status_code == 503, answer.text
    detail = answer.json()["detail"]
    assert isinstance(detail, str) and detail.strip() and "registry" in detail.lower()


# ── the route table and the guard over it ───────────────────────────────────────────────────────

HAND_CLASSED = {"/api/act/{name}"}


def test_the_route_table_classes_every_gated_route_and_the_ones_with_other_params_by_hand():
    from beeverforge.api.app import _ROUTE_CLASSES, app

    classes = {
        app_module.ROUTE_NAMES_PROJECT, app_module.ROUTE_FILTERED_LIST,
        app_module.ROUTE_WHOLE_DEPLOYMENT_FIGURE, app_module.ROUTE_STREAM_OR_SOCKET,
        app_module.ROUTE_NO_PROJECT_DATA,
    }
    seen: set[tuple[str, str]] = set()
    for route in app.routes:
        path = getattr(route, "path", "")
        if not path.startswith("/api/"):
            continue
        if isinstance(route, APIWebSocketRoute):
            methods = ["WS"]
        elif isinstance(route, APIRoute):
            methods = sorted(route.methods or [])
        else:
            continue
        for method in methods:
            key = (method, path)
            seen.add(key)
            assert key in _ROUTE_CLASSES, f"the route table does not class {key}"
            assert _ROUTE_CLASSES[key] in classes, (key, _ROUTE_CLASSES[key])

    for _method, path in seen:
        params = set(re.findall(r"\{([^}:]+)(?::[^}]*)?\}", path))
        if not params or "project" in params:
            continue
        if path.startswith("/api/projects/") and params <= {"name"}:
            continue
        assert path in HAND_CLASSED, f"{path} has a path parameter not classed by hand"


def test_the_eight_list_routes_are_classed_filtered_list():
    from beeverforge.api.app import _ROUTE_CLASSES

    for path in ("/api/v1/projects", "/api/projects", "/api/v1/product/projects",
                 "/api/product/projects", "/api/v1/jobs", "/api/jobs", "/api/v1/attention",
                 "/api/attention", "/api/v1/inbox", "/api/inbox", "/api/v1/decisions",
                 "/api/decisions", "/api/v1/coordinator/messages", "/api/coordinator/messages",
                 "/api/v1/temporal/jobs", "/api/temporal/jobs"):
        assert _ROUTE_CLASSES[("GET", path)] == app_module.ROUTE_FILTERED_LIST, path
