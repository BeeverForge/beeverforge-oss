"""Whether a card can start now is ONE answer, and every surface that says "ready" says it.

THE ANSWER: a refusal of another text, or one taken in shadow, holding the card; a card awaiting
refinement free; a wait for a card keeping a card out of the queue; a record nobody read said to
hold nothing. THE SURFACES: a selection, a card a person names, the role's board, the board page
and the queue's numbers each going back to their own reading.
"""

TEST = "tests/test_whether_a_card_can_start_is_one_answer.py"
STARTABLE = "beeverforge/runtime/startable.py"
QUEUEING = "beeverforge/product/queueing.py"

MUTATIONS = [
    ("a refusal of another text holds the card", STARTABLE,
     "    return verdict if unchanged else None\n", "    return verdict\n"),
    ("a refusal taken in shadow holds the card", STARTABLE,
     "    if verdict is None or card is None or verdict.ready or verdict.shadow \\\n",
     "    if verdict is None or card is None or verdict.ready \\\n"),
    ("a card awaiting refinement can start", STARTABLE,
     "    if ending is not None:\n        whys.append(Why(REFINEMENT",
     "    if False:\n        whys.append(Why(REFINEMENT"),
    ("a wait for a card keeps a card out of the queue", STARTABLE,
     "        return tuple(w for w in self.whys if w.kind != WAITS)\n",
     "        return self.whys\n"),
    ("a record nobody could read holds nothing", STARTABLE,
     "    unknown = (\"record\",) if reading_.awaiting is None or reading_.refusals is None "
     "else ()\n",
     "    unknown = ()\n"),
    ("a selection proposes a card that cannot start", QUEUEING,
     "        if card.holds:\n", "        if False:\n"),
    ("a card a person names goes in whatever holds it", QUEUEING,
     "        held = [w for w in (card.holds if card else ()) "
     "if w.kind not in startable.GUESSED]\n",
     "        held = []\n"),
    ("the role's board calls ready a card that cannot start", "beeverforge/product/model.py",
     "    held = {r for r in refs if of(r).holds}\n", "    held = set()\n"),
    ("the board page calls ready a card that cannot start", "beeverforge/product/board_view.py",
     "        elif held:\n            card[\"ready\"], card[\"reason\"] = False,",
     "        elif False:\n            card[\"ready\"], card[\"reason\"] = False,"),
    ("the queue numbers a card a start door will turn away", "beeverforge/techlead/sight.py",
     "    turned = _turned_away(project, read)\n", "    turned = {}\n"),
    ("…and the numbering does not hear it", "beeverforge/runtime/pickup_order.py",
     "        if held or lacks or turned:\n", "        if held or lacks:\n"),
]
