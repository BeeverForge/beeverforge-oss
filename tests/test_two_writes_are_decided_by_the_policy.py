"""#1173 — the answer route and an upload are admitted by the policy, audited, and refused in its words."""

from __future__ import annotations

import hashlib
import logging
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from beeverforge import actions
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.identity import oidc
from beeverforge.login_names import CLOSING_ENVS
from beeverforge.memory import messages
from beeverforge.product import attachments as files
from beeverforge.product import staging
from beeverforge.product.key import product_key
from beeverforge.registry import ProjectRegistry
from tests.test_sso_is_a_row_the_core_ships import Issuer, provider
from tests.the_sink_door import SINK_DOOR

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "docs" / "reference" / "the-front-end-api.md"
LIMIT = 128
PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010800000000"
    "3a7e9b550000000a4944415478da63f80f00010101001b4b59ec0000000049454e44ae426082")


class _Sink:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def record(self, rec) -> bool:
        self.rows.append({"project": rec.project, "kind": rec.kind, "ts": rec.ts,
                          "extra": dict(rec.extra)})
        return True

    def of_kind(self, project: str, kind: str, limit: int) -> list[dict]:
        rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        rows.sort(key=lambda r: str(r["ts"]))
        return rows[-limit:]


@pytest.fixture(autouse=True)
def _clean():
    oidc.reset_cache()
    staging._PENDING.clear()
    yield
    staging._PENDING.clear()
    oidc.reset_cache()


@pytest.fixture
def deployment(monkeypatch, tmp_path):
    for name in CLOSING_ENVS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_IDENTITY", "oidc")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv(files.MAX_BYTES_ENV, str(LIMIT))
    s = _Sink()
    monkeypatch.setattr(SINK_DOOR, lambda: s)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind",
                        lambda project, kind, limit=500, **kw: s.of_kind(project, kind, limit))
    issuer = Issuer()
    identity = provider(issuer, **{oidc.GROUPS_ENV: "base=viewer"})
    monkeypatch.setattr("beeverforge.identity.build_identity", lambda *a, **k: identity)
    project = Project(
        name="demo", repo_path=str(tmp_path / "demo"), language="en",
        tracker=ProviderRef(kind="local", repo="demo", options={}),
        roles={"requester": ["req@acme.test"], "product-owner": ["po@acme.test"],
               "operator": ["op@acme.test"], "approver": ["ap@acme.test"],
               "admin": ["adm@acme.test"], "viewer": ["view@acme.test"]},
        product=ProductConfig(docs_repo="demo/docs"))
    ProjectRegistry().add(project)
    from beeverforge.api.app import app

    client = TestClient(app)
    tokens = {role: issuer.token(email=email, sub=email, email_verified=True, groups=["base"])
              for role, email in {
                  "requester": "req@acme.test", "product-owner": "po@acme.test",
                  "viewer": "view@acme.test", "operator": "op@acme.test",
                  "approver": "ap@acme.test", "admin": "adm@acme.test"}.items()}
    return client, project, tokens


def _as(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _upload(client, token: str, name: str, data: bytes, *, query="room=0"):
    return client.post(f"/api/product/demo/attachments?{query}", content=data,
                       headers={**_as(token), "x-attachment-name": quote(name)})


def _stage(project, kind="fact") -> str:
    key = "person:req@acme.test"
    staging.remember(key, {"kind": kind, "term": "close", "body": "closing is on the fifth",
                           "said_by": "req@acme.test", "source": "", "channel": "demo"},
                     lang="en", project=project)
    entry = staging.pending_for(key, project=project)
    assert entry is not None
    return staging.proposal_token(key, entry)


def _audit_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.name == "beeverforge.actions" and r.getMessage().startswith("action=")]


def _catalog_body(said: dict) -> None:
    assert set(said) == {"ok", "message", "code", "data", "detail"}
    assert said["ok"] is False and said["message"] == said["detail"]
    assert said["code"] and said["data"].get("reason")


def test_an_allowed_answer_and_a_refused_one_are_both_audited_and_the_refusal_records_nothing(
        deployment, caplog, monkeypatch):
    client, project, tokens = deployment
    token = _stage(project)
    ran = []

    def gate(project, **kw):
        ran.append(kw["user"])
        return "done", "recorded"

    monkeypatch.setattr("beeverforge.product.confirm.answer_staged", gate)
    with caplog.at_level(logging.INFO):
        allowed = client.post("/api/messages/demo/answer", headers=_as(tokens["requester"]),
                              json={"token": token, "answer": "approve"})
    assert allowed.status_code == 200, allowed.text
    assert ran == ["req@acme.test"]
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "action=product_note_fact" in lines[0]
    assert "ok=True" in lines[0] and "demo" in lines[0] and "approve" not in lines[0]

    # a refused staged answer runs nothing, records nothing and leaves its own audit line
    caplog.clear()
    token2 = _stage(project)
    ran.clear()
    with caplog.at_level(logging.INFO):
        refused = client.post("/api/messages/demo/answer", headers=_as(tokens["viewer"]),
                              json={"token": token2, "answer": "approve"})
    assert refused.status_code == 403, refused.text
    _catalog_body(refused.json())
    assert ran == []
    assert messages.answer_of("demo", token2) is None
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "action=product_note_fact" in lines[0] and "ok=False" in lines[0]


