"""OpenTelemetry export rows on the observability axes (#271)."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest


class Collector:
    def __init__(self):
        self.requests, self.status = [], 200
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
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

            def log_message(self, *_args):
                return None

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_exc):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def collector():
    with Collector() as running:
        yield running


def _event(**kw):
    from beeverforge.observability.events import JobEvent

    base = dict(ts="2026-12-20T10:00:00+00:00", job_id="#5", ticket_id="#5", kind="error",
                message="the build failed", data={"step": "validate", "code": 2})
    return JobEvent(**{**base, **kw})


def _record(**kw):
    from beeverforge.observability.metrics import MetricRecord

    base = dict(project="demo", ticket="#7", ts="2026-12-20T10:00:00+00:00", kind="agent_run",
                role="executor", model="opus", harness="claude_code", cost_usd=1.5,
                num_turns=12, input_tokens=1000, output_tokens=250)
    return MetricRecord(**{**base, **kw})


def _clear(monkeypatch):
    for name in ("BEEVERFORGE_OTEL_ENDPOINT", "BEEVERFORGE_OTEL_HEADERS",
                 "BEEVERFORGE_EVENT_SINK", "BEEVERFORGE_METRICS_SINK",
                 "BEEVERFORGE_METRICS_TABLE", "BEEVERFORGE_METRICS_DB"):
        monkeypatch.delenv(name, raising=False)


def test_otel_rows_exist_and_an_unknown_kind_still_raises(monkeypatch):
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


def test_nothing_configured_keeps_the_journal_and_metrics_as_before(monkeypatch, tmp_path):
    from beeverforge.observability.events import FileEventSink
    from beeverforge.observability.registry import (
        event_sink_kind,
        journal_for,
        metrics_sink_kind,
    )

    _clear(monkeypatch)
    assert event_sink_kind() == "file" and metrics_sink_kind() == "null"
    assert isinstance(journal_for(tmp_path / "e.jsonl"), FileEventSink)


def test_an_event_exports_as_a_log_record(monkeypatch, collector):
    from beeverforge.observability.registry import build_event_sink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    build_event_sink("otel", path=None).emit(_event())
    [sent] = collector.requests
    assert sent["path"] == "/v1/logs"
    assert sent["headers"]["content-type"] == "application/json"
    logs = sent["json"]["resourceLogs"][0]["scopeLogs"][0]["logRecords"]
    log = logs[0]
    assert log["body"] == {"stringValue": "the build failed"}
    assert log["severityText"] == "ERROR" and log["timeUnixNano"] == "1797760800000000000"
    attrs = {a["key"]: a["value"] for a in log["attributes"]}
    assert attrs["beeverforge.job_id"] == {"stringValue": "#5"}
    assert attrs["beeverforge.ticket_id"] == {"stringValue": "#5"}
    assert attrs["beeverforge.kind"] == {"stringValue": "error"}
    assert json.loads(attrs["beeverforge.data"]["stringValue"]) == {"step": "validate", "code": 2}


def test_a_metric_record_exports_as_metrics(monkeypatch, collector):
    from beeverforge.observability.registry import build_metrics_sink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    assert build_metrics_sink("otel").record(_record()) is True
    [sent] = collector.requests
    assert sent["path"] == "/v1/metrics"
    metrics = {m["name"]: m for m in
               sent["json"]["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]}
    assert {"beeverforge.records", "beeverforge.cost_usd", "beeverforge.num_turns"} <= set(metrics)
    point = metrics["beeverforge.records"]["gauge"]["dataPoints"][0]
    assert point["asInt"] == "1" and point["timeUnixNano"] == "1797760800000000000"
    dims = {a["key"]: a["value"] for a in point["attributes"]}
    for key, value in (("project", "demo"), ("ticket", "#7"), ("kind", "agent_run"),
                       ("role", "executor"), ("model", "opus"), ("harness", "claude_code")):
        assert dims[f"beeverforge.{key}"] == {"stringValue": value}
    assert metrics["beeverforge.cost_usd"]["gauge"]["dataPoints"][0]["asDouble"] == 1.5
    assert metrics["beeverforge.num_turns"]["gauge"]["dataPoints"][0]["asDouble"] == 12.0


def _file_secret(tmp_path, name, value):
    directory = tmp_path / "secrets"
    directory.mkdir(mode=0o700, exist_ok=True)
    directory.chmod(0o700)
    path = directory / name
    path.write_text(value, encoding="utf-8")
    path.chmod(0o600)
    return directory


def test_a_header_secret_is_read_through_the_store_and_not_logged(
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


def test_a_missing_header_secret_refuses_by_name(monkeypatch, tmp_path):
    from beeverforge.observability.registry import build_event_sink

    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(_file_secret(tmp_path, "o", "x")))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "authorization=file:missing")
    with pytest.raises(ValueError) as raised:
        build_event_sink("otel", path=None)
    assert "authorization" in str(raised.value) and "BEEVERFORGE_OTEL_HEADERS" in str(raised.value)


def test_an_endpoint_with_credentials_or_query_is_refused(monkeypatch):
    from beeverforge.observability.registry import build_event_sink

    for endpoint in ("http://user:pass@127.0.0.1:4318", "http://127.0.0.1:4318/?token=x",
                     "ftp://127.0.0.1:4318"):
        monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", endpoint)
        with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_ENDPOINT"):
            build_event_sink("otel", path=None)


def test_a_collector_that_fails_is_logged_and_costs_nothing(monkeypatch, collector, caplog):
    from beeverforge.observability.registry import build_event_sink, build_metrics_sink

    collector.status = 500
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    with caplog.at_level("WARNING"):
        build_event_sink("otel", path=None).emit(_event())
        assert build_metrics_sink("otel").record(_record()) is False
    assert "500" in caplog.text and "demo" in caplog.text


def test_a_failed_event_export_warns_naming_the_collector_and_the_status(
        monkeypatch, collector, caplog):
    from beeverforge.observability.registry import build_event_sink

    collector.status = 503
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    with caplog.at_level("WARNING"):
        build_event_sink("otel", path=None).emit(_event())
    assert "503" in caplog.text and collector.url in caplog.text


def test_the_metrics_row_keeps_no_rows_and_forgets_none(monkeypatch):
    from beeverforge.observability.metrics import ForgettingSink
    from beeverforge.observability.registry import build_metrics_sink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    sink = build_metrics_sink("otel")
    assert isinstance(sink, ForgettingSink)
    assert sink.forget("demo", kind="message") == 0

