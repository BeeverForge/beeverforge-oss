"""The product owner's conversations are kept until a person deletes them (lot 6, section 4.6).

WHAT WAS WRONG: the role's memory expired. A conversation row carried `expires_at = now + 180 days`,
the daily purge deleted it, and four more places (the recall index, the product index's `_forget`,
the search record, the sink's read) forgot on the same constant. Every read of a conversation was
a window that broke silently as a table grew (300, 32,000 and 100,000 rows), and deleting one
conversation left its distillate and the bytes it freed in the index file.

WHAT IS HELD HERE:
  1. a conversation row carries no expiry unless the operator sets `BEEVERFORGE_CONVERSATION_
     RETENTION_DAYS`; anything but a positive whole number is refused in the log and read as
     "for good"; every OTHER kind of row keeps its expiry and its sweep;
  2. rows written the old way are re-stamped before the first purge after the upgrade, once;
  3. the recall index, the index's turns and the search record forget on the operator's bound only;
  4. a table larger than every old ceiling is read whole (recall rebuild) and erased whole;
  5. deleting a conversation leaves its text in no file: not the metrics store, not the product
     index (every kind of item, the distillate included), not the recall index;
  6. a dated archive of what cannot be rebuilt, kept for N days, written only when a directory is
     set, with a schedule that exists only then.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
import tarfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.memory import recall, transcript
from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

ENV = "BEEVERFORGE_CONVERSATION_RETENTION_DAYS"
MARK = "zorbulax7731"


@pytest.fixture
def home(tmp_path, monkeypatch):
    """A real sqlite sink, the log root and the memory directory under `tmp_path`."""
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv(ENV, raising=False)
    monkeypatch.delenv("BEEVERFORGE_BACKUP_DIR", raising=False)
    monkeypatch.delenv("BEEVERFORGE_BACKUP_KEEP_DAYS", raising=False)
    monkeypatch.setattr("beeverforge.paths.project_memory_dir",
                        lambda p: tmp_path / "memory" / p.name)
    return tmp_path


def _project(name: str = "acme"):
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef

    return Project(name=name, repo_path="/t", language="en",
                   tracker=ProviderRef(kind="github", repo="a/b"),
                   forge=ProviderRef(kind="github", repo="a/b"),
                   product=ProductConfig(docs_repo=f"{name}/docs", agent_name="Clara", admins=[]))


def _sink(home: Path) -> SqliteMetricsSink:
    return SqliteMetricsSink(home / "metrics.db")


def _expiries(home: Path, kind: str) -> list:
    with sqlite3.connect(home / "metrics.db") as con:
        return [r[0] for r in con.execute(
            "SELECT expires_at FROM metrics WHERE kind = ? ORDER BY sk", (kind,))]


def _bulk(path: Path, project: str, rows: int, *, thread, text, since: datetime) -> None:
    """`rows` conversation rows written straight into the table — cheap, and the same shape
    `record` writes (one `executemany`, one second apart)."""
    SqliteMetricsSink(path).record(MetricRecord(project=project, ticket="seed", kind="job",
                                                  ts="2025-01-01T00:00:00+00:00"))

    def gen():
        for i in range(rows):
            ts = (since + timedelta(seconds=i)).isoformat()
            who = thread(i)
            sk = f"{ts}#{who}#person"
            data = {"project": project, "ticket": who, "ts": ts, "kind": "message",
                    "role": "person", "expires_at": None, "extra": {"text": text(i), "actor": "x"},
                    "pk": project, "sk": sk}
            yield project, sk, "message", ts, who, None, json.dumps(data)

    with sqlite3.connect(path) as con:
        con.executemany("INSERT OR REPLACE INTO metrics (pk, sk, kind, ts, ticket, expires_at, "
                        "data) VALUES (?,?,?,?,?,?,?)", gen())


# ── 1. no expiry unless the operator says so ────────────────────────────────────────────────────

def test_a_conversation_is_kept_for_good_unless_the_operator_sets_a_bound(home, monkeypatch):
    assert transcript.retention_days() is None
    assert transcript.record("acme", thread="room:a", role="person", text="olá") != ""
    assert _expiries(home, "message") == [None]

    monkeypatch.setenv(ENV, "90")
    assert transcript.retention_days() == 90
    transcript.record("acme", thread="room:a", role="agent", text="oi",
                      at="2026-12-09T10:00:00+00:00")
    bound = [e for e in _expiries(home, "message") if e is not None]
    assert bound == [int(datetime(2026, 12, 9, 10, tzinfo=UTC).timestamp()) + 90 * 86400]


@pytest.mark.parametrize("value", ["0", "-5", "abc", "1.5", "", "  ", "10 days"])
def test_a_bound_that_is_not_a_positive_whole_number_is_said_and_read_as_for_good(
        value, monkeypatch, caplog):
    monkeypatch.setenv(ENV, value)
    with caplog.at_level(logging.WARNING):
        assert transcript.retention_days() is None
    if value.strip():
        assert any(ENV in r.getMessage() for r in caplog.records), caplog.text


def test_only_conversation_rows_lose_their_expiry(home):
    sink = _sink(home)
    soon = int(time.time()) + 3600
    for kind in ("person", "card_accepted", "preview", "channel_message"):
        assert sink.record(MetricRecord(project="acme", ticket="t", kind=kind, expires_at=soon,
                                        ts="2026-12-01T00:00:00+00:00"))
    transcript.record("acme", thread="room:a", role="person", text="olá")

    assert sink.keep_forever("message") == 0, "the conversation row was already for good"
    for kind in ("person", "card_accepted", "preview", "channel_message"):
        assert _expiries(home, kind) == [soon], kind
    assert sink.purge_expired(now=soon + 1) == 4
    assert _expiries(home, "message") == [None]


# ── 2. the migration ────────────────────────────────────────────────────────────────────────────

def _old_way(home: Path) -> tuple[int, int]:
    """A store as 0.3.x wrote it: conversation rows stamped 180 days, one about to expire, and a
    person row that must keep its expiry."""
    sink = _sink(home)
    now = int(time.time())
    for n, expires in enumerate((now + 100 * 86400, now - 60)):
        assert sink.record(MetricRecord(
            project="acme", ticket="room:a", kind="message", role="person", expires_at=expires,
            ts=f"2026-06-0{n + 1}T10:00:00+00:00", extra={"text": f"{MARK} {n}"}))
    assert sink.record(MetricRecord(project="acme", ticket="t", kind="person", expires_at=now - 5,
                                    ts="2026-06-01T10:00:00+00:00"))
    return now, now - 5


def test_rows_written_the_old_way_are_re_stamped_once_and_before_a_purge(home):
    now, person_expiry = _old_way(home)

    assert transcript.keep_forever() == 2
    assert _expiries(home, "message") == [None, None]
    with sqlite3.connect(home / "metrics.db") as con:
        for (data,) in con.execute("SELECT data FROM metrics WHERE kind = 'message'"):
            assert json.loads(data)["expires_at"] is None, "the row's own JSON still carries it"
    assert transcript.keep_forever() == 0, "the migration is idempotent"
    assert _sink(home).purge_expired(now=now + 400 * 86400) == 1, "only the person row goes"
    assert _expiries(home, "person") == []
    assert len(_sink(home).records_of_kind("acme", "message")) == 2


def test_the_first_scheduled_purge_after_the_upgrade_re_stamps_before_it_deletes(home):
    from beeverforge.runtime.temporal.activities import purge_expired_records

    _old_way(home)

    said = asyncio.run(purge_expired_records())

    assert "purged 1 expired row(s)" in said, said        # the person row, not a conversation
    assert _expiries(home, "message") == [None, None]


def test_the_migration_leaves_rows_alone_while_the_operator_has_set_a_bound(home, monkeypatch):
    _old_way(home)
    monkeypatch.setenv(ENV, "180")

    assert transcript.keep_forever() == 0
    assert all(e is not None for e in _expiries(home, "message"))


# ── 3. every place the 180 days was enforced ────────────────────────────────────────────────────

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _said(i: int, ts: datetime, text: str) -> recall.Said:
    return recall.Said(id=f"t:room:a:{i}", ts=ts.isoformat(), store=recall.CONVERSATION,
                       where="room:a", role="person", actor="", text=text)


def test_the_recall_index_keeps_what_is_old_unless_the_operator_bounds_it(tmp_path, monkeypatch):
    rows = [{"ts": T0.isoformat(), "ticket": "room:a", "role": "person",
             "extra": {"text": "fechamento antigo"}}]
    later = T0 + timedelta(days=900)

    kept = recall.refresh("acme", tmp_path, transcript_rows=lambda n: rows, now=later)
    assert len(kept.rows) == 1

    monkeypatch.setenv(ENV, "180")
    forgot = recall.refresh("acme", tmp_path, transcript_rows=lambda n: rows, now=later)
    assert forgot.rows == {}


def test_the_search_record_keeps_what_is_old_unless_the_operator_bounds_it(tmp_path, monkeypatch):
    from beeverforge.product.index import retrieval
    from beeverforge.product.index.search import Found, Query

    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path))
    old = datetime.now(UTC) - timedelta(days=900)

    def record(words, when=None):
        retrieval.record("repo:acme/docs", by=retrieval.ENGINE,
                         found=Found(query=Query(text=words), hits=[]), now=when)

    record("old words", old)
    record("new words")
    assert [r["query"] for r in retrieval.recorded("repo:acme/docs")] == ["old words", "new words"]

    monkeypatch.setenv(ENV, "180")
    record("newer words")
    assert [r["query"] for r in retrieval.recorded("repo:acme/docs")] == ["new words",
                                                                          "newer words"]


def test_the_index_forgets_a_turn_on_the_operator_s_bound_only(home, monkeypatch):
    from beeverforge.product.index.items import from_turn
    from beeverforge.product.index.store import Index
    from beeverforge.product.index.sync import Synced, _forget

    key = "repo:acme/docs"
    index = Index(key)
    old = _said(1, datetime.now(UTC) - timedelta(days=900), "an old line")
    with index.open() as con, con:
        item = from_turn(old, product=key)
        index.replace_group(con, item.grp, "v", [item])

    def count() -> int:
        with index.open() as con:
            return con.execute("SELECT COUNT(*) FROM items").fetchone()[0]

    with index.open() as con:
        _forget(con, datetime.now(UTC), Synced())
    assert count() == 1

    monkeypatch.setenv(ENV, "180")
    done = Synced()
    with index.open() as con:
        _forget(con, datetime.now(UTC), done)
    assert count() == 0 and done.forgotten == 1


# ── 4. permanent rows stay readable ─────────────────────────────────────────────────────────────

def test_the_recall_rebuild_reads_every_row_of_a_table_larger_than_its_old_ceiling(home, tmp_path):
    rows = recall.FETCH * 16 + 500                    # the old ceiling was 32,000
    _bulk(home / "metrics.db", "acme", rows, thread=lambda i: "room:a",
          text=lambda i: f"fechamento numero{i}", since=T0)

    index = recall.refresh("acme", tmp_path / "idx", now=T0 + timedelta(days=1))

    assert len(index.rows) == rows
    assert recall.refresh("acme", tmp_path / "idx", now=T0 + timedelta(days=1)).rows.keys() \
        == index.rows.keys(), "a second refresh reads what is new and adds nothing"


def test_a_rebuild_reads_only_what_is_newer_than_the_index(home, tmp_path):
    _bulk(home / "metrics.db", "acme", 50, thread=lambda i: "room:a",
          text=lambda i: f"linha numero{i}", since=T0)
    recall.refresh("acme", tmp_path / "idx", now=T0)
    pages = []
    real = transcript.scan

    def spy(project, **kw):
        pages.append(kw.get("since"))
        return real(project, **kw)

    import unittest.mock as mock

    with mock.patch.object(transcript, "scan", spy):
        recall.refresh("acme", tmp_path / "idx", now=T0)
    assert pages and pages[0], "the second refresh asked for what is newer than the first"


def test_a_row_written_late_with_an_older_stamp_is_indexed_by_the_next_refresh(home, tmp_path):
    """Review of #1056, F2: `transcript.record(at=...)` stamps the arrival time of a message, so a
    row can be written after a newer one with an earlier `ts`. The refresh started at the index's
    last line and never saw it."""
    _bulk(home / "metrics.db", "acme", 50, thread=lambda i: "room:a",
          text=lambda i: f"linha numero{i}", since=T0)
    recall.refresh("acme", tmp_path / "idx", now=T0)
    _bulk(home / "metrics.db", "acme", 1, thread=lambda i: "room:b",
          text=lambda i: "chegou tarde zorbulax9", since=T0 + timedelta(seconds=5))

    index = recall.refresh("acme", tmp_path / "idx", now=T0)

    assert any("zorbulax9" in row["text"] for row in index.rows.values())
    assert len(index.rows) == 51, "the overlap adds nothing twice"


def test_an_index_built_under_the_old_ceiling_is_rebuilt_whole(home, tmp_path):
    """Review of #1056, F3: an index with holes (it was built from the newest 2,000 to 32,000 rows)
    kept its `last_ts` and was only ever topped up. Its version says it must be rebuilt."""
    _bulk(home / "metrics.db", "acme", 50, thread=lambda i: "room:a",
          text=lambda i: f"linha numero{i}", since=T0)
    path = tmp_path / "idx" / recall.INDEX_FILE
    path.parent.mkdir()
    newest = (T0 + timedelta(days=2)).isoformat()   # far beyond the rows: only a rebuild reads them
    path.write_text(json.dumps({"version": 1, "project": "acme", "last_ts": {"conversation": newest},
                                "rows": {}, "postings": {}}), encoding="utf-8")

    index = recall.refresh("acme", tmp_path / "idx", now=T0)

    assert len(index.rows) == 50, "the rows older than the old index's last line are in it now"
    assert json.loads(path.read_text(encoding="utf-8"))["version"] == recall.INDEX_VERSION


def test_a_scan_pages_through_every_row_whatever_the_page_size(home):
    _bulk(home / "metrics.db", "acme", 1001, thread=lambda i: "room:a", text=lambda i: str(i),
          since=T0)

    pages = list(transcript.scan("acme", page=100))

    assert [len(p) for p in pages] == [100] * 10 + [1]
    assert len({r["sk"] for p in pages for r in p}) == 1001
    later = list(transcript.scan("acme", since=(T0 + timedelta(seconds=1000)).isoformat()))
    assert [len(p) for p in later] == [1]


def test_erase_deletes_a_conversation_inside_a_table_larger_than_its_old_scan(home):
    old = 100_000 + 50                                  # the old window was the newest 100,000
    _bulk(home / "metrics.db", "acme", old,
          thread=lambda i: "room:target" if i < 5 or i == 77_777 else "room:other",
          text=lambda i: f"{MARK} {i}" if i < 5 or i == 77_777 else "keep", since=T0)

    lines, complete = transcript.erase("acme", thread="room:target")

    assert (lines, complete) == (6, True)
    with sqlite3.connect(home / "metrics.db") as con:
        assert con.execute("SELECT COUNT(*) FROM metrics WHERE ticket = 'room:target'"
                           ).fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM metrics WHERE ticket = 'room:other'"
                           ).fetchone()[0] == old - 6
    assert MARK.encode() not in _bytes(home / "metrics.db")


def test_a_scan_neither_skips_nor_repeats_rows_that_share_a_moment(home):
    path = home / "metrics.db"
    SqliteMetricsSink(path).record(MetricRecord(project="acme", ticket="seed", kind="job",
                                                ts="2025-01-01T00:00:00+00:00"))
    ts = T0.isoformat()
    with sqlite3.connect(path) as con:
        con.executemany(
            "INSERT INTO metrics (pk, sk, kind, ts, ticket, expires_at, data) VALUES (?,?,?,?,?,?,?)",
            [("acme", f"{ts}#room:a#r{i}", "message", ts, "room:a", None,
              json.dumps({"project": "acme", "ticket": "room:a", "ts": ts, "kind": "message",
                          "role": "person", "extra": {"text": f"x{i}"}, "sk": f"{ts}#room:a#r{i}"}))
             for i in range(7)])

    got = [r["sk"] for page in transcript.scan("acme", page=2) for r in page]

    assert got == sorted(set(got)) and len(got) == 7, got


def test_erase_deletes_only_what_this_product_wrote_under_its_key(home):
    from beeverforge.product.key import product_key

    project = _project()
    key = product_key(project)
    transcript.record(project, thread="room:a", role="person", text="ours")
    # a row of the same partition and conversation that carries no product mark is not this
    # product's (`rows`' rule): it is written before the mark existed, under another registry name
    SqliteMetricsSink(home / "metrics.db").record(MetricRecord(
        project=key, ticket="room:a", ts="2026-01-01T00:00:00+00:00", kind="message",
        role="person", extra={"text": "not ours"}))

    assert transcript.erase(project, thread="room:a") == (1, True)

    assert [r["extra"]["text"] for r in _sink(home).records_of_kind(key, "message")] \
        == ["not ours"]


def test_erase_leaves_another_products_rows_of_the_same_name_alone(home):
    transcript.record("acme", thread="room:a", role="person", text="acme words")
    transcript.record("other", thread="room:a", role="person", text="other words")

    assert transcript.erase("acme", thread="room:a") == (1, True)
    assert [r["extra"]["text"] for r in _sink(home).records_of_kind("other", "message")] \
        == ["other words"]


class _Plain:
    """A store that records and reads the newest rows of a kind, and can neither page, read by a key
    nor delete by one - what a store added from outside offers before it declares more."""

    def __init__(self, inner):
        self.record, self.records_of_kind = inner.record, inner.records_of_kind


def test_a_store_that_cannot_delete_by_a_key_is_walked_whole_and_its_lines_are_blanked(
        home, monkeypatch):
    transcript.record("acme", thread="room:a", role="person", text="to go", actor="ana")
    transcript.record("acme", thread="room:b", role="person", text="to stay", actor="ana")
    plain = _Plain(_sink(home))
    monkeypatch.setattr("beeverforge.observability.registry.deployment_metrics_sink",
                        lambda: plain)

    assert transcript.erase("acme", thread="room:a") == (1, True)

    rows, _full = transcript.rows("acme", limit=10)
    [blank] = [r for r in rows if r["ticket"] == "room:a"]
    assert blank["extra"]["text"] == "" and blank["extra"][transcript.ERASED_MARK]
    assert transcript.recent("acme", thread="room:a") == []
    assert [t.text for t in transcript.recent("acme", thread="room:b")] == ["to stay"]


def test_a_move_copies_every_line_of_the_conversation(home):
    _bulk(home / "metrics.db", "acme", 100_010, thread=lambda i: "room:a" if i < 3 else "room:z",
          text=lambda i: f"line {i}", since=T0)

    assert transcript.move("acme", source="room:a", target="room:b") == 3


# ── 5. deleting a conversation erases it everywhere ─────────────────────────────────────────────

def _bytes(path: Path) -> bytes:
    return b"".join(p.read_bytes() for p in (path, path.with_name(path.name + "-wal"))
                    if p.exists())


def _a_build_that_keeps_deleted_bytes(monkeypatch) -> None:
    real = sqlite3.connect

    def connect(*args, **kwargs):
        conn = real(*args, **kwargs)
        conn.execute("PRAGMA secure_delete=OFF")
        return conn

    monkeypatch.setattr(sqlite3, "connect", connect)


def test_deleting_a_conversation_leaves_its_words_in_no_file(home, monkeypatch):
    from beeverforge.paths import project_memory_dir
    from beeverforge.product import sessions
    from beeverforge.product.index.items import (
        DISTILLATE,
        Item,
        conversation_digest,
        from_turn,
    )
    from beeverforge.product.index.store import Index, index_path
    from beeverforge.product.key import product_key

    _a_build_that_keeps_deleted_bytes(monkeypatch)
    project = _project()
    key = product_key(project)
    thread = "person:ana"
    stamp = transcript.record(project, thread=thread, role="person",
                              text=f"the {MARK} is a secret", actor="ana")
    transcript.record(project, thread="room:other", role="person", text="a harmless line")
    memory = project_memory_dir(project)
    recall.refresh(project.name, memory, partition=transcript.partition(project))
    said = recall.Said(id="x", ts=stamp, store=recall.CONVERSATION, where=thread, role="person",
                       actor="", text=f"the {MARK} is a secret")
    digest = conversation_digest(thread)
    index = Index(key)
    with index.open() as con, con:
        turn = from_turn(said, product=key)
        index.replace_group(con, turn.grp, "v1", [turn])
        for kind in ("distillate",):
            summary = Item(id=f"{kind}:{digest}", grp=f"{kind}:{digest}", product=key,
                           kind=DISTILLATE, source="a conversation", conversation=digest,
                           text=f"summary: {MARK} again")
            index.replace_group(con, summary.grp, "v1", [summary])
        other = Item(id="doc:1", grp="doc:1", product=key, kind="document", source="a doc",
                     text="a harmless document")
        index.replace_group(con, other.grp, "v1", [other])
    files = [home / "metrics.db", index_path(key), memory / recall.INDEX_FILE]
    for path in files:
        assert MARK.encode() in _bytes(path), f"{path.name} never held the marker"

    done = sessions.delete(project, conversation=thread)

    assert done.complete and done.lines == 1
    for path in files:
        assert MARK.encode() not in _bytes(path), f"{path.name} still holds the deleted words"
    with index.open() as con:
        assert [r[0] for r in con.execute("SELECT id FROM items")] == ["doc:1"]
    assert [r["extra"]["text"] for r in _sink(home).records_of_kind(key, "message")] \
        == ["a harmless line"]


def test_deleting_a_conversation_leaves_no_thread_summary_and_the_summary_never_expires(home):
    """THE ROLLING SUMMARY IS WHAT THE CONVERSATION SAID: model output, kept with no expiry like
    every other non-derived memory, and deleted with the conversation - not a row left behind."""
    from beeverforge.memory import thread
    from beeverforge.product import sessions
    from beeverforge.product.key import product_key

    project = _project()
    cut = thread.Cut(summary="the gist", notes="- fact: one", through="2026-12-01T00:00:00+00:00",
                     turns=9, at="2026-12-01T00:00:01+00:00")
    for conversation in ("person:ana", "person:bruno"):
        transcript.record(project, thread=conversation, role="person", text="olá", actor="x")
        assert thread.write(project, conversation, cut)

    def rows():
        return _sink(home).records_of_kind(product_key(project), thread.KIND, limit=10)

    assert [r["expires_at"] for r in rows()] == [None, None], "a summary was given an expiry"

    sessions.delete(project, conversation="person:ana")

    assert thread.read(project, "person:ana") is None
    assert [r["ticket"] for r in rows()] == ["person:bruno"], "a thread_summary row was left"
    assert thread.read(project, "person:bruno") is not None


def test_forgetting_a_project_takes_every_rolling_summary_of_it(home):
    from beeverforge.memory import thread

    project = _project()
    cut = thread.Cut(summary="the gist", notes="", through="2026-12-01T00:00:00+00:00", turns=3,
                     at="2026-12-01T00:00:01+00:00")
    for conversation in ("person:ana", "person:bruno"):
        assert thread.write(project, conversation, cut)

    assert thread.forget_product(project) == 2
    assert thread.read(project, "person:ana") is None
    assert thread.read(project, "person:bruno") is None


def test_forgetting_a_conversation_drops_every_kind_the_index_can_hold(home):
    from beeverforge.product.index.items import KINDS, Item, conversation_digest
    from beeverforge.product.index.store import Index

    key = "repo:acme/docs"
    index = Index(key)
    mine, theirs = conversation_digest("room:a"), conversation_digest("room:b")
    with index.open() as con, con:
        for kind in KINDS:
            for who, digest in (("mine", mine), ("theirs", theirs)):
                item = Item(id=f"{kind}:{who}", grp=f"{kind}:{who}", product=key, kind=kind,
                            source="s", text=f"{kind} {who}", conversation=digest)
                index.replace_group(con, item.grp, "v", [item])

    index.forget_conversation("room:a")

    with index.open() as con:
        left = sorted(r[0] for r in con.execute("SELECT id FROM items"))
    assert left == sorted(f"{kind}:theirs" for kind in KINDS), (
        "a kind the index can hold was left behind, or another conversation's went with it")


# ── 6. the backup ───────────────────────────────────────────────────────────────────────────────

def _state(home: Path, project) -> Path:
    from beeverforge.paths import product_state_dir
    from beeverforge.product.key import product_key

    state = product_state_dir(product_key(project))
    (state / "sessions").mkdir(parents=True)
    (state / "index").mkdir()
    (state / "shared_conversations.json").write_text('{"room:a": {"name": "Pricing"}}')
    (state / "sessions" / "ana.json").write_text('{"names": {}}')
    (state / "index" / "memory.sqlite").write_text(f"derived {MARK}")
    (state / "searches.jsonl").write_text(f"derived {MARK}\n")
    return state


def test_a_backup_is_a_dated_archive_of_what_cannot_be_rebuilt(home, monkeypatch):
    from beeverforge import backup

    project = _project()
    _state(home, project)
    transcript.record(project, thread="room:a", role="person", text="a line worth keeping")
    target = home / "backups"
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(target))
    now = datetime(2026, 12, 9, 3, 0, tzinfo=UTC)

    report = backup.run(now=now, projects=[project])

    assert report.path == target / "beeverforge-backup-2026-12-09.tar.gz"
    assert report.path.stat().st_mode & 0o777 == 0o600
    with tarfile.open(report.path) as tar:
        names = sorted(tar.getnames())
        assert "metrics.sqlite" in names
        assert any(n.endswith("/shared_conversations.json") for n in names)
        assert any(n.endswith("/sessions/ana.json") for n in names)
        assert not any("index/" in n or n.endswith("searches.jsonl") for n in names), names
        tar.extract("metrics.sqlite", home / "restored", filter="data")
    with sqlite3.connect(home / "restored" / "metrics.sqlite") as con:
        assert con.execute("SELECT COUNT(*) FROM metrics WHERE kind = 'message'").fetchone()[0] == 1
    said = report.said()
    assert "beeverforge-backup-2026-12-09.tar.gz" in said and "30 days" in said, said


def test_a_backup_keeps_the_days_it_was_told_and_touches_nothing_else(home, monkeypatch):
    from beeverforge import backup

    target = home / "backups"
    target.mkdir()
    for day in ("2026-10-01", "2026-11-20", "2026-12-05"):
        (target / f"beeverforge-backup-{day}.tar.gz").write_bytes(b"x")
    (target / "notes.txt").write_text("not ours")
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(target))
    monkeypatch.setenv("BEEVERFORGE_BACKUP_KEEP_DAYS", "10")

    report = backup.run(now=datetime(2026, 12, 9, 3, 0, tzinfo=UTC), projects=[])

    left = sorted(p.name for p in target.iterdir())
    assert left == ["beeverforge-backup-2026-12-05.tar.gz", "beeverforge-backup-2026-12-09.tar.gz",
                    "notes.txt"]
    assert report.pruned == ["beeverforge-backup-2026-10-01.tar.gz",
                             "beeverforge-backup-2026-11-20.tar.gz"]
    assert "10 days" in report.said()


def test_an_archive_is_kept_for_the_days_it_was_told_not_one_more(home, monkeypatch):
    """Review of #1056, F5: `> days` kept an archive for days + 1 days."""
    from beeverforge import backup

    target = home / "backups"
    target.mkdir()
    for day in ("2026-11-29", "2026-11-30", "2026-12-01"):
        (target / f"beeverforge-backup-{day}.tar.gz").write_bytes(b"x")
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(target))
    monkeypatch.setenv("BEEVERFORGE_BACKUP_KEEP_DAYS", "10")

    report = backup.run(now=datetime(2026, 12, 10, 3, 0, tzinfo=UTC), projects=[])

    assert report.pruned == ["beeverforge-backup-2026-11-29.tar.gz",
                             "beeverforge-backup-2026-11-30.tar.gz"], report.pruned
    assert (target / "beeverforge-backup-2026-12-01.tar.gz").exists()


