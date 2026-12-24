"""An index built before pieces - a long line, a requirement and a card held whole under one
vector - is brought up to date by the next syncs, and a search meanwhile finds what it found
before (#1302).

  - a short line keeps its row and its vector, and is not embedded again;
  - a long one is cut again, and its pieces' vectors are made in the same sync;
  - a sync spends at most `RECUT_SECONDS` on cutting again: what is left keeps its old rows,
    which still answer, and the next sync (or the scheduled pass) takes them;
  - a source whose TEXT changed is never left for later.
"""

from __future__ import annotations

import pytest

from beeverforge.product.index import sync as sync_module
from beeverforge.product.index.items import digest_of, from_turn
from beeverforge.product.index.search import Query, search
from beeverforge.product.index.sync import sync
from tests import index_bed as bed
from tests import pieces_bed as pb
from tests.index_bed import lines_in_the_index  # noqa: F401

pytestmark = pytest.mark.usefixtures("lines_in_the_index")

FACT = "The reimbursement is paid within thirty days of the return."


def _old_index(tmp_path, lines, emb):
    """What the previous version left: every line one item under `digest_of(text, addressed)`."""
    index = pb.index_of(tmp_path)
    with index.open() as con:
        with con:
            for line in lines:
                item = from_turn(line, product=index.key)
                index.replace_group(con, item.grp, digest_of(item.text, item.addressed), [item])
    sync(index, said=[], embedder=emb, embed_limit=None)
    with index.open() as con:
        assert con.execute("SELECT count(*), count(vector) FROM items").fetchone()[:] == (
            len(lines), len(lines))
    return index


def _lines():
    short = bed.said("room-a", "A short note about the warranty.", ts="2026-11-01T10:00:00+00:00")
    long = bed.said("room-a", pb.long_line(FACT, before=2500, after=2500),
                    ts="2026-11-02T10:00:00+00:00")
    return short, long


def test_a_short_line_keeps_its_row_and_its_vector_and_a_long_one_is_cut_again(tmp_path):
    short, long = _lines()
    emb = pb.Diluting()
    index = _old_index(tmp_path, [short, long], emb)
    with index.open() as con:
        before = {r["grp"]: (r["rowid"], bytes(r["vector"])) for r in
                  con.execute("SELECT grp, rowid, vector FROM items")}
    emb.calls = 0
    # a turn's budget of vectors is smaller than what was cut again: the pieces are embedded in
    # THIS sync anyway, or the line would be found by its words only until a later one
    done = sync(index, said=[short, long], embedder=emb, embed_limit=3)
    with index.open() as con:
        rows = con.execute("SELECT grp, rowid, vector FROM items ORDER BY rowid").fetchall()
    short_grp = from_turn(short, product="acme").grp
    kept = [r for r in rows if r["grp"] == short_grp]
    assert [(r["rowid"], bytes(r["vector"])) for r in kept] == [before[short_grp]]
    pieces = [r for r in rows if r["grp"] != short_grp]
    assert len(pieces) > 5 and all(r["vector"] is not None for r in pieces)
    assert done.recut == len(pieces) and emb.calls == len(pieces)


def test_a_search_meanwhile_finds_the_line_by_its_old_row_until_it_is_cut_again(tmp_path,
                                                                                monkeypatch):
    short, long = _lines()
    emb = pb.Diluting()
    index = _old_index(tmp_path, [short, long], emb)
    bound = sync_module.RECUT_SECONDS
    monkeypatch.setattr(sync_module, "RECUT_SECONDS", -1.0)
    done = sync(index, said=[short, long], embedder=emb)
    assert done.deferred == 1 and "left to be cut into pieces" in done.sentence()
    with index.open() as con:
        assert con.execute("SELECT count(*) FROM items").fetchone()[0] == 2
    found = search(index, Query(text="reimbursement", own="room-b", overheard=True),
                   embedder=emb)
    assert len(found.hits) == 1 and found.hits[0].locator == ""   # the old row, by its words
    monkeypatch.setattr(sync_module, "RECUT_SECONDS", bound)
    done = sync(index, said=[short, long], embedder=emb)
    assert done.deferred == 0
    found = search(index, Query(text="refund", own="room-b", overheard=True), embedder=emb)
    assert len(found.hits) == 1 and found.hits[0].locator.startswith("part")


def test_the_scheduled_pass_has_no_bound_and_cuts_everything_again(tmp_path, monkeypatch):
    short, long = _lines()
    emb = pb.Diluting()
    index = _old_index(tmp_path, [short, long], emb)
    monkeypatch.setattr(sync_module, "RECUT_SECONDS", -1.0)
    assert sync(index, said=[short, long], embedder=emb, embed_limit=None).deferred == 0


def test_a_requirement_whose_text_changed_is_never_left_for_later(tmp_path, monkeypatch):
    emb = pb.Diluting()
    index = pb.index_of(tmp_path)
    first = pb.requirement(3, "\n\n".join(f"{n}. {pb.prose(110, n, paragraphs=False)}"
                                          for n in range(1, 20)))
    sync(index, corpus=pb.Corpus(first), embedder=emb, embed_limit=None)
    monkeypatch.setattr(sync_module, "RECUT_SECONDS", -1.0)
    edited = pb.requirement(3, first.body.split("\n\n", 1)[1] + "\n\n20. " + FACT)
    done = sync(index, corpus=pb.Corpus(edited), embedder=emb)
    assert done.deferred == 0 and done.changed == 1
    with index.open() as con:
        assert con.execute("SELECT count(*) FROM items WHERE text LIKE '%reimbursement%'"
                           ).fetchone()[0] == 1
