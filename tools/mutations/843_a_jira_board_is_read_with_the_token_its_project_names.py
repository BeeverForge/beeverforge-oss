"""#843, proven by breaking it — a Jira board is read with the token its project names.

#737 did it for the doctor. The action catalogue's two boards passed a provider alone, which the
Jira row never takes, and the readers that pass nothing got `JIRA_API_TOKEN` or no token at all,
never the variable `tracker.options.token_env` names. Every test of the file has a row
that breaks it.
"""

TEST = "tests/test_every_jira_board_is_read_with_the_token_its_project_names.py"

CATALOG = "beeverforge/actions/catalog.py"
REGISTRY = "beeverforge/adapters/tracker/registry.py"
CREDENTIALS = "beeverforge/credentials.py"

ROW = ("    token = kw.get(\"token\") or (None if refused else tracker_token_for(project))\n")

MUTATIONS = [
    ("a project's board columns are read with no token", CATALOG,
     "        proj, token=tracker_token_for(proj),\n", "        proj,\n",
     f"{TEST}::test_a_jira_projects_columns_are_read_with_the_token_it_names"),

    ("a new mapping is tried on a board built with no token", CATALOG,
     "        trial, token=tracker_token_for(trial),\n", "        trial,\n",
     f"{TEST}::test_a_new_mapping_is_tried_on_a_board_built_with_the_token_the_project_names"),

    ("another vendor's board loses the token its provider resolves", CATALOG,
     "        proj, token=tracker_token_for(proj),\n", "        proj, token=None,\n",
     f"{TEST}::test_another_vendors_board_gets_the_token_its_provider_resolves"),

    ("a Jira row handed no token reads the vendor's variable alone", REGISTRY,
     ROW, "    from beeverforge.credentials import vendor_default\n"
          "    token = kw.get(\"token\") or (None if refused else "
          "vendor_default(project.tracker))\n",
     f"{TEST}::test_a_jira_board_handed_no_token_reads_with_the_one_its_project_names"),

    ("...so a card's column cannot be said", REGISTRY,
     ROW, "    from beeverforge.credentials import vendor_default\n"
          "    token = kw.get(\"token\") or (None if refused else "
          "vendor_default(project.tracker))\n",
     f"{TEST}::test_a_cards_state_finds_its_column_on_a_jira_board_with_a_named_token"),

    ("the project's own resolution overrides the token a caller passes", REGISTRY,
     ROW, "    token = tracker_token_for(project) or kw.get(\"token\")\n",
     f"{TEST}::test_a_token_the_caller_passes_is_the_one_used"),

    ("the Jira row reads the variable the project names, and nothing when it is empty", REGISTRY,
     ROW, "    from beeverforge.adapters.credential_store.registry import look\n"
          "    named = (project.tracker.options or {}).get(\"token_env\") or \"JIRA_API_TOKEN\"\n"
          "    token = kw.get(\"token\") or (None if refused else look(named).value)\n",
     f"{TEST}::test_a_named_variable_that_is_empty_still_falls_to_the_vendors_own"),

    ("an empty named variable is answered by the vendor's own in silence", CREDENTIALS,
     "        if announce:\n            # WHAT IS ASKED NEXT, by row (#101)",
     "        if False:\n            # WHAT IS ASKED NEXT, by row (#101)",
     f"{TEST}::test_a_named_variable_that_is_empty_still_falls_to_the_vendors_own"),
]
