"""A re-run of some of the nightly release's jobs has the go of whoever started it, and not the one
an earlier attempt was given (#969), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/969_a_re_run_has_its_own_go.py

"Re-run failed jobs" runs neither `plan` nor `go` again and reuses their answer, so the release App
wrote for whoever started it. The claims:

  1. a go is good for the attempt it was given in, an admin's later attempt is one, and nobody
     else's is, nor one whose attempt is missing;
  2. each job that holds the App's key asks before its first token, with the attempt `plan` gave;
  3. the go says which attempt it was given in, and a stop says why in the tracking issue.
"""

TEST = "tests/test_main_is_released_every_night.py"
SCRIPT = "scripts/nightly_release.py"
WORKFLOW = ".github/workflows/nightly-release.yml"


def _test(name: str) -> str:
    """Each row runs the one test that holds its claim: the whole file takes a minute a row."""
    return f"{TEST}::{name}"


SAME = _test("test_a_job_in_the_attempt_the_go_was_given_in_goes_on_and_asks_nobody")
ADMIN = _test("test_a_later_attempt_goes_on_when_an_admin_started_it")
OTHERS = _test("test_a_later_attempt_anybody_else_started_has_no_go")
MISSING = _test("test_an_attempt_that_is_missing_or_still_to_come_is_no_go_even_for_an_admin")
ORDER = _test(
    "test_each_job_that_holds_the_key_asks_whose_go_its_attempt_has_before_its_first_token")
PRINTED = _test("test_the_go_command_prints_the_environment_and_how_the_run_started")
STEPS = _test("test_the_step_of_each_job_goes_on_or_stops_as_the_runner_runs_it")
REFUSED = _test("test_a_go_that_is_refused_or_times_out_says_so_in_the_issue_and_closes_it")
GIVEN_GO = _test("test_a_go_that_passed_says_a_re_run_of_failed_jobs_inherits_it")

LATER = "    if attempt > int(given) and _is_admin(actor, repo=repo, run=run or _command):\n"
STEP = """      - id: rerun
        name: this attempt has the run's go
        env:
          GH_TOKEN: ${{ github.token }}
          GIVEN: ${{ needs.plan.outputs.attempt }}
        run: python3 scripts/nightly_release.py rerun --attempt "$GITHUB_RUN_ATTEMPT" --given "$GIVEN" --actor "$GITHUB_TRIGGERING_ACTOR"
"""
#: Each job's own lines around the step, so that a cut names one job.
IN_VERSION = STEP + """
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: make install

      # AT THE GO,"""
IN_TAG = STEP + """
      - id: app
"""
IN_AFTER = STEP + """
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: make install
      - id: app
"""

MUTATIONS = [
    # 1. whose go an attempt has
    ("#969'S DEFECT: A RE-RUN TAGS FOR WHOEVER STARTED IT", SCRIPT,
     LATER, "    if attempt > int(given):\n", OTHERS),
    ("an admin's re-run of the failed jobs is refused", SCRIPT,
     LATER, "    if False:\n", ADMIN),
    ("a first attempt is asked whose it is, and the night with it", SCRIPT,
     "    if attempt == int(given):\n", "    if False:\n", SAME),
    ("an attempt that is missing is a go", SCRIPT,
     "    if not given.isdigit():\n",
     "    if not given:\n        return 'nobody said'\n    if not given.isdigit():\n", MISSING),
    ("a go given in an attempt still to come is an admin's", SCRIPT,
     LATER, "    if _is_admin(actor, repo=repo, run=run or _command):\n", MISSING),
    # 2. where it is asked
    ("the version job does not ask", WORKFLOW, IN_VERSION, IN_VERSION.replace(STEP, ""), ORDER),
    ("the tag job does not ask", WORKFLOW, IN_TAG, IN_TAG.replace(STEP, ""), ORDER),
    ("the job after the tag does not ask", WORKFLOW, IN_AFTER, IN_AFTER.replace(STEP, ""), ORDER),
    ("the tag job asks, and goes on whatever the answer", WORKFLOW,
     IN_TAG, IN_TAG.replace("        env:\n", "        continue-on-error: true\n        env:\n"),
     ORDER),
    ("the tag job asks with its own attempt, which is always the go's", WORKFLOW,
     IN_TAG, IN_TAG.replace("${{ needs.plan.outputs.attempt }}", "${{ github.run_attempt }}"),
     ORDER),
    ("the plan job gives the attempt of the job and not of the go", WORKFLOW,
     "      attempt: ${{ steps.go.outputs.attempt }}\n",
     "      attempt: ${{ github.run_attempt }}\n", ORDER),
    ("the tag job asks about whoever started the first attempt", WORKFLOW,
     IN_TAG, IN_TAG.replace("$GITHUB_TRIGGERING_ACTOR", "$GITHUB_ACTOR"), STEPS),
    # 3. what is said
    ("the go does not say in which attempt it was given", SCRIPT,
     'started={started}\\nattempt={args.attempt}")', 'started={started}")', PRINTED),
    ("why the tag job stopped is not written in the tracking issue", WORKFLOW,
     "${{ steps.rerun.outputs.stopped || steps.published.outputs.stopped }}",
     "${{ steps.published.outputs.stopped }}", ORDER),
    ("a refused go sends everybody to a re-run only an admin can finish", WORKFLOW,
     "or re-run all of this run's jobs: that asks", "or re-run this run's failed jobs: that asks",
     REFUSED),
    ("the go's log says anybody's re-run inherits it", WORKFLOW,
     "That is for an admin's re-run alone (#969).", "That is for any re-run.", GIVEN_GO),
]
