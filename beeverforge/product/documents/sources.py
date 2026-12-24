"""Every configured document source of a product, read into one report (#274)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.product.documents.ingest import Report
from beeverforge.product.documents.store import MCP_PREFIX, Store

log = logging.getLogger("beeverforge.product.documents")


def ingest_sources(project, *, root: Path, **kw) -> Report:
    """Read every configured source, in order, as one merged `Report`; failures are said.

    The file source is read whatever the configuration says of another one. `budget_seconds`
    bounds the whole pass: each source gets what the ones before it left."""
    from beeverforge.adapters.document_source.registry import (
        FILE,
        build_document_source,
        configured_sources,
    )
    from beeverforge.product.key import product_key

    report = Report(product=product_key(project))
    try:
        rows = configured_sources(project)
    except Exception as exc:  # noqa: BLE001 — a kind nobody knows never costs the file source
        _failed(project, report, "documents.kind", exc)
        rows = [build_document_source(FILE, project=project)]
    if kw.get("paths") is not None:
        for row in rows:
            if str(getattr(row, "kind", "")) == FILE:
                return row.ingest(project, root=root, **kw)
        return report
    if len(rows) == 1 and str(getattr(rows[0], "kind", "")) == FILE and not report.failed_sources:
        part = rows[0].ingest(project, root=root, **kw)
        _forget_remote(project, part)
        return part
    budget = kw.get("budget_seconds")
    clock = kw.get("clock") or time.monotonic
    deadline = None if budget is None else clock() + budget
    for row in rows:
        if deadline is not None:
            kw["budget_seconds"] = max(0.0, deadline - clock())
        try:
            part = row.ingest(project, root=root, **kw)
        except Exception as exc:  # noqa: BLE001 — one source's failure never costs another
            _failed(project, report, str(getattr(row, "kind", "") or type(row).__name__), exc)
            continue
        if isinstance(part, Report):
            report.merge(part)
    return report


def _failed(project, report: Report, kind: str, exc: Exception) -> None:
    log.warning("BEEVERFORGE_DOCUMENT_SOURCE_FAILED project=%s source=%s %s",
                getattr(project, "name", "?"), kind, type(exc).__name__, exc_info=True)
    report.failed_sources.append(f"{kind}: the source failed ({type(exc).__name__})")


def _forget_remote(project, report: Report) -> None:
    """A product that no longer names a remote source keeps none of its documents in the index.
    Only when the configuration was read and names the file source alone: a kind that could not
    be built, or a server that did not answer, takes nothing out."""
    store = Store(report.product)
    try:
        remote = [p for p in store.index()["paths"] if p.startswith(MCP_PREFIX)]
    except (OSError, ValueError) as exc:
        log.warning("[%s] the index could not be read (%s) — nothing is taken out of it",
                    report.product, exc)
        return
    if not remote:
        return
    store.update_index({}, removed=remote,
                       checked_at=datetime.now(UTC).isoformat(timespec="seconds"))
    report.removed += remote
