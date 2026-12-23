"""The OpenTelemetry rows of the event and metrics axes (#271), over OTLP/HTTP JSON: `event.otel`
posts to `<endpoint>/v1/logs`, `metrics.otel` to `<endpoint>/v1/metrics`.

BESIDE THE DEPLOYMENT'S OWN STORE, NEVER IN ITS PLACE. The metrics store holds the cards' records
and the conversations, and the journal is what the panel and the retry read: a row that only sent
them away would lose both. So `metrics.otel` keeps every row in the SQLite file and `event.otel`
every event in the job's journal, exactly as `sqlite` and `tee` do, and a copy is sent.

NUMBERS AND CODES, NEVER A TEXT (#507). A metric row leaves as `forwarding.forward_row` builds it,
from an allowlist per kind: no title, no reason, no conversation. An event leaves as its time, its
job, its kind and, for a state, the state; its message and its data stay in the journal.

SENDING COSTS A JOB NOTHING. The caller puts the payload in a bounded queue and goes on; one thread
posts. A collector that is slow, down or refuses costs the copies it did not take, which are said
in the log at most once a minute. A copy may arrive twice (a retried step says its events again)."""

from __future__ import annotations

import atexit
import http.client
import ipaddress
import json
import logging
import os
import queue
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urlsplit

from beeverforge import __version__
from beeverforge.contracts.state import JobState
from beeverforge.observability.events import _never_raises
from beeverforge.observability.forwarding import forward_row
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

log = logging.getLogger("beeverforge.otel")

ENDPOINT_ENV = "BEEVERFORGE_OTEL_ENDPOINT"
HEADERS_ENV = "BEEVERFORGE_OTEL_HEADERS"
DEFAULT_TIMEOUT_SECONDS = 5.0
#: How many payloads wait for the collector; past it a new one is dropped and counted.
MAX_WAITING = 2_000
#: How often a failing collector is said, and how long a process that ends waits for the rest.
SAID_EVERY_SECONDS = 60.0
FLUSH_AT_EXIT_SECONDS = 3.0

_HEADER_NAME = re.compile(r"^[A-Za-z0-9-]+$")
_LOOPBACK_NAMES = frozenset({"localhost"})
#: The unit of a forwarded number; one with no line here is a plain count.
_UNITS = {
    "cost_usd": "USD", "total_cost_usd": "USD", "wall_s": "s",
    "input_tokens": "{token}", "output_tokens": "{token}", "cache_read_tokens": "{token}",
    "cache_creation_tokens": "{token}", "prompt_chars": "{char}",
}
_STATES = frozenset(state.value for state in JobState)


class OtelExportError(RuntimeError):
    """The collector did not accept one export; its sentence names the status, never a header."""


def _loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _endpoint() -> str:
    said = (os.environ.get(ENDPOINT_ENV) or "").strip()
    if not said:
        raise ValueError(f"{ENDPOINT_ENV} is not set: it names the OTLP/HTTP collector endpoint")
    parts = urlsplit(said)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host:
        raise ValueError(f"{ENDPOINT_ENV} is not an http(s) address")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError(f"{ENDPOINT_ENV} carries userinfo, a query or a fragment")
    if parts.scheme == "http" and not _loopback(host):
        raise ValueError(f"{ENDPOINT_ENV} is plain http to another machine — give its https")
    return said.rstrip("/")


def _signal_url(endpoint: str, signal: str) -> str:
    parts = urlsplit(endpoint)
    path = parts.path.rstrip("/")
    for known in ("logs", "metrics"):
        suffix = f"/v1/{known}"
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    if path.endswith("/v1"):
        path = path[:-3]
    return f"{parts.scheme}://{parts.netloc}{path}/v1/{signal}"


def _header_references() -> tuple[tuple[str, str], ...]:
    """`(header, credential reference)` as the deployment names them. The shape is judged here,
    where the sink is built; the secret is read by whoever sends (`_header_values`)."""
    raw = (os.environ.get(HEADERS_ENV) or "").strip()
    out: list[tuple[str, str]] = []
    for number, entry in enumerate((e.strip() for e in raw.split(",") if e.strip()), 1):
        name, sep, reference = (p.strip() for p in entry.partition("="))
        if not sep or not _HEADER_NAME.fullmatch(name) or not reference:
            # by its place, never its words: what is badly written may be a pasted secret
            raise ValueError(f"{HEADERS_ENV}: entry {number} is not `Header=credential-reference`")
        out.append((name, reference))
    return tuple(out)


