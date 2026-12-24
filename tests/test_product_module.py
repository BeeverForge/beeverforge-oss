# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus, Requirement
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule

DOCS = "acmecorp/acme-books-documentation"


ADMIN, OUTSIDER = "U0ADMIN", "U0RANDOM"


class _Harness:
    name = "recording"

    def __init__(self, answer="ok"):
        self.prompts: list[str] = []
        self.answer = answer

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        self.prompts.append(prompt)
        return AgentRunResult(ok=True, summary=self.answer)


def _project(**kw):
    cfg = kw.pop("product", {"docs_repo": DOCS, "slack_admins": [ADMIN]})
    return Project(name="books", language="pt-BR", repo_path="/work/books",
                   product=ProductConfig(**cfg) if cfg is not None else None)


def _ctx(tmp_path, *, active=True, corpus=None, reason="nope"):
    return ProductContext(
        link=ProductLink(active=active, docs_repo=DOCS, kind="ok" if active else "config",
                         reason="fine" if active else reason),
        corpus=corpus or Corpus(requirements=[
            Requirement(number=1, slug="x", path="0001-x.md", title="Immutable statements",
                        status="accepted")]),
        docs_path=str(tmp_path), docs_commit="abc123", requirements_dir="requirements")


def _module(tmp_path, *, answer="ok", **kw):
    h = _Harness(answer)
    return ProductModule(_project(**kw.pop("project_kw", {})), context=_ctx(tmp_path, **kw),
                         agent=h), h
