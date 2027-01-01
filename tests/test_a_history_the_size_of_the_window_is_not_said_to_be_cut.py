"""What a conversation touched says that older acts were not read only when some were not."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.memory import messages
from beeverforge.product import conversation_context


@pytest.mark.parametrize("asks, cut", [(2, False), (3, False), (4, True)])
def test_only_a_history_longer_than_what_is_read_is_said_to_be_cut(
        tmp_path, monkeypatch, asks, cut):
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setattr(messages, "READ_LAST", 3)
    for n in range(asks):
        messages.ask("acme", f"draft {n}", token=f"room{n}|x", approve="yes", reject="no")
    gaps: list[str] = []

    conversation_context._acts(SimpleNamespace(name="acme"), f"room{asks - 1}", "ana",
                               conversation_context._Named(), gaps)

    assert bool(gaps) is cut, gaps
