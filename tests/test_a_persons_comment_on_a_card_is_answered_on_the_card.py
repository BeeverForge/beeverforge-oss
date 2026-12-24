# Only what other test files import from here; this file's own tests left in a cut.
from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

SINCE = datetime(2026, 12, 9, 15, 0, tzinfo=UTC)


def said(author: str, body: str, at: str = "2026-12-11T10:00:00+00:00"):
    return SimpleNamespace(author=author, body=body, created_at=at)
