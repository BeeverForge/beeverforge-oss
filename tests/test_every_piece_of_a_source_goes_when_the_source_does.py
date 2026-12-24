"""Deleting a conversation, and a line leaving the transcript's retention, take EVERY piece of it -
rows, full-text entries and bytes - not just the first (#1302)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beeverforge.product.index.items import conversation_digest
from beeverforge.product.index.sync import Synced, _forget
from tests import index_bed as bed
from tests import pieces_bed as pb
from tests.index_bed import lines_in_the_index  # noqa: F401

pytestmark = pytest.mark.usefixtures("lines_in_the_index")


def _rows(index) -> tuple[int, int]:
    with index.open() as con:
        return (con.execute("SELECT count(*) FROM items").fetchone()[0],
                con.execute("SELECT count(*) FROM fts").fetchone()[0])


def _two_conversations(tmp_path):
    mine = bed.said("room-a", pb.long_line("The reimbursement was agreed.", before=3000, after=3000),
                    ts="2026-11-01T10:00:00+00:00")
    other = bed.said("room-b", pb.long_line("The warranty is two years.", before=3000, after=3000),
                     ts="2026-11-02T10:00:00+00:00")
    return pb.built(tmp_path, said=[mine, other], embedder=pb.Diluting())


def test_deleting_a_conversation_takes_every_piece_of_its_long_lines(tmp_path):
    index = _two_conversations(tmp_path)
    items, words = _rows(index)
    assert items == words and items > 20
    assert index.forget_conversation("room-a") == 1
    left_items, left_words = _rows(index)
    assert 0 < left_items < items and left_items == left_words
    with index.open() as con:
        assert con.execute("SELECT count(*) FROM items WHERE conversation = ?",
                           (conversation_digest("room-a"),)).fetchone()[0] == 0
        assert con.execute("SELECT count(*) FROM fts WHERE fts MATCH 'reimbursement'"
                           ).fetchone()[0] == 0
    assert b"reimbursement was agreed" not in index.path.read_bytes()


def test_a_line_past_the_transcripts_retention_leaves_with_all_its_pieces(tmp_path, monkeypatch):
    index = _two_conversations(tmp_path)
    monkeypatch.setattr("beeverforge.memory.transcript.retention_cutoff",
                        lambda now: datetime(2026, 11, 2, tzinfo=UTC))
    done = Synced()
    with index.open() as con:
        _forget(con, datetime(2026, 12, 1, tzinfo=UTC), done)
    assert done.forgotten == 1
    items, words = _rows(index)
    assert items == words
    with index.open() as con:
        assert {r[0] for r in con.execute("SELECT DISTINCT conversation FROM items")} == {
            conversation_digest("room-b")}
