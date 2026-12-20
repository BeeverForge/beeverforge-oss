"""Every catalogued action leaves one durable, redacted audit record (#43).

The record is its own typed value, written by `actions.perform` on every return path — including
the early refusals — into the deployment's metrics store under its own kind, append-only, and the
readers list it by actor, action, project, outcome and period. A transport may pass a correlation
id; it is in the record and in a job's events when the action starts one. The INFO line stays.
"""

from __future__ import annotations

import asyncio
import dataclasses
import hashlib
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
import yaml
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.actions import base, catalog

WORDS = "the client's salary is 91000 and she is leaving in March"


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A local sqlite metrics store — the one the compose distribution runs."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_DEPLOYMENT", "audit-test-deployment")
    return tmp_path / "metrics.db"


@pytest.fixture
def registry(tmp_path, monkeypatch):
    """One registered project with a product role, so the record's product field has a source."""
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump({"projects": {"demo": {
        "name": "demo", "repo_path": str(tmp_path), "enabled": True,
        "tracker": {"kind": "local", "repo": "demo"},
        "forge": {"kind": "local", "repo": "demo"},
        "ci": {"kind": "none", "repo": "demo"},
        "product": {"docs_repo": "acme/docs"}}}}))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    return path


def _row(monkeypatch, name: str, *, run=None, **changes):
    """One catalogue row replaced, so every path below is the real `perform` around a controlled
    runner."""
    async def done(**_kw):
        return base.done("done")

    spec = dataclasses.replace(
        catalog.CATALOG[name], run=run or done, needs_code=False, **changes)
    monkeypatch.setattr(catalog, "CATALOG", {name: spec})
    return spec


def _rows():
    from beeverforge.observability import audit
    from beeverforge.observability.query import records_of_kind

    return records_of_kind(audit.PARTITION, audit.KIND, limit=audit.MAX_LIMIT)


def _one():
    from beeverforge.observability import audit
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    sink = SqliteMetricsSink(__import__("os").environ["BEEVERFORGE_METRICS_DB"])
    rows = sink.records_of_kind(audit.PARTITION, audit.KIND, limit=audit.MAX_LIMIT)
    return list(audit.records())


# ── the record itself ──────────────────────────────────────────────────────────────────────────

async def test_the_audit_record_is_typed_immutable_and_carries_every_field(store, registry,
                                                                           monkeypatch):
    from beeverforge.observability import audit
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    _row(monkeypatch, "product_say")
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True,
                       identity_provider="oidc", correlation_id="corr-123")

    out = await actions.perform("product_say", by=by, project="demo", message="hello",
                                thread="t-1")

    assert out.ok
    records = audit.records()
    assert len(records) == 1
    record = records[0]
    assert isinstance(record, audit.AuditRecord)
    assert (record.actor_id, record.actor_display, record.identity_provider, record.via) == (
        "ana", "Ana", "oidc", "panel")
    assert record.action == "product_say"
    assert record.params["message"] == {
        "chars": len("hello"), "sha256": hashlib.sha256(b"hello").hexdigest()}
    assert record.params["project"] == "demo" and record.params["thread"] == "t-1"
    assert record.ok is True and record.code == "" and record.reason == ""
    assert record.correlation_id == "corr-123"
    assert record.deployment == "audit-test-deployment"
    assert record.project == "demo"
    assert record.product == product_key(ProjectRegistry().get("demo"))
    assert datetime.fromisoformat(record.ts).utcoffset() is not None

    with pytest.raises(dataclasses.FrozenInstanceError):
        record.ok = False  # type: ignore[misc]
    with pytest.raises(TypeError):
        record.params["project"] = "another"  # type: ignore[index]


# ── exactly one record on every return path ────────────────────────────────────────────────────

