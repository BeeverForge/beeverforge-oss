"""Whether a card awaits refinement is one reading, the start door's, wherever it is said: the
record's refinement while the door's own judgement holds the card — its text as it reads now, its
requirement, the commits a start check's refusal was validated against, and what people said on it
since."""

TEST = "tests/test_a_cards_state_is_the_one_reading_never_a_stale_marker.py"
ENDINGS = "beeverforge/runtime/endings.py"
STATE = "beeverforge/runtime/card_state.py"

MUTATIONS = [
    # re-aimed 2026-12-15: the card's state asks the door's own judgement (`judge`)
    ("a person's word since the run does not lift the hold", ENDINGS,
     "    if may_lift is not None and any(may_lift(said) for said in said_since(thread, "
     "held.since)):\n",
     "    if False:\n"),
    ("the card's state is the record's marker alone", STATE,
     "    found = endings.awaiting_of(project, ref, history, thread=thread, tracker=tracker)\n",
     "    found = endings.awaiting_refinement(history)\n"),
    ("every card's reading never reads the card", ENDINGS,
     "            found = awaiting_of(project, ref, history, ticket=(tickets or {}).get(ref),\n"
     "                                tracker=tracker)\n",
     "            found = awaiting_refinement(history, (tickets or {}).get(ref))\n"),
    ("a card that could not be read is said as not awaiting", ENDINGS,
     "card)\n            return found\n",
     "card)\n            return None\n"),
    # the live check of 2026-12-15: cards the door let through, their start-check refusals pinned
    # to commits that had moved, were still said to await refinement
    ("the card's state judges the hold apart from the door", ENDINGS,
     "        held = _the_doors_judgement(project, card, history, ticket, thread, "
     "tracker=tracker,\n                                    quiet=True)\n",
     "        held = awaiting_refinement(history, ticket, thread,\n"
     "                                   may_lift=_who_lifts(project, tracker, card, thread, "
     "history))\n"),
    ("the door's judgement leaves the commits out", ENDINGS,
     "                 commits_now=lambda: _commits_now(project, ticket),\n",
     "                 commits_now=None,\n"),
    ("the door's judgement leaves a revised requirement out", ENDINGS,
     "    return judge(card, history, ticket, thread, requirement=requirement,\n",
     "    return judge(card, history, ticket, thread, requirement=\"\",\n"),
]
