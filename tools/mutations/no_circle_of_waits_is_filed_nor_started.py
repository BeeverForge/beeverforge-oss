"""No circle of waits is filed, made by an edit, or started — proven by breaking it.

THE CLAIMS, each held by `tests/test_no_circle_of_waits_is_filed_nor_started.py`:

  1. a breakdown's circle goes back to its writer before anything of it is filed, bounded; a card
     still in one is not filed and the rest is; a card that names itself is a circle of one; a
     circle through cards of the board, or the part they wait on, is found;
  2. an edit that closes one is refused with the circle, and the Tech Lead is not asked about a card
     that waits for this one;
  3. the pickup and every start by name hold the cards of one and the ones behind it, in shadow and
     by force too, and a chain that could not be read is not a chain with no circle;
  4. the queue, the Tech Lead, the board and the proposal say it.
"""

TEST = "tests/test_no_circle_of_waits_is_filed_nor_started.py"

CIRCLES = "beeverforge/runtime/circles.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
ACTS = "beeverforge/runtime/temporal/activities.py"
READY = "beeverforge/runtime/ready.py"
CATALOG = "beeverforge/actions/catalog.py"
ORDER = "beeverforge/runtime/pickup_order.py"
SIGHT = "beeverforge/techlead/sight.py"
BOARD = "beeverforge/product/board_view.py"

MUTATIONS = [
    # ── 1. a breakdown ─────────────────────────────────────────────────────────────────────────
    ("a circle is filed", MODULE,
     "            circle = waits_of.circle(fronts, index)\n",
     "            circle = []\n"),
    ("the writer of a circle is never asked", MODULE,
     "    if waits.left <= 0:\n        return False\n",
     "    return False\n"),
    ("the writer's answer changes a card outside the circle", MODULE,
     "        if not at or at[0] - 1 not in inside:\n",
     "        if not at or at[0] - 1 not in range(len(fronts)):\n",
     TEST + "::test_the_writers_answer_is_taken_for_the_cards_of_the_circle_alone"),
    ("a card that names itself is read as waiting for nothing", ROLE,
     "    return [b for b in dict.fromkeys(said) if 1 <= b <= count]\n",
     "    return [b for b in dict.fromkeys(said) if 1 <= b <= count and b != own]\n"),
    ("a card waiting on the part being filed is not seen", MODULE,
     "                for waiting in self.awaited.get(title, ()):\n",
     "                for waiting in ():\n"),
    ("what stands on a circle is filed before it is known", MODULE,
     "            pick = next(i for i in left if circles.through(graph, i))\n",
     "            pick = left[0]\n"),

    # ── 2. an edit ─────────────────────────────────────────────────────────────────────────────
    ("a delivered card still closes a circle", CIRCLES,
     "        if t.state == \"closed\":\n            continue\n",
     ""),
    ("a wait on a title closes no circle", CIRCLES,
     "        if len(part.matches) == 1:\n",
     "        if False:\n"),
    ("a Jira key in another case is another card", CIRCLES,
     "    return (bare if own else f\"{repo}#{bare}\").upper()\n\n\ndef of_the_board(",
     "    return (bare if own else f\"{repo}#{bare}\")\n\n\ndef of_the_board("),
    ("the Tech Lead is asked about a card that waits for this one", ACTS,
     "        if _waits_for_this_one(project, tracker, ticket, ref):\n",
     "        if False:\n"),

    # ── 3. no door starts one ──────────────────────────────────────────────────────────────────
    ("the pickup lets a card go that its own circle holds", ACTS,
     '                if d in in_column or d in running or (d in found and not found[d].delivered)]\n',
     '                if d != key(ref) and not circles.through(graph, key(ref)) and (\n                    d in in_column or d in running or (d in found and not found[d].delivered))]\n'),
    ("the pickup does not say the circle", ACTS,
     "        circle = circles.ahead_of(graph, key(ref))\n",
     "        circle = []\n"),
    ("a start by name asks nothing about a circle", READY,
     "    held = _in_a_circle(project, ref, card)\n",
     "    held = None\n"),
    ("a chain that could not be read is a chain with no circle", READY,
     "    if unknown:\n        return _could_not_run(",
     "    if False:\n        return _could_not_run("),
    ("force starts a card of a circle", CATALOG,
     "    if answer.circle:\n", "    if False:\n"),
    ("a chain is followed for ever", CIRCLES,
     "        if len(graph) >= FOLLOWED:\n", "        if len(graph) >= 10 * FOLLOWED:\n            "
     "raise AssertionError('followed past its bound')\n        if False:\n"),

    # ── 4. it is said ──────────────────────────────────────────────────────────────────────────
    ("the queue does not carry the circle", ORDER,
     '                             circle=circle, turned_away=turned,\n',
     '                             circle=(), turned_away=turned,\n'),
    ("the Tech Lead's dependencies do not say the circle", SIGHT,
     "    for found in circles.every(graph):\n", "    for found in ():\n"),
    ("the board calls a card of a circle ready", "beeverforge/runtime/startable.py",
     "    circle = reading_.circles.get(ref)\n", "    circle = None\n"),
    ("the proposal offers the cards of a circle", MODULE,
     "    round_ = {number: circle for number, circle in round_.items() if circle}\n",
     "    round_ = {}\n"),
]
