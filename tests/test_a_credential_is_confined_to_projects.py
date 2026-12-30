"""A credential confined to named projects stays within them, and nothing outside is an oracle.

Exercised over the real HTTP app: the groups and actor, `people_invite`, whoami, `perform`, the
gate's path and query project, the fail-closed refusals and their log line, an unreadable registry,
the preview host, the shell, and the route-class guard.
"""

from __future__ import annotations

import re
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions.base import Actor
from beeverforge.api import app as app_module
from beeverforge.identity import oidc, people
from beeverforge.identity.base import Subject
from beeverforge.identity.local import (
    PEOPLE_ENV,
    PRODUCT_PEOPLE_ENV,
    LocalIdentity,
)
from beeverforge.identity.people import PeopleStore
from tests.test_a_person_is_invited_not_signed_up import GOOD, Rows
from tests.test_sso_is_a_row_the_core_ships import CLIENT, Issuer

PROJECTS = ("alpha", "beta", "gamma")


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

    oidc_panel.monkeypatch.setenv(oidc.GROUPS_ENV, "BF-BA=product,BF-Ops=floor")
    for group, role in (("BF-BA", "requester"), ("BF-Ops", "operator")):
        who = oidc_panel.issuer.token(groups=[group], email=f"{group}@acme.example")
        assert oidc_panel.client.get(
            "/api/v1/whoami", headers=_headers(who)).json()["roles"] == [role]
    who = LocalIdentity(env={PEOPLE_ENV: "tok:ana:Ana", PRODUCT_PEOPLE_ENV: "ptok:bia:Bia"}
                        ).identify(credential="tok")
    assert who is not None and app_module._projects_of(who) is None


def test_a_provider_group_that_names_itself_a_project_is_dropped_and_logged(
        oidc_panel, caplog):
    token = oidc_panel.issuer.token(groups=["project:alpha"])

    with caplog.at_level("WARNING", logger="beeverforge.identity"):
        answer = oidc_panel.client.get("/api/v1/whoami", headers=_headers(token))

    assert answer.status_code == 200 and answer.json()["projects"] is None, answer.text
    assert "project:alpha" in caplog.text and "dropped" in caplog.text


def test_a_provider_group_called_like_a_project_confines_as_the_map_says(oidc_panel):
    oidc_panel.monkeypatch.setenv(
        oidc.GROUPS_ENV, "project:alpha=operator,project:alpha=project:beta")
    who = oidc_panel.client.get("/api/v1/whoami", headers=_headers(
        oidc_panel.issuer.token(groups=["project:alpha"]))).json()

    assert (who["roles"], who["projects"]) == (["operator"], ["beta"])


def test_people_invite_takes_projects_and_confines_the_invitee(deployment):
    client = deployment.client
    answer = client.post(
        "/api/act/people_invite", headers=_headers(deployment.unconfined),
        json={"params": {"person": "new@acme.example", "projects": "alpha, beta"}})
    assert answer.status_code == 200, answer.text
    token = answer.json()["data"]["link"].split("invite=")[1]
    assert PeopleStore().invitation_for(token).groups == ("project:alpha", "project:beta")
    assert not isinstance(PeopleStore().register(token=token, display="New", password=GOOD), str)
    session = PeopleStore().login("new@acme.example", GOOD)
    who = LocalIdentity(env={}, store=PeopleStore()).identify(credential=session)
    assert app_module._projects_of(who) == frozenset({"alpha", "beta"})
    assert who.roles == ("admin",)

    plain = client.post(
        "/api/act/people_invite", headers=_headers(deployment.unconfined),
        json={"params": {"person": "plain@acme.example"}})
    assert plain.status_code == 200, plain.text
    token = plain.json()["data"]["link"].split("invite=")[1]
    assert PeopleStore().invitation_for(token).groups == ()
    assert PeopleStore().register(token=token, display="Plain", password=GOOD)
    session = PeopleStore().login("plain@acme.example", GOOD)
    who = LocalIdentity(env={}, store=PeopleStore()).identify(credential=session)
    assert app_module._projects_of(who) is None


def test_a_group_nobody_knows_gives_no_role_beside_a_confinement_or_alone(deployment):
    for ident, groups in (("odd@acme.example", ("somewhere",)),
                          ("both@acme.example", ("project:alpha", "somewhere"))):
        token, _ = PeopleStore().invite(ident, groups=groups, by="ana")
        assert not isinstance(PeopleStore().register(token=token, display="", password=GOOD),
                              str)
        session = PeopleStore().login(ident, GOOD)
        who = LocalIdentity(env={}, store=PeopleStore()).identify(credential=session)
        assert (who.groups, who.roles) == (groups, ())


