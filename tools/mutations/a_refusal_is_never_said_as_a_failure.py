"""A refusal is never said as a failure, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/a_refusal_is_never_said_as_a_failure.py
"""

TEST = "tests/test_a_refusal_is_never_said_as_a_failure.py"
CONFIRM = "beeverforge/product/confirm.py"
QUEUEING = "beeverforge/product/queueing.py"
VOICE = "beeverforge/product/voice.py"
READY = "beeverforge/runtime/ready.py"

MUTATIONS = [
    ("TODAY'S RUN: the words of the reason decide", CONFIRM,
     "    safe, raw = (client_safe_refusal if refused else client_safe_detail)(detail, "
     "language=lang)\n",
     "    safe, raw = client_safe_detail(detail, language=lang)\n",
     f"{TEST}::test_THE_CONVERSATION_a_card_held_for_a_question_is_answered_with_the_question"),
    ("the reply is right and the record of the yes is not", CONFIRM,
     "_client_detail(c.why, lang, project=project,\n"
     "                                                            refused=c.refused)}\n",
     "_client_detail(c.why, lang, project=project)}\n",
     f"{TEST}::test_the_record_of_the_yes_keeps_the_same_reason"),
    ("a failure is said as a refusal", QUEUEING,
     "                           refused=not ok and answer.get(\"outcome\") in DECIDED,\n",
     "                           refused=not ok,\n",
     f"{TEST}::test_the_outcome_says_which_one_it_is"),
    ("every other write goes by its words", CONFIRM,
     "                          refused=bool(getattr(result, \"refusal\", \"\")))\n",
     "                          refused=False)\n",
     f"{TEST}::test_a_decision_of_the_module_is_read_and_a_failure_of_it_is_not"),
    ("what a yes would be refused for goes by its words", "beeverforge/product/engine.py",
     "    return (_client_detail(said, lang, project=project, refused=True)\n",
     "    return (_client_detail(said, lang, project=project)\n",
     f"{TEST}::test_what_a_yes_would_be_refused_for_is_read_before_the_question"),
    ("the first pass over the code goes by its words", VOICE,
     "        safe, raw = (client_safe_refusal if refused else client_safe_detail)(\n"
     "            detail, language=language)\n",
     "        safe, raw = client_safe_detail(detail, language=language)\n",
     f"{TEST}::test_the_first_pass_over_the_code_says_which_one_it_was"),
    ("an exception inside a refusal takes the whole sentence", VOICE,
     "            \"\" if _AN_EXCEPTION.search(m.group(0)) else m.group(0)), said)\n",
     "            m.group(0)), said)\n",
     f"{TEST}::test_an_exception_inside_a_refusal_is_left_out_and_the_rest_is_read"),
    ("the folders of a path are read", VOICE,
     "    said = _A_PATH.sub(r\"\\1\", _AN_ADDRESS.sub(\"…\", raw))\n",
     "    said = _AN_ADDRESS.sub(\"…\", raw)\n",
     f"{TEST}::test_THE_CONVERSATION_a_card_held_for_a_question_is_answered_with_the_question"),
    ("TODAY'S RUN: the Tech Lead is asked in the project's language", QUEUEING,
     "        answer = _ask(\"product_ask_queue\", project, number, by=by, "
     "language=str(language or \"\"))\n",
     "        answer = _ask(\"product_ask_queue\", project, number, by=by)\n",
     f"{TEST}::test_the_tech_lead_is_asked_in_the_conversations_language"),
    ("the question is only said to be on the card", "beeverforge/actions/catalog.py",
     "                                else ready.said_in(self.proj, ref, answer, self.language)),\n",
     "                                else techlead_asks.written_on(ref, self.language)),\n",
     f"{TEST}::test_the_question_a_card_is_held_for_is_asked_in_the_conversations_language"),
    ("what cannot be said in the conversation's language is dropped in silence", READY,
     "    return said if len(theirs) == len(items) else f\"{said} {on_the_card}\"\n",
     "    return said\n",
     f"{TEST}::test_what_exists_only_in_the_projects_language_is_said_to_be_on_the_card"),
    ("the question keeps the project's sentence around it", "beeverforge/product/contract.py",
     "            else words[\"card\"].format(needed=_needed(item, language)))\n",
     "            else words[\"card\"].format(needed=item.needed))\n",
     f"{TEST}::test_the_question_a_card_is_held_for_is_asked_in_the_conversations_language"),
    ("the reply says twice that it did not go in the queue", QUEUEING,
     "    said = said.removeprefix(techlead_asks.refused_head(language)).strip()\n", "",
     f"{TEST}::test_the_reply_says_once_that_the_card_did_not_go_in_the_queue"),
    ("the team foi avisado", "beeverforge/language/pt_pt.py",
     "    text = _RULES[\"of_the_team\"].sub(r\"\\1 \\2\\3a\", text)\n", "",
     f"{TEST}::test_what_is_said_of_the_team_agrees_with_it_in_portugal"),
    ("TODAY'S RUN: a card that waits is left out of the queue read back", QUEUEING,
     "    if waiting:\n", "    if False:\n",
     f"{TEST}::test_a_queued_card_that_waits_is_named_with_what_it_waits_for"),
    ("the cards that wait have no bound", QUEUEING,
     "order=_bounded(waiting, language)))\n", "order=\", \".join(waiting)))\n",
     f"{TEST}::test_the_cards_that_wait_are_one_clause_bounded_like_every_list"),
]
