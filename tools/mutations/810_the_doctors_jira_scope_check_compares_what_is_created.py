"""The doctor's Jira scope check compares what is created, and fails on a mismatch (#810).

The claims, each held by a test this plan cuts under:

  - a `project = X` clause of `scope_jql` selects only when X is the tracker's `project_key`, the
    key the adapter ANDs in front of the scope, compared without regard to case as Jira compares
    keys;
  - the key is the `project_key` option, else the registry row's `repo`, as the registry builds
    the tracker; with no key, a `project` clause cannot be told and is never read as selecting;
  - a scope of only `project = <key>` declared without either create-side option selects what is
    created, so the doctor says nothing;
  - a scope that does not select what the factory creates FAILS the check, so the verdict is not
    "OK — can run a ticket"; a scope the doctor cannot read stays a note, whether or not either
    create-side option is declared;
  - a tracker whose kind is `Jira` or `JIRA` is checked, as the registry builds it;
  - a scope that selects what is created passes silently, with no note on its finding.
"""

TEST = "tests/test_a_ticket_the_factory_creates_on_a_scoped_jira_project_lands_inside_its_scope.py"
DOCTOR = "beeverforge/doctor.py"
#: the verdict a `project` clause gets: one of its values is the tracker's key, whatever the case
PROJECT_CLAUSE = "    return any(v.casefold() == project_key.casefold() for v in values)\n"

MUTATIONS = [
    ("a project clause reads as selecting whatever project it names", DOCTOR,
     PROJECT_CLAUSE,
     "    return True\n",
     f"{TEST}::test_the_doctor_says_when_the_scope_does_not_select_what_is_created"),

    ("a project clause is compared with the key in its own case", DOCTOR,
     PROJECT_CLAUSE,
     "    return any(v == project_key for v in values)\n",
     f"{TEST}::test_the_doctor_says_nothing_when_the_scope_selects_what_is_created"),

    ("the project_key option is ignored, and the repo is taken as the key", DOCTOR,
     'key = str(options.get("project_key") or getattr(tracker, "repo", "") or "").strip()',
     'key = str(getattr(tracker, "repo", "") or "").strip()',
     f"{TEST}::test_the_doctor_says_nothing_when_the_scope_selects_what_is_created"),

    ("the repo is not taken as the key, so a project clause cannot be told", DOCTOR,
     'key = str(options.get("project_key") or getattr(tracker, "repo", "") or "").strip()',
     'key = str(options.get("project_key") or "").strip()',
     f"{TEST}::test_the_doctor_says_nothing_when_the_scope_selects_what_is_created"),

    ("with no key, a project clause reads as selecting", DOCTOR,
     "    if not project_key:\n        return None\n",
     "    if not project_key:\n        return True\n",
     f"{TEST}::test_a_project_clause_without_a_key_cannot_be_told"),

    ("a scope of only the project's own key, with no option, is warned about", DOCTOR,
     '        if bare:\n            return True, ""\n',
     "",
     f"{TEST}::test_the_doctor_says_nothing_when_the_scope_selects_what_is_created"),

    ("a scope that does not select what is created passes, and the verdict reads OK", DOCTOR,
     '    return Finding("jira_scope_create", False, said,\n',
     '    return Finding("jira_scope_create", True, said,\n',
     f"{TEST}::test_a_scope_that_does_not_select_what_is_created_fails_the_doctor"),

    ("a scope the doctor cannot read fails the check", DOCTOR,
     '        return True, (f"the doctor cannot tell whether tracker.options.scope_jql {jql!r} selects "',
     '        return False, (f"the doctor cannot tell whether tracker.options.scope_jql {jql!r} selects "',
     f"{TEST}::test_a_scope_the_doctor_cannot_read_stays_a_note"),

    ("a scope the doctor cannot read, declared with neither option, fails the check", DOCTOR,
     '            return True, (f"the doctor cannot tell whether tracker.options.scope_jql {jql!r} "\n',
     '            return False, (f"the doctor cannot tell whether tracker.options.scope_jql {jql!r} "\n',
     f"{TEST}::test_a_scope_the_doctor_cannot_read_without_either_option_stays_a_note"),

    ("a Jira row spelled Jira or JIRA is not checked", DOCTOR,
     '    if tracker_kind(project) != "jira" or not jql:\n',
     '    if getattr(tracker, "kind", "") != "jira" or not jql:\n',
     f"{TEST}::test_the_doctor_checks_a_jira_tracker_whatever_the_case_of_its_kind"),

    ("the silent pass carries the note meant for a sentence", DOCTOR,
     '    if not said:\n        return ""\n',
     "",
     f"{TEST}::test_a_scope_that_selects_what_is_created_carries_no_note"),
]