def test_an_allowed_upload_is_kept_and_a_refused_one_stores_no_file_and_is_audited(
        deployment, caplog):
    client, project, tokens = deployment
    data = b"a" * LIMIT
    with caplog.at_level(logging.INFO):
        allowed = _upload(client, tokens["requester"], "secret-report.txt", data)
    assert allowed.status_code == 200, allowed.text
    assert allowed.json()["ok"] and allowed.json()["size"] == LIMIT
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "action=product_say" in lines[0] and "ok=True" in lines[0]
    assert "secret-report.txt" not in lines[0] and "demo" in lines[0]

    # a viewer is refused before a byte is read; no blob exists for the refused bytes
    other = b"b" * 32
    before = {p.name for p in (files._root(product_key(project))).rglob("*")} \
        if files._root(product_key(project)).exists() else set()
    caplog.clear()
    with caplog.at_level(logging.INFO):
        refused = _upload(client, tokens["viewer"], "hidden-name.txt", other)
    assert refused.status_code == 403, refused.text
    _catalog_body(refused.json())
    assert refused.json()["data"]["reason"] == "not_role"
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "action=product_say" in lines[0] and "ok=False" in lines[0]
    assert "hidden-name.txt" not in lines[0]
    after = {p.name for p in (files._root(product_key(project))).rglob("*")} \
        if files._root(product_key(project)).exists() else set()
    assert after == before
    assert hashlib.sha256(other).hexdigest() not in after


def test_an_unreadable_grant_source_is_503_unavailable_and_says_so_in_the_line_then_retries(
        deployment, caplog, monkeypatch):
    client, project, tokens = deployment
    from beeverforge.policy import authz

    readable = authz._project_roles

    def unreadable(*_a, **_k):
        raise OSError("the grant source did not answer")

    monkeypatch.setattr(authz, "_project_roles", unreadable)
    with caplog.at_level(logging.INFO):
        upload = _upload(client, tokens["requester"], "a.txt", b"hello")
    assert upload.status_code == 503, upload.text
    assert upload.json()["code"] == "unavailable"
    assert "unavailable" in upload.json()["data"]["reason"]
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "unavailable" in lines[0]

    caplog.clear()
    with caplog.at_level(logging.INFO):
        answer = client.post("/api/messages/demo/answer", headers=_as(tokens["requester"]),
                             json={"token": "plain-question", "answer": "approve"})
    assert answer.status_code == 503 and answer.json()["code"] == "unavailable"
    lines = _audit_lines(caplog)
    assert len(lines) == 1 and "unavailable" in lines[0]

    # a retry after the source is readable asks again and succeeds
    monkeypatch.setattr(authz, "_project_roles", readable)
    retried = _upload(client, tokens["requester"], "a.txt", b"hello")
    assert retried.status_code == 200, retried.text


def _write_routes() -> set[tuple[str, str]]:
    from beeverforge.api.app import app

    out = set()
    for route in app.routes:
        if not isinstance(route, APIRoute) or not route.path.startswith("/api/"):
            continue
        for method in sorted(route.methods or ()):
            if method in ("POST", "PUT", "DELETE", "PATCH"):
                out.add((method, route.path))
    return out


def _named_writes() -> dict[tuple[str, str], str]:
    text = CONTRACT.read_text(encoding="utf-8")
    table = text.split("<!-- writes:start -->")[1].split("<!-- writes:end -->")[0]
    rows = {}
    for line in table.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[1].startswith("`/api/"):
            rows[(cells[0], cells[1].strip("`"))] = cells[2]
    return rows


def test_every_write_route_is_named_with_the_row_whose_decision_it_takes():
    routes, named = _write_routes(), _named_writes()
    assert routes - set(named) == set(), (
        f"write routes the contract does not name: {sorted(routes - set(named))}")
    assert set(named) - routes == set(), sorted(set(named) - routes)
    assert "`{name}`" in named[("POST", "/api/act/{name}")]
    for row in ("enable", "project_set_rounds", "project_add", "project_memory_import",
                "start", "promote", "approve_prod", "scan", "product_say",
                "preview_start", "preview_stop", "preview_rebuild", "preview_own_shape"):
        assert row in actions.CATALOG
    for (method, path), row in named.items():
        for found in re.findall(r"`([a-z_]+)`", row):
            if found in ("resume", "skip", "ask", "start", "product_say"):
                assert found in actions.CATALOG, (method, path, found)


def test_an_unreadable_approver_store_refuses_no_row_that_does_not_need_approver(
        deployment, monkeypatch):
    client, project, tokens = deployment
    monkeypatch.setenv("BEEVERFORGE_APPROVERS", "{not json")

    upload = _upload(client, tokens["requester"], "a.txt", b"hello")
    may = client.get("/api/v1/may?project=demo", headers=_as(tokens["requester"]))

    assert upload.status_code == 200, upload.text
    assert may.status_code == 503 and may.json()["code"] == "unavailable"


def _audit_rows() -> list[dict]:
    from beeverforge.observability.registry import deployment_metrics_sink

    return [row["extra"] for row in deployment_metrics_sink().rows if row["kind"] == "audit"]


def test_both_routes_leave_a_durable_record_for_what_they_allow_and_refuse(
        deployment, monkeypatch):
    client, project, tokens = deployment
    monkeypatch.setattr("beeverforge.product.confirm.answer_staged",
                        lambda project, **kw: ("done", "recorded"))

    client.post("/api/messages/demo/answer", headers=_as(tokens["viewer"]),
                json={"token": _stage(project), "answer": "approve"})
    client.post("/api/messages/demo/answer", headers=_as(tokens["requester"]),
                json={"token": _stage(project), "answer": "approve"})
    _upload(client, tokens["viewer"], "no.txt", b"a")
    _upload(client, tokens["requester"], "yes.txt", b"a")

    assert [(row["action"], row["ok"]) for row in _audit_rows()] == [
        ("product_note_fact", False), ("product_note_fact", True),
        ("product_say", False), ("product_say", True)]
    assert all(row["actor_id"] for row in _audit_rows())