def test_a_backup_that_cannot_be_written_says_so_and_exits_non_zero(home, monkeypatch):
    """Review of #1056, F6: a full or read-only target was a traceback, not a named failure."""
    from typer.testing import CliRunner

    from beeverforge.cli import app

    blocker = home / "not-a-directory"
    blocker.write_text("a file where the directory should be")
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(blocker / "b"))

    out = CliRunner().invoke(app, ["backup"])

    assert out.exit_code == 1, out.output
    assert "error: " in out.output
    assert "Traceback" not in out.output


@pytest.mark.parametrize("value", ["0", "-1", "x", "2.5"])
def test_a_keep_window_that_is_not_a_positive_whole_number_is_said_and_read_as_thirty(
        value, monkeypatch, caplog):
    from beeverforge import backup

    monkeypatch.setenv("BEEVERFORGE_BACKUP_KEEP_DAYS", value)
    with caplog.at_level(logging.WARNING):
        assert backup.keep_days() == 30
    assert any("BEEVERFORGE_BACKUP_KEEP_DAYS" in r.getMessage() for r in caplog.records)


def test_without_a_directory_there_is_no_backup_and_it_says_why(home):
    from beeverforge import backup

    with pytest.raises(backup.NotConfigured, match="BEEVERFORGE_BACKUP_DIR"):
        backup.run(projects=[])


