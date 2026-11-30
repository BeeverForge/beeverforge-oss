"""A ticket the factory creates on a scoped Jira project lands inside its scope (#105).

The claims, each held by a test this plan cuts under:

  - `scope_labels` reaches the tracker from the registry row and is written to `fields.labels` on
    create, so the scoped `find_ticket` finds what the factory just created;
  - `scope_component` is written to `fields.components`;
  - a project without either creates exactly as before;
  - a `scope_labels` that is not a list of non-empty strings is refused, naming the option;
  - `beeverforge doctor` says, in one line, when `scope_jql` is declared with neither option.
"""

TEST = "tests/test_a_ticket_the_factory_creates_on_a_scoped_jira_project_lands_inside_its_scope.py"
JIRA = "beeverforge/adapters/tracker/jira.py"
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

    ("a scope_labels that is not a list of strings is accepted", JIRA,
     "            or not all(isinstance(x, str) and x.strip() for x in labels)):",
     "            ):",
     f"{TEST}::test_scope_labels_that_are_not_a_list_of_non_empty_strings_are_refused"),

    ("the refusal no longer names the option", JIRA,
     'f"scope_labels {raw!r} is not a list',
     'f"{raw!r} is not a list',
     f"{TEST}::test_scope_labels_that_are_not_a_list_of_non_empty_strings_are_refused"),

    ("the doctor says nothing about a scope with no create-side option", DOCTOR,
     '    if getattr(tracker, "kind", "") != "jira" or '
     'not str(options.get("scope_jql") or "").strip():\n',
     "    if True:\n",
     f"{TEST}::test_the_doctor_warns_in_one_line_when_a_scope_has_no_create_side_option"),

    ("the doctor warns although the project declares the labels", DOCTOR,
     "    if str(options.get(\"scope_labels\") or \"\").strip() or str(\n"
     "            options.get(\"scope_component\") or \"\").strip():\n"
     "        return \"\"\n",
     "",
     f"{TEST}::test_the_doctor_says_nothing_otherwise"),
]
