"""The metrics store's default path is relative: the same words name another file from another
directory, and that file gets its tables too."""

from __future__ import annotations

from beeverforge.observability.sqlite_metrics import SqliteMetricsSink


def test_a_read_from_another_directory_prepares_the_store_it_finds_there(tmp_path, monkeypatch):
    for name in ("one", "two"):
        (tmp_path / name).mkdir()
        monkeypatch.chdir(tmp_path / name)
        assert SqliteMetricsSink("metrics.db").scan() == [], name