def test_a_conversation_deleted_before_the_backup_is_not_in_it(home, monkeypatch):
    from beeverforge import backup
    from beeverforge.product import sessions

    project = _project()
    transcript.record(project, thread="person:ana", role="person", text=f"{MARK} words")
    sessions.delete(project, conversation="person:ana")
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(home / "b"))

    report = backup.run(now=datetime(2026, 12, 9, tzinfo=UTC), projects=[project])

    with tarfile.open(report.path) as tar:
        tar.extract("metrics.sqlite", home / "r", filter="data")
    assert MARK.encode() not in _bytes(home / "r" / "metrics.sqlite")


def test_the_scheduled_activity_says_what_it_wrote_or_why_it_wrote_nothing(home, monkeypatch):
    from beeverforge.runtime.temporal.activities import back_up_product_state

    assert "BEEVERFORGE_BACKUP_DIR" in asyncio.run(back_up_product_state())
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(home / "b"))
    said = asyncio.run(back_up_product_state())
    assert "beeverforge-backup-" in said and (home / "b").is_dir()


class _Engine:
    def __init__(self):
        self.created, self.deleted = {}, []

    async def create_schedule(self, sid, schedule):
        self.created[sid] = schedule

    async def list_schedules(self):
        async def _each():
            for sid in list(self.created):
                yield type("Listed", (), {"id": sid})()

        return _each()

    def get_schedule_handle(self, sid):
        engine = self

        class _Handle:
            async def delete(self):
                engine.deleted.append(sid)
                engine.created.pop(sid, None)

        return _Handle()