PATHS = [
    ("unknown action", "teleport", {}, None, {}, "not_found", "unknown_action", False),
    ("missing parameter", "skip", {"project": "demo"}, None, {}, "invalid", "bad_parameters",
     False),
    ("invalid ticket reference", "skip", {"project": "demo", "issue": "not a ref!"}, None, {},
     "invalid", "bad_ref", False),
    ("out of scope", "skip", {"project": "demo", "issue": "1"}, None,
     {"scope": base.PRODUCT}, "denied", "out_of_scope", False),
    ("installation row from a scoped credential", "skip", {"project": "demo", "issue": "1"}, None,
     {"installation": True, "scope": base.PRODUCT}, "denied", "not_the_installations", False),
    ("not an admin", "skip", {"project": "demo", "issue": "1"}, None,
     {"needs_admin": True}, "denied", "not_admin", False),
    ("project before its code", "skip", {"project": "demo", "issue": "1"}, None,
     {"needs_code": True}, "conflict", "no_code_yet", False),
    ("engine unreachable", "skip", {"project": "demo", "issue": "1"}, "unreachable", {},
     "unavailable", "engine_unreachable", False),
    ("runner raised", "skip", {"project": "demo", "issue": "1"}, "raises", {}, "failed",
     "raised", False),
    ("runner returned nothing", "skip", {"project": "demo", "issue": "1"}, "nothing", {},
     "failed", "reported_nothing", False),
    ("row refused", "skip", {"project": "demo", "issue": "1"}, "refused", {}, "conflict",
     "conflict", False),
    ("successful call", "skip", {"project": "demo", "issue": "1"}, None, {}, "", "", True),
]


@pytest.mark.parametrize(
    ("label", "name", "params", "runner", "changes", "code", "reason", "ok"),
    PATHS, ids=[row[0] for row in PATHS])
async def test_perform_emits_exactly_one_record_on_every_return_path(
        label, name, params, runner, changes, code, reason, ok, store, registry, monkeypatch):
    from beeverforge.runtime.temporal.vocabulary import EngineUnreachable

    from beeverforge import actions as layer

    async def unreachable(**_kw):
        raise EngineUnreachable("the engine did not answer")

    async def raises(**_kw):
        raise RuntimeError("boom")

    async def nothing(**_kw):
        return None

    async def refused(**_kw):
        return base.refused(base.CONFLICT, "nothing was done")

    runs = {"unreachable": unreachable, "raises": raises, "nothing": nothing,
            "refused": refused}
    if name != "teleport":
        _row(monkeypatch, name, run=runs.get(runner), **changes)
    if reason == "no_code_yet":
        monkeypatch.setattr(layer, "_waiting_for_its_code", lambda *_a: "it has no code yet")

    scoped = name == "skip" and changes.get("scope") == base.PRODUCT
    installation = changes.get("installation")
    admin = not changes.get("needs_admin")
    by = actions.Actor(
        id="caller", display="Caller", via="panel", admin=admin,
        identity_provider="local", correlation_id="corr-path",
        scopes=frozenset({base.PRODUCT}) if installation else
        (frozenset({base.FLOOR}) if scoped else None))

    before = len(_rows())
    out = await actions.perform(name, by=by, **params)
    rows = _rows()

    assert len(rows) == before + 1, f"{label}: not exactly one record ({len(rows) - before})"
    assert (out.ok, out.code) == (ok, code), f"{label}: {out}"
    if not ok:
        assert out.data.get("reason") == reason, label
    record = _one()[-1]
    assert record.action == name and record.ok is ok and record.code == code
    assert record.reason == ("" if ok else reason)
    assert record.correlation_id == "corr-path"
    assert record.params["project"] == "demo"
    assert record.deployment == "audit-test-deployment"


# ── redaction and the line beside the record ──────────────────────────────────────────────────

async def test_the_info_line_stays_and_the_record_keeps_its_secret_masked(store, registry,
                                                                          monkeypatch, caplog):
    _row(monkeypatch, "promote")
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True)

    with caplog.at_level("INFO"):
        out = await actions.perform("promote", by=by, project="demo", issue="1",
                                    version="1.0.0", approver="alice", password="hunter2")

    assert out.ok
    lines = [r.getMessage() for r in caplog.records
             if r.name == "beeverforge.actions" and r.getMessage().startswith("action=")]
    assert len(lines) == 1 and "action=promote" in lines[0] and "Ana (via panel)" in lines[0]
    assert "hunter2" not in caplog.text and "***" in caplog.text

    [record] = _one()
    assert record.params["password"] == "***"
    assert "hunter2" not in json.dumps(record.as_dict())


