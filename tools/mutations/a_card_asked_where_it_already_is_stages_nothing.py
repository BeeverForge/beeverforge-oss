"""A card a person asks to put where it already is in the queue stages nothing, and the reply says
where it is.

THE CHECK: before the question, the cards asked for a place are compared with the queue as the
board reads it; already there, in the order asked, is no proposal.
"""

TEST = "tests/test_a_card_asked_where_it_already_is_stages_nothing.py"
QUEUEING = "beeverforge/product/queueing.py"

MUTATIONS = [
    # RE-PINNED 2026-12-15: a card asked first that cannot start is kept out before this, and the
    # head of the column is first too
    ("cards already where they are asked are proposed anyway", QUEUEING,
     "                there = already_there(module, numbers, place, anchor) if numbers else \"\"\n",
     "                there = \"\"\n"),
    ("a card already first is not seen as first", QUEUEING,
     "        there = starts[:k] == asked or column[:k] == asked\n", "        there = False\n"),
    ("a card already at the end is not seen at the end", QUEUEING,
     "        there = column[-k:] == asked\n", "        there = False\n"),
    ("a card beside its anchor is not seen beside it", QUEUEING,
     "            else column[i + 1:i + 1 + k] == asked\n", "            else False\n"),
    ("a card in the backlog beside a queued one is taken as already there", QUEUEING,
     "    if not found or any(stage != QUEUE for _ref, stage, _column in found.values()):\n",
     "    if not found:\n"),
    ("a queue that could not be read is taken as the card already there", QUEUEING,
     "    if read is None:\n        return \"\"\n    column = [canonical_ref(r) for r in "
     "read.column]\n    k = len(asked)\n",
     "    if read is None:\n        return \"already.first\"\n    column = [canonical_ref(r) for r "
     "in read.column]\n    k = len(asked)\n"),
]
