"""A card a person asks to put first in the queue goes in the queue first, and the order comes after,
proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after.py

The claims, each a row:
  1. the marker names the cards and their place, and the bare one still starts the agreed work;
  2. a named card goes through the ask to the Tech Lead and then to its place; a refusal is named;
  3. cards are ordered among the cards of their column; a backlog card asked ahead of a queued one is
     queued first, and only when the proposal said so;
  4. the reply says what the board holds, read back, and "recorded" only of an order it holds;
  5. a refused place opens no problem card, and a placement that broke still does;
  6. whoever proposes a queue is told the cards the person named, and one left out is said.
"""

TEST = "tests/test_the_card_asked_for_goes_in_the_queue_first_and_the_order_comes_after.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
QUEUEING = "beeverforge/product/queueing.py"
CONFIRM = "beeverforge/product/confirm.py"
MODULE = "beeverforge/product/module.py"
INTENTS = "beeverforge/product/intents.py"
STAGING = "beeverforge/product/staging.py"
ASKS = "beeverforge/product/techlead_asks.py"

MUTATIONS = [
    ("TODAY'S RUN: a card named for the queue is the bare start of the agreed work", ENGINE,
     "    if getattr(answer, \"gesture\", \"\") == \"queue\" and _queue_acts(answer):\n",
     "    if False:\n",
     f"{TEST}::test_the_card_asked_for_first_is_what_is_proposed_and_the_yes_puts_it_first"),
    ("the marker's place is not read", ROLE,
     "    place = next((p for p in (\"first\", \"before\", \"after\", \"last\") if found.group(p)), "
     "\"add\")\n",
     "    place = \"last\"\n", f"{TEST}::test_the_marker_names_the_cards_and_their_place"),
    ("the card is queued and never placed", QUEUEING,
     # RE-PINNED 2026-12-14: first is what is left once the end and a named place are read
     "            side = {\"before\": others[0]} if others else {}\n", "            side = {}\n",
     f"{TEST}::test_the_card_asked_for_first_is_what_is_proposed_and_the_yes_puts_it_first"),
    ("several cards all go first, the last one said ahead", QUEUEING,
     "        previous = card.ref\n", "        previous = \"\"\n",
     f"{TEST}::test_several_cards_go_in_after_another_in_the_order_they_were_said"),
    ("a first place nobody could look up is passed over in silence", QUEUEING,
     "                card.why = say(\"queue_unread\", language)\n", "                pass\n",
     f"{TEST}::test_a_first_place_the_queue_could_not_be_read_for_is_said_and_never_passed_over"),
    ("a card queued and not read back is answered as a board nothing changed on", ASKS,
     "    place, read = await asyncio.to_thread(_place_after, world, ref)\n",
     "    place, read = await asyncio.to_thread(_place, world, ref), True\n",
     f"{TEST}::test_a_first_place_the_queue_could_not_be_read_for_is_said_and_never_passed_over"),
    ("a place given and not read back is answered as a board nothing changed on", ASKS,
     "    place, _read = await asyncio.to_thread(_place_after, world, ref)\n",
     "    place = await asyncio.to_thread(_place, world, ref)\n",
     f"{TEST}::test_a_place_given_and_not_read_back_is_never_said_to_be_refused"),
    ("a card the Tech Lead refused is said without its reason", QUEUEING,
     "                           why=\"\" if ok else _why(answer, language)))\n",
     "                           why=\"\"))\n",
     f"{TEST}::test_a_card_the_start_check_refuses_stays_where_it_is_and_is_named_with_the_reason"),
    ("TODAY'S RUN: every card is ranked in the backlog", MODULE,
     "                if stage == QUEUE:\n", "                if False:\n",
     f"{TEST}::test_an_order_of_queued_cards_is_written_in_the_queue_and_queues_nothing"),
    ("a backlog card ahead of the queue is ranked in the backlog as if that were the order", MODULE,
     "        ahead = set(ahead_of_the_queue(numbers, stages))\n", "        ahead = set()\n",
     f"{TEST}::test_an_order_staged_before_this_rule_queues_nothing_it_did_not_say"),
    ("the order is not read against the board before it is asked", QUEUEING,
     "    return OrderPlan(list(stages), to_queue=ahead_of_the_queue(list(stages), stages),\n",
     "    return OrderPlan(list(stages), to_queue=[],\n",
     f"{TEST}::test_an_order_that_puts_a_backlog_card_ahead_of_the_queue_says_it_is_queued_first"),
    ("the yes does not queue the cards the proposal said", CONFIRM,
     "    asked = [str(n) for n in entry.get(\"to_queue\") or () if str(n) in numbers]\n",
     "    asked = []\n",
     f"{TEST}::test_an_order_that_puts_a_backlog_card_ahead_of_the_queue_says_it_is_queued_first"),
    ("TODAY'S RUN: the order is said as it was asked, not as it is", CONFIRM,
     "    found = queueing.where(module, placed)\n",
     "    return reordered(placed, language=lang)\n    found = queueing.where(module, placed)\n",
     f"{TEST}::test_an_order_the_board_took_and_does_not_hold_is_never_said_to_be_there"),
    ("an order that was not whole is said to be recorded", CONFIRM,
     "    if stages == {queueing.BACKLOG} and whole:\n", "    if stages == {queueing.BACKLOG}:\n",
     f"{TEST}::test_an_order_the_board_did_not_take_whole_is_never_said_to_be_recorded"),
    ("only the first refused card is named", CONFIRM,
     "        if line and line not in said:\n", "        if line and not said:\n",
     f"{TEST}::test_a_refusal_of_several_cards_names_each"),
    ("TODAY'S RUN: a refused place opens a problem card", MODULE,
     "    _MAY_BE_REFUSED = frozenset({\"place_after\"})\n", "    _MAY_BE_REFUSED = frozenset()\n",
     f"{TEST}::test_a_place_the_board_refuses_is_not_told_as_a_write_that_failed"),
    ("the sentence shortcut takes a message that names a card", INTENTS,
     "        if name == \"queue\" and _NAMES_A_CARD.search(body):\n",
     "        if False:\n",
     f"{TEST}::test_a_sentence_that_names_a_card_goes_to_the_role_and_never_to_the_shortcut"),
    ("a named card the proposal left out is not said", ENGINE,
     "    if missing:\n        from beeverforge.product.queueing import left_out_text\n",
     "    if False:\n        from beeverforge.product.queueing import left_out_text\n",
     f"{TEST}::test_the_queue_proposal_is_told_the_cards_the_person_named_and_says_the_ones_it_left_"
     "out"),
    ("two places in the queue share one button", STAGING,
     "                             \" \".join(str(m.get(k) or \"\") for k in (\"place\", \"anchor\")).strip()\n",
     "                             \"\"\n",
     f"{TEST}::test_two_places_for_one_card_are_two_proposals"),
]
