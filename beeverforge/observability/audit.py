"""The durable record of who asked the factory to do what (#43).

`actions.perform` wrote one INFO line per call and a default deployment dropped it, so a refused
action — an unknown name, a bad ticket ref, a denial by scope or admin — left nothing behind to
read later. This module is the typed record and the one door that writes and reads it.

THE RECORD IS ITS OWN VALUE: immutable, with the actor (id, display, identity provider and
transport), the action, its redacted parameters (the same view `actions._loggable` puts on the
line, so a secret or free text is treated alike in both), the outcome (`ok`, code and reason),
the correlation id, the deployment, the project and its product when there is one, and the time.

THE STORE IS THE DEPLOYMENT'S METRICS STORE, under its own kind `audit` and under one
deployment-wide partition. A row is written only if its key is absent (`KeyedSink`), under a key
that carries the time, a process-wide sequence and a random suffix — append-only, never an
overwrite. The local default is the sqlite file the compose distribution runs. Rows are kept for
`RETENTION_DAYS` (documented in `docs/rotation-and-retention.md`) and the store's purge removes
them after that; an installation with no store configured keeps behaving exactly as it did.

READING IS BOUNDED: `records` validates every filter, refuses an unknown outcome or a malformed
time by sentence, and returns at most `limit` (default `DEFAULT_LIMIT`, never more than
`MAX_LIMIT`), the newest matching records in chronological order. EVERY KEPT ROW IS ASKED: a
record of eleven months ago is found by its actor however many rows came after it.
`beeverforge audit` and `GET /api/v1/audit` both call it.
"""

from __future__ import annotations

import contextlib
import contextvars
import copy
import itertools
import logging
import re
import time
import uuid
from collections import deque
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from types import MappingProxyType

log = logging.getLogger("beeverforge.audit")

#: The row kind in the metrics store, and the partition every audit row lives under. Deployment-
#: wide like the people store: one read lists the whole trail, whatever project it names.
KIND = "audit"
PARTITION = "_deployment_"

#: How long a record is kept. Fixed and documented in `docs/rotation-and-retention.md`: an audit
#: row outlives ordinary telemetry by a year, and the store's purge removes it after that.
RETENTION_DAYS = 365

#: The bound on one read: at most `limit` records are returned, and a limit above `MAX_LIMIT` is
#: refused by sentence. The filters are asked of the store's newest `RECENT_ROWS` first, which
#: answers most reads, and of every kept row, `PAGE_ROWS` at a time, when those did not settle it.
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000
RECENT_ROWS = 5_000
PAGE_ROWS = 2_000

#: The header a transport names the correlation id in, and the shape it may carry. A header is
#: untrusted input, so a value outside this shape is ignored and a fresh id generated: no control
#: character, space or long text from a caller ever reaches the record or the job events.
CORRELATION_HEADER = "x-correlation-id"
CORRELATION_MAX = 128
_CORRELATION_OK = re.compile(rf"^[A-Za-z0-9._:-]{{1,{CORRELATION_MAX}}}$")

#: A process-wide tie-breaker so two rows minted in one microsecond never share a key.
_SEQ = itertools.count()

#: The correlation id of the work in this context: the action layer sets it around a row's body
#: and the job's events read it through `current_correlation_id`.
_CORRELATION: contextvars.ContextVar[str] = contextvars.ContextVar(
    "beeverforge_audit_correlation", default="")


class FilterError(ValueError):
    """A read's filter could not be trusted: unknown outcome, malformed time, limit past its
    bound."""


def new_correlation_id() -> str:
    """A fresh correlation id — a UUID in hex, the CLI's and any transport's default."""
    return uuid.uuid4().hex


def sanitize_correlation_id(raw: object) -> str:
    """`raw` when it is a safe correlation id, else `""` — never an error, never arbitrary text."""
    text = str(raw or "")
    return text if _CORRELATION_OK.fullmatch(text) else ""


def current_correlation_id() -> str:
    """The correlation id set by the action or job scope, or `""` outside one."""
    return _CORRELATION.get()


