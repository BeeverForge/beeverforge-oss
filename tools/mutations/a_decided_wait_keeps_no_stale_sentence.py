"""A card whose wait a person decided is still brought up to date when its part has a card.

THE CHECK: `unfiled_waits.stale` leaves an open queued card to the settling only while the settling
can still write its wait; a decided wait is amended like every other sentence.
"""

TEST = "tests/test_a_decided_wait_keeps_no_stale_sentence.py"
RULE = "beeverforge/product/unfiled_waits.py"

MUTATIONS = [
    ("every open queued card is left to the settling", RULE,
     "        if queued and not closed and _to_be_settled(t):\n",
     "        if queued and not closed:\n"),
    ("a decided wait counts as one to settle", RULE,
     "    return bool(title_awaited(ticket))\n", "    return True\n"),
]
