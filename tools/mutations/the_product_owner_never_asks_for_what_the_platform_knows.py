"""The product owner never asks a person for what the platform knows, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_product_owner_never_asks_for_what_the_platform_knows.py
"""

TEST = "tests/test_the_product_owner_never_asks_for_what_the_platform_knows.py"
KNOWN = "beeverforge/product/known.py"
CARDS = "beeverforge/product/cards.py"

MUTATIONS = [
    ("TODAY'S RUN: the person is asked where the record goes", KNOWN,
     "    if record and facts.home.rule():\n", "    if False:\n",
     f"{TEST}::test_THE_CONVERSATION_a_reply_that_asks_where_the_record_goes_is_written_again"),
    ("the question is corrected when nobody knows the place", KNOWN,
     "    if record and facts.home.rule():\n", "    if record:\n",
     f"{TEST}::test_where_the_records_go_is_asked_when_nobody_knows"),
    ("the one repository is asked for", KNOWN,
     "    if repository and facts.repository:\n", "    if False:\n",
     f"{TEST}::test_the_repository_of_a_product_that_has_one_is_never_asked"),
    ("the first of several repositories is the one", KNOWN,
     "repository=sources[0] if len(sources) == 1 else \"\")",
     "repository=sources[0] if sources else \"\")",
     f"{TEST}::test_the_module_reads_the_facts_it_hands_over"),
    ("a sentence about a record and a question about a title are one question", KNOWN,
     "    return bool(_asks(sentence) and _A_RECORD.search(sentence) and _WHERE.search(sentence))\n",
     "    return bool(_asks(sentence) and _A_RECORD.search(sentence))\n",
     f"{TEST}::test_these_do_not"),
    ("the role is not told", "beeverforge/product/role.py",
     "([\"\", self.known_rule] if self.known_rule else [])", "[]",
     f"{TEST}::test_the_role_of_an_answer_carries_it_and_a_role_nobody_told_claims_nothing"),
    ("the drafter is not told", CARDS,
     "records_rule=records.rule() if records is not None else \"\", known=known)))\n",
     "records_rule=records.rule() if records is not None else \"\")))\n",
     f"{TEST}::test_the_drafter_and_the_reviewer_are_given_the_same_facts"),
    ("TODAY'S RUN: the reviewer objects that nobody said the folder", CARDS,
     "            language=language, names_a_check=False, known=known)), rubric)\n",
     "            language=language, names_a_check=False)), rubric)\n",
     f"{TEST}::test_the_drafter_and_the_reviewer_are_given_the_same_facts"),
    ("the reviewer of a breakdown's card is not told where the records live", CARDS,
     "known=records.rule() if records is not None else \"\")), rubric), project_name)\n",
     "known=\"\")), rubric), project_name)\n",
     f"{TEST}::test_the_reviewer_of_a_breakdowns_card_knows_where_the_records_live"),
]
