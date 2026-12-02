"""A readiness test names only the hung check however loaded the runner (#806), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/806_a_readiness_test_names_only_the_hung_check.py

The claims, each a row:
  1. readiness bounds each check by its own `deadline_for`, so a case can give the hung check a
     short bound and every other check the file's bound for "never happened";
  2. that seam's default follows `deadline()`, so production's bound is unchanged.
"""

TEST = "tests/test_a_running_deployment_says_whether_it_is_alive_and_ready.py"

HEALTH = "beeverforge/observability/health.py"

MUTATIONS = [
    ("_verdict bounds every check by the one deadline again", HEALTH,
     "    bound = deadline_for(name)", "    bound = deadline()",
     TEST + "::test_a_hung_check_starves_no_request_and_blames_no_other_check"),
    ("the seam's default no longer follows deadline()", HEALTH,
     "    loaded runner cannot make a check that answered miss the hung one's bound.\"\"\"\n"
     "    return deadline()",
     "    loaded runner cannot make a check that answered miss the hung one's bound.\"\"\"\n"
     "    return 5.0",
     TEST + "::test_a_supervisor_reads_which_check_hung_through_the_listener_and_the_probe"),
]
