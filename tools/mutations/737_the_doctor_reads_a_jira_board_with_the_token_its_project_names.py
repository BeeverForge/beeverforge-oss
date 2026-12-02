"""#737, proven by breaking it — the doctor reads a Jira board with the token its project names.

`beeverforge doctor` built its board and tracker probes with a provider only, and the Jira row
refuses a caller's provider, so a project whose `tracker.options.token_env` names its credential
reached Jira anonymously and `board_columns` failed as "could not be read". Each probe now resolves
`tracker_token_for(project)` and passes it as `token=`. One row per site: each cut drops that
site's `token=` and targets the test that proves it.
"""

TEST = "tests/test_the_doctor_reads_a_jira_board_with_the_token_its_project_names.py"

DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    ("the board_columns probe builds its Jira board with no token, so it reads anonymously and "
     "fails as 'could not be read'", DOCTOR,
     "build_board(project, token=columns_token,", "build_board(project,",
     f"{TEST}::test_the_board_columns_probe_builds_the_board_with_the_named_token"),

    ("the pickup column probe builds its Jira board with no token", DOCTOR,
     "build_board(project, token=pickup_token,", "build_board(project,",
     f"{TEST}::test_the_pickup_column_probe_builds_the_board_with_the_named_token"),

    ("the intake probe builds its Jira board with no token", DOCTOR,
     "build_board(project, token=intake_token,", "build_board(project,",
     f"{TEST}::test_the_intake_probe_builds_the_board_with_the_named_token"),

    ("the intake probe's own tracker is built with no token, so where a card is born is asked "
     "anonymously", DOCTOR,
     "build_tracker(project, token=intake_token,", "build_tracker(project,",
     f"{TEST}::test_the_intake_probe_builds_the_tracker_with_the_named_token"),

    ("the stages probe builds its Jira board with no token", DOCTOR,
     "build_board(project, token=stages_token,", "build_board(project,",
     f"{TEST}::test_the_stages_probe_builds_the_board_with_the_named_token"),

    ("the budget probe builds its Jira tracker with no token", DOCTOR,
     "build_tracker(project, token=budget_token,", "build_tracker(project,",
     f"{TEST}::test_the_budget_probe_builds_the_tracker_with_the_named_token"),
]
