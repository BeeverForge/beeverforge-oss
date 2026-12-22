"""#213, proven by breaking it — a project's forge, box and board options are set by verbs.

The guard under test is
`tests/test_a_projects_registry_options_are_set_by_verbs.py`.
"""

TEST = "tests/test_a_projects_registry_options_are_set_by_verbs.py"

REGISTRY = "beeverforge/registry.py"
CATALOG = "beeverforge/actions/catalog.py"
PROJECT_OPTIONS = "beeverforge/project_options.py"
DOCTOR = "beeverforge/doctor.py"
GUIDE = "docs/setup/azure-devops.md"
API_APP = "beeverforge/api/app.py"
API_TEST = ("tests/test_the_api_is_versioned.py"
            "::test_the_committed_document_is_the_one_the_app_generates")
BOUND_TEST = ("tests/test_a_bound_that_cuts_has_a_name_and_a_row.py"
              "::test_no_file_gains_a_cut_that_has_no_name")

MUTATIONS = [
    ("the forge options row validates but writes nothing to the registry",
     REGISTRY,
     "            forge[\"options\"] = options_held\n            raw[name][\"forge\"] = forge\n",
     "            forge[\"options\"] = options_held\n"),

    ("the box options writer validates but does not put the box back",
     REGISTRY,
     "            if box:\n                raw[name][\"box\"] = box\n"
     "            else:\n                raw[name].pop(\"box\", None)\n",
     "            if box:\n                raw[name].pop(\"box\", None)\n"
     "            else:\n                raw[name].pop(\"box\", None)\n"),

    ("project add ignores the options it was given",
     CATALOG,
     "        extra = _add_options_asked(options)\n",
     "        extra = {}\n"),

    ("a dry run is not a dry run: it writes and marks stale",
     CATALOG,
     "    said = _either(value)\n    return bool(said) if said is not None else False\n",
     "    said = _either(value)\n    return False\n"),

    ("a null value is not a clear: a credential cannot be switched without an edit",
     CATALOG,
     "    return isinstance(value, str) and value.strip().lower() == \"null\"\n",
     "    return False\n"),

    ("the doctor does not name a key the model does not know",
     DOCTOR,
     "    unknown = unknown_entry_keys(raw)\n    if unknown:\n",
     "    unknown = []\n    if unknown:\n"),

    ("the doctor does not say box.image came from the deployment environment",
     DOCTOR,
     "    elif (os.environ.get(\"BEEVERFORGE_SANDBOX_IMAGE\") or \"\").strip():\n",
     "    elif False:\n"),

    ("a box option the docs tell the reader to write is dropped from the verb's keys",
     PROJECT_OPTIONS,
     "    \"env\", \"cache_volume\", \"network\", \"cpus\", \"memory\",\n",
     "    \"env\", \"cache_volume\", \"cpus\", \"memory\",\n"),

    ("the Azure guide tells the reader to edit the registry inside the worker again",
     GUIDE,
     "",
     "\nexec worker vi /var/lib/beeverforge/registry.yaml\n"),

    ("the new project request loses its options field, and the committed description is stale",
     API_APP,
     "    #: `axis.key=value` options for the axes at registration (#213): the same keys "
     "the option\n"
     "    #: verbs take, so a first registration is one request.\n"
     "    options: list[str] | None = None\n",
     "",
     API_TEST),

    ("the refusal reason is cut at a bare number again, with no name and no row",
     CATALOG,
     "                    return refused(INVALID, f\"{name} was not registered — \"\n"
     "                                           f\"{' '.join(why.split())"
     "[:_REFUSAL_WHY_CHARS]}. \"\n"
     "                                           f\"Nothing was changed.\", project=name)\n",
     "                    return refused(INVALID, f\"{name} was not registered — \"\n"
     "                                           f\"{' '.join(why.split())[:400]}. \"\n"
     "                                           f\"Nothing was changed.\", project=name)\n",
     BOUND_TEST),
]
