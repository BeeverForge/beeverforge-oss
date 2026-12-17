"""A person queues exactly the cards they name, where they say, and nothing else in the queue moves,
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_person_queues_exactly_the_cards_they_name.py
"""

TEST = "tests/test_a_person_queues_exactly_the_cards_they_name.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
QUEUEING = "beeverforge/product/queueing.py"
CONFIRM = "beeverforge/product/confirm.py"
STAGING = "beeverforge/product/staging.py"
ASKS = "beeverforge/product/techlead_asks.py"

MUTATIONS = [
    ("TODAY'S RUN: a reply that names a card over a bare start is planned over", ENGINE,
     "    if getattr(answer, \"gesture\", \"\") != \"queue\" or _queue_acts(answer):\n",
     "    if True:\n",
     f"{TEST}::test_a_reply_that_names_a_card_and_only_asks_to_start_the_work_is_written_again"),
    ("a card joins the queue wherever the board dropped it", QUEUEING,
     "    if place in (ADD, LAST) and going:\n", "    if False:\n",
     f"{TEST}::test_a_card_joins_the_end_wherever_the_board_drops_it"),
    ("a card that waits is left at the top, where it starts first the day its wait ends", ASKS,
     "    if new == order and await asyncio.to_thread(_stored_there, world, ref, other, side):\n",
     "    if new == order:\n",
     f"{TEST}::test_a_card_that_waits_and_was_dropped_at_the_top_still_joins_the_end"),
    ("a card already queued is staged again with no place asked", QUEUEING,
     "            if place == ADD:\n", "            if False:\n",
     f"{TEST}::test_a_card_already_queued_and_nothing_else_asked_stages_nothing"),
    ("a part of a selection nobody can read is skipped", ROLE,
     "        if found is None or (at == 0 and name not in (\"select\", \"requirements\")) \\\n"
     "                or (at and name == \"select\"):\n            return {}\n",
     "        if found is None:\n            continue\n",
     f"{TEST}::test_a_selection_with_a_condition_nobody_can_read_is_an_act_not_done"),
    ("a wait still open passes for a delivered one", QUEUEING,
     "        elif chosen.get(\"waits\") and card.whys:\n", "        elif False:\n",
     f"{TEST}::test_a_selection_is_resolved_to_exact_cards_and_each_is_listed_before_the_yes"),
    ("a wait nobody could read passes for a delivered one", "beeverforge/runtime/startable.py",
     "    if words and not circle:\n", "    if False:\n",
     f"{TEST}::test_a_selection_is_resolved_to_exact_cards_and_each_is_listed_before_the_yes"),
    ("the requirement asked for is not read", QUEUEING,
     "                and (not wanted or _cited_requirement(by_ref[r].body or \"\") in wanted)]\n",
     "                and True]\n",
     f"{TEST}::test_a_selection_by_requirement_takes_that_requirements_cards_alone"),
    ("an unread board is an empty selection", QUEUEING,
     "    if tickets is None:\n        return Selected(read=False)\n",
     "    if tickets is None:\n        return Selected()\n",
     f"{TEST}::test_a_board_that_cannot_be_read_is_never_an_empty_selection"),
    ("what a card will wait for is not said before the yes", QUEUEING,
     "    if held:\n        parts.append(\"\\n\".join(held))\n", "",
     f"{TEST}::test_without_the_condition_a_card_that_waits_goes_and_is_said_to_wait"),
    ("the second place of a reply is dropped", ENGINE,
     "    return (list(getattr(answer, \"queue_acts\", None) or [])\n"
     "            or ([dict(args)]", "    return (list((getattr(answer, \"queue_acts\", None) or [])[:1])\n"
     "            or ([dict(args)]",
     f"{TEST}::test_two_places_in_one_reply_are_one_proposal_and_neither_card_is_lost"),
    ("the cards past one yes are never asked for", CONFIRM,
     "    rest = queueing.rest_of(entry, done)\n", "    rest = []\n",
     f"{TEST}::test_a_list_past_the_bound_says_what_this_yes_does_and_asks_for_the_rest"),
    ("the second page goes ahead of the first", QUEUEING,
     "            rest[0].update(place=AFTER, anchor=went[-1])\n", "            pass\n",
     f"{TEST}::test_a_list_past_the_bound_keeps_its_place_across_the_two_yeses"),
    ("two pages share a button", STAGING,
     "                          if entry.get(\"kind\") == \"queue\" else \"\"),\n",
     "                          if False else \"\"),\n",
     f"{TEST}::test_the_button_of_one_page_never_approves_another"),
    ("the queue read back is cut", QUEUEING,
     "    lines = [say(\"queue\", language, order=listed(numbered))] if numbered else []\n",
     "    lines = [say(\"queue\", language, order=_cut(numbered, language))] if numbered else []\n",
     f"{TEST}::test_the_reply_names_every_card_of_a_long_queue"),
]
