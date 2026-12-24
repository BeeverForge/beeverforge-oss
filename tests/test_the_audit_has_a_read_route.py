"""The audit has a read route (#203).

`GET /api/v1/audit` (and its unversioned alias) lists the durable audit records with the same
filters and the same bound as `beeverforge audit`, as the typed model the API contract describes.
A credential without the floor area is refused by name, and so is one that reaches the floor without
the `operator` role ADR-0057 D3 asks of this read.
"""

from __future__ import annotations

import json

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.actions import base, catalog
from beeverforge.identity import oidc
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider


@pytest.fixture
def audit_store(tmp_path, monkeypatch):
    from beeverforge.observability import audit

    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump({"projects": {"demo": {
        "name": "demo", "repo_path": str(tmp_path), "enabled": True,
        "tracker": {"kind": "local", "repo": "demo"},
        "forge": {"kind": "local", "repo": "demo"},
        "ci": {"kind": "none", "repo": "demo"},
        "product": {"docs_repo": "acme/docs"}}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "audit-read-deployment")
    for name in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                 "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS"):
        monkeypatch.delenv(name, raising=False)

    async def done(**_kw):
        return base.done("done")

    monkeypatch.setattr(catalog, "CATALOG", {
        "skip": __import__("dataclasses").replace(catalog.CATALOG["skip"], run=done,
                                                  needs_code=False)})
    return audit


def _seed(audit):
    import asyncio

    async def go():
        ana = actions.Actor(id="ana", display="Ana", via="panel", admin=True)
        bia = actions.Actor(id="bia", display="Bia", via="panel", admin=True)
        await actions.perform("skip", by=ana, project="demo", issue="1")
        await actions.perform("skip", by=ana, project="demo", issue="2")
        await actions.perform("skip", by=bia, project="other", issue="3")
        refused = await actions.perform("skip", by=bia, project="demo", issue="bad ref!")
        assert not refused.ok

    asyncio.run(go())
    recent = audit.records()
    old = audit.make_record(action="skip", by=actions.Actor(id="older", display="Older",
                                                             via="cli", admin=True),
                            params={"project": "demo"}, ok=True, code="",
                            ts="2020-01-01T00:00:00+00:00")
    assert audit.emit(old)
    return recent


def _gated(monkeypatch, *tokens):
    from beeverforge.api.app import app

    if "panel" in tokens:
        monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "the-operator")
    if "product" in tokens:
        monkeypatch.setenv("BEEVERFORGE_PRODUCT_TOKENS", "the-analyst:bia")
    return TestClient(app)


# ── the route lists what the CLI lists, with the same filters and bound ─────────────────────────

@pytest.mark.parametrize("path", ["/api/v1/audit", "/api/audit"])
def test_the_read_route_lists_audit_records_with_the_same_filters_and_bound(
        path, audit_store, monkeypatch):
    from beeverforge import cli
    from beeverforge.observability import audit

    records = _seed(audit)
    since = min(r.ts for r in records)
    until = max(r.ts for r in records)
    client = _gated(monkeypatch, "panel")
    headers = {"Authorization": "Bearer the-operator"}

    def route(**params):
        r = client.get(path, params=params, headers=headers)
        assert r.status_code == 200, r.text
        return r.json()

    def cli_(*argv):
        result = CliRunner().invoke(cli.app, ["audit", *argv, "--json"])
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    cases = [
        {},
        {"actor": "bia"},
        {"action": "skip"},
        {"project": "other"},
        {"outcome": "ok"},
        {"outcome": "bad_ref"},
        {"since": since},
        {"until": until},
        {"since": since, "until": until},
        {"limit": 1},
        {"limit": 2},
    ]
    for params in cases:
        flags = [x for name, value in params.items() for x in (f"--{name}", str(value))]
        assert route(**params) == cli_(*flags), params
    assert len(route()) == 5
    assert len(route(limit=1)) == 1
    assert route(project="other")[0]["project"] == "other"
    assert len(route(since=since)) == 4
    assert [r["actor_id"] for r in route(until="2021-01-01T00:00:00Z")] == ["older"]


