"""The OpenTelemetry exporter — OTLP/HTTP JSON for the event and metrics axes (#271).

TWO ROWS, ONE WIRE PROTOCOL. `event.otel` posts each `JobEvent` as an OTLP log record to
`<endpoint>/v1/logs`; `metrics.otel` posts each `MetricRecord` as a gauge data point to
`<endpoint>/v1/metrics`. The endpoint is `BEEVERFORGE_OTEL_ENDPOINT` and the headers are
`BEEVERFORGE_OTEL_HEADERS`: comma-separated `Header=reference` pairs whose values are resolved
through the credential store at build time (a bare reference is a deployment credential; `file:x`
reads a mounted secret). No SDK is imported and no new dependency is needed: OTLP/HTTP JSON is a
plain POST, and the collector the deployment already runs does the rest.

NOTHING HERE MAY FAIL A JOB. A telemetry `emit` never raises and a `record` returns False when the
collector did not take the row — both say so in a warning that names the collector and no secret.
The header values never appear in a log line, an error sentence, a payload, or `repr`.
"""

from __future__ import annotations

import http.client
import ipaddress
import json
import logging
import os
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from beeverforge import __version__
from beeverforge.observability.events import _never_raises

log = logging.getLogger("beeverforge.otel")

ENDPOINT_ENV = "BEEVERFORGE_OTEL_ENDPOINT"
HEADERS_ENV = "BEEVERFORGE_OTEL_HEADERS"

DEFAULT_TIMEOUT_SECONDS = 5.0

_HEADER_NAME = re.compile(r"^[A-Za-z0-9-]+$")
_LOOPBACK_NAMES = frozenset({"localhost"})

#: Numeric fields of a `MetricRecord` exported as gauges of their own, with their OTLP unit.
_NUMERIC_GAUGES = {
    "cost_usd": "USD",
    "num_turns": "{turn}",
    "input_tokens": "{token}",
    "output_tokens": "{token}",
    "cache_read_tokens": "{token}",
    "cache_creation_tokens": "{token}",
    "prompt_chars": "{char}",
    "tool_calls": "{call}",
    "repeated_calls": "{call}",
    "refused_calls": "{call}",
    "turns_to_first_edit": "{turn}",
    "wall_s": "s",
    "total_cost_usd": "USD",
}


class OtelExportError(RuntimeError):
    """The collector did not accept one export. Its sentence names the status, never a header."""


def _loopback(host: str) -> bool:
    if host.lower() in _LOOPBACK_NAMES:
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _endpoint() -> str:
    """The configured base address, validated: http(s), no userinfo/query/fragment, and plain
    http only to this machine's loopback — a header secret sent in clear across a network is a
    secret handed to whoever is on it."""
    said = (os.environ.get(ENDPOINT_ENV) or "").strip()
    if not said:
        raise ValueError(f"{ENDPOINT_ENV} is not set: it names the OTLP/HTTP endpoint the "
                         f"OpenTelemetry export sends to")
    parts = urlsplit(said)
    host = parts.hostname or ""
    if parts.scheme not in ("https", "http") or not host:
        raise ValueError(f"{ENDPOINT_ENV} is not an http(s) address")
    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:
        raise ValueError(f"{ENDPOINT_ENV} carries more than a place (userinfo, a query or a "
                         f"fragment)")
    if parts.scheme == "http" and not _loopback(host):
        raise ValueError(f"{ENDPOINT_ENV} is plain http to another machine, and a header secret "
                         f"would cross the network in clear: give its https address")
    return said.rstrip("/")


def _signal_url(endpoint: str, signal: str) -> str:
    """`endpoint` with `/v1/<signal>` appended, accepting a base, `/v1` or a signal address."""
    parts = urlsplit(endpoint)
    path = parts.path.rstrip("/")
    for known in ("logs", "metrics"):
        suffix = f"/v1/{known}"
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    if path.endswith("/v1"):
        path = path[:-3]
    return f"{parts.scheme}://{parts.netloc}{path}/v1/{signal}"


def _headers() -> dict[str, str]:
    """`BEEVERFORGE_OTEL_HEADERS` as headers, each value resolved through the credential store."""
    from beeverforge.adapters.credential_store import registry as credential_store

    raw = (os.environ.get(HEADERS_ENV) or "").strip()
    out: dict[str, str] = {}
    for entry in (e.strip() for e in raw.split(",") if e.strip()):
        name, sep, reference = (p.strip() for p in entry.partition("="))
        if not sep or not _HEADER_NAME.fullmatch(name) or not reference:
            raise ValueError(f"{HEADERS_ENV} entry {entry!r} is not `Header=credential-reference`")
        found = credential_store.look(reference, quiet=True)
        if found.refused:
            raise ValueError(f"{HEADERS_ENV}: the header {name!r} names {reference!r}, which the "
                             f"credential store refused: {found.refused}")
        value = (found.value or "").strip()
        if not value:
            raise ValueError(f"{HEADERS_ENV}: the header {name!r} names {reference!r}, which holds "
                             f"no secret")
        if "\r" in value or "\n" in value:
            raise ValueError(f"{HEADERS_ENV}: the header {name!r} resolved to a value carrying a "
                             f"line break")
        out[name] = value
    return out


