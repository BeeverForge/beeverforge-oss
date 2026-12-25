"""The transport of the forwarded rows (#507): off by default, only the allowlist on the wire, the
credential nowhere but its header, nothing lost while the collector is down, a bounded outbox, and
a job that a hanging collector cannot hold. A loopback stand-in, or a fake; no real waits."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from beeverforge import doctor
from beeverforge.lifecycle.record import KIND as CARD_TRANSITION
from beeverforge.observability import forward_sender, forwarding, otel
from beeverforge.observability.metrics import KeyedSink, MetricRecord, ReadableSink
from beeverforge.observability.registry import deployment_metrics_sink

TOKEN = "collector-secret-5f1c9a"
TITLE = "Ada Lovelace's invoice export is broken"
WHY = "she said the totals are wrong for her biggest customer"


class Collector:
    """A stand-in collector on loopback; `status` is what it answers."""

    def __init__(self) -> None:
        self.status = 200
        self.requests: list[tuple[str, dict, bytes]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.requests.append((self.path, dict(self.headers), body))
                self.send_response(outer.status)
                if 300 <= outer.status < 400:
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/rows"

    def rows(self) -> list[dict]:
        return [row for _p, _h, body in self.requests for row in json.loads(body)["rows"]]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture(autouse=True)
def _environment(monkeypatch, tmp_path):
    for name in ("BEEVERFORGE_FORWARD_ENDPOINT", "BEEVERFORGE_FORWARD_TOKEN",
                 "BEEVERFORGE_FORWARD_OUTBOX", "BEEVERFORGE_FORWARD_MAX_ROWS",
                 "BEEVERFORGE_CREDENTIAL_STORE", "BEEVERFORGE_METRICS_TABLE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    yield
    forward_sender.stop()


@pytest.fixture
def collector(monkeypatch):
    stand_in = Collector()
    monkeypatch.setenv("BEEVERFORGE_FORWARD_ENDPOINT", stand_in.url)
    monkeypatch.setenv("BEEVERFORGE_FORWARD_TOKEN", TOKEN)
    yield stand_in
    stand_in.close()


@pytest.fixture
def by_hand(monkeypatch):
    """No background thread: the test sends, one batch or one step at a time."""
    monkeypatch.setattr(forward_sender, "start", lambda: None)


def _job(ticket: str = "7", **more) -> MetricRecord:
    return MetricRecord(project="acme", ticket=ticket, ts="2026-01-02T03:04:05+00:00",
                        kind="job", role="_job_", state="merged", title=TITLE,
                        pr_url="https://forge.example/pull/1", repair_passes=0, **more)


def _write_a_job_and_a_card_row() -> None:
    sink = deployment_metrics_sink()
    assert sink.record(_job())
    assert sink.record_if_absent(MetricRecord(
        project="acme", ticket="7", ts="2026-01-02T03:04:06+00:00", kind=CARD_TRANSITION,
        extra={"event": "park", "why": WHY, "by": "ada", "before": "doing", "after": "parked",
               "facts": {"title": TITLE}, "event_id": "e-1", "effects": ["comment"]}),
        key="card#7#00000001")


def _waiting() -> int:
    with sqlite3.connect(forward_sender.outbox_path()) as conn:
        return conn.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]


def test_off_by_default_nothing_is_kept_or_sent(monkeypatch):
    _write_a_job_and_a_card_row()
    forward_sender.start()

    assert forward_sender.send_batch(lambda rows: pytest.fail("sent while off")) == (0, "")
    assert forward_sender._running is None
    assert not forward_sender.outbox_path().exists()
    assert "record" not in vars(deployment_metrics_sink())


def test_only_the_allowlist_reaches_the_wire_and_the_local_store_keeps_the_text(
        collector, by_hand):
    _write_a_job_and_a_card_row()

    assert forward_sender.send_batch() == (2, "")

    ((path, headers, body),) = collector.requests
    assert path == "/rows"
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert json.loads(body)["version"] == 1
    for text in (TITLE, WHY, "ada", "pr_url", "facts", TOKEN):
        assert text.encode() not in body
    job, card = (entry["row"] for entry in collector.rows())
    assert set(job) <= set(forwarding.JOB_FIELDS) and job["repair_passes"] == 0
    assert set(card) == {"project", "ticket", "ts", "kind", "event", "before", "after", "effects"}
    # the deployment's own store still holds what the panel shows
    stored = deployment_metrics_sink().scan()
    assert {r.get("title") for r in stored if r["kind"] == "job"} == {TITLE}
    assert [r["extra"]["why"] for r in stored if r["kind"] == CARD_TRANSITION] == [WHY]


def test_the_tapped_sink_keeps_every_capability(collector, by_hand):
    sink = deployment_metrics_sink()

    assert isinstance(sink, KeyedSink) and isinstance(sink, ReadableSink)
    assert forward_sender.tap(sink).record is sink.record


def test_a_row_the_store_did_not_take_is_not_forwarded(collector, by_hand):
    _write_a_job_and_a_card_row()
    sink = deployment_metrics_sink()

    assert not sink.record_if_absent(_job(), key="card#7#00000001")

    assert _waiting() == 2


def test_a_collector_down_then_back_loses_nothing_and_repeats_only_an_id(collector, by_hand):
    _write_a_job_and_a_card_row()
    collector.status = 503
    sent, why = forward_sender.send_batch()
    assert sent == 0 and "503" in why
    refused = [entry["id"] for entry in collector.rows()]
    collector.requests.clear()
    collector.status = 204

    # a restart reads the same file: nothing of the outbox lives in the process
    assert forward_sender.Sender().step() == forward_sender.IDLE_SECONDS

    assert [entry["id"] for entry in collector.rows()] == refused
    assert len(set(refused)) == 2 and _waiting() == 0
    # the same row recorded again has the same id
    deployment_metrics_sink().record(_job())
    forward_sender.send_batch()
    assert collector.rows()[-1]["id"] == refused[0]


def test_the_retry_backs_off_and_recovers(collector, by_hand):
    _write_a_job_and_a_card_row()
    answers = iter(["down"] * 8 + [""])
    sender = forward_sender.Sender(post=lambda rows: next(answers))

    delays = [sender.step() for _ in range(9)]

    assert delays == [5, 10, 20, 40, 80, 160, 300, 300, forward_sender.IDLE_SECONDS]


def test_at_the_bound_the_oldest_go_and_the_count_is_said(collector, by_hand, monkeypatch,
                                                          caplog):
    monkeypatch.setenv("BEEVERFORGE_FORWARD_MAX_ROWS", "2")
    sink = deployment_metrics_sink()
    with caplog.at_level(logging.WARNING):
        for ticket in ("1", "2", "3", "4"):
            sink.record(_job(ticket))

    assert "BEEVERFORGE_FORWARD_ROWS_DROPPED dropped=1 total=2" in caplog.text
    assert "2 row(s) wait, 2 lost" in forward_sender.doctor_line()[1]
    collector.requests.clear()
    forward_sender.send_batch()
    assert [entry["row"]["ticket"] for entry in collector.rows()] == ["3", "4"]


def test_a_redirect_is_not_followed(collector, by_hand):
    _write_a_job_and_a_card_row()
    collector.status = 307

    sent, why = forward_sender.send_batch()

    assert sent == 0 and "307" in why and _waiting() == 2
    assert [path for path, _h, _b in collector.requests] == ["/rows"]


@pytest.mark.parametrize("endpoint", [
    "http://collector.example.com/rows", "ftp://127.0.0.1/rows", "https://u:p@example.com/rows",
    "https://example.com/rows?key=1", "https://example.com:port/rows"])
def test_an_address_that_would_leak_is_refused_and_the_rows_wait(
        endpoint, collector, by_hand, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_FORWARD_ENDPOINT", endpoint)
    _write_a_job_and_a_card_row()

    sent, why = forward_sender.send_batch()

    assert sent == 0 and "BEEVERFORGE_FORWARD_ENDPOINT" in why and endpoint not in why
    assert not collector.requests and _waiting() == 2


@pytest.mark.parametrize("token", [TOKEN, f"{TOKEN}\nX-Evil: 1", f"{TOKEN}é"])
def test_the_credential_is_in_no_log_or_refusal(token, collector, by_hand, monkeypatch, caplog):
    monkeypatch.setenv("BEEVERFORGE_FORWARD_TOKEN", token)
    _write_a_job_and_a_card_row()
    collector.status = 401

    with caplog.at_level(logging.DEBUG):
        forward_sender.Sender().step()
        line = forward_sender.doctor_line()

        def quoting(*_a, **_kw):   # a library that quotes the header in its error
            raise ValueError(f"Invalid header value {token!r}")

        monkeypatch.setattr(forward_sender, "post_json", quoting)
        _sent, why = forward_sender.send_batch()

    assert why
    assert TOKEN not in caplog.text + why + "".join(map(str, line))
    assert _waiting() == 2


def test_no_credential_sends_nothing(collector, by_hand, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_FORWARD_TOKEN")
    _write_a_job_and_a_card_row()

    sent, why = forward_sender.send_batch()

    assert sent == 0 and "BEEVERFORGE_FORWARD_TOKEN" in why and not collector.requests


def test_a_hanging_collector_does_not_hold_the_job(collector, monkeypatch):
    entered, release = threading.Event(), threading.Event()

    def hangs(*_a, **_kw):
        entered.set()
        release.wait(30)

    monkeypatch.setattr(forward_sender, "post_json", hangs)
    try:
        _write_a_job_and_a_card_row()
        assert entered.wait(30), "the sender never ran"
        # the collector still holds the first request, and the job goes on recording
        assert deployment_metrics_sink().record(_job("8"))
        assert not release.is_set()
    finally:
        release.set()


def test_an_outbox_that_cannot_be_written_does_not_fail_the_job(collector, by_hand, monkeypatch,
                                                               tmp_path):
    monkeypatch.setenv("BEEVERFORGE_FORWARD_OUTBOX", str(tmp_path))

    assert deployment_metrics_sink().record(_job())


def test_doctor_says_off_on_and_unreachable_without_the_credential(monkeypatch, by_hand):
    ok, message, _ = forward_sender.doctor_line()
    assert ok and "forwarding is off" in message
    stand_in = Collector()
    monkeypatch.setenv("BEEVERFORGE_FORWARD_ENDPOINT", stand_in.url)
    monkeypatch.setenv("BEEVERFORGE_FORWARD_TOKEN", TOKEN)
    _write_a_job_and_a_card_row()

    ok, message, _ = forward_sender.doctor_line()
    assert ok and "the collector answers" in message and "2 row(s) wait, 0 lost" in message
    stand_in.status = 500
    ok, message, _ = forward_sender.doctor_line()
    stand_in.close()

    assert ok and "NOT sending" in message and "500" in message and TOKEN not in message
    assert doctor._forwarding_probe()[0]


def test_a_command_that_exits_tries_once(collector, by_hand):
    _write_a_job_and_a_card_row()

    forward_sender.flush()

    assert len(collector.rows()) == 2 and _waiting() == 0


def test_the_otel_sink_sends_no_title():
    assert TITLE not in json.dumps(otel.metrics_payload(_job()))


def test_the_otel_sink_sends_a_card_records_transition_and_not_its_words():
    row = MetricRecord(project="acme", ticket="7", ts="2026-01-02T03:04:05+00:00",
                       kind="card_transition", extra={
        "event": "started", "after": "running", "why": "the client's own words",
        "facts": {"title": TITLE}, "by": "maple"})

    sent = json.dumps(otel.metrics_payload(row))

    assert "started" in sent and "running" in sent
    assert "the client's own words" not in sent and TITLE not in sent and "maple" not in sent


def test_a_row_that_cannot_be_decoded_is_set_aside_and_the_rest_are_sent(collector, by_hand,
                                                                        monkeypatch, caplog):
    monkeypatch.setattr(forward_sender, "_set_aside", set())
    monkeypatch.setattr(forward_sender, "BATCH_ROWS", 2)
    with sqlite3.connect(forward_sender.outbox_path()) as conn:
        conn.executescript(forward_sender._SCHEMA)
        conn.executemany("INSERT INTO outbox (id, row) VALUES (?, ?)",
                         [("cut", '{"project": "ac'), ("bytes", b"\xff\xfe\x00")])
    _write_a_job_and_a_card_row()

    with caplog.at_level(logging.WARNING):
        assert forward_sender.send_batch() == (2, "")
        assert forward_sender.send_batch() == (0, "")

    assert [entry["row"]["kind"] for entry in collector.rows()] == ["job", CARD_TRANSITION]
    assert _waiting() == 2      # the two are still there
    assert caplog.text.count("BEEVERFORGE_FORWARD_ROW_SET_ASIDE id=cut ") == 1
    assert caplog.text.count("BEEVERFORGE_FORWARD_ROW_SET_ASIDE id=bytes ") == 1
