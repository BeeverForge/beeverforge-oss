"""A skip with an open pull request leaves its card in review (#938), proven by breaking each
claim.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/938_a_skip_with_an_open_pr_leaves_the_card_in_review.py
"""

FLOW = "tests/test_a_skipped_job_leaves_a_delivered_card_in_done.py"
TABLE = "tests/test_the_card_lifecycle_does_what_its_table_says.py"
WORKFLOW = ("tests/test_temporal_workflow.py::"
            "test_a_skip_with_an_open_pr_tells_the_settle_to_leave_the_card_in_review")
DISCARD = ("tests/test_the_merge_gate_is_heard_on_every_path.py::"
           "test_a_discard_sends_the_card_back_to_the_backlog_and_says_who")
TEST = FLOW

TABLE_PY = "beeverforge/lifecycle/table.py"
IO = "beeverforge/runtime/temporal/io.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW_PY = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    ("a skip with an open PR goes back to the backlog", TABLE_PY,
     "    if event is CardEvent.SKIPPED and facts.get(\"pr_left_open\"):\n"
     "        # A SKIP WHOSE PULL REQUEST IS STILL OPEN LEAVES IT FOR A PERSON (#938): the card "
     "stays in\n",
     "    if event is CardEvent.SKIPPED and False:\n"
     "        # A SKIP WHOSE PULL REQUEST IS STILL OPEN LEAVES IT FOR A PERSON (#938): the card "
     "stays in\n",
     TABLE),
    ("a skip with an open PR leaves the card in the backlog state", TABLE_PY,
     "    if event is CardEvent.SKIPPED and facts.get(\"pr_left_open\"):\n"
     "        return State.WAITING_ON_A_PERSON\n",
     "    if event is CardEvent.SKIPPED and False:\n"
     "        return State.WAITING_ON_A_PERSON\n",
     TABLE),
    ("the settle activity never tells the door the PR was left open", ACTIVITIES,
     "    if state is JobState.SKIPPED and inp.pr_left_open:\n"
     "        facts[\"pr_left_open\"] = True\n",
     "    if state is JobState.SKIPPED and False:\n"
     "        facts[\"pr_left_open\"] = True\n",
     FLOW),
    ("the settle input defaults to an open PR, so a plain skip goes to review", IO,
     "    pr_left_open: bool = False\n",
     "    pr_left_open: bool = True\n",
     FLOW),
    ("the workflow never sends that the PR was left open", WORKFLOW_PY,
     "        left_open = bool(result.pr_url) if pr_left_open is None else pr_left_open\n",
     "        left_open = False\n",
     WORKFLOW),
    ("the workflow comment says the ticket goes to Backlog even with an open PR", WORKFLOW_PY,
     "                f\"for a person, and the card stays in the review column. What it was "
     "skipped \"\n",
     "                f\"for a person, and the card goes back to the backlog. What it was "
     "skipped \"\n",
     WORKFLOW),
    ("a discard (PR closed) is treated as an open PR", WORKFLOW_PY,
     "                                        said, by_a_person=True, pr_left_open=False)\n",
     "                                        said, by_a_person=True)\n",
     DISCARD),
]
