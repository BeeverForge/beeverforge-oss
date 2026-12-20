"""A skip with an open pull request leaves its card waiting for a person (#938), proven by breaking
each claim.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/938_a_skip_with_an_open_pr_leaves_the_card_in_review.py

THE CLAIMS:
  1. A skip whose pull request is open moves the card to the review column, and the comment names
     the pull request; one with none goes to the backlog. On every tracker that maps `SKIPPED`.
  2. Two hands settle one skip (the catalogue's row, as the person decides, and the job's ending):
     they share one id, so the card moves and is commented on once, in either order.
  3. What is open is what the job was not seen to end: a pull request closed or merged outside the
     job, a merge whose documents were not filed and a discard (which closes it) leave none.
"""

NEW = "tests/test_a_skip_leaves_an_open_pull_request_for_a_person.py"
FLOW = "tests/test_a_skipped_job_leaves_a_delivered_card_in_done.py"
TABLE = "tests/test_the_card_lifecycle_does_what_its_table_says.py"
WORKFLOW = ("tests/test_temporal_workflow.py::"
            "test_a_skip_with_an_open_pr_tells_the_settle_to_leave_the_card_in_review")
DISCARD = ("tests/test_the_merge_gate_is_heard_on_every_path.py::"
           "test_a_discard_sends_the_card_back_to_the_backlog_and_says_who")
OPEN = NEW + "::test_a_skip_with_an_open_pull_request_leaves_the_card_in_review"
NO_PR = NEW + "::test_a_skip_with_no_pull_request_sends_the_card_to_the_backlog"
EARLIER = NEW + "::test_a_park_that_names_no_pull_request_still_leaves_the_one_the_job_opened"
CLOSED = NEW + "::test_a_pull_request_closed_outside_the_job_is_not_one_left_open"
SKIP_AFTER_CLOSE = (NEW + "::test_a_skip_given_once_the_pull_request_was_seen_closed_leaves_"
                    "none_open")
ENDED = NEW + "::test_only_a_pull_request_not_seen_to_end_is_left_open"
SECOND = NEW + "::test_a_second_press_of_skip_is_answered_and_writes_nothing_again"
KEPT = NEW + "::test_every_tracker_keeps_a_card_with_an_open_pull_request_in_its_review_column"
BACKLOG = NEW + "::test_every_tracker_sends_a_card_with_no_pull_request_to_its_backlog"
TOLD = NEW + ("::test_its_requester_is_told_the_pull_request_is_open_and_not_that_the_card_went_"
              "back")
TEST = FLOW

TABLE_PY = "beeverforge/lifecycle/table.py"
IO = "beeverforge/runtime/temporal/io.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW_PY = "beeverforge/runtime/temporal/workflow.py"
CATALOG = "beeverforge/actions/catalog.py"

_ROW = ("    if event is CardEvent.SKIPPED and facts.get(\"pr_left_open\"):\n"
        "        # A SKIP WHOSE PULL REQUEST IS STILL OPEN LEAVES IT FOR A PERSON (#938): the card "
        "waits\n")
_ROW_OFF = ("    if event is CardEvent.SKIPPED and False:\n"
            "        # A SKIP WHOSE PULL REQUEST IS STILL OPEN LEAVES IT FOR A PERSON (#938): the "
            "card waits\n")

