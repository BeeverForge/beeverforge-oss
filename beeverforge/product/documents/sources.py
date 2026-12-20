"""Every configured document source of a product, read into one report (#274).

The `file` row is always first and is today's pass unchanged. A product whose
`product.documents.kind` is another row (the open tree ships `mcp`) reads that row beside it, into
the same store and index. An event naming context-repository paths is the file source alone: it
names files, and a push of one file must not walk every resource of a remote server.
"""

from __future__ import annotations

import logging
from pathlib import Path

from beeverforge.product.documents.ingest import Report

log = logging.getLogger("beeverforge.product.documents")


def ingest_sources(project, *, root: Path, **kw) -> Report:
    """Read every document source this product configures, in order, as one merged `Report`.

    A source that fails to build or raises is named in `failed_sources` (its kind and the
    exception's type, never a secret or a server's words) and the remaining sources still run."""
    from beeverforge.adapters.document_source.registry import configured_sources
    from beeverforge.product.key import product_key

    rows = configured_sources(project)
    if kw.get("paths") is not None:
        for row in rows:
            if str(getattr(row, "kind", "")) == "file":
                return row.ingest(project, root=root, **kw)
        return Report(product=product_key(project))
    if len(rows) == 1 and str(getattr(rows[0], "kind", "")) == "file":
        return rows[0].ingest(project, root=root, **kw)
    report = Report(product=product_key(project))
    for row in rows:
        try:
            part = row.ingest(project, root=root, **kw)
        except Exception as exc:  # noqa: BLE001 — one source's failure never costs another
            kind = str(getattr(row, "kind", "") or type(row).__name__)
            log.warning("BEEVERFORGE_DOCUMENT_SOURCE_FAILED project=%s source=%s %s",
                        getattr(project, "name", "?"), kind, type(exc).__name__, exc_info=True)
            report.failed_sources.append(f"{kind}: the source failed ({type(exc).__name__})")
            continue
        if isinstance(part, Report):
            report.merge(part)
    return report
