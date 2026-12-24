"""The record that a requirement was accepted, and the file's status line that shows it.

A REQUIREMENT'S PROMISE USED TO LIVE IN ITS MARKDOWN. `corpus._status_of` read
`- **Status:** accepted` from the file's text, so whether the factory defended a requirement
depended on every writer of that text never opening a line that looked like the document's own.
The core now keeps the record — the requirement, the revision of its file that was accepted, who
accepted it and when — and the corpus reads the requirement's status from it. The file still
carries the status line, written by the act that wrote the record, for people reading it in Git.

WHERE IT LIVES. Rows of kind `requirement_accepted` in the deployment's metrics store — the same
append-only store the open-loop ledger and the conversation's staged proposals use. One row is a
status change (an acceptance, a drop or a supersession), keyed by the product (the context
repository, as `product/key.py` names it). The newest row for a requirement is its record; the
store is append-only, so "who agreed and when" survives a later drop or supersession.

THE ONE-TIME MIGRATION. Before this record existed, every accepted requirement was only a line in
its file. A product whose store has no migration marker is read once: its accepted files and its
superseded files stamped `(was accepted)` become records, and a marker row closes the migration.
After that a file saying `accepted` without a record is not trusted, and neither is a hand edit of
an existing status line. A file that cannot be read or carries no readable status is skipped: it
keeps no record and the corpus reports it as it always did.

NOTHING READ FROM THE STORE IS TRUSTED BLINDLY. Every value is a bounded string or an integer; a
malformed row is skipped, never raised. Every value written is a requirement number, path,
revision digest, status, person id and date — never a credential.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime

log = logging.getLogger("beeverforge.product.requirement_acceptance")

#: The metrics store's kind for one requirement record (`observability/metrics.py::MetricKind`).
KIND = "requirement_accepted"

#: The statuses a record can carry. A requirement with no row is not a promise, and the file's own
#: status is read for it unless it says `accepted`. `proposed` is recorded only for one put back in
#: force that had never been agreed, over the row that said it was replaced.
ACCEPTED, DROPPED, SUPERSEDED, PROPOSED = "accepted", "dropped", "superseded", "proposed"
RECORDED_STATUSES = frozenset({ACCEPTED, DROPPED, SUPERSEDED, PROPOSED})

#: The marker row that says the one-time migration of existing files has run for a product.
_MARKER = "migrated"
_MARKER_TICKET = "_migration"

#: How many rows a read considers. Requirements are tens, and each one has at most a handful of
#: status changes; generous and finite.
READ_LIMIT = 10_000

# The bounds on what a store row may carry back into the corpus.
_REVISION_MAX, _BY_MAX, _ON_MAX, _PATH_MAX, _AT_MAX = 128, 200, 40, 300, 64


@dataclass(frozen=True)
class Acceptance:
    """One requirement's recorded status: who and when, against which revision of its file."""

    number: int
    status: str = ACCEPTED
    revision: str = ""
    by: str = ""
    on: str = ""
    at: str = ""
    path: str = ""
    superseded_by: int | None = None
    was_accepted: bool = False


def revision_of(text: str) -> str:
    """The revision of a requirement file: the SHA-256 of the text that was accepted."""
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def product_of(docs_repo: str) -> str:
    """The product key for a documentation repository — `product_key`'s spelling of a linked
    project, so the writer and the corpus reader name the same product."""
    from beeverforge.product.config import normalize_repo

    repo = normalize_repo(docs_repo)
    return f"repo:{repo}" if repo else ""


def store_enabled() -> bool:
    """Whether this deployment keeps a metrics store that can hold the record AND give it back.
    The null sink, and any sink that records and cannot be read back (the in-memory one), count as
    no store: the file's status line stays the accepted status. A sink that was named and cannot be
    built is still a store, so its reads refuse rather than trusting the files."""
    try:
        from beeverforge.observability.registry import metrics_sink_kind

        kind = metrics_sink_kind()
    except Exception as exc:  # noqa: BLE001 — an unreadable setting is not a store
        log.warning("the metrics store kind could not be read (%s) — acceptance records are off",
                    str(exc)[:160])
        return False
    if kind == "null":
        return False
    try:
        from beeverforge.observability.metrics import ReadableSink
        from beeverforge.observability.registry import build_metrics_sink, metrics_db_path

        return isinstance(build_metrics_sink(kind, path=metrics_db_path()), ReadableSink)
    except Exception as exc:  # noqa: BLE001 — named and unbuildable: the reads say so
        log.warning("the metrics store %r could not be built (%s)", kind, str(exc)[:160])
        return True


