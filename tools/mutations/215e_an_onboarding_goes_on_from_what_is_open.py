"""#215 — an onboarding that stopped goes on from what already has its pull request open.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/215e_an_onboarding_goes_on_from_what_is_open.py

Rows 1-5 are what a resumed run skips and what it says of it. Rows 6-7 are what it does not skip.
Rows 8-11 are the doors, and what a stopped run tells its reader. Rows 12-13 are a run the worker
gave up, and what is asked before a resumed run starts.
"""

TEST = "tests/test_an_onboarding_goes_on_from_what_is_open.py"

ONBOARD = "beeverforge/onboarding/onboard.py"
JOB = "beeverforge/onboarding/job.py"
ROWS = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"
WORKER = "beeverforge/runtime/temporal/activities.py"

SKIPS = TEST + "::test_a_repository_whose_proposal_is_open_is_skipped_and_named"
CONTEXT = TEST + "::test_the_backfill_is_not_paid_for_again_when_the_context_is_open"
PLAIN = TEST + "::test_a_second_onboarding_that_does_not_resume_runs_as_it_did"
WORKS = TEST + "::test_the_worker_is_told_to_resume"

MUTATIONS = [
    ("a repository whose proposal is open is onboarded again", ONBOARD,
     "(open_proposal(project, repo) if resume else \"\")", "\"\"", SKIPS),
    ("what was skipped is not named", ONBOARD,
     "                skipped.append(repo)\n", "", SKIPS),
    ("the records folder of a skipped repository is left out", ONBOARD,
     "                records_in_context = records_in_context or context_expected\n", "", SKIPS),
    ("the backfill is paid for again", ONBOARD,
     "            if found := (open_context_proposal(project) if resume else \"\"):\n",
     "            if found := \"\":\n", CONTEXT),
    ("the cost of a backfill that is not made is expected", ONBOARD,
     "        found = open_context_proposal(project) if resume else \"\"\n",
     "        found = \"\"\n", CONTEXT),

    ("the manifest's other branch is the one asked about", ONBOARD,
     "already_proposed(forge, repo, PROPOSED_ON)", "already_proposed(forge, repo)",
     TEST + "::test_the_real_onboarding_s_own_proposal_is_the_one_found"),
    ("every second run skips", ONBOARD,
     "(open_proposal(project, repo) if resume else \"\")", "open_proposal(project, repo)", PLAIN),

    ("the command's word is dropped", CLI,
     "                           skip_context=skip_context, resume=resume)\n",
     "                           skip_context=skip_context)\n",
     TEST + "::test_the_command_resumes_and_prints_what_it_skipped"),
    ("the worker's ask drops it", ROWS,
     "skip_context=skip_context is True, resume=resume,\n",
     "skip_context=skip_context is True,\n", WORKS),
    ("the worker drops it", WORKER,
     "approved_by=by.display or by.id, resume=inp.resume)\n",
     "approved_by=by.display or by.id)\n", WORKS),
    ("a run whose process died does not say how to go on", JOB,
     "            f\"with `resume` to skip what has its pull request open.\"))\n",
     "            f\"\"))\n", TEST + "::test_a_run_that_stopped_says_how_to_go_on"),

    ("a run the worker gave up forgets what it skipped", ONBOARD,
     "\"repos\": documents, \"context\": None, \"skipped\": skipped, \"detail\": detail,",
     "\"repos\": documents, \"context\": None, \"detail\": detail,",
     TEST + "::test_a_resumed_run_the_worker_gave_up_still_names_what_it_skipped"),
    ("the question names every repository as one that opens a pull request", CLI,
     "                   + (\" — not where one is already open: `--resume` leaves those alone\"\n"
     "                      if resume else \"\"))\n",
     "                   + \"\")\n",
     TEST + "::test_the_command_that_asks_first_says_a_pull_request_that_is_open_is_left_alone"),
]
