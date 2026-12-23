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
from datetime import UTC, datetime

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
        catalog.CATALOG[name], run=run or done, **{"needs_code": False, **changes})
    monkeypatch.setattr(catalog, "CATALOG", {name: spec})
    return spec


def _stored_rows():
    from beeverforge.observability import audit
    from beeverforge.observability.query import records_of_kind

    return records_of_kind(audit.PARTITION, audit.KIND, limit=audit.MAX_LIMIT)


def _records():
    from beeverforge.observability import audit

    return audit.records()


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

    # Nested values are frozen too, and the plain view stays JSON-serialisable.
    nested = audit.AuditRecord(
        actor_id="a", actor_display="A", identity_provider="local", via="cli", action="x",
        params={"details": {"count": 1}, "items": [1]}, ok=True, code="", reason="",
        correlation_id="c", deployment="d", project="p", product="", ts="2026-01-01T00:00:00Z")
    with pytest.raises(TypeError):
        nested.params["details"]["count"] = 2  # type: ignore[index]
    with pytest.raises(AttributeError):
        nested.params["items"].append(2)  # type: ignore[union-attr]
    assert nested.as_dict()["params"] == {"details": {"count": 1}, "items": [1]}


# ── exactly one record on every return path ────────────────────────────────────────────────────

PATHS = [
    ("unknown action", "teleport", {"project": "demo"}, None, {}, "not_found",
     "unknown_action", False),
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
    from beeverforge import actions as layer
    from beeverforge.runtime.temporal.vocabulary import EngineUnreachable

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

    scoped = changes.get("scope") == base.PRODUCT
    installation = changes.get("installation")
    admin = not changes.get("needs_admin")
    by = actions.Actor(
        id="caller", display="Caller", via="panel", admin=admin,
        identity_provider="local", correlation_id="corr-path",
        scopes=frozenset({base.PRODUCT}) if installation else
        (frozenset({base.FLOOR}) if scoped else None))

    before = len(_stored_rows())
    out = await actions.perform(name, by=by, **params)
    rows = _stored_rows()

    assert len(rows) == before + 1, f"{label}: not exactly one record ({len(rows) - before})"
    assert (out.ok, out.code) == (ok, code), f"{label}: {out}"
    if not ok:
        assert out.data.get("reason") == reason, label
    record = _records()[-1]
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

    [record] = _records()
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
    [record] = _records()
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


async def test_a_metrics_store_that_cannot_be_built_never_fails_the_action(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "not-a-sink")
    _row(monkeypatch, "skip")

    out = await actions.perform("skip", by=actions.SYSTEM, project="demo", issue="1")

    assert out.ok is True and out.message == "done"


# ── correlation ids ───────────────────────────────────────────────────────────────────────────

async def test_a_call_that_was_cut_leaves_its_record_and_still_passes_through(store, registry,
                                                                              monkeypatch):
    """A person who stops waiting does not undo what the row did: the trail says it was asked."""
    began = asyncio.Event()

    async def forever(**_kw):
        began.set()
        await asyncio.Event().wait()

    _row(monkeypatch, "start", run=forever)
    call = asyncio.create_task(actions.perform(
        "start", by=base.Actor(id="ana", via="panel", admin=True), project="demo", issue="7"))
    await began.wait()
    call.cancel()
    with pytest.raises(asyncio.CancelledError):
        await call
    (record,) = _records()
    assert (record.actor_id, record.action, record.ok) == ("ana", "start", False)
    assert (record.code, record.reason) == (base.FAILED, base.RAISED)


async def test_the_record_is_written_off_the_event_loop(store, registry, monkeypatch):
    """One call's write may wait for the file's lock, and never makes every other request wait."""
    import threading

    from beeverforge.observability import audit

    _row(monkeypatch, "start")
    wrote_on, emit = [], audit.emit
    monkeypatch.setattr(audit, "emit", lambda record: wrote_on.append(
        threading.current_thread()) or emit(record))
    out = await actions.perform("start", by=base.Actor(id="ana", admin=True), project="demo",
                                issue="7")
    assert out.ok and len(_records()) == 1
    assert wrote_on and wrote_on[0] is not threading.current_thread()


@pytest.mark.parametrize("pages", [True, False])
def test_an_old_record_is_found_behind_any_number_of_newer_ones(store, monkeypatch, pages):
    """The filters are asked of every kept row, not of the newest ones only: "nobody did it" is
    never the answer about a row the store still holds."""
    from beeverforge.observability import audit
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    monkeypatch.setattr(audit, "RECENT_ROWS", 4)
    monkeypatch.setattr(audit, "PAGE_ROWS", 3)
    kept = SqliteMetricsSink(store)

    class OnlyTheNewest:
        """A store added from outside that reads a kind and has no cursor."""

        records_of_kind = staticmethod(kept.records_of_kind)

    sink = kept if pages else OnlyTheNewest()
    for minute in range(30):
        who = "rare" if minute in (2, 5) else "busy"
        assert audit.emit(audit.make_record(
            action="start", by=base.Actor(id=who), params={"project": "demo"}, ok=True, code="",
            ts=f"2026-01-31T12:{minute:02d}:00+00:00"), sink=kept)

    def minutes(**asked):
        return [int(r.ts[14:16]) for r in audit.records(sink=sink, **asked)]

    assert minutes(actor="rare") == [2, 5]
    assert minutes(actor="rare", limit=1) == [5]
    assert minutes(actor="busy", limit=2) == [28, 29]
    assert minutes(until="2026-01-31T12:06:00Z", limit=3) == [4, 5, 6]
    # the period is a moment, whatever offset it was written with
    assert minutes(actor="rare", since="2026-01-31T13:05:00+01:00") == [5]


def test_the_cli_generates_a_correlation_id_for_each_action_call(store, registry, monkeypatch):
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

    # Outside the documented shape, padding included: ignored, and a generated id recorded.
    r = client.post("/api/act/skip", json={"params": {"project": "demo", "issue": "3"}},
                    headers={"X-Correlation-Id": " padded-id "})
    assert r.status_code == 200, r.text
    padded = audit.records()[-1].correlation_id
    assert padded and padded != "padded-id" and uuid.UUID(hex=padded)


async def test_a_durable_start_stamps_the_correlation_id_on_the_job_params(store, registry,
                                                                           monkeypatch):
    from beeverforge.runtime.temporal import view as tv

    class _Client:
        def __init__(self):
            self.launched = []

        async def list_workflows(self, _query):
            if False:
                yield None

        async def start_workflow(self, workflow_type, params, *, id, task_queue):  # noqa: A002
            self.launched.append((id, params))

    class _Await:
        def __init__(self, value):
            self.value = value

        def __await__(self):
            async def inner():
                return self.value
            return inner().__await__()

    async def nothing_else(*_a, **_k):
        return None, ""

    client = _Client()
    monkeypatch.setattr(tv, "connect", lambda: _Await(client))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image", lambda *_a, **_k: "image:1")
    monkeypatch.setattr("beeverforge.runtime.start_scope.refusal", lambda *_a, **_k: "")
    monkeypatch.setattr(catalog, "_unchanged_since_it_ended", nothing_else)
    monkeypatch.setattr(catalog, "_not_verified_before_the_lane", nothing_else)
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True,
                       correlation_id="corr-start")

    out = await actions.perform("start", by=by, project="demo", issue="7", durable=True,
                                sandbox="container")

    assert out.ok is True, out.message
    _wf_id, params = client.launched[0]
    assert params.correlation_id == "corr-start"


