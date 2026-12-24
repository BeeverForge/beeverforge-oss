"""A line of a conversation, a requirement and a card are indexed in PIECES, each with its own
vector, so what was said in the middle of a long answer is found by its meaning (#1302).

THE DEFECT: a line of a conversation was ONE item with ONE vector however long it was (a requirement
and a card too, the card cut at 4,000 characters). The vector of twenty thousand characters is the
mean of everything in it - close to nothing in particular - so one rule of a long requirement, or
what was said in the middle of a long answer, could be found only when the words happened to match,
never by meaning.
"""

from __future__ import annotations

import re

import pytest

from beeverforge.product.index.items import CHUNK_CHARS, RULE_CHARS, chunks
from beeverforge.product.index.search import Query, search
from beeverforge.product.triage import Ticket
from tests import index_bed as bed
from tests import pieces_bed as pb
from tests.index_bed import lines_in_the_index  # noqa: F401

pytestmark = pytest.mark.usefixtures("lines_in_the_index")

FACT = "Customers get their reimbursement within thirty days of the return."
ASK = "how long until the money comes back?"
ASK_WORDS = "refund window"


def _line(text: str, *, ts="2026-11-02T10:00:00+00:00", where="room-a"):
    return bed.said(where, text, ts=ts)


def test_what_was_said_in_the_middle_of_a_long_line_is_found_by_its_meaning(tmp_path):
    long = pb.long_line(FACT, before=2500, after=2500)
    assert len(long) > 30_000
    index = pb.built(tmp_path, said=[_line(long)], embedder=pb.Diluting())
    # the question shares no word with the fact: only the vector of the piece can find it
    found = search(index, Query(text="refund", own="room-b", overheard=True),
                   embedder=pb.Diluting())
    [hit] = found.hits
    assert "reimbursement" in hit.text
    assert hit.semantic == 1 and hit.lexical is None


def test_the_hit_says_which_piece_and_where_in_the_line_it_starts(tmp_path):
    long = pb.long_line(FACT, before=900, after=900)
    index = pb.built(tmp_path, said=[_line(long)], embedder=pb.Diluting())
    [hit] = search(index, Query(text="refund", own="room-b", overheard=True),
                   embedder=pb.Diluting()).hits
    assert re.fullmatch(r"part \d+ of \d+", hit.locator)
    start, end = hit.extra["from"], hit.extra["to"]
    # a reader opens the line at that place and finds the fact there
    assert FACT in long[start:end]
    assert hit.extra["piece"] > 1 and hit.extra["ts"] == "2026-11-02T10:00:00+00:00"


def test_a_short_line_is_exactly_the_item_it_always_was(tmp_path):
    short = f"Please note: {FACT}"
    index = pb.built(tmp_path, said=[_line(short)], embedder=pb.Diluting())
    with index.open() as con:
        rows = con.execute("SELECT id, text, locator, extra FROM items").fetchall()
    [row] = rows
    assert row["text"] == short and row["locator"] == ""
    assert row["id"].count("#") == 0 and "piece" not in row["extra"]


def test_a_long_line_is_one_group_so_one_source_is_one_hit(tmp_path):
    long = pb.long_line(FACT + " " + FACT.replace("thirty", "forty"), before=1500, after=1500)
    index = pb.built(tmp_path, said=[_line(long)], embedder=pb.Diluting())
    with index.open() as con:
        groups = {r[0] for r in con.execute("SELECT grp FROM items")}
        pieces = con.execute("SELECT count(*) FROM items").fetchone()[0]
    assert len(groups) == 1 and pieces > 5
    found = search(index, Query(text="refund", own="room-b", overheard=True, limit=8),
                   embedder=pb.Diluting())
    assert len(found.hits) == 1