MUTATIONS = [
    # ── 1. where the card goes ───────────────────────────────────────────────────────────────
    ("a skip with an open PR goes back to the backlog", TABLE_PY, _ROW, _ROW_OFF, TABLE),
    ("…on every tracker that maps `SKIPPED`", TABLE_PY, _ROW, _ROW_OFF, KEPT),
    ("a skip with an open PR leaves the card in the backlog state", TABLE_PY,
     "    if event is CardEvent.SKIPPED and facts.get(\"pr_left_open\"):\n"
     "        return State.WAITING_ON_A_PERSON\n",
     "    if event is CardEvent.SKIPPED and False:\n"
     "        return State.WAITING_ON_A_PERSON\n",
     TABLE),
    ("a skip is no longer a return to the backlog", TABLE_PY,
     "_BACK_TO_THE_BACKLOG = (CardEvent.DISCARDED, CardEvent.SKIPPED, CardEvent.STOPPED)\n",
     "_BACK_TO_THE_BACKLOG = (CardEvent.DISCARDED, CardEvent.STOPPED)\n",
     BACKLOG),
    ("the requester is told the card went back to the backlog although its PR is open", TABLE_PY,
     "Tell(STOPPED_PR_OPEN),", "Tell(STOPPED_WORK),", TOLD),
    ("the settle activity never tells the door the PR was left open", ACTIVITIES,
     "    if state is JobState.SKIPPED and inp.pr_left_open:\n"
     "        facts.update(pr_left_open=True, pr_url=inp.pr_url)\n",
     "    if state is JobState.SKIPPED and False:\n"
     "        facts.update(pr_left_open=True, pr_url=inp.pr_url)\n",
     FLOW),
    ("the settle input defaults to an open PR, so a plain skip goes to review", IO,
     "    pr_left_open: bool = False\n",
     "    pr_left_open: bool = True\n",
     FLOW),
    ("the skip row says a job with no pull request leaves one open", CATALOG,
     "    if left.get(\"pr_url\"):\n",
     "    if left is not None:\n",
     NO_PR),

    # ── 2. two hands, one skip ───────────────────────────────────────────────────────────────
    ("the job's settle writes under an id of its own, and the card is commented on twice",
     ACTIVITIES,
     "why=why_it_failed, event_id=inp.event_id or _this_activitys_event(event.value)))",
     "why=why_it_failed, event_id=_this_activitys_event(event.value)))",
     OPEN),
    ("the skip row writes under an id of its own", CATALOG,
     "                                    event_id=left.get(\"event_id\", \"\"))\n",
     "                                    event_id=\"\")\n",
     OPEN),
    ("the job gives its skip no id", WORKFLOW_PY,
     "        return f\"skipped-{workflow.info().run_id}\"\n", "        return \"\"\n", OPEN),
    ("the job does not say what its skip leaves", WORKFLOW_PY,
     "                        \"if_skipped\": {\"pr_url\": self._pr_left_open(result),\n"
     "                                       \"event_id\": self._skip_event()},\n",
     "                        \"if_skipped\": {},\n",
     OPEN),
    ("the skip row does not ask the job what its skip leaves", CATALOG,
     "    left = await _what_a_skip_leaves(proj.name, issue)\n", "    left = {}\n", OPEN),
    ("a second press of the skip is answered with a KeyError", CATALOG,
     "_after_the_door(moved, said.get(\"it\") or done(",
     "_after_the_door(moved, said[\"it\"] or done(",
     SECOND),

    # ── 3. what is open ──────────────────────────────────────────────────────────────────────
    ("a pull request seen to end, or merged with its documents unfiled, is left open", WORKFLOW_PY,
     "        if result.documents_unfiled or self._pr_end:\n            return \"\"\n",
     "        if False:\n            return \"\"\n",
     ENDED),
    ("a park that names no pull request leaves none, though an earlier pass opened one",
     WORKFLOW_PY,
     "        return result.pr_url or self._job_pr\n", "        return result.pr_url\n", EARLIER),
    ("a pull request the job saw closed is left open because the park names its URL", WORKFLOW_PY,
     "        pr = \"\" if pr_closed else self._pr_left_open(result)\n",
     "        pr = \"\" if pr_closed else (result.pr_url or \"\")\n",
     SKIP_AFTER_CLOSE),
    ("a discard (PR closed) is treated as an open PR", WORKFLOW_PY,
     "                                        said, by_a_person=True, pr_closed=True)\n",
     "                                        said, by_a_person=True)\n",
     DISCARD),
    ("the workflow never sends that the PR was left open", WORKFLOW_PY,
     "            open_pr=pr, event_id=self._skip_event())\n",
     "            open_pr=\"\", event_id=self._skip_event())\n",
     WORKFLOW),
]
