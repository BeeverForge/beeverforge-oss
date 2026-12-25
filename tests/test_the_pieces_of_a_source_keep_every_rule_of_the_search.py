"""A source cut into pieces is still ONE source to the search: its pieces carry every mark of it,
and none of them can win, leak, outlive or crowd out what the whole could not (#1302).

  - a source with a hundred matching pieces does not fill the results: the other sources still reach
    the fusion;
  - a requirement superseded is only ever under what replaced it, whichever of its pieces matched,
    and so is a long card that cites it;
  - a private conversation's pieces are its own, and a line said to somebody else is not found by a
    search that was not asked for it;
  - the exact reference tier holds for a long requirement's pieces.
"""

from __future__ import annotations

import pytest

from beeverforge.product.index.items import SUPERSEDED
from beeverforge.product.index.search import Query, search
from beeverforge.product.triage import Ticket
from tests import index_bed as bed
from tests import pieces_bed as pb
from tests.index_bed import lines_in_the_index  # noqa: F401

pytestmark = pytest.mark.usefixtures("lines_in_the_index")

EMB = pb.Diluting


def _many_pieces(count: int) -> str:
    return "\n\n".join(f"A reimbursement note number {n}. {pb.prose(120, n, paragraphs=False)}"
                       for n in range(count))


def test_a_source_with_a_hundred_pieces_does_not_crowd_the_others_out(tmp_path):
    crowd = bed.said("room-a", _many_pieces(150), ts="2026-11-01T10:00:00+00:00")
    others = [bed.said("room-a", f"A reimbursement rule {n}. {pb.prose(400, n, paragraphs=False)}",
                       ts=f"2026-11-0{n + 2}T10:00:00+00:00") for n in range(5)]
    index = pb.built(tmp_path, said=[crowd, *others], embedder=EMB())
    with index.open() as con:
        assert con.execute("SELECT count(*) FROM items WHERE grp LIKE '%2026-11-01%'"
                           ).fetchone()[0] >= 100
    found = search(index, Query(text="refund", own="room-b", overheard=True, limit=8),
                   embedder=EMB())
    assert len({h.grp for h in found.hits}) == 6 and len(found.hits) == 6


def test_a_long_line_is_one_hit_however_many_of_its_pieces_match(tmp_path):
    index = pb.built(tmp_path, said=[bed.said("room-a", _many_pieces(40),
                                              ts="2026-11-01T10:00:00+00:00")], embedder=EMB())
    found = search(index, Query(text="refund", own="room-b", overheard=True, limit=8),
                   embedder=EMB())
    assert len(found.hits) == 1


def test_a_superseded_requirement_is_only_under_what_replaced_it_whichever_piece_matched(tmp_path):
    old_rules = "\n\n".join(f"{n}. {pb.prose(110, n, paragraphs=False)}" for n in range(1, 30))
    old_rules += "\n\n30. The reimbursement is paid in sixty days."
    old_rules += "\n\n" + "\n\n".join(f"{n}. {pb.prose(110, n, paragraphs=False)}"
                                     for n in range(31, 50))
    old = pb.requirement(1, old_rules, status="superseded", superseded_by=2)
    new = pb.requirement(2, "1. Money comes back within thirty days of the return.")
    index = pb.built(tmp_path, reqs=[old, new], embedder=EMB())
    with index.open() as con:
        statuses = {r[0] for r in con.execute("SELECT status FROM items WHERE grp = 'req:0001'")}
        assert con.execute("SELECT count(*) FROM items WHERE grp = 'req:0001'"
                           ).fetchone()[0] > 10
    assert statuses == {SUPERSEDED}
    found = search(index, Query(text="refund", own="room-b"), embedder=EMB())
    assert [h.number for h in found.hits] == [2]
    [old_hit] = found.hits[0].history
    assert old_hit.number == 1 and old_hit.status == SUPERSEDED
    assert "reimbursement" in old_hit.text and old_hit.locator.startswith("part")


def test_a_long_card_that_cites_a_superseded_requirement_is_history_in_every_piece(tmp_path):
    old = pb.requirement(1, "1. Old rule.", status="superseded", superseded_by=2)
    new = pb.requirement(2, "1. Money comes back within thirty days of the return.")
    body = ("Built for REQ-1.\n\n" + pb.prose(400, 1)
            + "\n\nThe reimbursement is paid in sixty days.\n\n" + pb.prose(400, 2))
    card = Ticket(number="9", title="Returns", body=body, state="closed", state_reason="completed",
                  updated_at="2026-09-01T00:00:00Z")
    index = pb.built(tmp_path, reqs=[old, new], cards=[card], embedder=EMB())
    found = search(index, Query(text="refund", own="room-b"), embedder=EMB())
    assert [h.kind for h in found.hits] == ["requirement"]
    assert [(h.kind, h.status) for h in found.hits[0].history if h.kind == "card"] == \
        [("card", SUPERSEDED)]


def test_the_pieces_of_a_private_line_are_read_only_in_its_own_conversation(tmp_path):
    secret = bed.said("person:ana", pb.long_line("My reimbursement went to a second account.",
                                                  before=2000, after=2000),
                      ts="2026-11-01T10:00:00+00:00")
    index = pb.built(tmp_path, said=[secret], embedder=EMB())
    with index.open() as con:
        marks = con.execute("SELECT DISTINCT private, origin_kind, conversation FROM items"
                            ).fetchall()
        assert con.execute("SELECT count(*) FROM items").fetchone()[0] > 5
    assert len(marks) == 1 and marks[0]["private"] == 1 and marks[0]["origin_kind"] == "private"
    seen_by = lambda own: search(index, Query(text="refund", own=own, overheard=True),  # noqa: E731
                                 embedder=EMB()).hits
    assert seen_by("person:bob") == [] and seen_by("room-b") == []
    assert [h.grp for h in seen_by("person:ana")] != []


def test_a_long_line_said_to_somebody_else_is_found_only_by_a_search_asked_for(tmp_path):
    line = bed.said("room-a", pb.long_line("The reimbursement was agreed.", before=2000, after=2000),
                    ts="2026-11-01T10:00:00+00:00", addressed=False)
    index = pb.built(tmp_path, said=[line], embedder=EMB())
    assert search(index, Query(text="refund", own="room-b"), embedder=EMB()).hits == []
    assert len(search(index, Query(text="refund", own="room-b", overheard=True),
                      embedder=EMB()).hits) == 1


def test_the_exact_reference_tier_holds_for_the_pieces_of_a_long_requirement(tmp_path):
    body = "\n\n".join(f"{n}. {pb.prose(110, n, paragraphs=False)}" for n in range(1, 40))
    long_req = pb.requirement(7, body)
    near = bed.said("room-a", "See the reimbursement rule, it is the closest to this question.",
                    ts="2026-11-01T10:00:00+00:00")
    index = pb.built(tmp_path, said=[near], reqs=[long_req], embedder=EMB())
    found = search(index, Query(text="requirement 7 refund", own="room-b", overheard=True),
                   embedder=EMB())
    assert found.hits[0].number == 7 and found.hits[0].exact >= 2
