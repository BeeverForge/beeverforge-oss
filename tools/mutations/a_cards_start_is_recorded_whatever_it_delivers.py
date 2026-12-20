"""A card's start is on its record, whatever the card delivers, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_cards_start_is_recorded_whatever_it_delivers.py

The claims, each a row:
  1. the worker's activity and the attended driver record the start;
  2. it moves nothing, and a run the engine tries again is one start;
  3. a start that cannot be written is said, and costs the run nothing;
  4. the story reads the start from it, and from a run's older traces only where there is none.
"""

TEST = "tests/test_a_cards_start_is_recorded_whatever_it_delivers.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CLI = "beeverforge/cli.py"
TABLE = "beeverforge/lifecycle/table.py"
STARTED = "beeverforge/lifecycle/started.py"
STORY = "beeverforge/lifecycle/story.py"

MUTATIONS = [
    # re-pinned 2026-12-15: the start's actor is read once, for the record and the settle
    ("TODAY'S RUN: the worker records no start", ACTIVITIES,
     "    record_start(project, issue, event_id=_this_activitys_event(\"picked_up\"), by=who)\n",
     ""),
    ("the attended driver records no start", CLI,
     "    record_start(view, str(issue), tracker=getattr(runner, \"tracker\", None))\n", "",
     f"{TEST}::test_the_attended_driver_records_the_start"),
    ("a start moves the card", TABLE,
     # re-pinned 2026-12-15: a comment read as an instruction moves nothing either; and again for
     # #1323, whose two events move nothing too; and again for the sizer's own fact (`sized`)
     "CardEvent.PICKED_UP,\n                                                 CardEvent.SIZED, "
     "CardEvent.INSTRUCTED,",
     "\n                                                 CardEvent.SIZED, "
     "CardEvent.INSTRUCTED,",
     "tests/test_the_card_lifecycle_does_what_its_table_says.py"),
    ("a run tried again by the engine is a second start", ACTIVITIES,
     "    record_start(project, issue, event_id=_this_activitys_event(\"picked_up\"), by=who)\n",
     "    record_start(project, issue, by=who)\n",
     f"{TEST}::test_a_run_tried_again_by_the_engine_is_one_start_and_a_second_run_another"),
    ("a start the door refused is silence", STARTED,
     "    if moved.refused:\n"
     "        log.warning(\"BEEVERFORGE_CARD_START_UNRECORDED project=%s card=%s — %s\", name, "
     "card,\n"
     "                    moved.refused[:160])\n",
     "    if moved.refused:\n",
     f"{TEST}::test_a_start_that_cannot_be_recorded_is_said_and_the_run_goes_on"),
    ("a refusal before any lane is read as the start of a card picked up later", STORY,
     "    recorded = any(str(getattr(r, \"event\", \"\") or \"\") == _START for r in rows)\n",
     "    recorded = False\n",
     f"{TEST}::test_the_story_reads_the_start_from_the_start"),
    ("an older record loses the start its run's traces gave it", STORY,
     "_A_RUNS_TRACE = frozenset({\"pr_opened\", \"parked\", \"refused\", \"question_asked\"})",
     "_A_RUNS_TRACE = frozenset()",
     f"{TEST}::test_the_story_reads_the_start_from_the_start"),
]