async def test_a_local_start_hands_the_correlation_id_to_the_child_run(store, registry,
                                                                       monkeypatch):
    from beeverforge.runtime.temporal import view as tv

    class _Client:
        async def list_workflows(self, _query):
            if False:
                yield None

    class _Await:
        def __init__(self, value):
            self.value = value

        def __await__(self):
            async def inner():
                return self.value
            return inner().__await__()

    async def nothing_else(*_a, **_k):
        return None, ""

    calls = []
    monkeypatch.setattr(tv, "connect", lambda: _Await(_Client()))
    monkeypatch.setattr("beeverforge.factory.resolve_box_image", lambda *_a, **_k: "image:1")
    monkeypatch.setattr("beeverforge.runtime.start_scope.refusal", lambda *_a, **_k: "")
    monkeypatch.setattr(catalog, "_unchanged_since_it_ended", nothing_else)
    monkeypatch.setattr(catalog, "_not_verified_before_the_lane", nothing_else)
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(store.parent / "logs"))
    monkeypatch.setattr("subprocess.Popen", lambda argv, **kw: calls.append((argv, kw)))
    by = actions.Actor(id="ana", display="Ana", via="panel", admin=True,
                       correlation_id="corr-local")

    out = await actions.perform("start", by=by, project="demo", issue="7", sandbox="worktree")

    assert out.ok is True, out.message
    argv, _kw = calls[0]
    assert argv[argv.index("--correlation-id") + 1] == "corr-local"


