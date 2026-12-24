"""The client contract suite opens `GET /api/v1/events` (#37): envelope, order, resume.

The stream here is a double that keeps a journal and honours `Last-Event-ID`, with one fault at a
time; each fault is named by the suite, a healthy stream passes, and a stream with nothing to say is
told apart from one that was checked. The same checks run against a real server in
`tests/test_the_client_suite_runs_against_a_running_server.py`.
"""

from __future__ import annotations

import json

import httpx
import pytest

from beeverforge.conformance import client


def _envelope(number: int, kind: str = "update", **over) -> dict:
    data = {"jobs": {"connected": False, "jobs": None}, "resync": {"conversation": "*"}}.get(
        kind, {"projects": []})
    return {"kind": kind, "id": str(number), "at": "2026-10-12T08:00:00Z", "project": None,
            "data": data, **({"product": "*"} if kind == "resync" else {}), **over}


def _frame(envelope: dict, line: str | None = None) -> list[str]:
    return [f"id: {line or envelope.get('id')}", f"data: {json.dumps(envelope)}", ""]


class _Stream:
    """One connection: the lines it yields."""

    def __init__(self, lines, status=200, kind="text/event-stream"):
        self.lines, self.status_code = lines, status
        self.headers = {"content-type": kind}

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def iter_lines(self):
        for line in self.lines:
            if isinstance(line, Exception):
                raise line
            yield line


class _Journal:
    """A healthy server: a fresh reader is sent the journal as it grows, a resumed one what came
    after its id. `after` is where a fault changes what a resumed reader gets."""

    def __init__(self, *kinds: str, after=None):
        self.events = [_envelope(n, kind) for n, kind in enumerate(kinds, start=101)]
        self.after = after or (lambda events, last: [e for e in events if int(e["id"]) > last])
        self.asked: list[int | None] = []

    def __call__(self, _http, headers):
        last = headers.get("Last-Event-ID")
        self.asked.append(None if last is None else int(last))
        sent = self.events if last is None else self.after(self.events, int(last))
        return _Stream([line for e in sent for line in _frame(e)] + [": hb", ""])


def _run(monkeypatch, stream):
    monkeypatch.setattr(client, "_open_stream", stream)
    report = client.Report()
    with httpx.Client(base_url="http://api.test") as http:
        client._check_stream(http, None, report)
    return report


def _rules(report) -> list[str]:
    return [f.rule for f in report.findings]


def test_a_stream_that_keeps_its_promises_passes_and_says_what_was_checked(monkeypatch):
    journal = _Journal("update", "update", "update", "jobs")

    report = _run(monkeypatch, journal)

    assert report.findings == [], report.findings
    assert report.stream == ("4 event(s) read; resumed: 3 of the 3 after the first came again, "
                             "2 replayed event(s) compared")
    # opened, resumed from the last id, from the first, and from the first of that replay
    assert journal.asked == [None, 104, 101, 102]


def test_a_resume_that_repeats_an_event_fails(monkeypatch):
    report = _run(monkeypatch, _Journal(
        "update", "update", "update",
        after=lambda events, last: [e for e in events if int(e["id"]) >= last]))

    assert _rules(report) == ["client.stream-resume"] and "again" in report.findings[0].detail


def test_a_resume_that_skips_the_event_after_the_cursor_fails(monkeypatch):
    report = _run(monkeypatch, _Journal(
        "update", "update", "update", "update",
        after=lambda events, last: [e for e in events if int(e["id"]) > last + 1]))

    assert _rules(report) == ["client.stream-resume"], report.findings
    assert "[104]" in report.findings[0].detail


def test_a_jobs_snapshot_told_to_one_connection_alone_is_not_a_loss(monkeypatch):
    """A resumed stream with no later jobs event is told the jobs as they stand, under its own id."""
    own = iter(range(200, 210))

    def after(events, last):
        return [e for e in events if int(e["id"]) > last] + [_envelope(next(own), "jobs")]

    report = _run(monkeypatch, _Journal("update", "update", "update", after=after))

    assert report.findings == [], report.findings


@pytest.mark.parametrize(("lines", "rule"), [
    (_frame({**_envelope(101), "kind": "invented"}), "client.stream-envelope"),
    (_frame({k: v for k, v in _envelope(101).items() if k != "at"}), "client.stream-envelope"),
    (["id: 101", "data: not json", ""], "client.stream-envelope"),
    (_frame(_envelope(101), line="999"), "client.stream-envelope"),
    (_frame(_envelope(102)) + _frame(_envelope(101)), "client.stream-order"),
    (["event: ended", 'data: {"why": "signed_out"}', ""], "client.stream"),
    ([httpx.ReadTimeout("silent")], "client.stream"),
], ids=["unknown-kind", "no-time", "not-json", "id-line", "order", "ended", "silent"])
def test_a_broken_frame_or_connection_is_named(monkeypatch, lines, rule):
    report = _run(monkeypatch, lambda _http, _headers: _Stream([*lines, ": hb", ""]))

    assert rule in _rules(report), report.findings


def test_an_answer_that_is_not_a_stream_is_named(monkeypatch):
    report = _run(monkeypatch, lambda *_: _Stream([], status=404, kind="application/json"))

    assert _rules(report) == ["client.stream"] and "404" in report.findings[0].detail
    assert report.stream.startswith("not checked")


def test_a_credential_that_may_not_open_the_stream_is_said_and_is_no_finding(monkeypatch):
    report = _run(monkeypatch, lambda *_: _Stream([], status=403))

    assert report.findings == [] and "403" in report.stream


def test_a_stream_with_nothing_to_say_ends_after_a_few_keepalives_and_says_so(monkeypatch):
    def keepalives():
        while True:  # a real stream never ends; the suite has to
            yield ": hb"
            yield ""

    report = _run(monkeypatch, lambda *_: _Stream(keepalives()))

    assert report.findings == []
    assert report.stream.startswith("nothing to stream")
    assert "not checked" in report.stream


@pytest.mark.parametrize("line", [": hb", "ignored: a field"], ids=["keepalives", "noise"])
def test_one_connection_is_bounded_whatever_it_sends(monkeypatch, line):
    clock = iter(range(1000))
    monkeypatch.setattr(client.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(client, "STREAM_QUIET", 10_000)

    def forever():
        while True:
            yield line

    report = _run(monkeypatch, lambda *_: _Stream(forever()))

    assert report.stream.startswith("nothing to stream")


def test_a_stream_that_never_stops_sending_is_read_up_to_a_bound(monkeypatch):
    def forever():
        n = 0
        while True:
            n += 1
            yield from _frame(_envelope(n))

    monkeypatch.setattr(client, "_open_stream", lambda *_: _Stream(forever()))
    with httpx.Client(base_url="http://api.test") as http:
        read = client._read_stream(http, None, None, client.Report())

    assert len(read.events) == client.STREAM_EVENTS


def test_a_resync_is_said_as_not_checked(monkeypatch):
    report = _run(monkeypatch, _Journal(
        "update", "update", "update",
        after=lambda _events, _last: [_envelope(500, "resync")]))

    assert report.findings == [] and "resync" in report.stream and "not checked" in report.stream
