"""A card in a needs-action column is moved only on every fact, and each door asks the same
question — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_stranded_card_is_never_moved_on_a_guess.py`:

  1. **A merged card its deploy watch parked is merged**, read from every row of its record.
  2. **What could not be read is not "not started"**: the record, the ledger, a cut job list.
  3. **A move that failed is said as failed**, and a refused send-back has moved nothing.
  4. **A drag of a card something holds is refused**.
  5. **The role is told why an act was refused**, in words.
"""

TEST = "tests/test_a_stranded_card_is_never_moved_on_a_guess.py"

STATE = "beeverforge/runtime/card_state.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTS = "beeverforge/product/acts.py"
ENDINGS = "beeverforge/runtime/endings.py"
ASKS = "beeverforge/product/techlead_asks.py"

MUTATIONS = [
    ("a merged card its deploy watch parked is read from the latest move only", STATE,
     "            or reading.merged_and_not_delivered(history):\n",
     "            or False:\n"),

    ("a record that could not be read is a card that never started", STATE,
     "        return UNKNOWN, None, \"could not read its record\"\n",
     "        return NOT_STARTED, None, \"\"\n"),

    ("a ledger that could not be read asks nothing of the card", STATE,
     "        rows = list(loop_store.read(str(getattr(project, \"name\", \"\") or \"\"), "
     "strict=True))\n",
     "        rows = list(loop_store.read(str(getattr(project, \"name\", \"\") or \"\")))\n"),

    ("a job list cut at its bound says the card has no job", STATE,
     "    if job is None and len(rows) >= _list_bound():\n",
     "    if False:\n"),

    ("a move that failed stays where something holds the card", CATALOG,
     "            (moved if now else failed).append({**row, \"column\": now or column})\n",
     "            (moved if now else stays).append({**row, \"column\": now or column})\n"),

    ("a send-back is refused only after the card was moved", CATALOG,
     "    if precheck is not None:\n",
     "    if False:\n"),

    ("a drag of a card with a question waiting is allowed", CATALOG,
     "        if state.kind in (card_state.ASKED, card_state.UNREADABLE):\n",
     "        if False:\n"),

    ("a run is handed every comment ever written when the record could not be read", ENDINGS,
     "        if history is None and _keeps_a_record():\n",
     "        if False:\n"),

    ("an ask for a card whose engine did not answer says the factory started it", ASKS,
     "        outcome = (\"unreadable\" if state.kind in (card_state.UNREADABLE, "
     "card_state.UNKNOWN)\n                   else \"started\")\n",
     "        outcome = \"started\"\n"),

    ("the role is not told never to send a person to a button", ACTS,
     "            \"never tell them to press a button, or to open a page or a card, to do it \"\n"
     "            \"themselves.\")",
     "            \"\")"),
]