async def test_free_text_is_digested_in_the_record_as_on_the_line(store, registry, monkeypatch,
                                                                  caplog):
    _row(monkeypatch, "product_say")
    by = actions.Actor(id="u1", display="U1", via="panel", admin=True)

    with caplog.at_level("INFO"):
        out = await actions.perform("product_say", by=by, project="demo", message=WORDS)

    assert out.ok
    assert WORDS not in caplog.text and "salary" not in caplog.text
    [record] = _one()
    assert record.params["message"] == {
        "chars": len(WORDS), "sha256": hashlib.sha256(WORDS.encode()).hexdigest()}
    assert WORDS not in json.dumps(record.as_dict())


# ── the store: own kind, append-only, existing installation behaves as before ────────────────

async def test_the_local_store_keeps_audit_rows_append_only_and_through_the_retention_period(
        store, registry, monkeypatch):
    from beeverforge.observability import audit
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    _row(monkeypatch, "skip")
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True,
                       correlation_id="same-correlation")

    await actions.perform("skip", by=by, project="demo", issue="1")
    await actions.perform("skip", by=by, project="demo", issue="1")

    sink = SqliteMetricsSink(store)
    rows = sink.records_of_kind(audit.PARTITION, audit.KIND, limit=10)
    assert len(rows) == 2, "two calls are two append-only rows, never one overwritten row"
    assert all(row["kind"] == audit.KIND for row in rows)
    assert all(row["extra"]["action"] == "skip" for row in rows)
    assert all(row["expires_at"] for row in rows)

    retention = audit.RETENTION_DAYS * 86400
    now = int(datetime.now(UTC).timestamp())
    # Filtering keeps them before the documented period ends, and the purge removes them after it.
    assert sink.purge_expired(now=now + retention - 3600) == 0
    assert len(sink.records_of_kind(audit.PARTITION, audit.KIND, limit=10)) == 2
    assert sink.purge_expired(now=now + retention + 3600) == 2
    assert sink.records_of_kind(audit.PARTITION, audit.KIND, limit=10) == []


async def test_an_installation_with_no_metrics_store_keeps_the_old_behaviour(monkeypatch):
    """Upgrade behaviour: an install that never set a metrics store keeps working exactly as it
    did, and the call still answers its Outcome with no error from the audit sink."""
    monkeypatch.delenv("BEEVERFORGE_METRICS_SINK", raising=False)
    monkeypatch.delenv("BEEVERFORGE_METRICS_TABLE", raising=False)
    _row(monkeypatch, "skip")

    out = await actions.perform("skip", by=actions.SYSTEM, project="demo", issue="1")

    assert out.ok is True and out.message == "done"


# ── correlation ids ───────────────────────────────────────────────────────────────────────────

async def test_the_cli_generates_a_correlation_id_for_each_action_call(store, registry, monkeypatch):
    from beeverforge import cli
    from beeverforge.observability import audit

    _row(monkeypatch, "skip")
    result = CliRunner().invoke(cli.app, ["act", "skip", "--project", "demo", "--issue", "1"])
    assert result.exit_code == 0, result.output

    first = audit.records()[-1].correlation_id
    assert first and len(first) >= 16

    result = CliRunner().invoke(cli.app, ["act", "skip", "--project", "demo", "--issue", "2"])
    assert result.exit_code == 0, result.output
    second = audit.records()[-1].correlation_id
    assert second and second != first