async def test_run_job_writes_its_correlation_id_into_the_job_events(monkeypatch):
    from temporalio.testing import ActivityEnvironment

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.contracts import RunResult
    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.runtime.temporal.io import RunJobInput

    seen = []

    async def heartbeat(fn, detail, *, tick=None, stop=None, box=None):
        return fn()

    def do_run_job(inp, run_id=None, watch=None, stop=None):
        seen.append(JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="state",
                             message="running"))
        return RunResult(ticket_id="7", state="pr_open")

    async def no_preview(*_a, **_k):
        return ""

    monkeypatch.setattr(acts, "_heartbeat_while", heartbeat)
    monkeypatch.setattr(acts, "_do_run_job", do_run_job)
    monkeypatch.setattr(acts, "_a_preview_starts_on_its_own", no_preview)
    monkeypatch.setattr(acts, "_watch_for", lambda _inp: None)

    env = ActivityEnvironment()
    await env.run(acts.run_job, RunJobInput(project="demo", issue="7", sandbox="worktree",
                                            correlation_id="corr-job"))

    assert [e.correlation_id for e in seen] == ["corr-job"]
    assert JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="state",
                    message="outside").correlation_id == ""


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


async def test_a_later_pass_writes_its_events_under_the_actions_correlation_id(monkeypatch):
    from temporalio.testing import ActivityEnvironment

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.contracts import RunResult
    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.runtime.temporal.io import CiRepairInput

    seen = []

    def repair(inp, run_id=None):
        assert inp.correlation_id == "corr-repair"
        seen.append(JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="state",
                             message="repairing"))
        return RunResult(ticket_id="7", state="pr_open")

    async def noop(*_a, **_k):
        return None

    monkeypatch.setattr(acts, "_run_ci_repair", repair)
    monkeypatch.setattr(acts, "_the_checks_went_red", lambda _inp: None)
    monkeypatch.setattr(acts, "_the_worker_applies", lambda _p, _i, _e, result: result)
    monkeypatch.setattr(acts, "_this_activitys_event", lambda *_a, **_k: "event")
    monkeypatch.setattr(acts, "_the_earlier_attempt_ends", noop)
    monkeypatch.setattr(acts, "_the_engine_asked", lambda _loop: None)

    await ActivityEnvironment().run(
        acts.repair_ci, CiRepairInput(project="demo", issue="7", pr_url="https://example/pr",
                                      correlation_id="corr-repair"))

    assert [event.correlation_id for event in seen] == ["corr-repair"]


async def test_the_gather_writes_its_events_under_the_actions_correlation_id(monkeypatch):
    from temporalio.testing import ActivityEnvironment

    import beeverforge.runtime.temporal.activities as acts
    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.runtime.temporal.io import GatherInput, GatherVerdict

    seen = []

    def gather(_inp):
        seen.append(JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="note",
                             message="gathered"))
        return GatherVerdict()

    monkeypatch.setattr(acts, "_do_gather", gather)

    await ActivityEnvironment().run(
        acts.gather_context, GatherInput(project="demo", issue="7", touches=["src/a.py"],
                                         correlation_id="corr-gather"))

    assert [event.correlation_id for event in seen] == ["corr-gather"]


def test_a_box_phase_runs_its_events_under_the_actions_correlation_id():
    from types import SimpleNamespace

    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.runtime import boxed_job

    phase = boxed_job._in_its_correlation(
        lambda _cfg: JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="state",
                              message="boxed").correlation_id)

    assert phase(SimpleNamespace(correlation_id="corr-phase")) == "corr-phase"


