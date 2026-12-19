"""The mutants of #963: a pull request's checks are read when the App may not read Actions."""

FORGE = "beeverforge/adapters/forge/github.py"
DOCTOR = "beeverforge/doctor.py"
TEST = "tests/test_checks_are_read_when_the_app_may_not_read_actions.py"

MUTATIONS = [
    ("the refusal of the workflow is the whole answer again", FORGE,
     '            if "resource not accessible" in stderr and "workflowrun" in stderr:\n',
     '            if False:\n',
     f"{TEST}::test_every_check_is_listed_with_its_bucket_and_state_when_the_workflow_is_refused"),

    ("any permission GitHub refuses is taken for the workflow's", FORGE,
     '            if "resource not accessible" in stderr and "workflowrun" in stderr:\n',
     '            if "resource not accessible" in stderr:\n',
     f"{TEST}::test_another_refusal_is_still_an_unreadable_answer"),

    ("the query asks for the workflow again", FORGE,
     "detailsUrl checkSuite { id }\"", "detailsUrl checkSuite { id workflowRun { id } }\"",
     f"{TEST}::test_every_check_is_listed_with_its_bucket_and_state_when_the_workflow_is_refused"),

    ("a failed check reads as pending", FORGE,
     '            "FAILURE": "fail", "TIMED_OUT": "fail",', '            "TIMED_OUT": "fail",',
     f"{TEST}::test_the_decision_reads_green_and_red_from_those_rows"),

    ("an advisory check counts as required", FORGE,
     '            if required and n.get("isRequired") is not True:\n', '            if False:\n',
     f"{TEST}::test_the_aggregate_reads_the_same_checks"),

    ("only the first page of checks is read", FORGE,
     '                after = str(page["endCursor"] or "") if page["hasNextPage"] else ""\n',
     '                after = ""\n',
     f"{TEST}::test_every_page_of_checks_is_read"),

    ("the oldest run of a check is its answer", FORGE,
     '            if key not in newest or str(n.get("startedAt") or "") > str(\n',
     '            if key not in newest or str(n.get("startedAt") or "") < str(\n',
     f"{TEST}::test_a_check_run_again_counts_once_and_two_workflows_of_one_name_count_apart"),

    ("two suites of one name are one check, and a green one hides a red one", FORGE,
     '                   str((n.get("checkSuite") or {}).get("id") or ""))\n',
     '                   "")\n',
     f"{TEST}::test_a_check_run_again_counts_once_and_two_workflows_of_one_name_count_apart"),

    ("every poll repeats the warning", FORGE,
     "    if pr in _SAID_NO_ACTIONS_READ:\n        return\n", "",
     f"{TEST}::test_the_warning_names_the_permission_once_for_a_pull_request"),

    ("the refused read is asked again by the same adapter", FORGE,
     "                self._no_actions_read = True\n", "",
     f"{TEST}::test_the_refused_read_is_not_repeated_by_one_adapter"),

    ("the permission is reported missing when it is held", FORGE,
     '        return "" if any(g.startswith("actions:") for g in granted) else _NO_ACTIONS_READ\n',
     '        return _NO_ACTIONS_READ\n',
     f"{TEST}::test_the_doctor_says_nothing_of_a_permission_held_or_not_read"),

    ("a repository without workflows is warned about them", FORGE,
     '            (checkout / ".github" / "workflows").glob("*.y*ml")) else None\n',
     '            [True]) else None\n',
     f"{TEST}::test_a_repository_without_workflows_needs_no_such_permission"),

    ("the doctor never asks", DOCTOR,
     "        ci_read=_ci_read_probe,\n", "",
     f"{TEST}::test_the_real_doctor_asks_the_projects_forge"),

    ("the doctor asks and prints nothing", DOCTOR,
     "        *_ci_read(probes),\n", "",
     f"{TEST}::test_the_doctor_warns_that_the_permission_is_missing"),

    ("a forge that cannot be asked takes the whole report down", DOCTOR,
     '    found = _guarded("ci_read", lambda: Finding(\n',
     '    found = (lambda _, ask: ask())("", lambda: Finding(\n',
     f"{TEST}::test_a_forge_that_cannot_be_asked_is_a_red_line_and_not_a_traceback"),

    ("a check that could not be made is not printed", DOCTOR,
     "    return [found] if found.note or not found.ok else []\n",
     "    return [found] if found.note else []\n",
     f"{TEST}::test_a_forge_that_cannot_be_asked_is_a_red_line_and_not_a_traceback"),
]
