"""A decision with a written answer reads ANSWERED in any order its rows are read in (#814).

Since #813 a decision the person replied to is closed as `replied`; when an answer is later
written, `close_decisions_written` appends a second closed row with the same key, carrying
`answered` and `answered_in`. `fold` kept the last closed row it read, and a scan returns rows in
no guaranteed order: read `replied` after `answered` and the decision read REPLIED again, so a
later conversation asked a question that was already answered. Every other loop, and a decision
that was never answered, keeps "the last closed write wins".
"""

from __future__ import annotations

from dataclasses import replace
from itertools import permutations

import pytest

from beeverforge.memory.ledger import (
    ANSWERED,
    ANSWERED_IN,
    CANCELLED,
    CLOSED,
    DECISION,
    QUESTION,
    REMEDY,
    REPLIED,
    close_by_observation,
    decision_ended,
    fold,
    open_loop,
)

_PLACE = "requirement 12, decision row 3"


def _decision():
    return open_loop(DECISION, "thread-7", owner="product", about="pricing", ts="T1")


def _answered(loop, place=_PLACE):
    """The answered close, built the way `close_decisions_written` builds it."""
    return replace(loop, state=CLOSED, outcome=ANSWERED,
                   context={**loop.context, ANSWERED_IN: place})


def _closed(loop, outcome, **context):
    return replace(loop, state=CLOSED, outcome=outcome, context={**loop.context, **context})


def test_a_written_answer_reads_answered_in_every_read_order():
    opened = _decision()
    replied = close_by_observation([opened], {(DECISION, "thread-7", "pricing"): REPLIED})[0]
    answered = _answered(opened)
    for rows in permutations([opened, replied, answered]):
        folded = fold(list(rows))
        assert len(folded) == 1
        assert decision_ended(folded[0]) == ANSWERED, [r.outcome for r in rows]
        assert folded[0].context[ANSWERED_IN] == _PLACE


@pytest.mark.parametrize("kind", [REMEDY, QUESTION])
def test_other_loops_keep_the_last_closed_write(kind):
    opened = open_loop(kind, "478", owner="techlead", about="sig", ts="T1")
    answered = _closed(opened, ANSWERED, **{ANSWERED_IN: _PLACE})
    worked = _closed(opened, "worked")
    for first, last in ((answered, worked), (worked, answered)):
        assert fold([opened, first, last]) == [last]


@pytest.mark.parametrize("earlier", [
    pytest.param(REPLIED, id="replied"),
    pytest.param(ANSWERED, id="legacy-answered-with-no-place"),
])
def test_a_decision_never_answered_keeps_the_last_closed_write(earlier):
    opened = _decision()
    one = _closed(opened, earlier)
    cancelled = _closed(opened, CANCELLED)
    for first, last in ((one, cancelled), (cancelled, one)):
        assert fold([opened, first, last]) == [last]


def test_a_later_written_answer_replaces_an_earlier_one():
    opened = _decision()
    here = _answered(opened, "requirement 12")
    there = _answered(opened, "fact 4")
    for first, last in ((here, there), (there, here)):
        assert fold([opened, first, last]) == [last]