@contextlib.contextmanager
def correlation_scope(value: str) -> Iterator[None]:
    """Every `JobEvent` built inside this block carries the correlation id `value`."""
    safe = sanitize_correlation_id(value)
    token = _CORRELATION.set(safe)
    try:
        yield
    finally:
        _CORRELATION.reset(token)


def _frozen(value: object) -> object:
    """`value` with every mapping read-only and every list a tuple, so no nested part of a
    record's parameters can change after the record exists."""
    if isinstance(value, Mapping):
        return MappingProxyType({key: _frozen(item) for key, item in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_frozen(item) for item in value)
    return copy.deepcopy(value)


def _plain(value: object) -> object:
    """`value` back as plain JSON-serialisable values (`as_dict`'s view of frozen parameters)."""
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


@dataclass(frozen=True)
class AuditRecord:
    """One immutable audit record. `params` is a read-only mapping; the record value itself is
    frozen. `reason` is empty for a success and the outcome's `data.reason` for a refusal."""

    actor_id: str
    actor_display: str
    identity_provider: str
    via: str
    action: str
    params: Mapping[str, object]
    ok: bool
    code: str
    reason: str
    correlation_id: str
    deployment: str
    project: str
    product: str
    ts: str
    actor_label: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "params", _frozen(self.params))

    def as_dict(self) -> dict[str, object]:
        """The record as plain JSON-serialisable values, in the field order of the record."""
        return {
            "ts": self.ts,
            "actor_id": self.actor_id,
            "actor_display": self.actor_display,
            "actor_label": self.actor_label,
            "identity_provider": self.identity_provider,
            "via": self.via,
            "action": self.action,
            "params": _plain(self.params),
            "ok": self.ok,
            "code": self.code,
            "reason": self.reason,
            "correlation_id": self.correlation_id,
            "deployment": self.deployment,
            "project": self.project,
            "product": self.product,
        }


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _deployment() -> str:
    """This deployment's id, by the one definition every record and claim already uses."""
    try:
        from beeverforge.runtime.claims import deployment_id

        return str(deployment_id() or "")
    except Exception as exc:  # noqa: BLE001 — naming the deployment must never fail a record
        log.info("could not read this deployment's id for an audit record (%s)", str(exc)[:120])
        return ""


def _product_of(project: str) -> str:
    """The product key a registered project belongs to, or `""` when it names none."""
    if not project:
        return ""
    try:
        from beeverforge.product.key import product_key
        from beeverforge.registry import ProjectRegistry

        return str(product_key(ProjectRegistry().get(project)) or "")
    except Exception as exc:  # noqa: BLE001 — an unregistered project simply has no product here
        log.info("no product could be read for project %s in an audit record (%s)",
                 project, str(exc)[:120])
        return ""


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def make_record(*, action: str, by: object, params: Mapping[str, object], ok: bool,
                code: str, reason: str = "", ts: str = "",
                correlation_id: str = "") -> AuditRecord:
    """Build the record of one call from the actor, its redacted `params` and its outcome."""
    subject = getattr(by, "subject", None)
    provider = (str(getattr(by, "identity_provider", "") or "")
                or str(getattr(subject, "via", "") if subject is not None else ""))
    correlation = (sanitize_correlation_id(correlation_id)
                   or sanitize_correlation_id(getattr(by, "correlation_id", ""))
                   or current_correlation_id() or new_correlation_id())
    project = _text((params or {}).get("project"))
    return AuditRecord(
        actor_id=str(getattr(by, "id", "") or ""),
        actor_display=str(getattr(by, "display", "") or ""),
        actor_label=str(getattr(by, "label", "") or ""),
        identity_provider=provider,
        via=str(getattr(by, "via", "") or ""),
        action=action,
        params=dict(params or {}),
        ok=bool(ok),
        code=str(code or ""),
        reason="" if ok else str(reason or ""),
        correlation_id=correlation,
        deployment=_deployment(),
        project=project,
        product=_product_of(project),
        ts=ts or _now(),
    )


