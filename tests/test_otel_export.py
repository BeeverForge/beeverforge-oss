"""OpenTelemetry export as rows on the observability axes (#271).

`event.otel` and `metrics.otel` are rows on the two observability axes, like `sqlite`, `file`
and the vendor's add-on row. What leaves the deployment is OTLP/HTTP JSON: the journal's events
to `/v1/logs` and the metric records to `/v1/metrics`, with the headers the deployment configured
resolved through the credential store. Nothing is exported when a deployment sets none of it.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from beeverforge.observability.events import JobEvent
from beeverforge.observability.metrics import MetricRecord


class Collector:
    """An in-process OTLP/HTTP collector: records every request, and answers with `status`."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.status = 200
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802 — the standard library's name
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length)
                try:
                    parsed = json.loads(body.decode("utf-8")) if body else None
                except ValueError:
                    parsed = None
                outer.requests.append({"path": self.path,
                                       "headers": {k.lower(): v for k, v in self.headers.items()},
                                       "body": body, "json": parsed})
                self.send_response(outer.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *_args) -> None:
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self) -> Collector:
        self.thread.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def collector():
    with Collector() as running:
        yield running


def _event(**kw) -> JobEvent:
    base = dict(ts="2026-12-20T10:00:00+00:00", job_id="#5", ticket_id="#5", kind="error",
                message="the build failed", data={"step": "validate", "code": 2})
    base.update(kw)
    return JobEvent(**base)


def _record(**kw) -> MetricRecord:
    base = dict(project="demo", ticket="#7", ts="2026-12-20T10:00:00+00:00", kind="agent_run",
                role="executor", model="opus", harness="claude_code", cost_usd=1.5,
                num_turns=12, input_tokens=1000, output_tokens=250)
    base.update(kw)
    return MetricRecord(**base)


def _clear(monkeypatch) -> None:
    for name in ("BEEVERFORGE_OTEL_ENDPOINT", "BEEVERFORGE_OTEL_HEADERS",
                 "BEEVERFORGE_EVENT_SINK", "BEEVERFORGE_METRICS_SINK",
                 "BEEVERFORGE_METRICS_TABLE", "BEEVERFORGE_METRICS_DB"):
        monkeypatch.delenv(name, raising=False)


# ── the rows exist and dispatch ─────────────────────────────────────────────────────────────────

def test_otel_is_a_row_on_both_observability_axes_and_an_unknown_kind_still_raises(monkeypatch):
    from beeverforge.observability.registry import (
        EVENT_SINKS,
        METRICS_SINKS,
        build_event_sink,
        build_metrics_sink,
    )

    assert "otel" in EVENT_SINKS and "otel" in METRICS_SINKS
    _clear(monkeypatch)
    with pytest.raises(ValueError, match="unknown event sink"):
        build_event_sink("loki", path=None)
    with pytest.raises(ValueError, match="unknown metrics sink"):
        build_metrics_sink("loki", path=None)
    with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_ENDPOINT"):
        build_event_sink("otel", path=None)
    with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_ENDPOINT"):
        build_metrics_sink("otel")


def test_an_installation_that_sets_nothing_keeps_its_journal_and_metrics_as_before(
        monkeypatch, tmp_path):
    from beeverforge.observability.events import FileEventSink
    from beeverforge.observability.registry import (
        event_sink_kind,
        journal_for,
        metrics_sink_kind,
    )

    _clear(monkeypatch)
    assert event_sink_kind() == "file"
    assert metrics_sink_kind() == "null"
    assert isinstance(journal_for(tmp_path / "e.jsonl"), FileEventSink)


# ── what is sent, to the collector's own endpoint ──────────────────────────────────────────────

