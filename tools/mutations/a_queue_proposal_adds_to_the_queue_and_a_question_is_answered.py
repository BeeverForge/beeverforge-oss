"""A queue proposal adds to the queue, the queue has no length, and a question about it is answered,
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_queue_proposal_adds_to_the_queue_and_a_question_is_answered.py
"""

TEST = "tests/test_a_queue_proposal_adds_to_the_queue_and_a_question_is_answered.py"
MODULE = "beeverforge/product/module.py"
MODEL = "beeverforge/product/model.py"
SIGHT = "beeverforge/techlead/sight.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("TODAY'S RUN: the confirmed cards go above the ones already authorised", MODULE,
     "        anchor: str | None = already[-1] if already else None\n",
     "        anchor: str | None = None\n",
     f"{TEST}::test_ten_cards_added_to_five_keep_the_order_of_the_five"),
    ("TODAY'S RUN: the cards already queued are candidates too", MODULE,
     "            state.ready + state.waiting, key=lambda n: at.get(canonical_ref(n), len(at)))\n",
     "            state.todo + state.ready + state.waiting,\n"
     "            key=lambda n: at.get(canonical_ref(n), len(at)))\n",
     f"{TEST}::test_a_card_already_authorised_is_never_proposed_again"),
    ("a card already queued is moved by a proposal's yes", MODULE,
     "            if card in there:\n                result.ranked = \"kept\"\n                continue\n",
     "", f"{TEST}::test_a_queue_staged_before_this_rule_does_not_move_the_cards_already_there"),
    ("what a proposal leaves out is not counted", VOICE,
     "    if total > len(proposal.items):\n", "    if False:\n",
     f"{TEST}::test_a_proposal_past_one_yes_says_the_total_and_how_to_have_the_rest"),
    ("the candidates past the ones read whole are not named", MODULE,
     "                by_title=candidates[READ_WHOLE:NAMED_CANDIDATES], limit=limit,\n",
     "                limit=limit,\n",
     f"{TEST}::test_every_ready_card_can_be_proposed_however_many_there_are"),
    ("a queue nobody could read is taken for an empty one", MODULE,
     "            if already is None:\n                result.ranked = \"not_kept\"\n"
     "                continue\n", "",
     f"{TEST}::test_a_queue_that_cannot_be_read_first_is_not_written_over"),
    ("TODAY'S RUN: the queue stops at its fortieth card", SIGHT,
     "    for at, (ref, _labels) in enumerate(column):\n",
     "    for at, (ref, _labels) in enumerate(column[:QUEUE_CAP]):\n",
     f"{TEST}::test_a_card_past_the_fortieth_has_its_place_on_every_surface"),
    ("the readiness of the backlog stops at its fortieth card", SIGHT,
     "    for at, ref in enumerate(refs):\n", "    for at, ref in enumerate(list(refs)[:40]):\n",
     f"{TEST}::test_a_card_past_the_fortieth_has_its_place_on_every_surface"),
    ("a long queue costs one tracker read a card", SIGHT,
     "            ticket = (get_ticket if at < QUEUE_CAP or ref not in on_the_board\n",
     "            ticket = (get_ticket if True\n",
     f"{TEST}::test_the_queue_is_read_from_the_tracker_for_the_cards_that_start_next_alone"),
    ("a card nobody could judge is ready", MODEL,
     "                      for r in refs if r not in held and r in found.verdicts\n",
     "                      for r in refs if r not in held\n",
     f"{TEST}::test_the_roles_board_says_what_is_authorised_what_is_not_and_what_could_not_be_checked"),
    ("a check that did not run is an empty backlog", MODEL,
     "                          f\"be checked — it is not known, never that none is\")\n"
     "        return None\n",
     "                          f\"be checked — it is not known, never that none is\")\n"
     "        return {\"ready\": [], \"not_ready\": [], \"unchecked\": []}\n",
     f"{TEST}::test_a_start_check_that_does_not_run_is_never_a_ready_card"),
    ("a question about the queue is the shortcut to a proposal again",
     "beeverforge/product/intents.py",
     "        _START + r\"(?:suger\\w*|", "        _START + r\"(?:o que entra|pr[óo]xim\\w*|what.s next|"
     "suger\\w*|",
     f"{TEST}::test_a_question_about_the_queue_is_not_the_shortcut_to_a_proposal"),
]
