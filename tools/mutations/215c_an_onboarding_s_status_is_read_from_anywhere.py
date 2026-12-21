"""#215 — how an onboarding stands is read by a verb and by a row, while it runs and after.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/215c_an_onboarding_s_status_is_read_from_anywhere.py

Rows 1-5 are what is said of a run. Rows 6-8 are the row the panel asks. Rows 9-10 are the verb
beside the command it shares a word with. Rows 11-12 are the reference.
"""

TEST = "tests/test_an_onboarding_s_status_is_read_from_anywhere.py"

JOB = "beeverforge/onboarding/job.py"
ROWS = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"
DOCS = "docs/reference/the-front-end-api.md"

RUNS = TEST + "::test_the_panel_and_the_verb_read_a_run_while_it_goes_on"
FAILED = TEST + "::test_a_repository_that_failed_says_at_which_step_and_why"
OLDER = TEST + "::test_an_older_run_is_asked_for_by_its_id"

MUTATIONS = [
    ("what is being done now is not said", JOB,
     "f\"Now: {said['doing'] or 'its start'}\")", "\"\")", RUNS),
    ("a repository's step is not said", JOB,
     "            row[\"state\"] not in (WAITING, DONE)) else \"\")\n",
     "            False) else \"\")\n", FAILED),
    ("the time is counted on after the run ended", JOB,
     "said[\"ended\"] or _now())\n", "_now())\n",
     TEST + "::test_how_long_a_run_took_is_its_own_and_not_the_time_since"),
    ("a record with no count of passes cannot be read", JOB,
     "    spend = said.get(\"spend\")", "    spend = said[\"spend\"]",
     TEST + "::test_a_record_written_before_the_passes_were_counted_is_read"),
    ("a reader who cannot open the lock calls the run stopped", JOB,
     "nobody can tell, and the record stands\n        return True\n",
     "nobody can tell, and the record stands\n        return False\n",
     TEST + "::test_a_reader_who_cannot_open_the_lock_does_not_call_the_run_stopped"),

    ("the run that was named is not the one read", ROWS,
     "asyncio.to_thread(job.read_record, found, asked)",
     "asyncio.to_thread(job.read_record, found)", OLDER),
    ("a project never onboarded is refused", ROWS,
     "    if said is None and asked:\n", "    if said is None:\n",
     TEST + "::test_a_project_never_onboarded_is_an_answer_and_not_a_refusal"),
    ("only an administrator may read it", ROWS,
     "            optional=(\"run\",),\n            needs_admin=False,\n",
     "            optional=(\"run\",),\n            needs_admin=True,\n",
     TEST + "::test_reading_it_takes_no_authority_and_starts_nothing"),

    ("`onboard status` onboards a project named status", CLI,
     "        if args[:1] == [\"status\"]:\n", "        if False:\n", FAILED),
    ("the word is taken wherever it stands", CLI,
     "        if args[:1] == [\"status\"]:\n", "        if \"status\" in args:\n",
     TEST + "::test_the_onboarding_itself_is_asked_for_as_it_was"),
    ("the reference says the read's rules inside the estimate's", DOCS,
     "is not true or false is a 400.\n\n`onboard_status` (",
     "is not true or false is a 400.\n`onboard_status` (",
     TEST + "::test_the_reference_says_each_row_s_rules_in_its_own_paragraph"),
    ("the reference says the estimate's rules inside the onboarding's", DOCS,
     "The row is the floor's, for an admin.\n\nTHE ASK IS THE CONSENT",
     "The row is the floor's, for an admin.\nTHE ASK IS THE CONSENT",
     TEST + "::test_the_reference_says_each_row_s_rules_in_its_own_paragraph"),
]
