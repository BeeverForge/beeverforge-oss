"""The sentence of a card that waits on a part never says the part is filed as a card that was
closed as not delivered.

THE CHECK: a ref taken from the record of filed parts is dropped when it names a card of the board
that is withdrawn (`ports.withdrawn`); the open card that carries the part is then the one named,
or the sentence is left.
"""

TEST = "tests/test_a_card_stops_saying_it_waits_for_a_part_that_has_its_card.py"
MODULE = "beeverforge/product/unfiled_waits.py"

MUTATIONS = [
    ("a ref naming a withdrawn card is dropped", MODULE,
     "if r and r not in given_up]\n",
     "if r]\n"),
    ("only withdrawn cards are given up", MODULE,
     "given_up = {ref_label(c.number) for c in tickets or () if withdrawn(c)}\n",
     "given_up = set()\n"),
]