def test_the_daily_schedule_exists_only_while_a_directory_is_set(monkeypatch):
    from beeverforge.runtime.temporal import schedule

    engine = _Engine()

    async def connect(*a, **k):
        return engine

    monkeypatch.setattr(schedule, "connect", connect)
    monkeypatch.delenv("BEEVERFORGE_BACKUP_DIR", raising=False)

    said = asyncio.run(schedule.ensure_metrics_backup())
    assert engine.created == {} and engine.deleted == [] and "BEEVERFORGE_BACKUP_DIR" in said

    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", "/srv/backups")
    asyncio.run(schedule.ensure_metrics_backup())
    built = engine.created[schedule.METRICS_BACKUP_SCHEDULE_ID]
    assert built.action.workflow == "MetricsBackupWorkflow"
    assert built.spec.intervals[0].every == timedelta(hours=24)

    monkeypatch.delenv("BEEVERFORGE_BACKUP_DIR")
    assert asyncio.run(schedule.ensure_metrics_backup()).startswith("no backup scheduled")
    assert asyncio.run(schedule.retire_metrics_backup())
    assert schedule.METRICS_BACKUP_SCHEDULE_ID in engine.deleted and engine.created == {}


def test_retiring_the_schedules_of_a_removed_project_keeps_the_backups_schedule(monkeypatch):
    """Review of #1056, F8: the sweep of orphan schedules lists every schedule of the engine, and
    the daily backup belongs to no project: it must survive it."""
    from types import SimpleNamespace

    from beeverforge.runtime.temporal import schedule

    engine = _Engine()

    async def connect(*a, **k):
        return engine

    monkeypatch.setattr(schedule, "connect", connect)
    monkeypatch.setattr("beeverforge.registry.ProjectRegistry.list",
                        lambda self: [SimpleNamespace(name="acme")])
    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", "/srv/backups")
    asyncio.run(schedule.ensure_metrics_backup())
    engine.created[f"{schedule.WATCH_SCHEDULE_PREFIX}-gone"] = object()

    retired = asyncio.run(schedule.retire_orphan_schedules())

    assert len(retired) == 1 and f"{schedule.WATCH_SCHEDULE_PREFIX}-gone" in retired[0], retired
    assert schedule.METRICS_BACKUP_SCHEDULE_ID in engine.created


