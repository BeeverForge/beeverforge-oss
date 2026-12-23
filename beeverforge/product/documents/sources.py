"""Every configured document source of a product, read into one report (#274)."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.product.documents.ingest import Report

log = logging.getLogger("beeverforge.product.documents")


def ingest_sources(project, *, root: Path, paths=None, budget_seconds: float | None = None,
                   clock=time.monotonic, **kw) -> Report:
    """One pass over the product's files and then over the source it names beside them, in ONE time
    budget. The files are read whatever the other source does; what it could not do is said.
    `paths` is the event "these files changed": the files alone are read."""
    from beeverforge.adapters.document_source.registry import (
        beside_the_files,
        build_document_source,
        chosen_kind,
    )
    from beeverforge.product.key import product_key

    ends = None if budget_seconds is None else clock() + budget_seconds
    report = build_document_source("file").ingest(
        project, root=root, paths=paths, budget_seconds=budget_seconds, clock=clock, **kw)
    if paths is not None:
        return report
    _forget_sources_nobody_names(project, product_key(project), report)
    kind = chosen_kind(project)
    try:
        other = beside_the_files(project)
    except ValueError as exc:  # a kind nobody installed: its words name the known ones
        log.warning("BEEVERFORGE_DOCUMENT_SOURCE_FAILED project=%s source=%s %s",
                    getattr(project, "name", "?"), kind, exc)
        report.failed_sources.append(f"{kind}: {exc}")
        return report
    if other is None:
        return report
    left = None if ends is None else ends - clock()
    if left is not None and left <= 0:
        report.failed_sources.append(f"{kind}: the pass's time was over before it was read — the "
                                     f"next pass reads it")
        return report
    try:
        report.merge(other.ingest(project, root=root, budget_seconds=left, clock=clock, **kw))
    except Exception as exc:  # noqa: BLE001 — one source's failure never costs another
        log.warning("BEEVERFORGE_DOCUMENT_SOURCE_FAILED project=%s source=%s %s",
                    getattr(project, "name", "?"), kind, type(exc).__name__, exc_info=True)
        report.failed_sources.append(f"{kind}: the source failed ({type(exc).__name__})")
    return report


def _forget_sources_nobody_names(project, key: str, report: Report) -> None:
    """The documents of a source no project of the product names any more leave the index: until
    then the product role went on quoting a server the operator had taken away."""
    from beeverforge.adapters.document_source.registry import chosen_kind
    from beeverforge.product.documents.store import Store, of_another_source
    from beeverforge.product.model import members

    try:
        store = Store(key)
        held = [path for path in store.index()["paths"] if of_another_source(path)]
        if not held:
            return
        named = tuple(f".{chosen_kind(member)}/" for member in (project, *members(project)))
        gone = [path for path in held if not path.startswith(named)]
        if gone:
            store.update_index({}, removed=gone,
                               checked_at=datetime.now(UTC).isoformat(timespec="seconds"))
            report.removed += gone
    except (OSError, ValueError) as exc:
        log.warning("[%s] the documents of a source that is no longer named could not be taken out "
                    "of the index (%s) — the next pass does", key, exc)
