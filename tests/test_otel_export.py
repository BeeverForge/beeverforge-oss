"""OpenTelemetry export rows on the observability axes (#271): a copy beside the deployment's own
store and journal, of numbers and codes alone, that costs a job nothing."""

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


@pytest.fixture(autouse=True)
def outbox(monkeypatch, tmp_path):
    """A queue of this test's own: what another test left waiting is not read here, and a failing
    collector is said from the first time."""
    from beeverforge.observability import otel

    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr(otel, "_OUTBOX", otel._Outbox())


@pytest.fixture
def collector():
    with Collector() as running:
        yield running


def _sent(collector) -> list[dict]:
    from beeverforge.observability import otel

    assert otel._OUTBOX.flush(10), "the queue did not empty"
    return collector.requests


def _events(tmp_path):
    from beeverforge.observability.registry import build_event_sink

    return build_event_sink("otel", path=tmp_path / "job.jsonl")


def _store(tmp_path):
    from beeverforge.observability.registry import build_metrics_sink

    return build_metrics_sink("otel", path=str(tmp_path / "metrics.db"))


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
        build_metrics_sink("otel", path="unused.db")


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


def test_an_event_is_kept_in_the_journal_and_its_codes_are_exported(
        monkeypatch, collector, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    sink = _events(tmp_path)
    sink.emit(_event())
    sink.emit(_event(kind="state", message="merged", data={"reason": "the client asked for it"}))
    sink.emit(_event(kind="state", message="some words of a person"))

    sent = _sent(collector)
    assert [r["path"] for r in sent] == ["/v1/logs"] * 3
    assert sent[0]["headers"]["content-type"] == "application/json"
    logs = [r["json"]["resourceLogs"][0]["scopeLogs"][0]["logRecords"][0] for r in sent]
    assert logs[0]["severityText"] == "ERROR" and logs[0]["timeUnixNano"] == "1797760800000000000"
    said = [{a["key"]: a["value"]["stringValue"] for a in log["attributes"]} for log in logs]
    known = {"beeverforge.ts": "2026-12-20T10:00:00+00:00", "beeverforge.job_id": "#5",
             "beeverforge.ticket_id": "#5"}
    assert said == [{**known, "beeverforge.kind": "error"},
                    {**known, "beeverforge.kind": "state", "beeverforge.state": "merged"},
                    {**known, "beeverforge.kind": "state"}]
    assert [log["body"]["stringValue"] for log in logs] == ["error", "merged", "state"]
    kept = [json.loads(line) for line in (tmp_path / "job.jsonl").read_text().splitlines()]
    assert [e["message"] for e in kept] == ["the build failed", "merged", "some words of a person"]


def test_a_row_is_kept_in_the_store_and_its_numbers_are_exported(
        monkeypatch, collector, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    store = _store(tmp_path)
    assert store.record(_record()) is True
    [sent] = _sent(collector)
    assert sent["path"] == "/v1/metrics"
    metrics = {m["name"]: m for m in
               sent["json"]["resourceMetrics"][0]["scopeMetrics"][0]["metrics"]}
    assert set(metrics) == {"beeverforge.records", "beeverforge.cost_usd", "beeverforge.num_turns",
                            "beeverforge.input_tokens", "beeverforge.output_tokens"}
    point = metrics["beeverforge.records"]["gauge"]["dataPoints"][0]
    assert point["asInt"] == "1" and point["timeUnixNano"] == "1797760800000000000"
    assert {a["key"]: a["value"]["stringValue"] for a in point["attributes"]} == {
        "beeverforge.project": "demo", "beeverforge.ticket": "#7",
        "beeverforge.ts": "2026-12-20T10:00:00+00:00", "beeverforge.kind": "agent_run",
        "beeverforge.role": "executor", "beeverforge.model": "opus",
        "beeverforge.harness": "claude_code"}
    assert metrics["beeverforge.cost_usd"]["gauge"]["dataPoints"][0]["asDouble"] == 1.5
    assert metrics["beeverforge.num_turns"]["gauge"]["dataPoints"][0]["asDouble"] == 12.0
    assert [r["ticket"] for r in store.records_of_kind("demo", "agent_run")] == ["#7"]


def test_a_persons_words_are_stored_and_never_sent(monkeypatch, collector, tmp_path):
    """The metrics store holds the conversations and the cards' records too."""
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    store = _store(tmp_path)
    words = "the client wants the invoice list by Friday"
    store.record(_record(kind="message", role="", extra={"text": words}))
    store.record(_record(kind="job", role="_job_", title=words, state="merged",
                         pr_url="https://forge.example/pull/9", extra={"ending": True}))
    assert store.record_if_absent(_record(
        kind="card_transition", role="", ticket="8",
        extra={"event": "merged", "before": "running", "after": "done", "why": words, "by": "ana",
               "effects": ["Close:delivered"], "facts": {"title": words}}), key="card#8#1") is True
    assert store.record_if_absent(_record(kind="card_transition", ticket="8"),
                                  key="card#8#1") is False

    sent = _sent(collector)
    assert len(sent) == 2, "the message, and the write the store refused, are not sent"
    assert not any(b"Friday" in r["body"] or b"ana" in r["body"] or b"pull/9" in r["body"]
                   for r in sent)
    job, card = ({a["key"]: a["value"] for a in r["json"]["resourceMetrics"][0]["scopeMetrics"][0]
                  ["metrics"][0]["gauge"]["dataPoints"][0]["attributes"]} for r in sent)
    assert job["beeverforge.ending"] == {"boolValue": True}
    assert job["beeverforge.state"] == {"stringValue": "merged"}
    assert card["beeverforge.effects"] == {"stringValue": "Close:delivered"}
    assert [r["extra"]["text"] for r in store.records_of_kind("demo", "message")] == [words]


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
    directory = _file_secret(tmp_path, "otel-auth", "Bearer otel-s3cret-value")
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(directory))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "authorization=file:otel-auth")
    with caplog.at_level(logging.DEBUG):
        _events(tmp_path).emit(_event())
        assert _store(tmp_path).record(_record()) is True
        sent = _sent(collector)
    assert len(sent) == 2
    assert all(r["headers"]["authorization"] == "Bearer otel-s3cret-value" for r in sent)
    assert all(b"otel-s3cret-value" not in r["body"] for r in sent)
    assert "otel-s3cret-value" not in caplog.text


