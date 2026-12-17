"""A decision a person confirmed is written, or the reply says it was not, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_confirmed_decision_is_written_or_the_reply_says_it_was_not.py
"""

TEST = "tests/test_a_confirmed_decision_is_written_or_the_reply_says_it_was_not.py"
ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
FACTS = "beeverforge/product/facts.py"
SIGHT = "beeverforge/techlead/sight.py"

MUTATIONS = [
    ("TODAY'S RUN: the queue beside the decisions is dropped in silence", ENGINE,
     "    if intent == \"waits\" and getattr(answer, \"queue_acts\", None):\n", "    if False:\n",
     f"{TEST}::test_THE_CONVERSATION_the_twelve_waits_and_the_queue_are_one_proposal_and_one_yes"),
    ("a start beside the decision is not said to wait", "beeverforge/product/role.py",
     "                         acts_not_staged=(len(others) + (starts and not beside)) if act else 0,\n",
     "                         acts_not_staged=len(others) if act else 0,\n",
     f"{TEST}::test_a_start_of_the_agreed_work_never_takes_the_place_of_the_decision"),
    ("the queue's question is asked as if the decision were not written first", SIGHT,
     "        if str(ref) in (decided or {}):\n", "        if False:\n",
     f"{TEST}::test_a_card_the_decision_frees_is_not_said_to_wait"),
    ("two pairs share a button", "beeverforge/product/staging.py",
     "    if str(entry.get(\"kind\") or \"\") == \"together\":\n", "    if False:\n",
     f"{TEST}::test_the_button_of_one_pair_never_approves_another"),
    ("a write is reported without reading the card", CONFIRM,
     "    if callable(held):\n", "    if False:\n",
     f"{TEST}::test_a_write_the_card_does_not_hold_is_never_said_to_be_recorded"),
    ("a card that could not be read back is said to be written", CONFIRM,
     "        elif isinstance(said, Unread):\n            unread.append((card, str(said)))\n",
     "        elif isinstance(said, Unread):\n            written.append((card, str(said)))\n",
     f"{TEST}::test_a_write_that_cannot_be_read_back_is_said_as_that"),
    ("a decision the card already held is said to be written now", CONFIRM,
     "                       already=bool(result.existed), language=lang),\n"
     "        result, lang, project=project), result)\n",
     "                       already=bool(result.existed), language=lang),\n"
     "        result, lang, project=project), None)\n",
     f"{TEST}::test_a_decision_the_card_already_holds_is_unchanged_and_a_retry_writes_it_once"),
    ("TODAY'S RUN: a false claim is only watched", ENGINE,
     "    return verdict == \"false\"\n", "    return False\n",
     f"{TEST}::test_a_false_recorded_is_written_again_and_the_act_it_lost_is_proposed"),
    ("a doubt is taken for a false claim", ENGINE,
     "    return verdict == \"false\"\n", "    return verdict != \"true\"\n",
     f"{TEST}::test_a_claim_nobody_could_judge_is_left_alone_and_logged"),
    ("the claim stays in front of the proposal", ENGINE,
     "        answer.text = claim_not_written(\"proposed\", language=ex.lang)\n", "",
     f"{TEST}::test_a_false_claim_in_front_of_a_proposal_is_not_said_and_the_proposal_is"),
    ("a second reply that still claims it goes out as it is", ENGINE,
     "    if not _announced(again) and (again is answer or _claims_unwritten(ex, again)):\n",
     "    if False:\n",
     f"{TEST}::test_a_reply_that_still_claims_it_stands_with_the_line_that_it_was_not"),
    ("whose yes it was is not kept", CONFIRM,
     "        row.setdefault(\"by\", user)", "        pass",
     f"{TEST}::test_one_failed_write_and_the_others_written_each_have_their_own_result"),
    ("a card not written is listed as written", FACTS,
     "            outcome = (\"written\" if one.get(\"written\") else", "            outcome = (\"written\" "
     "if True else",
     f"{TEST}::test_every_card_every_yes_covered_is_in_the_roles_files_whole"),
    ("a record that could not be read is no record", FACTS,
     "            gaps.append(f\"what a yes wrote in this conversation could not be read ({exc}) — it is \"\n"
     "                        f\"not known, never that nothing was written\")\n", "            pass\n",
     f"{TEST}::test_a_record_of_the_yeses_that_cannot_be_read_is_a_gap_and_never_no_yes"),
]
