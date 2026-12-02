"""A ticket the factory creates on a scoped Jira project lands inside its scope (#105).

The claims, each held by a test this plan cuts under:

  - `scope_labels` reaches the tracker from the registry row and is written to `fields.labels` on
    create, so the scoped `find_ticket` finds what the factory just created;
  - `scope_component` is written to `fields.components`;
  - a project without either creates exactly as before;
  - a `scope_labels` that is not a list of non-empty strings is refused, naming the option;
  - `beeverforge doctor` compares `scope_jql` with what a created ticket carries (its labels, its
    component, and a `project` clause against the tracker's `project_key`, #810): a scope that
    does not select it, or one declared with neither option, fails the check in one line, and a
    scope the doctor cannot read is a note.
"""

TEST = "tests/test_a_ticket_the_factory_creates_on_a_scoped_jira_project_lands_inside_its_scope.py"
JIRA = "beeverforge/adapters/tracker/jira.py"
#: the one rule for a valid `scope_labels`, read by the adapter and by the doctor (core)
SCOPE_OPTIONS = "beeverforge/adapters/tracker/scope_options.py"
REGISTRY = "beeverforge/adapters/tracker/registry.py"
DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    ("the registry row drops the labels, and the created ticket is outside its scope", REGISTRY,
     'scope_labels=options.get("scope_labels"),',
     "scope_labels=None,",
     f"{TEST}::test_a_created_ticket_carries_the_scope_labels"),

    ("…and a retry cannot find what the first attempt created", REGISTRY,
     'scope_labels=options.get("scope_labels"),',
     "scope_labels=None,",
     f"{TEST}::test_find_ticket_under_the_label_scope_finds_what_was_just_created"),

    ("the create writes no labels", JIRA,
     '            fields["labels"] = list(self.scope_labels)\n',
     "            pass\n",
     f"{TEST}::test_a_created_ticket_carries_the_scope_labels"),

    ("the create writes no component", JIRA,
     '            fields["components"] = [{"name": self.scope_component}]\n',
     "            pass\n",
     f"{TEST}::test_a_created_ticket_carries_the_scope_component"),

    ("a project without the options gets a labels field anyway", JIRA,
     "        if self.scope_labels:\n",
     "        if True:\n",
     f"{TEST}::test_a_project_without_the_options_creates_exactly_as_before"),

    ("a scope_labels that is not a list of strings is accepted", SCOPE_OPTIONS,
     "            or not all(isinstance(x, str) and x.strip() and not any(c.isspace() for c in x.strip())\n"
     "                       for x in labels)):",
     "            ):",
     f"{TEST}::test_scope_labels_that_are_not_a_list_of_non_empty_strings_are_refused"),

    ("the refusal no longer names the option", SCOPE_OPTIONS,
     'f"scope_labels {raw!r} is not a list',
     'f"{raw!r} is not a list',
     f"{TEST}::test_scope_labels_that_are_not_a_list_of_non_empty_strings_are_refused"),

    ("the doctor says nothing about a scope with no create-side option", DOCTOR,
     '    if tracker_kind(project) != "jira" or not jql:\n',
     "    if True:\n",
     f"{TEST}::test_the_doctor_warns_in_one_line_when_a_scope_has_no_create_side_option"),

    ("the doctor warns although the scope selects what is created", DOCTOR,
     "    if selected:\n        return True, \"\"\n",
     "",
     f"{TEST}::test_the_doctor_says_nothing_when_the_scope_selects_what_is_created"),

    # ── the review of #809: the scope is compared with what is created ──
    ("the doctor stops at a declared option, whatever the scope selects",
     "beeverforge/doctor.py",
     "    selected = scope_selects(jql, labels, component, key)\n",
     "    selected = True\n"),
    ("a label the scope names is not looked for among the created ones",
     "beeverforge/doctor.py",
     "        return any(v in labels for v in values)\n",
     "        return True\n"),
    ("a component the scope names is not compared with the created one",
     "beeverforge/doctor.py",
     "        return bool(component) and any(",
     "        return True or bool(component) and any("),
    ("a clause the doctor cannot read is taken as selecting",
     "beeverforge/doctor.py",
     "    if m is None or values is None:\n        return None\n",
     "    if m is None or values is None:\n        return True\n"),
    ("labels the tracker refuses silence the doctor",
     "beeverforge/doctor.py",
     "        return True, f\"tracker.options.{str(exc)}\"\n",
     "        return True, \"\"\n"),
    ("the real doctor never asks the scope",
     "beeverforge/doctor.py",
     "        jira_scope_create=lambda: jira_scope_create_line(project),\n",
     ""),
    ("a label with a space is accepted, and every filing of the project is refused by Jira",
     SCOPE_OPTIONS,
     " and not any(c.isspace() for c in x.strip())",
     ""),
]
