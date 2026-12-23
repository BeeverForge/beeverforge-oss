# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript

THREAD = "person:ana"


@pytest.fixture
def books(monkeypatch, tmp_path) -> Project:
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    project = Project(name="books", repo_path="/work/books", language="en",
                      tracker=ProviderRef(kind="local", repo="books", options={}),
                      product=ProductConfig(docs_repo="acme/books-docs", admins=["ana"],
                                            agent_name="Nina"))
    ProjectRegistry().add(project)
    return project


#: When the first turn of a test is said: an hour ago, so every row is inside its retention.
SAID_FROM = datetime.now(UTC) - timedelta(hours=1)


def _said(project, thread: str, n: int, *, size: int = 1000, prefix: str = "turn",
          start: int = 0) -> list[str]:
    """`n` turns of `size` characters in `thread`, alternating the person and the role, said a
    second apart from `start` seconds after `SAID_FROM`.

    STAMPED WHEN SAID (`at`), as every turn that arrives is (`engine.Message.at`, #394), never by
    the clock of the write: this machine's wall clock stepped back 89 ms every 30 s under the
    suite's load (measured, 2026-10-10), and forty writes a few milliseconds apart then came back
    in the clock's order — which is the clock's question, not the page's."""
    texts = []
    for i in range(n):
        text = f"{prefix} {i:03d} " + "x" * (size - len(prefix) - 5)
        role = "person" if i % 2 == 0 else "agent"
        at = (SAID_FROM + timedelta(seconds=start + i)).isoformat()
        assert transcript.record(project, thread=thread, role=role, text=text, at=at,
                                 actor="ana" if role == "person" else "")
        texts.append(text)
    return texts
