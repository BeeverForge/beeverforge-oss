"""A new design record is drafted, the first time, where this project's records live, proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_new_design_record_is_drafted_where_the_projects_records_live.py

The claims, each a row:
  1. the records folder of the context repository decides, also while a move is half done;
  2. the drafter, the answer and the breakdown are told; nothing is claimed of what is not known;
  3. a draft that puts a record elsewhere is sent back before a person reads it, and only such one.
"""

TEST = "tests/test_a_new_design_record_is_drafted_where_the_projects_records_live.py"
RECORDS = "beeverforge/product/design_records.py"
CARDS = "beeverforge/product/cards.py"
ROLE = "beeverforge/product/role.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    ("the code repository's manifest decides while a move is half done", RECORDS,
     "        if folder:\n            return Home(IN_CONTEXT, docs, folder)\n",
     "        if folder and not code_path:\n            return Home(IN_CONTEXT, docs, folder)\n",
     f"{TEST}::test_records_in_the_context_repository_are_said_to_be_there_while_the_move_is_half_"
     "done"),
    ("TODAY'S RUN: the drafter is not told", CARDS,
     '            records_rule=records.rule() if records is not None else "", known=known)))\n',
     '            records_rule="", known=known)))\n',
     f"{TEST}::test_the_drafter_is_told_where_the_records_live"),
    ("a draft that puts it elsewhere reaches the person", CARDS,
     "    if misplaced:\n", "    if False:\n",
     f"{TEST}::test_a_first_draft_that_puts_it_in_the_code_repository_never_reaches_the_person"),
    ("a card of code that cites a record by its path is sent back", RECORDS,
     "        if not (delivery.asks_for_a_record(title, objective, *texts) or wanted in away):\n"
     "            return \"\"\n", "",
     f"{TEST}::test_only_a_record_written_elsewhere_is_misplaced"),
    ("a requirement's card is not checked for it", CARDS,
     "                         requirement=requirement, records=records,\n",
     "                         requirement=requirement, records=None,\n",
     f"{TEST}::test_a_requirements_card_that_puts_its_record_in_the_code_repository_is_written_"
     "again"),
    ("the breakdown is not told", ROLE,
     "            + (f\"\\n\\n{self.records_rule}\" if self.records_rule else \"\")\n", "",
     f"{TEST}::test_the_answer_and_the_breakdown_are_both_told"),
    ("the roles are handed nothing to say", MODULE,
     '        role.records_rule, role.known_rule = facts.home.rule(), facts.rule()\n',
     '        role.records_rule, role.known_rule = "", facts.rule()\n',
     f"{TEST}::test_the_answer_and_the_breakdown_are_both_told"),
]
