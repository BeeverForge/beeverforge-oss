"""#260: a product's first code repository is created when it does not exist, proven by breaking it.

THE CLAIMS, each cut where it is decided:

  1. `product_first_source` with `create` makes the repository in the product's forge organisation
     — empty or from the template named — and refuses an address in another organisation;
  2. what it is to hold (language, framework, build) is read from a context document or named by
     the person, shown in the plan, and never guessed;
  3. onboarding runs on the new repository without touching the context, its box-proof flag is
     recorded, and the breakdown waits until that box is proven;
  4. a second run finds the repository and says so; a credential that cannot create is refused by
     name; and the default path without `create` is unchanged;
  5. the command line reaches the new parameters.

The guard under test is
`tests/test_a_products_first_code_repository_is_created_when_it_does_not_exist.py`, plus the
existing default-path test in `tests/test_a_product_can_start_before_its_code.py`.
"""

TEST = T = "tests/test_a_products_first_code_repository_is_created_when_it_does_not_exist.py"
BC = "beeverforge/product/before_code.py"
CAT = "beeverforge/actions/catalog.py"
REG = "beeverforge/registry.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    (# 1
     "`create` is ignored, so a missing repository is never created", CAT,
     "    making = _said_yes(create)\n",
     "    making = False\n",
     T + "::test_create_makes_the_repository_in_the_products_organisation_and_records_it"),
    ("the template the person named is not given to the forge", BC,
     "                    name=leaf, template=template,\n",
     '                    name=leaf, template="",\n',
     T + "::test_a_named_template_is_the_one_the_forge_is_asked_for"),
    ("a repository in another organisation is not refused before creation", BC,
     '        if owner and coordinate.split("/")[0] != owner:\n',
     "        if False:\n",
     T + "::test_a_repository_in_another_organisation_is_refused_before_anything_is_created"),
    ("a credential that cannot create is refused without its cause", BC,
     "            said = scrubbed(gitpin.without_pin(str(exc)))[:_FORGE_REFUSAL_CHARS]\n",
     '            said = "the forge refused"\n',
     T + "::test_a_credential_that_cannot_create_is_refused_by_name_and_nothing_is_recorded"),
    # 2
    ("what the repository holds is not read from the context document", BC,
     '    if not all(str(named[k] or "").strip() for k in _HOLDS):\n',
     "    if False:\n",
     T + "::test_the_context_document_names_what_the_repository_holds_and_the_plan_repeats_it"),
    ("a missing hold is guessed instead of refused", BC,
     "    if missing:\n        raise Refused(INVALID, f\"nothing was created:",
     "    if False:\n        raise Refused(INVALID, f\"nothing was created:",
     T + "::test_with_no_document_and_no_names_the_plan_refuses_and_guesses_nothing"),
    # 3
    ("the flag that holds the breakdown until the box is proven is not recorded", REG,
     '    if getattr(getattr(project, "product", None), "awaiting_box_proof", False) and isinstance(\n'
     '            entry.get("product"), dict):\n',
     '    if False and getattr(getattr(project, "product", None), "awaiting_box_proof", False) '
     "and isinstance(\n"
     '            entry.get("product"), dict):\n',
     T + "::test_create_makes_the_repository_in_the_products_organisation_and_records_it"),
    ("the breakdown does not wait for the box proof and names no missing step", BC,
     '    if not getattr(cfg, "awaiting_box_proof", False):\n        return ""\n',
     '    if True:\n        return ""\n',
     T + "::test_the_breakdown_waits_for_the_box_proof_and_names_the_missing_step"),
    ("onboarding does not run on the created repository", CAT,
     "        if step:\n            onboard_out = await _onboard(",
     "        if False:\n            onboard_out = await _onboard(",
     T + "::test_onboarding_runs_on_the_created_repository_without_touching_the_context"),
    ("onboarding is asked to backfill the context that already exists", CAT,
     "            onboard_out = await _onboard(project=found.name, by=by, skip_context=True)\n",
     "            onboard_out = await _onboard(project=found.name, by=by, skip_context=False)\n",
     T + "::test_onboarding_runs_on_the_created_repository_without_touching_the_context"),
    # 4
    ("a second run refuses instead of finding the repository already there", BC,
     "        if not _same_repository(project, kind, ref):\n",
     "        if True:\n",
     T + "::test_a_second_run_finds_the_repository_and_says_so_without_creating_twice"),
    ("the plan is not returned with the outcome", CAT,
     "                holds=dict(got.holds), hold_sources=dict(got.hold_sources),\n"
     "                plan=dict(got.plan), onboarding=onboarding_data, onboarding_ok=True)\n",
     "                holds=dict(got.holds), hold_sources=dict(got.hold_sources),\n"
     "                plan={}, onboarding=onboarding_data, onboarding_ok=True)\n",
     T + "::test_create_makes_the_repository_in_the_products_organisation_and_records_it"),
    ("the default path without `create` is changed into a creation", CAT,
     "    making = _said_yes(create)\n",
     "    making = True\n",
     "tests/test_a_product_can_start_before_its_code.py"
     "::test_the_first_source_is_listed_and_recorded_and_the_breakdown_needs_no_other_step"),
    # 5
    ("the command line does not pass `--create` to its row", CLI,
     '                           **({"create": create} if create else {}),\n',
     "                           **({} if create else {}),\n",
     T + "::test_the_command_line_creates_through_the_same_row"),
    # 6 — the whole-tree guards the change had to satisfy
    ("what the repository holds is read as YAML outside the one door", BC,
     "            from beeverforge.util import yaml_io\n\n"
     "            data = yaml_io.load(text)\n",
     "            import yaml\n\n"
     "            data = yaml.safe_load(text)\n",
     "tests/test_yaml_is_read_without_aliases_and_within_bounds.py"
     "::test_no_module_but_the_door_reads_or_writes_yaml"),
    ("generic code names the forge in the vendor's own words", BC,
     '                where = f"the {named} project" if named else "the project"\n',
     '                where = "the Azure DevOps project"\n',
     "tests/test_a_provider_is_named_by_its_own_row.py"
     "::test_no_generic_module_says_a_vendors_sentence"),
    ("a context document list is cut at a bare number", BC,
     "        key=lambda p: p.relative_to(root).as_posix())[:_HOLD_FILES]\n",
     "        key=lambda p: p.relative_to(root).as_posix())[:400]\n",
     "tests/test_a_bound_that_cuts_has_a_name_and_a_row.py"
     "::test_no_file_gains_a_cut_that_has_no_name"),
]
