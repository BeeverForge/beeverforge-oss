# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.product import blockers
from beeverforge.product.corpus import Corpus, Requirement
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import deployment  # noqa: F401 — imported from here by another test


def _corpus(*rows: tuple[int, str, int | None]) -> Corpus:
    return Corpus(requirements=[Requirement(number=n, slug=f"r{n}", path=f"requirements/{n}.md",
                                            status=status, superseded_by=by)
                                for n, status, by in rows])


@pytest.fixture
def requirements(monkeypatch):
    """Which requirements the product has: set by the test."""
    from beeverforge.techlead import sight

    held: dict = {}

    def context(_project):
        return SimpleNamespace(available=True, corpus=held["corpus"], link=SimpleNamespace(kind=""),
                               reason="")

    monkeypatch.setattr(sight, "_product_context", context)
    monkeypatch.setattr(blockers, "unreadable", lambda _project: {})
    return lambda *rows: held.update(corpus=_corpus(*rows))
