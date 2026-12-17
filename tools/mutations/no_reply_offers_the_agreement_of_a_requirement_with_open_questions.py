"""No reply offers the agreement of a requirement whose questions are still open, proven by breaking
it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/no_reply_offers_the_agreement_of_a_requirement_with_open_questions.py
"""

TEST = "tests/test_no_reply_offers_the_agreement_of_a_requirement_with_open_questions.py"
KNOWN = "beeverforge/product/known.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
VOICE = "beeverforge/product/voice.py"

MUTATIONS = [
    ("TODAY'S RUN: the reply that offers it is sent", ENGINE,
     "        if against:\n            return _from_the_record(ex, answer, against)\n",
     "        if False:\n            return _from_the_record(ex, answer, against)\n",
     f"{TEST}::test_THE_CONVERSATION_a_reply_that_offers_it_is_written_again_from_the_record"),
    ("the second offer is sent", ENGINE,
     "    for a in against:\n        again.text = a.out_of(again.text)\n", "",
     f"{TEST}::test_a_reply_that_offers_it_twice_has_that_sentence_replaced_by_the_platforms"),
    ("the platform's line is added and the offer stays", KNOWN,
     "for s in _SENTENCES.split(p) if not self.offends(s))", "for s in _SENTENCES.split(p))",
     f"{TEST}::test_a_reply_that_offers_it_twice_has_that_sentence_replaced_by_the_platforms"),
    ("what is said to be needed first is taken for an offer", KNOWN,
     "    if any(m.end() >= len(before) for m in _NOT_YET.finditer(before)):\n",
     "    if False:\n", f"{TEST}::test_these_do_not"),
    ("an invitation that is no question is let through", KNOWN,
     "    return _asks(sentence) or any(m.end() >= len(before) for m in _INVITED.finditer(before))"
     "\n", "    return _asks(sentence)\n", f"{TEST}::test_these_offer_the_agreement"),
    ("an agreed requirement is held for questions it kept", KNOWN,
     "    if getattr(req, \"status\", \"\") not in (PROPOSED, OBSERVED) \\\n"
     "            or getattr(req, \"superseded_by\", None) is not None:\n",
     "    if False:\n",
     f"{TEST}::test_a_requirement_with_nothing_to_hold_its_agreement_is_offered_freely"),
    ("a requirement named before another one is the one meant", KNOWN,
     "*reversed(str(said[-1] or \"\").splitlines())", "*str(said[-1] or \"\").splitlines()",
     f"{TEST}::test_the_requirement_is_the_one_named_last_where_the_reply_names_none"),
    ("the act is corrected as well as refused", KNOWN,
     "    if getattr(answer, \"gesture\", \"\") == \"agree\" or not offers_the_agreement(text):\n",
     "    if not offers_the_agreement(text):\n",
     f"{TEST}::test_a_person_who_says_it_is_agreed_meets_the_platforms_refusal_and_no_second_one"),
    ("the index says the bare status", ROLE,
     "        status = (known.status_said(r.status, len(known.open_before_agreeing(r)))\n",
     "        status = (r.status\n",
     f"{TEST}::test_the_index_says_how_many_are_open_and_that_it_is_not_agreed_yet"),
    ("the prompt says nothing of what is open", ROLE,
     "        lines = known.open_lines(self.corpus)\n", "        lines = []\n",
     f"{TEST}::test_the_prompt_of_an_answer_says_the_first_of_them_and_never_to_offer_the_agreement"
     ),
    ("every requirement with questions is named in the prompt", KNOWN,
     "    for r, questions in held[:NAMED_OPEN]:\n", "    for r, questions in held:\n",
     f"{TEST}::test_the_prompt_of_an_answer_says_the_first_of_them_and_never_to_offer_the_agreement"
     ),
    ("the role's file says the bare status", "beeverforge/product/model.py",
     "known.status_said(r[\"status\"], r.get(\"open_questions\", 0))", "str(r[\"status\"])",
     f"{TEST}::test_the_roles_file_of_the_requirements_says_it_too"),
    ("the recorded requirement is offered for agreement", VOICE,
     "    if merged and questions:\n", "    if False:\n",
     f"{TEST}::test_a_requirement_written_with_questions_open_is_not_offered_for_agreement"),
    ("the yes does not hand its questions over", "beeverforge/product/confirm.py",
     "number=number, language=lang,\n"
     "                          questions=getattr(entry[\"answer\"].draft, \"questions\", "
     "None))\n",
     "number=number, language=lang)\n",
     f"{TEST}::test_the_yes_that_writes_it_hands_over_its_questions"),
]
