""""It is done" sends on a card held at any gate, by one definition of what holds a card.

THE CHECK: the card's state and the parked list a resume answers read one definition
(`briefing.held_at`); "it is done" on a card at its merge has the merge decided again, and a gate
only a person answers is said, never "not stopped".
"""

TEST = "tests/test_it_is_done_sends_on_a_card_held_at_any_gate.py"
BRIEFING = "beeverforge/product/briefing.py"
PARKED = "beeverforge/product/parked.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the parked list reads its own two states again", PARKED,
     "        if row.get(\"project\") != project or held_at(row) not in ANSWERED_BY_A_RESUME:\n",
     "        if row.get(\"project\") != project or row.get(\"state\") not in (\"on_hold\", "
     "\"needs_refinement\"):\n"),
    ("a held job is only one of the parked states", BRIEFING,
     "    if not (waits_on_a_person(row) or str(row.get(\"state\") or \"\") in (*PARKED, "
     "*AT_A_GATE)):\n",
     "    if str(row.get(\"state\") or \"\") not in PARKED:\n"),
    ("a card at its merge is handed to the resume of a park", CATALOG,
     "    if gate == \"merge\":\n        _gate, bad = await _answer_gate(",
     "    if False:\n        _gate, bad = await _answer_gate("),
    ("a production approval is resumed as a park", CATALOG,
     "    if gate in (\"approval\", \"wedged\"):\n",
     "    if gate in (\"wedged\",):\n"),
]
