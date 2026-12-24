"""#1172 — a front end asks what its caller may do on a project, from the policy's one decision."""

from __future__ import annotations

import asyncio
import dataclasses
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.identity import oidc
from beeverforge.login_names import CLOSING_ENVS
from beeverforge.registry import ProjectRegistry
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider

#: The seven the issue names, plus `people_name`, a later row that also names no project: the
#: read computes the list from the catalogue and this pins it so a new such row shows in review.
DEPLOYMENT_ROWS = {"env_context", "env_read", "preview_proposal", "people_invite", "people_revoke",
                   "poller_pause", "poller_resume", "people_name", "product_handoff_discover",
                   "product_handoff_check"}


@pytest.fixture(autouse=True)
def _fresh_oidc():
    oidc.reset_cache()
    yield
    oidc.reset_cache()


def _env(monkeypatch, tmp_path):
    monkeypatch.delenv("BEEVERFORGE_IDENTITY", raising=False)
    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))


def _project(tmp_path, name="demo", *, product=True, release_by_requester=False,
             roles=None, admins=(), product_admins=()):
    return Project(
        name=name, repo_path=str(tmp_path / name), language="en",
        tracker=ProviderRef(kind="local", repo=name, options={}),
        roles=dict(roles or {}), admins=list(admins),
        release_by_requester=release_by_requester,
        product=ProductConfig(docs_repo=f"{name}/docs", admins=list(product_admins))
        if product else None)


@pytest.fixture
def bench(monkeypatch, tmp_path):
    _env(monkeypatch, tmp_path)
    registry = ProjectRegistry()
    registry.add(_project(tmp_path, "demo", roles={
        "operator": ["op@acme.test"], "requester": ["req@acme.test"],
        "viewer": ["view@acme.test"], "product-owner": ["po@acme.test"],
        "approver": ["ap@acme.test"], "admin": ["adm@acme.test"]},
        admins=["alias-op@acme.test"], product_admins=["alias-po@acme.test"]))
    registry.add(_project(tmp_path, "hidden", product=False))
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "shared-panel")
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "panel-row:panel@acme.test:Panel")
    monkeypatch.setenv("BEEVERFORGE_BOARD_TOKEN", "shared-board")
    monkeypatch.setenv("BEEVERFORGE_BOARD_TOKENS", "board-row:board@acme.test:Board")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKEN", "shared-product")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "product-row:req@acme.test:Req")
    monkeypatch.setenv("BEEVERFORGE_PROD_APPROVERS", "ap@acme.test")
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", json.dumps({"approver-store@acme.test": "x"}))
    issuer = Issuer()
    groups = ("base=viewer,product=product,floor=floor,approver=approver,"
              "admin=admin,product-owner=product-owner,operator=operator")
    identity = provider(issuer, **{oidc.GROUPS_ENV: groups})
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)
    from beeverforge.api.app import app

    return TestClient(app), issuer


def _headers(credential: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {credential}"} if credential else {}


def _oidc(issuer, email: str, groups=("base",)) -> str:
    return issuer.token(email=email, sub=email, email_verified=True, groups=list(groups))


LOCAL_TOKENS = {
    "BEEVERFORGE_PANEL_TOKENS": "panel-row:panel@acme.test:Panel",
    "BEEVERFORGE_PANEL_TOKEN": "shared-panel",
    "BEEVERFORGE_BOARD_TOKENS": "board-row:board@acme.test:Board",
    "BEEVERFORGE_BOARD_TOKEN": "shared-board",
    "BEEVERFORGE_PRODUCT_TOKENS": "product-row:req@acme.test:Req",
    "BEEVERFORGE_PRODUCT_TOKEN": "shared-product",
}


def _oidc_identity(issuer):
    return provider(issuer, **{oidc.GROUPS_ENV: (
        "base=viewer,product=product,floor=floor,approver=approver,"
        "admin=admin,product-owner=product-owner,operator=operator")})


def _credential_cases(bench):
    _client, issuer = bench
    from beeverforge.identity.local import LocalIdentity

    local = LocalIdentity(env=dict(LOCAL_TOKENS))
    identity = _oidc_identity(issuer)
    cases = [("shared panel", _headers("shared-panel"), local),
             ("panel row", _headers("panel-row"), local),
             ("shared board", _headers("shared-board"), local),
             ("board row", _headers("board-row"), local),
             ("shared product", _headers("shared-product"), local),
             ("product row", _headers("product-row"), local),
             ("oidc product group",
              _headers(_oidc(issuer, "by-product@acme.test", ("product",))), identity),
             ("oidc floor group",
              _headers(_oidc(issuer, "by-floor@acme.test", ("floor",))), identity),
             ("oidc role approver",
              _headers(_oidc(issuer, "by-role@acme.test", ("approver",))), identity),
             ("oidc uncovered",
              _headers(_oidc(issuer, "by-default@acme.test", ("everyone",))), identity),
             ("project operator grant", _headers(_oidc(issuer, "op@acme.test")), identity),
             ("project requester grant", _headers(_oidc(issuer, "req@acme.test")), identity),
             ("project product-owner grant",
              _headers(_oidc(issuer, "po@acme.test")), identity),
             ("project viewer grant", _headers(_oidc(issuer, "view@acme.test")), identity),
             ("project approver grant", _headers(_oidc(issuer, "ap@acme.test")), identity),
             ("project admins alias",
              _headers(_oidc(issuer, "alias-op@acme.test")), identity),
             ("product admins alias",
              _headers(_oidc(issuer, "alias-po@acme.test")), identity),
             ("prod approvers env", _headers(_oidc(issuer, "ap@acme.test")), identity),
             ("approver store",
              _headers(_oidc(issuer, "approver-store@acme.test")), identity),
             ("admin group", _headers(_oidc(issuer, "adm@acme.test", ("admin",))), identity)]
    return cases


def _use(monkeypatch, identity):
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)


