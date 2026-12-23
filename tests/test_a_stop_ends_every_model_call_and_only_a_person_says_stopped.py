# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import time

import pytest

from beeverforge.product.module import ProductModule, WriteResult
from beeverforge.runtime.temporal import activities as acts
from tests.test_the_po_streams_its_answer_and_can_be_stopped import (  # noqa: F401 — imported from here by another test
    LANG,
    _harness,
    _Module,
    _project,
    _Staged,
    _tool,
    _turn_in_a_thread,
    memory,
    metered,
)


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(acts.activity, "heartbeat", lambda *a: None)
    monkeypatch.setattr(acts, "_STOP_POLL", 0.02)
    monkeypatch.setattr(acts, "_STOP_BACKOFF_MAX", 0.2)


def _until_ended(halt, seconds: float = 10.0):
    def _work(_abandoned):
        deadline = time.monotonic() + seconds
        while not halt.is_set() and time.monotonic() < deadline:
            time.sleep(0.01)
        return "stopped" if halt.requested else "ran to its end"
    return _work


class _WritesForReal(_Module):
    """A turn whose module took a write through the REAL `ProductModule._checked_write`, on the
    real semaphore, before the model was asked."""

    _checked_write = ProductModule._checked_write

    def answer(self, question, *, context="", conversation="", pending=""):
        self._checked_write(act="a requirement", kind="requirement", text=question, seen=None,
                            write=lambda: WriteResult(ok=True, ref="REQ-0001"),
                            found=lambda item: None)
        return super().answer(question, context=context, conversation=conversation,
                              pending=pending)