def test_the_worker_registers_the_backup_and_reconciles_its_schedule_at_boot():
    import inspect

    from beeverforge.runtime.temporal import schedule
    from beeverforge.runtime.temporal.activities import back_up_product_state
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    assert back_up_product_state in WORKER_ACTIVITIES
    assert "ensure_metrics_backup()" in inspect.getsource(schedule.ensure_all)
    assert "MetricsBackupWorkflow" in Path("beeverforge/runtime/temporal/worker.py").read_text()


def test_the_command_writes_the_archive_and_says_where(home, monkeypatch):
    from typer.testing import CliRunner

    from beeverforge.cli import app

    monkeypatch.setenv("BEEVERFORGE_BACKUP_DIR", str(home / "b"))
    out = CliRunner().invoke(app, ["backup"])
    assert out.exit_code == 0, out.output
    assert "beeverforge-backup-" in out.output
    monkeypatch.delenv("BEEVERFORGE_BACKUP_DIR")
    refused = CliRunner().invoke(app, ["backup"])
    assert refused.exit_code != 0 and "BEEVERFORGE_BACKUP_DIR" in refused.output


# ── the docs say it ─────────────────────────────────────────────────────────────────────────────

def test_the_documents_name_the_variables_the_restore_and_the_deleted_conversation_s_age():
    text = Path("docs/rotation-and-retention.md").read_text(encoding="utf-8")
    reference = Path("docs/reference/configuration.md").read_text(encoding="utf-8")

    for name in (ENV, "BEEVERFORGE_BACKUP_DIR", "BEEVERFORGE_BACKUP_KEEP_DAYS"):
        assert name in text and name in reference, name
    assert "### Restoring a backup" in text
    assert "a deleted conversation" in text and "keep window" in text


def test_the_adr_that_fixed_the_180_days_is_amended():
    text = Path("docs/adr/0025-delivery-closes-with-the-client.md").read_text(encoding="utf-8")

    assert "Amended 2026-12-09" in text
    assert "until a person deletes it" in text.split("Amended 2026-12-09", 1)[1]
    assert "Amended 2026-12-09" in Path("docs/adr/0053-the-guardians-memory.md").read_text(
        encoding="utf-8")