def test_a_remote_box_runs_its_events_under_the_actions_correlation_id(monkeypatch, capsys):
    from beeverforge.contracts import RunResult
    from beeverforge.observability.events import JobEvent, now_iso
    from beeverforge.runtime import boxed_job

    seen = {}

    def boxed(cfg, *, workdir, token):
        seen["cfg"] = cfg.correlation_id
        seen["event"] = JobEvent(ts=now_iso(), job_id="#7", ticket_id="#7", kind="state",
                                 message="running").correlation_id
        return RunResult(ticket_id="7", state="pr_open")

    for name in ("BEEVERFORGE_PROMOTE_PHASE", "BEEVERFORGE_REVIEW_PASS",
                 "BEEVERFORGE_CONFLICT", "BEEVERFORGE_CI_REPAIR", "BEEVERFORGE_ADJUST"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_PROJECT", "demo")
    monkeypatch.setenv("BEEVERFORGE_ISSUE", "7")
    monkeypatch.setenv("BEEVERFORGE_REPO", "demo/repo")
    monkeypatch.setenv("BEEVERFORGE_CORRELATION_ID", "corr-box")
    monkeypatch.setattr(boxed_job, "run_boxed", boxed)

    assert boxed_job.main() == 0
    capsys.readouterr()

    assert seen == {"cfg": "corr-box", "event": "corr-box"}
    assert boxed_job.config_from_env({
        "BEEVERFORGE_PROJECT": "demo", "BEEVERFORGE_ISSUE": "7", "BEEVERFORGE_REPO": "o/r",
        "BEEVERFORGE_CORRELATION_ID": "corr-box"}).correlation_id == "corr-box"


def test_a_remote_launch_carries_the_correlation_id_into_the_box_environment(monkeypatch):
    from beeverforge.observability import audit
    from beeverforge.runtime.temporal import activities as acts

    assert acts._the_correlation_env("corr-remote") == {"BEEVERFORGE_CORRELATION_ID": "corr-remote"}
    assert acts._the_correlation_env("") == {}
    with audit.correlation_scope("scope-corr"):
        assert acts._the_correlation_env("") == {"BEEVERFORGE_CORRELATION_ID": "scope-corr"}


# ── the CLI reader ────────────────────────────────────────────────────────────────────────────

def test_the_cli_lists_records_by_actor_action_project_outcome_and_period(
        store, registry, monkeypatch):
    from beeverforge import cli
    from beeverforge.observability import audit

    _row(monkeypatch, "skip")
    ana = actions.Actor(id="ana", display="Ana", via="panel", admin=True)
    bia = actions.Actor(id="bia", display="Bia", via="panel", admin=True)

    async def seed():
        await actions.perform("skip", by=ana, project="demo", issue="1")
        await actions.perform("skip", by=ana, project="demo", issue="2")
        await actions.perform("skip", by=bia, project="other", issue="3")
        refused = await actions.perform("skip", by=bia, project="demo", issue="bad ref!")
        assert not refused.ok

    asyncio.run(seed())
    all_records = audit.records()
    assert len(all_records) == 4
    since = min(r.ts for r in all_records)
    until = max(r.ts for r in all_records)
    old = audit.make_record(action="skip", by=actions.Actor(id="older", display="Older",
                                                             via="cli", admin=True),
                            params={"project": "demo"}, ok=True, code="",
                            ts="2020-01-01T00:00:00+00:00")
    assert audit.emit(old)

    def read(*argv):
        result = CliRunner().invoke(cli.app, ["audit", *argv, "--json"])
        assert result.exit_code == 0, result.output
        return json.loads(result.output)

    assert len(read()) == 5
    assert [r["actor_id"] for r in read("--actor", "bia")] == ["bia", "bia"]
    assert [r["action"] for r in read("--action", "skip")] == ["skip"] * 5
    assert [r["project"] for r in read("--project", "other")] == ["other"]
    assert [r["ok"] for r in read("--outcome", "ok")] == [True] * 4
    assert [r["reason"] for r in read("--outcome", "bad_ref")] == ["bad_ref"]
    assert len(read("--since", since, "--until", until)) == 4
    assert [r["actor_id"] for r in read("--until", "2021-01-01T00:00:00Z")] == ["older"]
    assert len(read("--limit", "1")) == 1

    refused_filter = CliRunner().invoke(cli.app, ["audit", "--limit", "0"])
    assert refused_filter.exit_code != 0 and "limit" in refused_filter.output.lower()
    bad_period = CliRunner().invoke(cli.app, ["audit", "--since", "yesterday-ish"])
    assert bad_period.exit_code != 0 and "since" in bad_period.output.lower()
