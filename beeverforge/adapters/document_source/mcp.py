"""The `mcp` document source row: a resource server speaking MCP over HTTP (#274)."""

from __future__ import annotations


class McpDocumentSource:
    kind = "mcp"

    def __init__(self, *, endpoint: str = "", scopes: tuple[str, ...] = (),
                 token_env: str = "") -> None:
        self.endpoint = str(endpoint or "").strip()
        self.scopes = tuple(str(s).strip() for s in scopes or () if str(s).strip())
        self.token_env = str(token_env or "").strip()

    @classmethod
    def from_project(cls, project=None, config=None) -> McpDocumentSource:
        cfg = config if config is not None else getattr(
            getattr(project, "product", None), "documents", None)
        if cfg is None:
            raise ValueError("this product names no `product.documents` section — a row other "
                             "than `file` needs one")
        return cls(endpoint=str(getattr(cfg, "endpoint", "") or ""),
                   scopes=tuple(getattr(cfg, "scopes", ()) or ()),
                   token_env=str(getattr(cfg, "token_env", "") or ""))

    def __repr__(self) -> str:
        return (f"McpDocumentSource(endpoint={self.endpoint!r}, scopes={list(self.scopes)!r}, "
                f"configured={bool(self.token_env)})")

    def ingest(self, project, *, root=None, **kw):
        from beeverforge.product.documents.mcp import ingest_mcp

        return ingest_mcp(project, endpoint=self.endpoint, scopes=self.scopes,
                          token_env=self.token_env, **kw)
