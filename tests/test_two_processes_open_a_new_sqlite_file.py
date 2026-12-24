"""Two processes open a brand-new SQLite file at once: the one that finds it held waits (#379).

The other process here is a real one, holding the write lock on a file nobody has converted to WAL
yet: SQLite refuses the conversion at once then, whatever the connection's busy timeout says."""

from __future__ import annotations

import sqlite3
import subprocess
import sys

import pytest

from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
from beeverforge.product.index import store
from beeverforge.product.index.store import Index

_HOLDER = """
import sqlite3, sys, time
con = sqlite3.connect(sys.argv[1], isolation_level=None)
con.execute("BEGIN IMMEDIATE")
con.execute("CREATE TABLE holder (x)")
print("held", flush=True)
time.sleep(0.7)
con.execute("COMMIT")
"""


def _another_process_holds(path) -> subprocess.Popen:
    other = subprocess.Popen([sys.executable, "-c", _HOLDER, str(path)],
                             stdout=subprocess.PIPE, text=True)
    assert other.stdout.readline().strip() == "held"
    return other


def test_a_metric_written_while_another_process_holds_the_new_store_lands(tmp_path):
    path = tmp_path / "metrics.db"
    other = _another_process_holds(path)
    landed = SqliteMetricsSink(path).record(
        MetricRecord(project="p", ticket="1", kind="job", ts="2026-01-01T00:00:00Z"))
    assert other.wait(timeout=30) == 0
    assert landed is True


def test_an_index_opened_while_another_process_holds_the_new_file_waits_and_keeps_it(tmp_path):
    path = tmp_path / "memory.sqlite"
    other = _another_process_holds(path)
    with Index("p", path=path).open() as con:
        tables = {row[0] for row in con.execute("SELECT name FROM sqlite_master")}
    assert other.wait(timeout=30) == 0
    assert "holder" in tables, "the file the other process was writing was deleted under it"
    assert "items" in tables


def test_an_index_that_is_given_up_on_leaves_no_connection_open(tmp_path, monkeypatch):
    opened = []

    def refused(con, *_a, **_k):
        opened.append(con)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(store, "open_wal", refused)

    with pytest.raises(sqlite3.OperationalError), Index("books", path=tmp_path / "i.db").open():
        pass

    with pytest.raises(sqlite3.ProgrammingError):   # what a closed connection answers
        opened[0].execute("SELECT 1")
