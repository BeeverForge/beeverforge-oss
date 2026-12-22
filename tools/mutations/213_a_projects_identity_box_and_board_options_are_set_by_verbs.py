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
    ("clearing a forge option can leave setup_identity_env without its identity",
     CATALOG,
     "    try:\n        build_forge(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split()).rstrip(\".\"))\n"
     "    from beeverforge.credentials import setup_credential_of\n\n"
     "    try:\n        setup_credential_of(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split())[:300])\n",
     "    try:\n        build_forge(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split()).rstrip(\".\"))\n"),

    ("clearing a legacy tracker option can leave setup_identity_env without its identity",
     CATALOG,
     "    try:\n        build_tracker(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split()).rstrip(\".\"))\n"
     "    from beeverforge.credentials import setup_credential_of\n\n"
     "    try:\n        setup_credential_of(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split())[:300])\n",
     "    try:\n        build_tracker(trial)\n    except ValueError as exc:\n"
     "        return no(\" \".join(str(exc).split()).rstrip(\".\"))\n"),

    ("adding again refuses a project whose box was changed by its own verbs since",
     CATALOG,
     "        elif isinstance(want, BoxConfig):\n"
     "            same = (isinstance(have, BoxConfig)\n"
     "                    and all(getattr(have, field) == getattr(want, field)\n"
     "                            for field in want.model_fields_set))\n"
     "        else:\n",
     "        elif False:\n"
     "            same = (isinstance(have, BoxConfig)\n"
     "                    and all(getattr(have, field) == getattr(want, field)\n"
     "                            for field in want.model_fields_set))\n"
     "        else:\n"),

    ("a second box option set names no option", CATALOG,
     "    names = sorted(asked)\n    if dry:\n",
     "    names = sorted(differing)\n    if dry:\n"),

    ("a credential-shaped key in project add options is quoted in its refusal", CATALOG,
     "        if _A_CREDENTIAL.search(path):\n",
     "        if False:\n"),

    ("project add accepts a box image the box cannot honour", CATALOG,
     "                if box_config.image:\n"
     "                    from beeverforge.factory import resolve_box_image\n"
     "                    from beeverforge.runtime.temporal.io import default_sandbox\n\n"
     "                    resolve_box_image(Project(name=name, repo_path=where, box=box_config),\n"
     "                                      sandbox=default_sandbox())\n",
     ""),

    ("the panel door drops the options it was given", API_APP,
     '        board_number=body.board_number or "", options=list(body.options or []))\n',
     '        board_number=body.board_number or "", options=[])\n'),

    ("the onboarding guide gives a GitHub forge an option only Azure reads", "docs/ONBOARDING.md",
     "--option forge.token_env=ACME_FORGE_TOKEN --option box.cpus=4",
     "--option forge.identity=workload --option box.cpus=4"),

    ("the Azure guide promises a dry run that set-box-image does not have", GUIDE,
     "`--dry-run` on `set-tracker-options`, `set-forge-options` and `set-box-options`",
     "`--dry-run` on `set-tracker-options`, `set-forge-options`, `set-box-image` and `set-box-options`"),

    ("the Azure guide shows cache_volume beside setup_identity_env", GUIDE,
     "  # cache_volume: beeverforge_cache        # refused while setup_identity_env is set\n",
     "  cache_volume: beeverforge_cache        # refused while setup_identity_env is set\n"),
]