def _post(url: str, payload: dict, headers: dict[str, str],
          timeout: float) -> None:
    """One OTLP/HTTP JSON POST. No redirect is followed, so a header secret reaches the one
    address the deployment configured and no other; a non-2xx is an `OtelExportError` naming only
    the status."""
    parts = urlsplit(url)
    connection_cls = (http.client.HTTPSConnection if parts.scheme == "https"
                      else http.client.HTTPConnection)
    path = parts.path or "/"
    if parts.query:
        path = f"{path}?{parts.query}"
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, default=str).encode()
    connection = connection_cls(parts.hostname, parts.port, timeout=timeout)
    try:
        connection.request("POST", path, body=body,
                           headers={"Content-Type": "application/json", **headers})
        response = connection.getresponse()
        response.read(4096)
        if not 200 <= response.status < 300:
            raise OtelExportError(f"the collector answered HTTP {response.status}")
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


def event_payload(event) -> dict:
    """One `JobEvent` as OTLP logs: message as body, job/ticket/kind/data as attributes, and the
    kind mapped to an OTLP severity (`error` → ERROR, `warning` → WARN, anything else INFO)."""
    severity = {"error": (17, "ERROR"), "warning": (13, "WARN")}.get(event.kind, (9, "INFO"))
    attributes = [
        {"key": "beeverforge.ts", "value": {"stringValue": str(event.ts)}},
        {"key": "beeverforge.job_id", "value": {"stringValue": str(event.job_id)}},
        {"key": "beeverforge.ticket_id", "value": {"stringValue": str(event.ticket_id)}},
        {"key": "beeverforge.kind", "value": {"stringValue": str(event.kind)}},
        {"key": "beeverforge.data",
         "value": {"stringValue": json.dumps(event.data or {}, sort_keys=True, default=str)}},
    ]
    return {"resourceLogs": [{
        "resource": _resource(),
        "scopeLogs": [{
            "scope": _scope("beeverforge.journal"),
            "logRecords": [{
                "timeUnixNano": _unix_nano(event.ts),
                "observedTimeUnixNano": _unix_nano(event.ts),
                "severityNumber": severity[0],
                "severityText": severity[1],
                "body": {"stringValue": str(event.message)},
                "attributes": attributes,
            }],
        }],
    }]}


def _metric_attributes(rec) -> list[dict]:
    out = []
    for field in ("project", "ticket", "kind", "role", "model", "harness", "state", "title",
                  "pr_url", "knowledge"):
        value = getattr(rec, field, "")
        if value:
            out.append({"key": f"beeverforge.{field}", "value": {"stringValue": str(value)}})
    if rec.extra:
        out.append({"key": "beeverforge.extra",
                    "value": {"stringValue": json.dumps(rec.extra, sort_keys=True, default=str)}})
    return out


def metrics_payload(rec) -> dict:
    """One `MetricRecord` as OTLP gauges: `beeverforge.records` (value 1) carries every dimension
    as an attribute, and each numeric field present is one gauge named `beeverforge.<field>` with
    the same attributes."""
    when = _unix_nano(rec.ts)
    attributes = _metric_attributes(rec)
    point = {"timeUnixNano": when, "attributes": attributes}
    metrics = [{
        "name": "beeverforge.records",
        "unit": "1",
        "gauge": {"dataPoints": [{**point, "asInt": "1"}]},
    }]
    for field, unit in _NUMERIC_GAUGES.items():
        value = getattr(rec, field, None)
        if value is None or isinstance(value, bool):
            continue
        metrics.append({
            "name": f"beeverforge.{field}",
            "unit": unit,
            "gauge": {"dataPoints": [{**point, "asDouble": float(value)}]},
        })
    return {"resourceMetrics": [{
        "resource": _resource(),
        "scopeMetrics": [{"scope": _scope("beeverforge.metrics"), "metrics": metrics}],
    }]}


class OtelEventSink:
    """The `event.otel` row: each `JobEvent` is one OTLP log record."""

    def __init__(self, *, endpoint: str, headers: dict[str, str] | None = None,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._url = _signal_url(endpoint, "logs")
        self._headers = dict(headers or {})
        self._timeout = timeout
        self._where = f"{urlsplit(self._url).scheme}://{urlsplit(self._url).netloc}"

    @classmethod
    def from_environment(cls) -> OtelEventSink:
        return cls(endpoint=_endpoint(), headers=_headers())

    def __repr__(self) -> str:
        return f"OtelEventSink(endpoint={self._where!r})"

    @_never_raises
    def emit(self, event) -> None:
        _post(self._url, event_payload(event), self._headers, self._timeout)


class OtelMetricsSink:
    """The `metrics.otel` row: each `MetricRecord` is one set of OTLP gauges."""

    def __init__(self, *, endpoint: str, headers: dict[str, str] | None = None,
                 timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        self._url = _signal_url(endpoint, "metrics")
        self._headers = dict(headers or {})
        self._timeout = timeout
        parts = urlsplit(self._url)
        self._where = f"{parts.scheme}://{parts.netloc}"

    @classmethod
    def from_environment(cls) -> OtelMetricsSink:
        return cls(endpoint=_endpoint(), headers=_headers())

    def __repr__(self) -> str:
        return f"OtelMetricsSink(endpoint={self._where!r})"

    def record(self, rec) -> bool:
        try:
            _post(self._url, metrics_payload(rec), self._headers, self._timeout)
            return True
        except Exception as exc:  # noqa: BLE001 — telemetry is additive
            log.warning("OTEL export to %s failed for %s#%s: %s", self._where, rec.project,
                        rec.ticket, str(exc)[:200])
            return False