def _metric(record: AuditRecord):
    """The `MetricRecord` an audit record is kept as, with its key prefix and expiry."""
    from beeverforge.observability.metrics import MetricRecord

    expires_at = int(time.time()) + RETENTION_DAYS * 86400
    ticket = (record.project or "_deployment_")[:256]
    return MetricRecord(
        project=PARTITION, ticket=ticket, ts=record.ts, kind=KIND, role=record.action,
        expires_at=expires_at, extra=record.as_dict(),
    )


def _key(record: AuditRecord) -> str:
    # Never starts with a digit: it can never meet a time-keyed row's sort key in the same table.
    return f"audit#{record.ts}#{next(_SEQ):016x}#{uuid.uuid4().hex}"


def emit(record: AuditRecord, *, sink=None) -> bool:
    """Write one record to the deployment's metrics store, append-only; never raises.

    Returns whether the row landed. A sink that supports `KeyedSink` takes a new key each time, so
    a second call is a second row and no existing row is ever replaced; a sink that does not
    still receives the unique time-keyed row through `record`."""
    try:
        from beeverforge.observability.metrics import KeyedSink
        from beeverforge.observability.registry import deployment_metrics_sink

        target = sink if sink is not None else deployment_metrics_sink()
        rec = _metric(record)
        if isinstance(target, KeyedSink):
            for _ in range(3):
                key = _key(record)
                if target.record_if_absent(rec, key=key):
                    return True
            return False
        return bool(target.record(rec))
    except Exception as exc:  # noqa: BLE001 — telemetry is additive; never fail the action
        log.warning("audit record for %s was not written (%s)", record.action, str(exc)[:160])
        return False


def _text_filter(name: str, value: object) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise FilterError(f"{name} must be text — got {type(value).__name__}.")
    text = value.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in text):
        raise FilterError(f"{name} carries a control character.")
    if len(text) > 256:
        raise FilterError(f"{name} is at most 256 characters.")
    return text


def _outcome_filter(value: object) -> str:
    text = _text_filter("outcome", value)
    if not text:
        return ""
    from beeverforge.actions.base import CODES, REASONS

    allowed = {"ok", "refused", *(code for code in CODES if code), *REASONS}
    if text not in allowed:
        raise FilterError(f"unknown outcome {text!r} — use `ok`, `refused`, or a refusal code or "
                          f"reason.")
    return text


def parse_time(name: str, value: object) -> datetime | None:
    """One period filter as a UTC-aware moment; a malformed value is refused by sentence."""
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value).strip()
        if not text:
            return None
        try:
            moment = datetime.fromisoformat(text[:-1] + "+00:00" if text.endswith("Z") else text)
        except ValueError:
            raise FilterError(
                f"{name} is not an ISO-8601 time — use e.g. 2026-01-31T12:00:00Z.") from None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _limit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise FilterError(f"limit must be a whole number between 1 and {MAX_LIMIT}.")
    if value < 1 or value > MAX_LIMIT:
        raise FilterError(f"limit must be between 1 and {MAX_LIMIT}, got {value}.")
    return value


def _from_row(row: dict) -> AuditRecord | None:
    """One stored metrics row back into a record, or None for a malformed one."""
    extra = row.get("extra") if isinstance(row, dict) else None
    if not isinstance(extra, dict):
        return None
    try:
        return AuditRecord(
            actor_id=str(extra.get("actor_id") or ""),
            actor_display=str(extra.get("actor_display") or ""),
            actor_label=str(extra.get("actor_label") or ""),
            identity_provider=str(extra.get("identity_provider") or ""),
            via=str(extra.get("via") or ""),
            action=str(extra.get("action") or ""),
            params=dict(extra.get("params") or {}),
            ok=bool(extra.get("ok")),
            code=str(extra.get("code") or ""),
            reason=str(extra.get("reason") or ""),
            correlation_id=str(extra.get("correlation_id") or ""),
            deployment=str(extra.get("deployment") or ""),
            project=str(extra.get("project") or ""),
            product=str(extra.get("product") or ""),
            ts=str(extra.get("ts") or row.get("ts") or ""),
        )
    except Exception as exc:  # noqa: BLE001 — one bad row must cost that row, not the history
        log.warning("skipping an unreadable audit row (%s)", str(exc)[:120])
        return None