def _bounded(value, limit: int) -> str:
    return str(value)[:limit] if value is not None else ""


def _number(value) -> int | None:
    if isinstance(value, bool):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if 0 < number <= 999_999 else None


def _fold(rows: Iterable[dict]) -> tuple[dict[int, Acceptance], bool]:
    """`(records, migrated)` from the store's rows, oldest first. The newest row per requirement
    wins; malformed rows are skipped. Never raises."""
    latest: dict[int, Acceptance] = {}
    ever_accepted: set[int] = set()
    migrated = False
    for row in rows or ():
        if not isinstance(row, dict):
            continue
        extra = row.get("extra") or {}
        if not isinstance(extra, dict):
            continue
        if extra.get("marker") == _MARKER:
            migrated = True
            continue
        number = _number(extra.get("number"))
        if number is None or extra.get("awaits_revision"):
            continue  # a change still waiting for its file to land (`settle`)
        status = str(extra.get("status") or "").strip().lower()
        if status not in RECORDED_STATUSES:
            continue
        superseded_by = _number(extra.get("superseded_by"))
        was = extra.get("was_accepted") is True
        if status == ACCEPTED or was:
            ever_accepted.add(number)
        latest[number] = Acceptance(
            number=number, status=status,
            revision=_bounded(extra.get("revision"), _REVISION_MAX),
            by=_bounded(extra.get("by"), _BY_MAX),
            on=_bounded(extra.get("on"), _ON_MAX),
            at=_bounded(row.get("ts"), _AT_MAX),
            path=_bounded(extra.get("path"), _PATH_MAX),
            superseded_by=superseded_by if status == SUPERSEDED else None,
            was_accepted=False,
        )
    for number, record in list(latest.items()):
        latest[number] = replace(
            record,
            was_accepted=record.status == SUPERSEDED and number in ever_accepted)
    return latest, migrated


def snapshot(product: str) -> tuple[dict[int, Acceptance], bool]:
    """Every requirement record of `product` and whether its one-time migration has run. RAISES
    `StoreUnreadable` when the store will not answer."""
    if not product:
        return {}, False
    from beeverforge.observability.query import records_of_kind

    return _fold(records_of_kind(product, KIND, limit=READ_LIMIT, must_answer=True))


def last_agreement(product: str, number: int) -> Acceptance | None:
    """The newest ACCEPTED record of `number`, though a later one replaced it: who had agreed and
    when. RAISES `StoreUnreadable` when the store will not answer."""
    from beeverforge.observability.query import records_of_kind

    rows = records_of_kind(product, KIND, limit=READ_LIMIT, must_answer=True)
    agreed = [r for r in rows or () if isinstance(r, dict) and isinstance(r.get("extra"), dict)
              and r["extra"].get("status") == ACCEPTED]
    return _fold(agreed)[0].get(int(number))


def settle(product: str, files: Mapping[str, str]) -> None:
    """Record the changes that were waiting for a proposal to land. `files` are the requirement
    files of the base, by name. A pending row applies once the file it awaits is there with the
    revision that was proposed, unless its requirement got a newer record in between. RAISES
    `StoreUnreadable` when the store will not answer."""
    if not product:
        return
    from beeverforge.observability.query import records_of_kind

    rows = records_of_kind(product, KIND, limit=READ_LIMIT, must_answer=True)
    rows = [r for r in rows if isinstance(r, dict) and isinstance(r.get("extra"), dict)]
    newest: dict[int | None, str] = {}
    for row in rows:
        if not row["extra"].get("awaits_revision"):
            number = _number(row["extra"].get("number"))
            newest[number] = max(newest.get(number, ""), str(row.get("ts") or ""))
    for row in rows:
        extra = row["extra"]
        awaited = str(extra.get("awaits_revision") or "")
        number = _number(extra.get("number"))
        text = files.get(str(extra.get("awaits_path") or ""))
        if (not awaited or number is None or text is None or revision_of(text) != awaited
                or newest.get(number, "") > str(row.get("ts") or "")):
            continue
        if record(product, number=number, status=str(extra.get("status") or ""),
                  revision=str(extra.get("revision") or ""), by=str(extra.get("by") or ""),
                  on=str(extra.get("on") or ""), path=str(extra.get("path") or ""),
                  superseded_by=_number(extra.get("superseded_by")),
                  was_accepted=extra.get("was_accepted") is True):
            newest[number] = datetime.now(UTC).isoformat()