def test_the_read_answers_every_row_and_states_the_roles_and_why(bench):
    client, issuer = bench
    said = client.get("/api/v1/may?project=demo", headers=_headers(_oidc(issuer, "req@acme.test")))
    assert said.status_code == 200, said.text
    body = said.json()
    assert body["project"] == "demo" and body["card"] is None
    assert body["roles"] == ["requester", "viewer"]
    assert set(body["actions"]) == set(actions.names())
    for name, row in body["actions"].items():
        assert isinstance(row["allowed"], bool), name
        if not row["allowed"]:
            assert row["reason"] in actions.reasons(name), (name, row["reason"])
            assert row["why"]
        spec = actions.CATALOG[name]
        if spec.role == "viewer":
            assert row.get("reads") is True, name
        if spec.per_card:
            assert row.get("per_card") is True, name


def test_the_sentence_never_names_another_project_or_the_roster(bench, monkeypatch):
    client, _issuer = bench
    other = "hidden"
    for _label, headers, identity in _credential_cases(bench):
        _use(monkeypatch, identity)
        said = client.get("/api/v1/may?project=demo", headers=headers)
        if said.status_code != 200:
            continue
        for name, row in said.json()["actions"].items():
            why = row.get("why") or ""
            assert other not in why and "It knows:" not in why, (name, why)


def test_a_viewer_holds_every_row_marked_reads_through_the_read_and_the_act(bench, monkeypatch):
    client, issuer = bench
    token = _oidc(issuer, "view@acme.test")
    headers = _headers(token)
    said = client.get("/api/v1/may?project=demo", headers=headers)
    assert said.status_code == 200
    rows = said.json()["actions"]
    read_rows = [n for n, row in rows.items() if row.get("reads")]
    assert read_rows and {actions.CATALOG[n].role for n in read_rows} == {"viewer"}
    for name in read_rows:
        assert rows[name]["allowed"] is True, name
    async def ok(**_kw):
        return actions.done("read")
    monkeypatch.setattr(catalog, "CATALOG", {
        n: dataclasses.replace(s, run=ok if n in read_rows else s.run)
        for n, s in catalog.CATALOG.items()})
    for name in read_rows:
        out = asyncio.run(actions.perform(name, by=actions.Actor(
            id="view@acme.test", display="View", via="panel", admin=False,
            roles=frozenset({"viewer"})), project="demo"))
        assert out.ok or out.code != actions.DENIED, (name, out.message)
    # …and over HTTP, the product area's reads by name
    named = {"product_board", "product_requirements", "product_sessions", "product_agenda",
             "product_triage", "product_pending"}
    assert named <= set(read_rows)
    for name in sorted(named):
        said = client.post(f"/api/act/{name}", headers=headers,
                           json={"params": {"project": "demo"}})
        assert said.status_code != 403, (name, said.text)


def test_without_a_project_only_the_deployment_rows_answer(bench):
    client, issuer = bench
    said = client.get("/api/v1/may", headers=_headers(_oidc(issuer, "adm@acme.test",
                                                            ("admin",))))
    assert said.status_code == 200, said.text
    body = said.json()
    assert body["project"] is None and body["card"] is None
    assert set(body["actions"]) == DEPLOYMENT_ROWS
    assert set(body["actions"]) == {
        n for n, s in actions.CATALOG.items() if "project" not in s.parameters}