def test_a_missing_header_secret_sends_nothing_and_the_store_goes_on(
        monkeypatch, collector, tmp_path, caplog):
    monkeypatch.setenv("BEEVERFORGE_CREDENTIAL_DIR", str(_file_secret(tmp_path, "o", "x")))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "authorization=file:missing")
    store = _store(tmp_path)
    with caplog.at_level("WARNING"):
        assert store.record(_record()) is True
        assert _sent(collector) == []
    assert "authorization" in caplog.text and "file:missing" in caplog.text
    assert len(store.records_of_kind("demo", "agent_run")) == 1


def test_a_header_entry_that_is_not_a_reference_is_refused_without_its_words(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    monkeypatch.setenv("BEEVERFORGE_OTEL_HEADERS", "x=file:a,Bearer pasted-s3cret")
    with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_HEADERS: entry 2") as raised:
        _events(tmp_path)
    assert "pasted-s3cret" not in str(raised.value)


def test_an_endpoint_with_credentials_or_query_is_refused(monkeypatch, tmp_path):
    for endpoint in ("http://user:pass@127.0.0.1:4318", "http://127.0.0.1:4318/?token=x",
                     "ftp://127.0.0.1:4318", "http://collector.example:4318"):
        monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", endpoint)
        with pytest.raises(ValueError, match="BEEVERFORGE_OTEL_ENDPOINT"):
            _events(tmp_path)


def test_a_collector_that_refuses_is_said_once_a_minute_and_costs_no_row(
        monkeypatch, collector, tmp_path, caplog):
    collector.status = 503
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", collector.url)
    store = _store(tmp_path)
    with caplog.at_level("WARNING", logger="beeverforge.otel"):
        for number in range(5):
            assert store.record(_record(ticket=f"#{number}")) is True
        assert len(_sent(collector)) == 5
    [said] = [r.getMessage() for r in caplog.records if r.name == "beeverforge.otel"]
    assert "503" in said and collector.url in said
    assert len(store.records_of_kind("demo", "agent_run")) == 5


def test_a_collector_that_never_answers_does_not_hold_the_job(monkeypatch, tmp_path):
    """The post waits in the sending thread; past the queue's bound a copy is dropped."""
    from beeverforge.observability import otel

    let_go, asked = threading.Event(), threading.Event()

    def never(*_a):
        asked.set()
        let_go.wait(20)

    monkeypatch.setattr(otel, "_post", never)
    monkeypatch.setattr(otel, "_OUTBOX", otel._Outbox(waiting=2))
    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:4318")
    sink = _events(tmp_path)
    try:
        for _ in range(50):
            sink.emit(_event())
        assert asked.wait(10) and not let_go.is_set()
        assert len((tmp_path / "job.jsonl").read_text().splitlines()) == 50
        assert otel._OUTBOX.flush(0) is False
    finally:
        let_go.set()


def test_the_store_an_exporting_deployment_keeps_can_be_forgotten(monkeypatch, tmp_path):
    from beeverforge.observability.metrics import ForgettingSink

    monkeypatch.setenv("BEEVERFORGE_OTEL_ENDPOINT", "http://127.0.0.1:9")
    store = _store(tmp_path)
    assert isinstance(store, ForgettingSink)
    store.record(_record(kind="message"))
    assert store.forget("demo", kind="message") == 1
    assert store.records_of_kind("demo", "message") == []