def test_a_card_keeps_its_whole_body_and_a_fact_past_four_thousand_characters_is_found(tmp_path):
    body = pb.long_line(FACT, before=1500, after=300)
    assert body.find(FACT) > 4000
    card = Ticket(number="77", title="Returns", body=body, state="closed",
                  state_reason="completed", updated_at="2026-09-01T00:00:00Z")
    index = pb.built(tmp_path, cards=[card], embedder=pb.Diluting())
    with index.open() as con:
        texts = [r[0] for r in con.execute("SELECT text FROM items ORDER BY rowid")]
    assert FACT in " ".join(texts)
    assert texts[0].startswith("Returns\n\n")
    [hit] = search(index, Query(text="refund", own="room-b"), embedder=pb.Diluting()).hits
    assert hit.kind == "card" and "reimbursement" in hit.text and hit.status == "closed"


def test_a_numbered_rule_of_a_requirement_is_found_by_its_own_piece(tmp_path):
    rules = [f"{n}. {pb.prose(120, n, paragraphs=False)}" for n in range(1, 40)]
    rules.insert(23, f"24. {FACT}")
    index = pb.built(tmp_path, reqs=[pb.requirement(7, "## Rules\n\n" + "\n\n".join(rules))],
                     embedder=pb.Diluting())
    [hit] = search(index, Query(text="refund", own="room-b"), embedder=pb.Diluting()).hits
    assert hit.kind == "requirement" and hit.number == 7 and "reimbursement" in hit.text
    assert re.fullmatch(r"§ Rules, part \d+ of \d+", hit.locator)


def test_a_numbered_rule_stays_whole_inside_one_piece():
    rules = [f"{n}. {pb.prose(60 + 17 * (n % 5), n, paragraphs=False)}" for n in range(1, 30)]
    longest = f"30. {pb.prose(450, 3, paragraphs=False)}"
    assert CHUNK_CHARS < len(longest) < RULE_CHARS
    rules.append(longest)
    cut = [text for _where, text in chunks("\n\n".join(rules), rules=True)]
    for rule in rules:
        assert sum(rule in piece for piece in cut) == 1, rule[:30]


def test_a_cut_is_never_in_the_middle_of_a_word():
    words = [f"word{n:05d}" for n in range(6000)]
    text = " ".join(words)
    cut = [piece for _where, piece in chunks(text)]
    assert len(cut) > 20 and all(len(p) <= CHUNK_CHARS for p in cut)
    assert " ".join(cut).split() == words


def test_a_long_answer_is_cut_at_its_list_items():
    items = [f"- item {n}: {pb.prose(30, n)}" for n in range(80)]
    cut = [piece for _where, piece in chunks("\n".join(items))]
    assert len(cut) > 3
    for piece in cut:
        assert all(line.startswith("- item ") for line in piece.split("\n"))


def test_the_hit_shows_the_whole_piece_that_matched_not_its_first_half(tmp_path):
    paragraph = pb.prose(150, 4, paragraphs=False) + " " + FACT
    assert 900 < len(paragraph) < CHUNK_CHARS
    long = "\n\n".join([pb.prose(1500, 1), paragraph, pb.prose(1500, 2)])
    index = pb.built(tmp_path, said=[_line(long)], embedder=pb.Diluting())
    [hit] = search(index, Query(text="refund", own="room-b", overheard=True),
                   embedder=pb.Diluting()).hits
    assert FACT in hit.text


def test_the_offsets_of_pieces_that_repeat_are_each_its_own_place():
    from beeverforge.product.index.items import Item, in_pieces

    paragraph = pb.prose(150, 3, paragraphs=False)
    text = "\n\n".join([paragraph] * 6)
    item = Item(id="x", grp="x", product="acme", kind="turn", source="a conversation", text=text)
    pieces = in_pieces(item)
    assert len(pieces) == 6
    starts = [p.extra["from"] for p in pieces]
    assert starts == [n * (len(paragraph) + 2) for n in range(6)]
    assert all(text[p.extra["from"]:p.extra["to"]] == paragraph for p in pieces)