def test_whoami_answers_projects_the_projects_a_credential_is_confined_to(deployment):
    client = deployment.client
    confined = client.get("/api/v1/whoami", headers=_headers(deployment.confined))
    open_ = client.get("/api/v1/whoami", headers=_headers(deployment.unconfined))
    assert confined.status_code == 200 and confined.json()["projects"] == ["alpha"]
    assert open_.status_code == 200 and open_.json()["projects"] is None
    assert client.get("/api/v1/product/beta/attachments",
                      headers=_headers(deployment.unconfined)).status_code == 200
    assert client.get("/api/v1/budget", headers=_headers(deployment.unconfined)).status_code == 200



def test_an_act_inside_the_confinement_runs_and_outside_is_refused_as_unregistered(
        deployment, caplog):
    client = deployment.client
    inside = client.post("/api/act/onboard_status", headers=_headers(deployment.confined),
                         json={"params": {"project": "alpha"}})
    assert inside.status_code == 200, inside.text

    with caplog.at_level("INFO", logger="beeverforge.actions"):
        outside = client.post("/api/act/onboard_status", headers=_headers(deployment.confined),
                              json={"params": {"project": "beta"}})

    assert outside.status_code == 404, outside.text
    body = outside.json()
    assert body["ok"] is False and body["code"] == "not_found", body
    assert body["data"]["reason"] == "no_such_project"
    assert body["message"] == app_module._no_such_project("beta").detail
    lines = [r.getMessage() for r in caplog.records if r.name == "beeverforge.actions"]
    assert any("action=onboard_status by=" in line and "ok=False code=not_found" in line
               for line in lines), lines
    assert all("beta" not in line for line in lines), lines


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
    projectless = {name for name, spec in actions.CATALOG.items()
                   if "project" not in spec.parameters}
    assert projectless == {
        "env_context", "env_read", "preview_proposal", "people_invite", "people_name",
        "people_revoke", "poller_pause", "poller_resume",
        "product_handoff_discover", "product_handoff_check",
    }



def test_a_path_project_outside_the_confinement_is_the_unregistered_404(deployment, caplog):
    client = deployment.client
    with caplog.at_level("WARNING", logger="beeverforge.api"):
        outside = client.get("/api/v1/product/beta/attachments",
                             headers=_headers(deployment.confined))
    unknown = client.get("/api/v1/product/ghost/attachments", headers=_headers(deployment.confined))

    assert outside.status_code == 404 and unknown.status_code == 404
    assert outside.json() == {"detail": "no project named 'beta' in this deployment"}
    assert unknown.json() == {"detail": "no project named 'ghost' in this deployment"}
    assert client.get(
        "/api/v1/product/beta/attachments", headers=_headers(deployment.unconfined)
    ).status_code == 200
    lines = [r.getMessage() for r in caplog.records if r.name == "beeverforge.api"]
    assert any("confined route=/api/v1/product/{project}/attachments by=" in line
               and "status=404" in line for line in lines), lines
    assert all("beta" not in line for line in lines), lines


def test_a_query_project_outside_the_confinement_is_refused_as_unregistered(deployment):
    client = deployment.client
    for name in ("beta", "ghost"):
        answer = client.get(f"/api/v1/metrics?project={name}", headers=_headers(deployment.confined))

        assert answer.status_code == 404, (name, answer.text)
        assert answer.json() == {"detail": f"no project named {name!r} in this deployment"}

    inside = client.get("/api/v1/metrics?project=alpha", headers=_headers(deployment.confined))
    assert inside.status_code == 200, inside.text


def test_a_whole_deployment_figure_answers_confined_and_logs_without_the_project(
        deployment, caplog):
    client = deployment.client
    with caplog.at_level("WARNING", logger="beeverforge.api"):
        figure = client.get("/api/v1/health", headers=_headers(deployment.confined))

    assert figure.status_code == 403, figure.text
    assert "confined" in figure.json()["detail"].lower(), figure.json()

    lines = [r.getMessage() for r in caplog.records if r.name == "beeverforge.api"]
    assert any("confined route=/api/v1/health by=" in line and "status=403" in line
               for line in lines), lines
    assert deployment.confined not in caplog.text and "beta" not in caplog.text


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



HAND_CLASSED = {"/api/act/{name}"}


