"""The document-source port (#274)."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class DocumentSource(Protocol):
    """A row: `ingest` takes the product, context root and pass arguments, answers a `Report`.

    A row beside `file` keeps its documents under `.<kind>/` (`store.of_another_source`): the file
    pass leaves them alone, and they leave the index when no project of the product names it."""

    #: `file`, `mcp`, or an installed add-on's kind.
    kind: str

    def ingest(self, project, *, root=None, **kw: Any) -> object:
        ...