def test_an_event_exports_as_an_otel_log_record_to_an_in_process_collector(monkeypatch, collector):
    from beeverforge.observability.registry import build_event_sink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    sink = build_event_sink("otel", path=None)
    sink.emit(_event())

    assert len(collector.requests) == 1
    sent = collector.requests[0]
    assert sent["path"] == "/v1/logs"
    assert sent["headers"]["content-type"] == "application/json"
    body = sent["json"]
    resource = body["resourceLogs"][0]["resource"]["attributes"]
    assert {"key": "service.name", "value": {"stringValue": "beeverforge"}} in resource
    logs = body["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
    assert len(logs) == 1
    log = logs[0]
    assert log["body"] == {"stringValue": "the build failed"}
    assert log["severityText"] == "ERROR"
    assert log["timeUnixNano"] == "1797760800000000000"
    attributes = {a["key"]: a["value"] for a in log["attributes"]}
    assert attributes["beeverforge.job_id"] == {"stringValue": "#5"}
    assert attributes["beeverforge.ticket_id"] == {"stringValue": "#5"}
    assert attributes["beeverforge.kind"] == {"stringValue": "error"}
    assert json.loads(attributes["beeverforge.data"]["stringValue"]) == {
        "step": "validate", "code": 2}


def test_a_metric_record_exports_as_otel_metrics_to_an_in_process_collector(monkeypatch,
                                                                            collector):
    from beeverforge.observability.registry import build_metrics_sink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    sink = build_metrics_sink("otel")
    assert sink.record(_record()) is True

    [(sent,)] = [(r,) for r in collector.requests]
    assert sent["path"] == "/v1/metrics"
    assert sent["headers"]["content-type"] == "application/json"
    metrics = {m["name"]: m for m in
               sent["json"]["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]}
    assert {"beeverforge.records", "beeverforge.cost_usd", "beeverforge.num_turns"} <= set(metrics)
    point = metrics["beeverforge.records"]["gauge"]["dataPoints"][0]
    assert point["asInt"] == "1"
    assert point["timeUnixNano"] == "1797760800000000000"
    dimensions = {a["key"]: a["value"] for a in point["attributes"]}
    assert dimensions["beeverforge.project"] == {"stringValue": "demo"}
    assert dimensions["beeverforge.ticket"] == {"stringValue": "#7"}
    assert dimensions["beeverforge.kind"] == {"stringValue": "agent_run"}
    assert dimensions["beeverforge.role"] == {"stringValue": "executor"}
    assert dimensions["beeverforge.model"] == {"stringValue": "opus"}
    assert dimensions["beeverforge.harness"] == {"stringValue": "claude_code"}
    assert metrics["beeverforge.cost_usd"]["gauge"]["dataPoints"][0]["asDouble"] == 1.5
    assert metrics["beeverforge.num_turns"]["gauge"]["dataPoints"][0]["asDouble"] == 12.0


# ── the header's secret comes from the credential store and reaches no log or payload ──────────

def _file_secret(tmp_path, name: str, value: str):
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    path = directory / name
    path.write_text(value, encoding="utf-8")
    path.chmod(0o600)
    return directory


def test_a_header_secret_is_resolved_through_the_credential_store_and_never_logged(
        monkeypatch, collector, tmp_path, caplog):
    from beeverforge.observability.registry import build_event_sink, build_metrics_sink

    directory = _file_secret(tmp_path, "otel-auth", "Bearer otel-s3cret-value")
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(directory))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "authorization=file:otel-auth")

    with caplog.at_level(logging.DEBUG):
        build_event_sink("otel", path=None).emit(_event())
        assert build_metrics_sink("otel").record(_record()) is True

    assert len(collector.requests) == 2
    assert all(r["headers"]["authorization"] == "Bearer otel-s3cret-value"
               for r in collector.requests)
    assert all(b"otel-s3cret-value" not in r["body"] for r in collector.requests)
    assert "otel-s3cret-value" not in caplog.text


def test_a_refused_or_missing_header_secret_refuses_the_row_by_name(monkeypatch, tmp_path):
    from beeverforge.observability.registry import build_event_sink

    directory = _file_secret(tmp_path, "other-secret", "something-else")
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(directory))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "authorization=file:missing-secret")
    with pytest.raises(ValueError) as raised:
        build_event_sink("otel", path=None)
    assert "authorization" in str(raised.value)
    assert "BEEVERFORGE_OTEL_HEADERS" in str(raised.value)
    assert "something-else" not in str(raised.value)


def test_an_endpoint_carrying_credentials_or_a_query_is_refused(monkeypatch):
    from beeverforge.observability.registry import build_event_sink

    for endpoint in ("http://user:pass@127.0.0.1:4318", "http://127.0.0.1:4318/?token=x",
                     "ftp://127.0.0.1:4318"):
        monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", endpoint)
        with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_ENDPOINT"):
            build_event_sink("otel", path=None)


# ── an export failure is said, never a failure of the job ──────────────────────────────────────

def test_a_collector_that_fails_is_logged_and_costs_nothing(monkeypatch, collector, caplog):
    from beeverforge.observability.registry import build_event_sink, build_metrics_sink

    collector.status = 500
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    with caplog.at_level("WARNING"):
        build_event_sink("otel", path=None).emit(_event())
        assert build_metrics_sink("otel").record(_record()) is False
    assert "500" in caplog.text
    assert "demo" in caplog.text
