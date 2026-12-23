# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts.project import Project
from beeverforge.product.config import ProductLink
from beeverforge.product.corpus import Corpus
from beeverforge.product.loader import ProductContext
from beeverforge.product.module import ProductModule
from tests.the_sink_door import SINK_DOOR

DOCS = "acme/books-docs"


ADMIN = "U0ADMIN"


def _git(*args, cwd=None) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                          check=True).stdout


class _Table:
    """The append-only telemetry table, in memory — where the durable staging mirror lands."""

    def __init__(self) -> None:
        self.rows: list[dict] = []
        self._lock = threading.Lock()

    def record(self, rec) -> bool:
        with self._lock:
            self.rows.append({"project": rec.project, "kind": rec.kind, "ticket": rec.ticket,
                              "role": rec.role, "ts": rec.ts, "extra": dict(rec.extra)})
        return True

    def of_kind(self, project, kind, limit=500, **_kw) -> list[dict]:
        with self._lock:
            rows = [r for r in self.rows if r["project"] == project and r["kind"] == kind]
        return sorted(rows, key=lambda r: str(r["ts"]))[-limit:]


@pytest.fixture(autouse=True)
def table(monkeypatch) -> _Table:
    t = _Table()
    monkeypatch.setattr(SINK_DOOR, lambda *a, **k: t)
    monkeypatch.setattr("beeverforge.observability.query.records_of_kind", t.of_kind)
    # the factory's own board is not what is under test, and a write reports to it
    monkeypatch.setattr("beeverforge.product.module._tell_the_factory", lambda *a, **k: None)
    return t


class _Forge:
    """The forge's reads over the context repository: no proposal branch is in flight."""

    def list_branches(self, repo: str = "", *, prefix: str = ""):
        return []

    def pr_for_head(self, head: str, *, repo: str = ""):
        return ""


class _Board:
    def add_item(self, *, issue_url):
        return True

    def set_column(self, *, issue, issue_url, name):
        return True


def _no_model(**_kw) -> str:
    raise AssertionError("no judgement was expected here")


def _module(project: Project, base: Path | None = None, *, corpus: Corpus | None = None,
            tracker=None, judge=_no_model) -> ProductModule:
    ctx = ProductContext(link=ProductLink(active=True, docs_repo=project.product.docs_repo,
                                          kind="ok"),
                         corpus=corpus if corpus is not None else Corpus(),
                         requirements_dir="requirements")
    module = ProductModule(project, token="", context=ctx, tracker=tracker, board=_Board())
    module._clone_url = lambda repo: str(base)
    module._forge = lambda: _Forge()
    module._forge_kind = lambda: "github"
    module._workspace = lambda: (None, None)
    module._role = lambda **_kw: SimpleNamespace(judge_same=judge)
    return module
