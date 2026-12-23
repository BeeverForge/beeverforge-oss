"""A Portuguese question word ("qual", "quando", "onde"...) is not a lexical candidate (#1302).

THE DEFECT: the words stage drops English question words (`recall._STOP`: what, which, how...) but
not the Portuguese ones, so "qual o prazo..." made EVERY item that says "qual" a candidate, and
reciprocal rank fusion put those above the semantic neighbours the question was about. Measured on
a bench of 40 facts asked in other words: 7 of 21 Portuguese requirement facts lost to it.
"""

from __future__ import annotations

from beeverforge.product.index import search as search_module
from beeverforge.product.index.search import Query
from tests import index_bed as bed
from tests import pieces_bed as pb


def test_a_portuguese_question_word_is_not_a_candidate_by_itself(tmp_path):
    said = [bed.said("room-a", f"qual {pb.prose(30, n)}", ts=f"2026-11-0{n + 1}T10:00:00+00:00")
            for n in range(6)]
    index = pb.built(tmp_path, said=said)
    with index.open() as con:
        where, params = search_module._filters(index.key, Query(text="qual quando onde"))
        assert search_module._lexical(con, Query(text="qual quando onde"),
                                      search_module.exact_terms("qual quando onde"), where,
                                      params) == []