def read(product: str) -> dict[int, Acceptance]:
    """`{requirement number: record}` for `product`. RAISES `StoreUnreadable` when the configured
    store will not answer: an unread record is not an empty one."""
    return snapshot(product)[0]


def record(product: str, *, number: int, status: str = ACCEPTED, revision: str, by: str,
           on: str, path: str = "", superseded_by: int | None = None,
           was_accepted: bool = False, at: str | None = None,
           awaits: tuple[str, str] | None = None) -> bool:
    """Append one requirement record — True only when the row LANDED. Never raises.

    `awaits` is `(file name, revision)` of a proposal not yet in the base: the row changes nothing
    until `settle` finds that file there."""
    if not product or status not in RECORDED_STATUSES:
        return False
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        stamp = at or datetime.now(UTC).isoformat()
        extra = {"number": int(number), "status": status,
                 "revision": _bounded(revision, _REVISION_MAX),
                 "by": _bounded(by, _BY_MAX), "on": _bounded(on, _ON_MAX),
                 "path": _bounded(path, _PATH_MAX)}
        if superseded_by is not None:
            extra["superseded_by"] = int(superseded_by)
        if was_accepted:
            extra["was_accepted"] = True
        if awaits:
            extra["awaits_path"], extra["awaits_revision"] = awaits
        return bool(deployment_metrics_sink().record(MetricRecord(
            project=product, ticket=f"REQ-{int(number):04d}", ts=stamp, kind=KIND,
            role=KIND, extra=extra)))
    except Exception as exc:  # noqa: BLE001 — the caller refuses the acceptance by name
        log.error("BEEVERFORGE_REQUIREMENT_RECORD_UNRECORDED project=%s req=%s (%s) — the "
                  "requirement's status could not be written down", product, number,
                  str(exc)[:200])
        return False


def _mark_migrated(product: str) -> bool:
    """Write the marker that closes the one-time migration for `product`."""
    try:
        from beeverforge.observability.metrics import MetricRecord
        from beeverforge.observability.registry import deployment_metrics_sink

        return bool(deployment_metrics_sink().record(MetricRecord(
            project=product, ticket=_MARKER_TICKET, ts=datetime.now(UTC).isoformat(), kind=KIND,
            role=KIND, extra={"marker": _MARKER})))
    except Exception as exc:  # noqa: BLE001 — the caller reports the migration unfinished
        log.error("BEEVERFORGE_REQUIREMENT_MIGRATION_UNRECORDED project=%s (%s) — the migration "
                  "marker was not written", product, str(exc)[:200])
        return False


def migrate_once(product: str, rows: Iterable[tuple]) -> bool:
    """Read the legacy files' statuses into records once per product, then close the migration.

    `rows` are `(number, status, revision, by, on, path, superseded_by, was_accepted)` for every
    file whose status the migration carries over. Returns whether a migration ran and finished;
    False when this product was already migrated or the store could not be written."""
    if not product or not store_enabled():
        return False
    try:
        _, migrated = snapshot(product)
    except Exception as exc:  # noqa: BLE001 — unreadable is reported by the caller
        log.warning("the requirement records of %s could not be read for migration (%s)",
                    product, str(exc)[:200])
        return False
    if migrated:
        return False
    for number, status, revision, by, on, path, superseded_by, was_accepted in rows:
        if not record(product, number=number, status=status, revision=revision, by=by, on=on,
                      path=path, superseded_by=superseded_by, was_accepted=was_accepted):
            return False
    return _mark_migrated(product)


__all__ = [
    "ACCEPTED", "DROPPED", "KIND", "SUPERSEDED", "Acceptance", "migrate_once", "product_of",
    "read", "record", "revision_of", "settle", "snapshot", "store_enabled",
]