def test_the_route_declares_its_bound_and_refuses_an_invalid_filter_by_sentence(
        audit_store, monkeypatch):
    from beeverforge.observability import audit

    _seed(audit)
    client = _gated(monkeypatch, "panel")
    headers = {"Authorization": "Bearer the-operator"}

    for params, word in (
        ({"limit": 0}, "limit"),
        ({"limit": audit.MAX_LIMIT + 1}, "limit"),
        ({"limit": "not-a-number"}, "limit"),
        ({"since": "yesterday-ish"}, "since"),
        ({"until": "not-a-time"}, "until"),
        ({"outcome": "not-an-outcome"}, "outcome"),
    ):
        r = client.get("/api/v1/audit", params=params, headers=headers)
        assert r.status_code == 400, (params, r.status_code, r.text)
        assert word in r.json()["detail"].lower()

    assert audit.DEFAULT_LIMIT <= audit.MAX_LIMIT


# ── the gate refuses a caller without the floor area, by name ──────────────────────────────────

def test_a_product_scoped_caller_is_refused_by_name(audit_store, monkeypatch):
    _seed(audit_store)
    client = _gated(monkeypatch, "panel", "product")

    r = client.get("/api/v1/audit", headers={"Authorization": "Bearer the-analyst"})

    assert r.status_code == 403, r.text
    detail = r.json()["detail"]
    assert "product" in detail and "floor" in detail, detail
    assert "scoped to product" in detail, detail
    # …and a missing credential is the contract's 401.
    anonymous = _gated(monkeypatch, "panel")
    assert anonymous.get("/api/v1/audit").status_code == 401


@pytest.fixture
def signed_in(audit_store, monkeypatch):
    """A panel behind a provider whose groups name roles, one person per group."""
    oidc.reset_cache()
    issuer = Issuer()
    identity = provider(issuer, **{oidc.GROUPS_ENV:
                                   "lookers=viewer,releasers=approver,runners=operator,"
                                   "owners=admin"})
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)
    from beeverforge.api.app import app

    def headers(group: str) -> dict[str, str]:
        email = f"{group}@acme.test"
        token = issuer.token(email=email, sub=email, email_verified=True, groups=[group])
        return {"Authorization": f"Bearer {token}"}

    yield TestClient(app), headers
    oidc.reset_cache()


@pytest.mark.parametrize("group", ["lookers", "releasers"])
def test_a_floor_caller_without_the_operator_role_is_refused_by_name(group, signed_in):
    client, headers = signed_in

    said = client.get("/api/v1/audit", headers=headers(group))

    assert said.status_code == 403, said.text
    assert said.json()["detail"] == (
        f"{group}@acme.test does not hold the operator role that the audit read requires — ask "
        "somebody who holds the operator role")
    who = client.get("/api/v1/whoami", headers=headers(group)).json()
    assert not {"operator", "admin"} & set(who["roles"]), who


@pytest.mark.parametrize("group", ["runners", "owners"])
def test_an_operator_and_an_admin_read_the_audit(group, signed_in):
    client, headers = signed_in

    assert client.get("/api/v1/audit", headers=headers(group)).status_code == 200


def test_an_operator_grant_on_one_project_does_not_open_the_deployments_trail(
        signed_in, tmp_path):
    client, headers = signed_in
    path = tmp_path / "registry.yaml"
    listed = yaml.safe_load(path.read_text())
    listed["projects"]["demo"]["roles"] = {"operator": ["lookers@acme.test"]}
    path.write_text(yaml.safe_dump(listed))

    on_demo = client.get("/api/v1/may?project=demo", headers=headers("lookers")).json()

    assert "operator" in on_demo["roles"]
    assert client.get("/api/v1/audit", headers=headers("lookers")).status_code == 403


def test_the_audit_route_is_read_only(audit_store, monkeypatch):
    client = _gated(monkeypatch, "panel")
    headers = {"Authorization": "Bearer the-operator"}

    assert client.post("/api/v1/audit", headers=headers, json={}).status_code == 405


def test_the_audit_route_is_not_private_to_the_default_panel(audit_store, monkeypatch):
    """A front end of one's own reads the same typed model the /api/v1 contract describes."""
    from beeverforge.api import read_models
    from beeverforge.api.app import app

    found = [r for r in app.routes if getattr(r, "path", "") == "/api/v1/audit"]
    assert len(found) == 1
    assert found[0].response_model is read_models.AuditRead
    assert found[0].methods == {"GET"}
