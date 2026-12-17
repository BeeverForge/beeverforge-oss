"""The product owner role says a card's state from the Tech Lead's reading, made now, proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_product_owner_says_a_cards_state_from_the_tech_leads_reading.py
"""

TEST = "tests/test_the_product_owner_says_a_cards_state_from_the_tech_leads_reading.py"
STATE = "beeverforge/runtime/card_state.py"
VIEW = "beeverforge/runtime/temporal/view.py"
MODEL = "beeverforge/product/model.py"
ENGINE = "beeverforge/product/engine.py"
NOTICE = "beeverforge/ops/notice.py"

MUTATIONS = [
    ("TODAY'S RUN: a job at a merge that happened waits for a person", STATE,
     "        [job] = read_now(project, [job])\n", "",
     f"{TEST}::test_a_job_at_its_merge_whose_record_says_merged_is_a_merged_card"),
    ("the forge is not asked", STATE,
     "        return pull_request_status(project, url) == \"merged\"\n", "        return False\n",
     f"{TEST}::test_a_pull_request_completed_on_the_forge_is_merged_before_the_factory_records_it"),
    ("a forge that does not say it is open is a merge", STATE,
     "        return pull_request_status(project, url) == \"merged\"\n",
     "        return pull_request_status(project, url) != \"open\"\n",
     f"{TEST}::test_a_forge_that_does_not_say_merged_leaves_the_gate_as_it_is"),
    ("a door that asks the engine about one card reads another state", STATE,
     "                    and merged_at_its_gate(project, card)):\n", "                    and False):\n",
     f"{TEST}::test_the_engine_asked_about_one_card_gives_the_same_answer"),
    ("every job costs the forge a question", STATE,
     "                              and r.get(\"state\") in AT_ITS_MERGE and r.get(\"issue\")\n",
     "                              and r.get(\"issue\")\n",
     f"{TEST}::test_only_a_job_at_its_merge_costs_a_question"),
    ("the engine's list keeps the stale gate", VIEW,
     "            card_state.merged_by_its_record, str(project), str(issue)):\n",
     "            lambda *_a: False, str(project), str(issue)):\n",
     f"{TEST}::test_the_engines_own_list_says_it_to_every_reader"),
    ("a merged job in its last steps is offered a stop", VIEW,
     "            and row.get(\"state\") != \"merged\"\n", "",
     f"{TEST}::test_the_engines_own_list_says_it_to_every_reader"),
    ("the lane says a merged card is being built", "beeverforge/runtime/lanes.py",
     "                **({\"merged\": True} if j.get(\"state\") == \"merged\" else {})}\n",
     "                }\n",
     f"{TEST}::test_the_lane_says_a_merged_card_is_finishing_and_never_waits_for_a_person"),
    ("the role's files keep the gate the job answers", MODEL,
     "    jobs = None if unread else card_state.read_now(member, list(reads.get(\"jobs\") or []))\n",
     "    jobs = None if unread else list(reads.get(\"jobs\") or [])\n",
     f"{TEST}::test_THE_MINUTE_AFTER_the_role_and_the_tech_lead_both_say_merged"),
    ("the Tech Lead's snapshot keeps it", "beeverforge/techlead/conversation.py",
     "    jobs = card_state.read_now(project, jobs)\n", "",
     f"{TEST}::test_THE_MINUTE_AFTER_the_role_and_the_tech_lead_both_say_merged"),
    ("the job's detail goes on saying a person merges it", MODEL,
     "            detail = card_state.merged_row(detail)\n", "            pass\n",
     f"{TEST}::test_THE_MINUTE_AFTER_the_role_and_the_tech_lead_both_say_merged"),
    ("the prompt's board says the column alone", "beeverforge/product/role.py",
     "        return f\" [now: {said}]\" if said else \"\"\n", "        return \"\"\n",
     f"{TEST}::test_the_prompts_own_board_says_it_beside_the_column"),
    ("an engine nobody could ask says no job holds the card", MODEL,
     "                member, ref, rows=rows, live={\"unreadable\": True} if rows is None else None,\n",
     "                member, ref, rows=rows or [], live=None,\n",
     f"{TEST}::test_a_state_that_could_not_be_read_is_said_as_that"),
    ("TODAY'S RUN: a notice goes out on what was read before the merge", ENGINE,
     "    past = (card_state.MERGED, card_state.CLOSED)\n", "    past = ()\n",
     f"{TEST}::test_a_notice_overtaken_by_the_merge_is_not_sent_and_the_reply_is_written_again"),
    ("a second reply that still reports it is sent to the operators", ENGINE,
     "            lines.append(operators_not_told(state=past, language=ex.lang))\n"
     "            continue\n", "            pass\n",
     f"{TEST}::test_a_second_reply_that_still_reports_it_is_answered_by_what_was_read"),
    ("a notice about anything is withdrawn by the merge", NOTICE,
     "                    and str(record.get(\"waiting_on\") or \"\").endswith(\"merge\")):\n",
     "                    and True):\n",
     f"{TEST}::test_a_notice_about_something_else_is_never_withdrawn_by_the_merge"),
    ("a stale notice stays with the operators", NOTICE,
     "        if not messages.answer(name, token=token, answer=WITHDRAWN, by=PRODUCT):\n",
     "        if False:\n",
     f"{TEST}::test_a_notice_raised_while_it_waited_for_the_merge_is_withdrawn_with_one_line"),
]
