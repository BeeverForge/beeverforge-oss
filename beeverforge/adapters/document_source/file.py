"""The `file` document source: today's context-repository pass (#274)."""

from __future__ import annotations

from pathlib import Path


class FileDocumentSource:
    kind = "file"

    def ingest(self, project, *, root: Path, **kw):
        from beeverforge.product.documents.ingest import ingest

        return ingest(project, root=root, **kw)