def test_an_unknown_project_and_one_the_caller_may_not_see_are_byte_for_byte_the_same(
        bench, monkeypatch, tmp_path):
    client, issuer = bench
    headers = _headers(_oidc(issuer, "by-product@acme.test", ("product",)))
    unknown = client.get("/api/v1/may?project=later-hidden", headers=headers)
    # the same name becomes an existing project the caller may not see
    ProjectRegistry().add(_project(tmp_path, "later-hidden", product=False))
    hidden = client.get("/api/v1/may?project=later-hidden", headers=headers)
    assert unknown.status_code == hidden.status_code == 404
    assert unknown.content == hidden.content
    assert unknown.json()["code"] == "no_such_project"
    # another route keeps its {"detail"} body alone
    plain = client.get("/api/v1/board/no-such-project",
                       headers=_headers(_oidc(issuer, "adm@acme.test", ("admin",))))
    assert plain.status_code == 404 and set(plain.json()) == {"detail"}
    plain = client.get("/api/projects/no-such-project",
                       headers=_headers(_oidc(issuer, "adm@acme.test", ("admin",))))
    assert plain.status_code == 404 and set(plain.json()) == {"detail"}


def test_version_lists_the_reads_and_the_old_reads_keep_their_shape(bench):
    client, issuer = bench
    headers = _headers(_oidc(issuer, "adm@acme.test", ("admin",)))
    version = client.get("/api/v1/version", headers=headers)
    assert version.status_code == 200 and "may" in version.json()["reads"]
    assert "may_card" in version.json()["reads"]
    whoami = client.get("/api/v1/whoami", headers=headers)
    assert set(whoami.json()) >= {"id", "display", "known", "scopes", "roles"}
    listed = client.get("/api/v1/actions", headers=headers)
    assert listed.status_code == 200 and isinstance(listed.json(), list)


def test_an_unreadable_grant_source_refuses_the_whole_read_with_503_unavailable(
        bench, monkeypatch):
    client, issuer = bench
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", "{not json")
    said = client.get("/api/v1/may?project=demo",
                      headers=_headers(_oidc(issuer, "adm@acme.test", ("admin",))))
    assert said.status_code == 503, said.text
    assert said.json().get("code") == "unavailable"
    assert "unavailable" in said.json()["detail"] or "could not" in said.json()["detail"]


def test_the_read_reaches_no_tracker_engine_or_model(bench, monkeypatch):
    def touched(*_a, **_k):
        raise AssertionError("a read that names no card reached the tracker or engine")

    client, issuer = bench
    monkeypatch.setattr("beeverforge.adapters.tracker.registry.build_tracker", touched)
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect", touched)
    said = client.get("/api/v1/may?project=demo",
                      headers=_headers(_oidc(issuer, "req@acme.test")))
    assert said.status_code == 200, said.text


def test_the_openapi_description_declares_the_read_its_refusal_and_the_reads():
    described = json.loads(
        (Path(__file__).resolve().parents[1] / "docs/reference/openapi.json").read_text())
    answers = described["paths"]["/api/v1/may"]["get"]["responses"]
    said = {status: answers[status]["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
            for status in ("200", "404", "503")}
    assert said == {"200": "MayRead", "404": "NoSuchProjectRead", "503": "NoSuchProjectRead"}
    schemas = described["components"]["schemas"]
    assert "code" in schemas["NoSuchProjectRead"]["properties"]
    assert "reads" in schemas["VersionRead"]["properties"]


def _params_for(spec) -> dict:
    out = {"project": "demo"} if "project" in spec.parameters else {}
    for name in spec.required:
        if name == "project":
            out[name] = "demo"
        elif name == "version":
            out[name] = "1.0.0"
        elif name in ("issue", "number", "card"):
            out[name] = "1"
        elif name == "yes":
            out[name] = True
        else:
            out[name] = "x"
    return out


@pytest.mark.parametrize("release", [False, True])
def test_one_function_the_read_and_perform_agree_for_every_row_and_credential(
        bench, monkeypatch, release):
    client, _issuer = bench
    ProjectRegistry().set_axes("demo", lambda p: {"release_by_requester": release})
    # spy every row's runner so what is watched is the admission, not a write
    async def spy(**_kw):
        return actions.done("ran")
    original = dict(catalog.CATALOG)
    monkeypatch.setattr(catalog, "CATALOG", {
        n: dataclasses.replace(s, run=spy) for n, s in original.items()})
    for label, headers, identity in _credential_cases(bench):
        _use(monkeypatch, identity)
        read = client.get("/api/v1/may?project=demo", headers=headers)
        assert read.status_code == 200, (label, read.text)
        actions_read = read.json()["actions"]
        from starlette.requests import Request

        from beeverforge.api.app import _actor

        request = Request({
            "type": "http", "method": "GET", "path": "/api/v1/may", "scheme": "http",
            "server": ("testserver", 80), "query_string": b"",
            "headers": [(b"authorization", value.encode()) for key, value in headers.items()
                        if key.lower() == "authorization"]})
        by = _actor(request)
        for name, spec in original.items():
            outcome = asyncio.run(actions.perform(name, by=by, **_params_for(spec)))
            allowed = bool(actions_read[name]["allowed"])
            assert allowed == bool(outcome.ok), (label, name, allowed, outcome)