def test_the_route_table_classes_every_gated_route_and_the_ones_with_other_params_by_hand():
    from beeverforge.api.app import _ROUTE_CLASSES, app

    classes = {
        app_module.ROUTE_NAMES_PROJECT, app_module.ROUTE_FILTERED_LIST,
        app_module.ROUTE_WHOLE_DEPLOYMENT_FIGURE, app_module.ROUTE_FILTERED_FIGURE,
        app_module.ROUTE_FILTERED_STREAM, app_module.ROUTE_NAMES_PROJECT_IN_FRAME,
        app_module.ROUTE_NO_PROJECT_DATA, app_module.ROUTE_STREAM_OR_SOCKET,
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
    for path in ("/api/projects", "/api/product/projects", "/api/jobs", "/api/attention",
                 "/api/inbox", "/api/decisions", "/api/coordinator/messages",
                 "/api/temporal/jobs"):
        for p in (path, app_module._v1(path)):
            assert _ROUTE_CLASSES[("GET", p)] == app_module.ROUTE_FILTERED_LIST, p
    for path in ("/api/floor", "/api/budget", "/api/metrics"):
        for p in (path, app_module._v1(path)):
            assert _ROUTE_CLASSES[("GET", p)] == app_module.ROUTE_FILTERED_FIGURE, p
    assert _ROUTE_CLASSES[("GET", "/api/temporal/stream")] == app_module.ROUTE_FILTERED_STREAM
    for path in ("/api/stream", "/api/product/stream"):
        assert _ROUTE_CLASSES[("WS", path)] == app_module.ROUTE_NAMES_PROJECT_IN_FRAME, path
    assert _ROUTE_CLASSES[("GET", "/api/v1/health")] == app_module.ROUTE_WHOLE_DEPLOYMENT_FIGURE


def test_may_refuses_every_row_without_a_project_and_answers_an_outside_one_as_unknown(
        deployment):
    client = deployment.client
    headers = _headers(deployment.confined)

    bare = client.get("/api/v1/may", headers=headers)
    assert bare.status_code == 200, bare.text
    rows = bare.json()["actions"]
    no_project = {name for name, spec in actions.CATALOG.items()
                  if "project" not in spec.parameters or spec.registers_project}
    assert set(rows) == no_project
    # a row that answers about no project's data (#263) is the role's to refuse, not confinement's
    assert {name: row["reason"] for name, row in rows.items() if row["reason"] != "no_such_project"
            } == {name: "not_role" for name, spec in actions.CATALOG.items()
                  if spec.no_project_data}
    assert not any(row["allowed"] for row in rows.values()), rows

    for card in ("", "&card=1"):
        outside = client.get(f"/api/v1/may?project=beta{card}", headers=headers)
        unknown = client.get(f"/api/v1/may?project=ghost{card}", headers=headers)
        unconfined = client.get(f"/api/v1/may?project=ghost{card}",
                                headers=_headers(deployment.unconfined))
        assert outside.status_code == unknown.status_code == unconfined.status_code == 404
        assert outside.content == unconfined.content.replace(b"ghost", b"beta")
        assert unknown.content == unconfined.content

    inside = client.get("/api/v1/may?project=alpha", headers=headers)
    assert inside.status_code == 200, inside.text


def test_a_confined_person_is_told_they_may_add_no_project_and_the_act_refuses_it(deployment):
    """Even one whose confinement names a project nobody has registered yet: adding it changes the
    installation, which is not theirs. The unconfined person is told yes, and it is registered."""
    client = deployment.client
    awaited = deployment.make("awaited@acme.example", ("new-line",))
    params = {"project": "new-line", "repo_path": "https://github.com/acme/new-line.git"}

    for session in (deployment.confined, awaited):
        said = client.get("/api/v1/may", headers=_headers(session)).json()["actions"]["project_add"]
        did = client.post("/api/act/project_add", headers=_headers(session),
                          json={"params": params})
        assert (said["allowed"], said["reason"]) == (False, "no_such_project"), said
        assert (did.status_code, did.json()["data"]["reason"]) == (404, "no_such_project"), did.text
        assert "new-line" not in yaml.safe_load(deployment.registry.read_text())["projects"]

    unconfined = _headers(deployment.unconfined)
    said = client.get("/api/v1/may", headers=unconfined).json()["actions"]["project_add"]
    did = client.post("/api/act/project_add", headers=unconfined, json={"params": params})
    assert said == {"allowed": True} and did.status_code == 200, (said, did.text)
    assert "new-line" in yaml.safe_load(deployment.registry.read_text())["projects"]


def test_the_card_reads_of_an_outside_project_are_the_unregistered_404(deployment):
    client = deployment.client
    for path in ("/api/v1/cards/{p}/1", "/api/v1/cards/{p}/1/comments",
                 "/api/v1/card/{p}/1/requester"):
        outside = client.get(path.format(p="beta"), headers=_headers(deployment.confined))
        assert outside.status_code == 404, (path, outside.text)
        assert outside.json() == {"detail": "no project named 'beta' in this deployment"}


def test_the_event_stream_is_closed_to_a_confined_caller(deployment):
    answer = deployment.client.get("/api/v1/events", headers=_headers(deployment.confined))

    assert answer.status_code == 403, answer.text
    assert answer.json()["code"] == "confined"


@pytest.mark.parametrize("query", (
    "project=beta&project=alpha", "project=alpha&project=beta",
))
def test_a_repeated_project_parameter_does_not_widen_a_confinement(deployment, query):
    answer = deployment.client.get(f"/api/v1/metrics?{query}",
                                   headers=_headers(deployment.confined))

    assert answer.status_code == 404, (query, answer.text)


def test_the_product_owners_board_allowance_does_not_pass_a_confinement(deployment):
    groups = ("product", "project:alpha")
    store = PeopleStore()
    token, _ = store.invite("po@acme.example", display="Po", groups=groups, by="root")
    assert not isinstance(store.register(token=token, display="Po", password=GOOD), str)
    headers = _headers(store.login("po@acme.example", GOOD))

    outside = deployment.client.get("/api/board/beta", headers=headers)

    assert outside.status_code == 404, outside.text
    assert outside.json() == {"detail": "no project named 'beta' in this deployment"}


def test_the_intake_of_a_confined_caller_names_only_its_projects_rounds():
    from beeverforge.runtime.temporal.schedule import WATCH_SCHEDULE_PREFIX

    intake = {"on": True, "note": "held while beta migrates",
              "watchers": {f"{WATCH_SCHEDULE_PREFIX}-{name}": {} for name in PROJECTS}}
    confined = Actor(id="ana", projects=frozenset({"alpha"}))

    got = app_module._confined_intake(intake, confined.projects)

    assert list(got["watchers"]) == [f"{WATCH_SCHEDULE_PREFIX}-alpha"] and got["note"] == ""
    assert app_module._confined_intake(intake, None) is intake


def _audit_rows(action: str):
    from beeverforge.observability import audit

    return [row.as_dict() for row in audit.records(action=action, limit=1000)]


def test_a_refused_act_and_a_refused_write_leave_an_audit_row_that_names_no_outside_project(
        deployment, monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    client = deployment.client
    headers = _headers(deployment.confined)
    for name in ("beta", "ghost"):
        client.post("/api/act/onboard_status", headers=headers,
                    json={"params": {"project": name}})
        client.post(f"/api/projects/{name}/scan", headers=headers)

    acts = _audit_rows("onboard_status")
    writes = _audit_rows("post /api/projects/{project}/scan")
    for rows in (acts, writes):
        assert len(rows) == 2, rows
        assert all(not row["ok"] and row["reason"] == "no_such_project" for row in rows), rows
        assert all(not row["project"] and not row["product"] for row in rows), rows
        assert "beta" not in str(rows) and "ghost" not in str(rows), rows


def test_the_audit_read_answers_a_confined_caller_their_projects_rows_only(
        deployment, monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    client = deployment.client
    for name in ("alpha", "beta"):
        client.post("/api/act/onboard_status", headers=_headers(deployment.unconfined),
                    json={"params": {"project": name}})

    answer = client.get("/api/v1/audit", headers=_headers(deployment.confined))

    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["confined_to"] == ["alpha"]
    assert {row["project"] for row in body["items"]} == {"alpha"}, body
    asked = client.get("/api/v1/audit?project=beta", headers=_headers(deployment.confined)).json()
    assert asked == {"items": [], "confined_to": ["alpha"]}
    newest = client.get("/api/v1/audit?limit=1", headers=_headers(deployment.confined)).json()
    assert [row["project"] for row in newest["items"]] == ["alpha"], \
        "the bound must be applied after the confinement"
    everyone = client.get("/api/v1/audit", headers=_headers(deployment.unconfined)).json()
    assert {"alpha", "beta"} <= {row["project"] for row in everyone}
