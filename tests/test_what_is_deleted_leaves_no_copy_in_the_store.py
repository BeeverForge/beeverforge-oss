"""What a person deletes is in no page of the metrics store, the copies a growing table left behind
included (#201). SQLite leaves those unless `secure_delete` is on while the table grows, and
whether it is on by default depends on how the library was built."""

from __future__ import annotations

import sqlite3

import pytest

from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

_MARK = "zorbulax"


@pytest.fixture
def a_library_built_without_it(monkeypatch):
    real = sqlite3.connect

    def connect(*args, **kwargs):
        con = real(*args, **kwargs)
        con.execute("PRAGMA secure_delete=OFF")
        return con

    monkeypatch.setattr(sqlite3, "connect", connect)


@pytest.mark.parametrize("rows", [6, 60])
def test_a_deleted_text_is_in_no_page_of_the_file(tmp_path, a_library_built_without_it, rows):
    store = SqliteMetricsSink(tmp_path / "metrics.db")
    for i in range(rows):
        gone = i % 3 == 0
        assert store.record(MetricRecord(
            project="p", ticket="gone" if gone else "kept", kind="memory",
            ts=f"2026-01-01T00:00:{i:02d}Z", extra={"text": _MARK if gone else "other"}))

    assert store.delete_ticket("p", "memory", "gone") == rows // 3

    for file in tmp_path.iterdir():
        assert _MARK.encode() not in file.read_bytes(), file.name