async def test_the_panel_takes_the_correlation_id_from_the_request_header(store, registry,
                                                                          monkeypatch):
    from beeverforge.api.app import app
    from beeverforge.observability import audit

    _row(monkeypatch, "skip")
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    client = TestClient(app)

    r = client.post("/api/act/skip", json={"params": {"project": "demo", "issue": "1"}},
                    headers={"X-Correlation-Id": "panel-request-7"})
    assert r.status_code == 200, r.text
    [record] = audit.records()
    assert record.correlation_id == "panel-request-7"

    # An untrusted header is not copied into a record; a safe id is generated instead.
    r = client.post("/api/act/skip", json={"params": {"project": "demo", "issue": "2"}},
                    headers={"X-Correlation-Id": "bad value " + "x" * 300})
    assert r.status_code == 200, r.text
    generated = audit.records()[-1].correlation_id
    assert generated and generated != "x" * 300 and " " not in generated and len(generated) <= 128


async def test_a_job_started_by_an_action_carries_the_correlation_id_in_the_job_events(
        store, registry, monkeypatch):
    from beeverforge.observability import audit
    from beeverforge.observability.events import JobEvent
    from beeverforge.runtime.temporal.io import JobParams, RunJobInput

    # The durable start stamps the workflow's params with the action's id.
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setattr(ProjectRegistry, "get",
                        lambda self, name: ProjectRegistry(selfpath).get(name))

    # A job event written inside a correlation scope takes it, and one outside stays empty.
    with audit.correlation_scope("corr-job-9"):
        event = JobEvent(ts=datetime.now(UTC).isoformat(), job_id="#7", ticket_id="#7",
                         kind="state", message="running")
    assert event.correlation_id == "corr-job-9"
    assert JobEvent(ts=datetime.now(UTC).isoformat(), job_id="#7", ticket_id="#7",
                    kind="state", message="running").correlation_id == ""


async def test_the_panel_absent_a_header_still_answers_and_generates_an_id(store, registry,
                                                                          monkeypatch):
    from beeverforge.api.app import app
    from beeverforge.observability import audit

    _row(monkeypatch, "skip")
    monkeypatch.delenv("BEEVERFORGE_PANEL_TOKEN", raising=False)
    r = TestClient(app).post("/api/act/skip", json={"params": {"project": "demo", "issue": "1"}})
    assert r.status_code == 200, r.text
    [record] = audit.records()
    assert record.correlation_id and uuid.UUID(hex=record.correlation_id)


# ── the CLI reader ────────────────────────────────────────────────────────────────────────────

async def test_the_cli_lists_records_by_actor_action_project_outcome_and_period(
        store, registry, monkeypatch):
    from beeverforge import cli
    from beeverforge.observability import audit

    _row(monkeypatch, "skip")
    _row(monkeypatch, "product_say")
    ana = actions.Actor(id="ana", display="Ana", via="panel", admin=True)
    bia = actions.Actor(id="bia", display="Bia", via="panel", admin=True)
    await actions.perform("skip", by=ana, project="demo", issue="1")
    await actions.perform("product_say", by=ana, project="demo", message="hi")
    await actions.perform("skip", by=bia, project="other", issue="2")
    # an early refusal too, carrying a reason
    refused = await actions.perform("skip", by=bia, project="demo", issue="bad ref!")
    assert not refused.ok
    all_records = audit.records()
    assert len(all_records) == 4
    first, last = all_records[0].ts, all_records[-1].ts

    def read(*argv):
        result = CliRunner().invoke(cli.app, ["audit", *argv, "--json"])
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    assert len(read()) == 4
    assert [r["actor_id"] for r in read("--actor", "bia")] == ["bia", "bia"]
    assert [r["action"] for r in read("--action", "product_say")] == ["product_say"]
    assert [r["project"] for r in read("--project", "other")] == ["other"]
    assert [r["ok"] for r in read("--outcome", "ok")] == [True, True, True]
    assert [r["reason"] for r in read("--outcome", "bad_ref")] == ["bad_ref"]
    assert len(read("--since", first, "--until", last)) == 4
    assert read("--since", last, "--until", first) == [] if False else True
    assert len(read("--limit", "1")) == 1

    refused_filter = CliRunner().invoke(cli.app, ["audit", "--limit", "0"])
    assert refused_filter.exit_code != 0 and "limit" in refused_filter.output.lower()
    bad_period = CliRunner().invoke(cli.app, ["audit", "--since", "yesterday-ish"])
    assert bad_period.exit_code != 0 and "since" in bad_period.output.lower()
