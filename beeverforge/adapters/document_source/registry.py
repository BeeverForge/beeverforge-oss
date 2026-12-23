"""Which document source reads a product's documents — from config, never an import (#274)."""

from __future__ import annotations

from collections.abc import Callable

from beeverforge import plugins
from beeverforge.adapters.document_source.base import DocumentSource

AXIS = "document_source"
FILE = "file"
MCP = "mcp"
DEFAULT_KIND = FILE


def _file(*, project=None, config=None) -> DocumentSource:
    from beeverforge.adapters.document_source.file import FileDocumentSource

    return FileDocumentSource()


def _mcp(*, project=None, config=None) -> DocumentSource:
    from beeverforge.adapters.document_source.mcp import McpDocumentSource

    return McpDocumentSource.from_project(project, config=config)


SOURCES: dict[str, Callable[..., object]] = {
    FILE: _file,
    MCP: _mcp,
}


def default_kind() -> str:
    return DEFAULT_KIND


def known() -> list[str]:
    return plugins.known(AXIS, SOURCES)


def build_document_source(name: str | None = None, *, project=None,
                          config=None) -> DocumentSource:
    chosen = (name or DEFAULT_KIND).strip().lower()
    builder = SOURCES.get(chosen) or plugins.builder(AXIS, chosen, builtin=SOURCES)
    if builder is None:
        raise ValueError(f"unknown document source {chosen!r} — known: {', '.join(known())}"
                         f"{plugins.install_hint(AXIS, chosen)}")
    row = builder(project=project, config=config)
    if not callable(getattr(row, "ingest", None)):
        raise ValueError(f"the document source {chosen!r} built something with no `ingest(...)`")
    return row  # type: ignore[return-value]


def chosen_kind(project) -> str:
    """The source `project`'s product names beside its files, or `file` for none."""
    cfg = getattr(getattr(project, "product", None), "documents", None)
    return str(getattr(cfg, "kind", "") or DEFAULT_KIND).strip().lower() or DEFAULT_KIND


def beside_the_files(project) -> DocumentSource | None:
    """The source the product names beside its files, built; None when it names none. Raises
    `ValueError` for a kind nobody installed: the files are read whatever this answers."""
    chosen = chosen_kind(project)
    if chosen == FILE:
        return None
    return build_document_source(chosen, project=project, config=project.product.documents)
