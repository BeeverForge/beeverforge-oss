"""A card closed as not delivered covers no part of a requirement.

THE CHECK: the cards a writer's "already on the board" claim is verified against, and the cards the
writer is shown as doing the work, leave out a card the tracker says was closed as not delivered
(`ports.withdrawn`); a card closed as done still covers.
"""

TEST = "tests/test_a_part_leaves_the_list_only_with_a_card.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    ("a card closed as not done is one a claim can be verified against", MODULE,
     "                         else [t for t in carrying if not withdrawn(t)])\n",
     "                         else list(carrying))\n"),
]
