"""A requirement the corpus does not hold (yet) is "cannot say", never "out of force".

THE CHECK: a sentence is removed as out of force only for a requirement the corpus holds and records
as not in force; a number the corpus does not have leaves the sentence as it is.
"""

TEST = "tests/test_a_card_stops_saying_it_waits_for_a_part_that_has_its_card.py"
MODULE = "beeverforge/product/unfiled_waits.py"

MUTATIONS = [
    ("a number the corpus lacks is not out of force", MODULE,
     "if n is not None and not known(n) and not _cannot_say(known, n)]\n",
     "if n is not None and not known(n)]\n"),
    ("the corpus is asked whether it holds the number", MODULE,
     "    if holds is None or holds(number):\n        return False\n",
     "    if True:\n        return False\n"),
]
