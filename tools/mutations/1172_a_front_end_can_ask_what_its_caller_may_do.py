"""#1172 — a front end asks one read what its caller may do, from the policy's one decision."""

TEST = "tests/test_what_a_caller_may_do.py"
APP = "beeverforge/api/app.py"
AUTHZ = "beeverforge/policy/authz.py"

MUTATIONS = [
    ("the read stops asking the one admission function", APP,
     '        got = actions.admit(spec, by=actor, project=proj.name if proj is not None else "",\n'
     '                            project_grants=proj, on=on)\n',
     '        got = actions.Admission(True, role=spec.role)\n',
     TEST + "::test_one_function_the_read_and_perform_agree_for_every_row_and_credential[False]"),
    ("a project's entries are answered without the project filter", APP,
     '        if proj is None and "project" in spec.parameters:\n',
     '        if False and "project" in spec.parameters:\n',
     TEST + "::test_without_a_project_only_the_seven_deployment_rows_answer"),
    ("the unknown-project code is dropped", APP,
     '    return {"detail": _no_such_project(project).detail, "code": "no_such_project"}\n',
     '    return {"detail": _no_such_project(project).detail, "code": ""}\n',
     TEST + "::test_an_unknown_project_and_one_the_caller_may_not_see_are_byte_for_byte_the_same"),
    ("the version read stops listing the reads", APP,
     '    return {**health.version(), "reads": ["may", "may_card"]}\n',
     '    return health.version()\n',
     TEST + "::test_version_lists_the_reads_and_the_old_reads_keep_their_shape"),
    ("an unreadable grant source reads as no grants instead of unavailable", AUTHZ,
     '        return frozenset(roles & set(ROLES)), (\n'
     '            "the policy could not read the grant source "\n'
     '            f"({type(exc).__name__}) — try again when the store answers")\n',
     '        return frozenset(roles & set(ROLES)), ""\n',
     TEST + "::test_an_unreadable_grant_source_refuses_the_whole_read_with_503_unavailable"),
    ("viewer rows stop being marked as reads", APP,
     '        if spec.role == "viewer":\n            entry["reads"] = True\n',
     '        if False and spec.role == "viewer":\n            entry["reads"] = True\n',
     TEST + "::test_the_read_answers_every_row_and_states_the_roles_and_why"),
]
