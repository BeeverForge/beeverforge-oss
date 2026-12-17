"""A card that waits for a person's acceptance of verifying it by hand stays held — proven by
breaking it: the record answers nothing about it, the door and the card's state hold it whatever its
text became, and the list of what holds the product asks for the acceptance.

THE CLAIMS, each held by
`tests/test_a_card_waiting_for_a_persons_acceptance_is_never_answered_away.py`.
"""

TEST = "tests/test_a_card_waiting_for_a_persons_acceptance_is_never_answered_away.py"

ASKS = "beeverforge/runtime/temporal/asks.py"
ENDINGS = "beeverforge/runtime/endings.py"
STARTABLE = "beeverforge/runtime/startable.py"
STATE = "beeverforge/runtime/card_state.py"
BLOCKERS = "beeverforge/product/blockers.py"
SAID = "beeverforge/product/blockers_said.py"
READINESS = "beeverforge/product/readiness.py"

MUTATIONS = [
    ("the record answers a card that waits for an acceptance", ASKS,
     "    by_hand = _waits_for_acceptance(ticket)\n", "    by_hand = False\n"),

    ("a card that cannot be read that way is held", ASKS,
     "        return bool(readiness.awaits_acceptance(ticket))\n",
     "        return True\n"),

    ("no card is said to wait for an acceptance", READINESS,
     "    return _manual(card)\n\n\n# ── the deliverable",
     "    return ()\n\n\n# ── the deliverable"),

    ("a line written on the card lifts a refusal for the acceptance", ENDINGS,
     "    if not all(e.found_by == START_CHECK for e in endings):\n        return True\n",
     "    if True:\n        return True\n"),

    ("an accepted card stays held by its old refusal", ENDINGS,
     "        return not readiness.awaits_acceptance(ticket)\n", "        return False\n"),

    ("a recorded refusal for the acceptance lifts with the text", STARTABLE,
     "    if _by_hand_unaccepted(verdict, card):\n", "    if False:\n"),

    ("the card's state calls it ended", STATE,
     "    if kind in (NOT_STARTED, ENDED, ASKED, AWAITING_REFINEMENT) and _waits",
     "    if kind in () and _waits"),

    ("a question waiting on the card hides the acceptance", STATE,
     "    if kind in (NOT_STARTED, ENDED, ASKED, AWAITING_REFINEMENT) and _waits",
     "    if kind in (NOT_STARTED, ENDED, AWAITING_REFINEMENT) and _waits"),

    ("the Portuguese state says the English", STATE,
     "pessoa aceitar verificá-lo à mão\"),", "person to accept verifying it by hand\"),"),

    ("the list of what holds the product does not ask for it", BLOCKERS,
     "    \"by_hand\": _by_hand,\n", ""),

    ("a stranger is told it is theirs", BLOCKERS,
     "        mine = f.admin or any(n.casefold() in reader for n in names)\n",
     "        mine = True\n"),

    ("a card in progress or closed is listed too", BLOCKERS,
     "stage_of(ticket.column, stages) not in (\"backlog\", \"todo\")",
     "stage_of(ticket.column, stages) in (\"backlog\", \"todo\")"),

    ("the criterion is not named", BLOCKERS,
     "        named = \"; \".join(", "        named = words[\"the_card\"] or \"; \".join("),

    ("the Portuguese item says the English", SAID,
     "\"what\": \"{subject} não pode começar até uma pessoa aceitar verificá-lo à mão\",",
     "\"what\": \"{subject} cannot start until a person accepts verifying it by hand\","),
]
