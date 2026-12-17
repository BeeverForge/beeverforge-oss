"""A card asked first that cannot start is not proposed first.

THE CHECK: `queueing.cannot_be_first` keeps out of a move first a queued card a start door turns
away or a circle holds, and `already_there` reads the head of the column as first.
"""

TEST = "tests/test_a_card_that_cannot_start_is_not_proposed_first.py"
QUEUEING = "beeverforge/product/queueing.py"

MUTATIONS = [
    ("a card that cannot start is proposed first", QUEUEING,
     "                if place == FIRST:\n                    numbers, cannot = cannot_be_first(",
     "                if False:\n                    numbers, cannot = cannot_be_first("),
    ("a card held by a start door counts as one that can start", QUEUEING,
     "        if at is None or getattr(at, \"position\", None):\n            goes.append(number)\n",
     "        if True:\n            goes.append(number)\n"),
    ("only the numbered cards say what is first", QUEUEING,
     "        there = starts[:k] == asked or column[:k] == asked\n",
     "        there = starts[:k] == asked\n"),
    ("a card already first is not said with why it has no number", QUEUEING,
     "                    said += unnumbered(module, numbers, language)\n",
     "                    said += []\n"),
]
