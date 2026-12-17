"""The queue's order is one answer on every surface — proven by breaking it.

THE CLAIMS, each held by
`tests/test_the_queue_order_is_one_on_every_surface_with_a_held_card_a_window_and_a_priority.py`:

  1. **"Queued, in this order" names first a card the pickup starts.**
  2. **"Already there" gives the number the board shows**, none for a held card.
  3. **A placement is not said to be a start**: a held card, a priority that outranks it.
  4. **The Tech Lead's queue reads the whole board** and the board read takes its numbers.
  5. **A card of another repository keeps its place**, and a place is never `None`.
"""

TEST = ("tests/test_the_queue_order_is_one_on_every_surface_with_a_held_card_a_window_and_a_"
        "priority.py")

SIGHT = "beeverforge/techlead/sight.py"
ASKS = "beeverforge/product/techlead_asks.py"
VIEW = "beeverforge/product/board_view.py"

MUTATIONS = [
    ("a card the pickup holds is named first in the confirmed sentence", SIGHT,
     "    started = [r for r in named if getattr(found.place(r), \"position\", None) is not None]\n",
     "    started = named\n"),

    ("\"already there\" answers the line index, not the number the board shows", ASKS,
     "        return _answer(True, \"same\", said, position=getattr(place, \"position\", None),\n"
     "                       waits_for=[_shown(d) for d in held])",
     "        return _answer(True, \"same\", said, position=order.index(ref) + 1)"),

    ("a held card that was placed is said to have moved there", ASKS,
     "    if held:\n        # PLACED, AND NOT STARTING",
     "    if False:\n        # PLACED, AND NOT STARTING"),

    ("a placement a priority outranks is said to have moved there", ASKS,
     "    elif not there:\n",
     "    elif False:\n"),

    ("the Tech Lead's queue reads the 300 newest cards of the board", SIGHT,
     "        tickets, error = read_board(project, token=token, limit=0)\n",
     "        tickets, error = read_board(project, token=token)\n"),

    ("the board read numbers the cards by itself, over what it was given", VIEW,
     "                   done=done, places=queue_found.places if todo else None,\n",
     "                   done=done, places=None,\n"),

    ("a card of another repository has no place by its own id", SIGHT,
     "        return found if found is not None else self.places.get(self.alias.get(key, \"\"))",
     "        return found"),

    ("a card the places hold no place for is numbered by its line", SIGHT,
     "            line if places is None else None)\n",
     "            line)\n"),
]