def _every_row(sink, since: str) -> Iterator[list[dict]]:
    """Every kept audit row at or after `since` (`""` is all of them), oldest first, in pages.

    A store that can page by a cursor (`KindScanningSink`, the sqlite one) is read a page at a
    time; one that cannot is asked for more rows until it comes back short, which is as complete
    and costs its size. RAISES what the store raises, so half a trail is never read as a whole."""
    from beeverforge.observability.metrics import KindScanningSink

    if not isinstance(sink, KindScanningSink):
        asked = RECENT_ROWS * 4
        while len(rows := sink.records_of_kind(PARTITION, KIND, limit=asked)) >= asked:
            asked *= 4
        yield rows
        return
    cursor = (since, "")
    while rows := sink.records_of_kind_after(PARTITION, KIND, after=cursor, limit=PAGE_ROWS):
        yield rows
        if len(rows) < PAGE_ROWS:
            return
        cursor = (str(rows[-1].get("ts", "")), str(rows[-1].get("sk", "")))


def _moment(record: AuditRecord) -> datetime | None:
    try:
        return parse_time("record time", record.ts)
    except FilterError:
        return None


def records(*, actor: str | None = None, action: str | None = None,
            project: str | None = None, outcome: str | None = None,
            since: str | None = None, until: str | None = None,
            limit: int = DEFAULT_LIMIT, sink=None) -> list[AuditRecord]:
    """Audit records matching every given filter, oldest first, at most `limit` (the newest ones).

    Validates what it is given before reading (`FilterError`) and raises `StoreUnreadable` when the
    configured store was named and cannot be read — as `query.records_of_kind` does."""
    actor = _text_filter("actor", actor)
    action = _text_filter("action", action).lower()
    project = _text_filter("project", project)
    outcome = _outcome_filter(outcome)
    bound = _limit(limit)
    start, end = parse_time("since", since), parse_time("until", until)
    if start is not None and end is not None and start > end:
        raise FilterError("since is after until — no record can fall in that period.")

    if sink is None:
        from beeverforge.api.metrics_view import _configured_sink

        sink = _configured_sink(must_build=True)
        if sink is None:  # no store was configured: nothing was ever kept
            return []

    def asked_for(record: AuditRecord) -> bool:
        if actor and actor not in (record.actor_id, record.actor_display, record.actor_label):
            return False
        if action and record.action.lower() != action:
            return False
        if project and record.project != project:
            return False
        if outcome == "ok" and not record.ok:
            return False
        if outcome == "refused" and record.ok:
            return False
        if outcome not in ("", "ok", "refused") and (
                record.ok or outcome not in (record.code, record.reason)):
            return False
        if start is None and end is None:
            return True
        at = _moment(record)
        return at is not None and (start is None or at >= start) and (end is None or at <= end)

    def matching(rows: list[dict]) -> list[AuditRecord]:
        return [record for record in map(_from_row, rows) if record is not None
                and asked_for(record)]

    rows = sink.records_of_kind(PARTITION, KIND, limit=RECENT_ROWS)
    found = matching(rows)
    since_utc = start.astimezone(UTC).isoformat() if start is not None else ""
    settled = (len(found) >= bound or len(rows) < RECENT_ROWS
               or (since_utc and str(rows[0].get("ts", "")) < since_utc))
    if not settled:
        kept: deque[AuditRecord] = deque(maxlen=bound)
        for page in _every_row(sink, since_utc):
            kept.extend(matching(page))
        found = list(kept)
    found.sort(key=lambda record: record.ts)
    return found[-bound:]