def _header_values(references: tuple[tuple[str, str], ...]) -> dict[str, str]:
    """Each header with the secret its reference names, read through the credential store at every
    send, so a rotated secret is used. Refused or empty, NOTHING is sent."""
    from beeverforge.adapters.credential_store import registry as credential_store

    out: dict[str, str] = {}
    for name, reference in references:
        found = credential_store.look(reference, quiet=True)
        if found.refused:
            raise OtelExportError(f"the header {name!r} names {reference!r}, which the credential "
                                  f"store refused: {found.refused}")
        value = (found.value or "").strip()
        if not value:
            raise OtelExportError(f"the header {name!r} names {reference!r}, which holds no secret")
        if "\r" in value or "\n" in value:
            raise OtelExportError(f"the header {name!r} resolved to a value carrying a line break")
        out[name] = value
    return out


def _post(url: str, payload: dict, headers: dict[str, str], timeout: float) -> None:
    parts = urlsplit(url)
    connection_cls = (http.client.HTTPSConnection if parts.scheme == "https"
                      else http.client.HTTPConnection)
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode()
    connection = connection_cls(parts.hostname, parts.port, timeout=timeout)
    try:
        connection.request("POST", parts.path or "/", body=body,
                           headers={"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        response.read(4096)
        if not 200 <= response.status < 300:
            raise OtelExportError(f"HTTP {response.status}")
    finally:
        connection.close()


def _unix_nano(ts: str) -> str:
    try:
        when = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        when = datetime.now(UTC)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return str(int(when.timestamp() * 1_000_000_000))


def _resource() -> dict:
    return {"attributes": [
        {"key": "service.name", "value": {"stringValue": "beeverforge"}},
        {"key": "service.version", "value": {"stringValue": __version__}},
    ]}


def _scope(name: str) -> dict:
    return {"name": name, "version": __version__}


def _attribute(field: str, value) -> dict:
    said = ({"boolValue": value} if isinstance(value, bool)
            else {"stringValue": ",".join(map(str, value)) if isinstance(value, (list, tuple))
                  else str(value)})
    return {"key": f"beeverforge.{field}", "value": said}


def event_payload(event) -> dict:
    """One event as a log record: when, which job, what kind and, for a state, which. Its message
    and its data name files, commands and people's words, and stay in the journal."""
    severity = {"error": (17, "ERROR"), "warning": (13, "WARN")}.get(event.kind, (9, "INFO"))
    said = {"ts": event.ts, "job_id": event.job_id, "ticket_id": event.ticket_id,
            "kind": event.kind}
    if event.kind == "state" and event.message in _STATES:
        said["state"] = event.message
    return {"resourceLogs": [{
        "resource": _resource(),
        "scopeLogs": [{"scope": _scope("beeverforge.journal"), "logRecords": [{
            "timeUnixNano": _unix_nano(event.ts),
            "observedTimeUnixNano": _unix_nano(event.ts),
            "severityNumber": severity[0], "severityText": severity[1],
            "body": {"stringValue": said.get("state") or str(event.kind)},
            "attributes": [_attribute(field, value) for field, value in said.items()],
        }]}],
    }]}


def metrics_payload(rec) -> dict | None:
    """One stored row as gauges: a `beeverforge.records` of 1 and one per number the row holds, each
    with the row's codes as attributes. None for a row that does not leave the deployment."""
    row = forward_row(rec)
    if row is None:
        return None
    numbers = {f: v for f, v in row.items()
               if isinstance(v, (int, float)) and not isinstance(v, bool)}
    point = {"timeUnixNano": _unix_nano(row.get("ts", "")),
             "attributes": [_attribute(f, v) for f, v in row.items()
                            if f not in numbers and v not in (None, "", [], ())]}
    metrics = [{"name": "beeverforge.records", "unit": "1",
                "gauge": {"dataPoints": [{**point, "asInt": "1"}]}}]
    metrics += [{"name": f"beeverforge.{field}", "unit": _UNITS.get(field, "1"),
                 "gauge": {"dataPoints": [{**point, "asDouble": float(value)}]}}
                for field, value in numbers.items()]
    return {"resourceMetrics": [{
        "resource": _resource(),
        "scopeMetrics": [{"scope": _scope("beeverforge.metrics"), "metrics": metrics}],
    }]}


@dataclass(frozen=True)
class _Parcel:
    url: str
    payload: dict
    headers: tuple[tuple[str, str], ...]
    timeout: float


class _Outbox:
    """The process's one queue to the collector and the one thread that empties it."""

    def __init__(self, waiting: int = MAX_WAITING) -> None:
        self._waiting: queue.Queue[_Parcel] = queue.Queue(maxsize=waiting)
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._lost, self._said_at = 0, 0.0

    def put(self, parcel: _Parcel) -> None:
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._send_all, daemon=True,
                                                name="beeverforge-otel")
                self._thread.start()
        try:
            self._waiting.put_nowait(parcel)
        except queue.Full:
            self._lose(parcel, f"{self._waiting.maxsize} payloads already wait for it")

    def _send_all(self) -> None:
        while True:
            parcel = self._waiting.get()
            try:
                _post(parcel.url, parcel.payload, _header_values(parcel.headers), parcel.timeout)
            except (OtelExportError, OSError) as exc:
                self._lose(parcel, str(exc)[:200] or type(exc).__name__)
            except Exception as exc:  # noqa: BLE001 — its words may carry a header: its kind only
                self._lose(parcel, type(exc).__name__)
            finally:
                self._waiting.task_done()

    def _lose(self, parcel: _Parcel, why: str) -> None:
        with self._lock:
            self._lost += 1
            now = time.monotonic()
            if self._said_at and now - self._said_at < SAID_EVERY_SECONDS:
                return
            lost, self._lost, self._said_at = self._lost, 0, now
        parts = urlsplit(parcel.url)
        log.warning("BEEVERFORGE_OTEL_NOT_SENT %d payload(s) did not reach the OpenTelemetry "
                    "collector %s://%s%s: %s", lost, parts.scheme, parts.netloc, parts.path, why)

    def flush(self, seconds: float) -> bool:
        """Wait until everything put so far was sent or lost; False when `seconds` ran out."""
        until = time.monotonic() + seconds
        while self._waiting.unfinished_tasks:
            if time.monotonic() >= until:
                return False
            time.sleep(0.01)
        return True


_OUTBOX = _Outbox()
# a box's program ends with its job: what it said last is what the collector would never see
atexit.register(_OUTBOX.flush, FLUSH_AT_EXIT_SECONDS)


class OtelEventSink:
    """The copy alone; the registry puts it beside the journal (`registry._otel_event`)."""

    def __init__(self, *, endpoint: str, headers: tuple[tuple[str, str], ...] = (),
                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._url, self._headers, self._timeout = _signal_url(endpoint, "logs"), headers, timeout

    @classmethod
    def from_environment(cls) -> OtelEventSink:
        return cls(endpoint=_endpoint(), headers=_header_references())

    @_never_raises
    def emit(self, event) -> None:
        _OUTBOX.put(_Parcel(self._url, event_payload(event), self._headers, self._timeout))


class OtelMetricsSink(SqliteMetricsSink):
    """The deployment's SQLite store, each row it takes also sent. A row that did not land is not
    sent, and one that could not be sent stays in the store."""

    def __init__(self, path, *, endpoint: str, headers: tuple[tuple[str, str], ...] = (),
                 export_timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        super().__init__(path)
        self._url, self._headers = _signal_url(endpoint, "metrics"), headers
        self._export_timeout = export_timeout

    @classmethod
    def from_environment(cls, path) -> OtelMetricsSink:
        return cls(path, endpoint=_endpoint(), headers=_header_references())

    def record(self, rec) -> bool:
        return self._sent(rec, super().record(rec))

    def record_if_absent(self, rec, *, key: str) -> bool:
        return self._sent(rec, super().record_if_absent(rec, key=key))

    def _sent(self, rec, landed: bool) -> bool:
        if landed:
            try:
                payload = metrics_payload(rec)
                if payload is not None:
                    _OUTBOX.put(_Parcel(self._url, payload, self._headers, self._export_timeout))
            except Exception:  # noqa: BLE001 — the row is stored; only its copy is lost
                log.warning("a %s row of %s could not be made into telemetry", rec.kind,
                            rec.project, exc_info=True)
        return landed
