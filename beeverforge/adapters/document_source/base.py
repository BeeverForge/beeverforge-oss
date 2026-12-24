"""The document-source port (#274)."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class DocumentSource(Protocol):
    """A row: `ingest` takes the product, context root and pass arguments, answers a `Report`."""

    #: `file`, `mcp`, or an installed add-on's kind.
    kind: str

    def ingest(self, project, *, root=None, **kw: Any) -> object:
        ...
