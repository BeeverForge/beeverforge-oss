"""A comment lifts a held card's hold only when its author may, by the one rule every act of a
comment is asked; anybody else's is answered, and the reply says who may.

THE CHECK: the start door asks the rule (`may_lift`, act LIFT) of each comment said since the hold
and lets the card through only on a yes; a rule that could not be asked lifts nothing; the Tech
Lead's reply to a comment that does not lift says who may; a start settles its conversations in
the name its record gives it; the card's state reads the hold by the door's rule.
"""

TEST = "tests/test_a_comment_lifts_a_hold_only_when_its_author_may.py"
STARTED = ("tests/test_the_record_names_who_or_what_started_a_card.py::"
           "test_the_question_a_start_settles_is_settled_by_who_started_it")
ENDINGS = "beeverforge/runtime/endings.py"
COMMENTS = "beeverforge/techlead/comments.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
READING = ("tests/test_a_cards_state_is_the_one_reading_never_a_stale_marker.py::"
           "test_a_word_from_somebody_who_may_not_lift_it_leaves_it_held_for_every_reading")

MUTATIONS = [
    ("any person's comment lifts the hold again", ENDINGS,
     "    if may_lift is not None and any(may_lift(said) for said in said_since(thread, "
     "held.since)):\n",
     "    if said_since(thread, held.since):\n"),
    ("a rule that could not be asked lifts the hold", ENDINGS,
     "                asked[key] = f\"the rule could not be asked ({str(exc)[:160]})\"\n",
     "                asked[key] = \"\"\n"),
    # re-pinned 2026-12-15: the door's judgement is one function, the card's state asks it too
    ("the door never asks the rule", ENDINGS,
     "                 may_lift=_who_lifts(project, tracker, card, thread, history, "
     "quiet=quiet))\n",
     "                 may_lift=None)\n"),
    ("a stranger's word sends the card back", COMMENTS,
     "        if act == LIFT:\n            return \"\" if module().may_send_back(",
     "        if act == LIFT:\n            return \"\" if True or module().may_send_back("),
    ("the reply to a comment that does not lift never says who may", COMMENTS,
     "        stays = (world.may(pending, LIFT) or _say(\"still_held\", language)) if held "
     "else \"\"\n",
     "        stays = _say(\"still_held\", language) if held else \"\"\n"),
    ("a start settles its conversations as the factory", ACTIVITIES,
     "            project, issue, \"picked_up\", by=who, language=",
     "            project, issue, \"picked_up\", by=\"the factory\", language=", STARTED),
    # re-aimed 2026-12-15: the card's state asks the door's own judgement, its rule asked quietly
    ("the card's state reads any person's word as lifting it", ENDINGS,
     # re-pinned 2026-12-15: the rule's answer, before the Tech Lead's reading is looked at
     "        if asked[key]:\n            return False\n",
     "        if asked[key] and not quiet:\n            return False\n", READING),
]
