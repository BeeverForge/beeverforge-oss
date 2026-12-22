"""#260: a product's first code repository is created when it does not exist, proven by breaking it.

THE CLAIMS, each cut where it is decided:

  1. `product_first_source` with `create` returns the plan on `dry_run` and creates nothing; with
     `yes` it makes the repository in the product's forge organisation — empty or from the
     template named — and refuses an address in another organisation; creation without `yes` is
     refused;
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
BRK = "beeverforge/product/breaking.py"
MOD = "beeverforge/product/module.py"

MUTATIONS = [
    (# 1
     "`create` is ignored, so a missing repository is never created", CAT,
     "    making = _said_yes(create)\n",
     "    making = False\n",
     T + "::test_create_makes_the_repository_in_the_products_organisation_and_records_it"),
    ("the template the person named is not given to the forge", BC,
     "                    name=planned.leaf, template=template,\n",
     '                    name=planned.leaf, template="",\n',
     T + "::test_a_named_template_is_the_one_the_forge_is_asked_for"),
    ("a dry run creates the repository instead of only returning the plan", CAT,
     "                before_code.plan_first_source, found.name, repo_path,\n",
     "                before_code.create_first_source, found.name, repo_path,\n",
     T + "::test_the_dry_run_returns_the_plan_and_creates_nothing"),
    ("creating without the yes is not refused", CAT,
     "        if making and (planning or not consented):\n",
     "        if making and planning:\n",
     T + "::test_creating_without_the_yes_is_refused_and_creates_nothing"),
    ("the plan does not say where the repository goes", BC,
     '        "project": name, "repository": label, "where": where, "kind": kind,\n',
     '        "project": name, "repository": label, "where": "", "kind": kind,\n',
     T + "::test_the_dry_run_returns_the_plan_and_creates_nothing"),
    ("the creation reports a plan other than the one it first showed", BC,
     '        plan["where"] = target_ref\n',
     '        plan["where"] = "somewhere else"\n',
     T + "::test_with_the_yes_it_creates_what_the_dry_run_planned"),
    ("a repository in another organisation is not refused before creation", BC,
     '        if owner and coordinate.split("/")[0] != owner:\n',
     "        if False:\n",
     T + "::test_a_repository_in_another_organisation_is_refused_before_anything_is_created"),
    ("a credential that cannot create is refused without its cause", BC,
     "            said = scrubbed(gitpin.without_pin(str(exc)))[:_FORGE_REFUSAL_CHARS]\n",
     '            said = "the forge refused"\n',
     T + "::test_a_credential_that_cannot_create_is_refused_by_name_and_nothing_is_recorded"),
    ("a repository address on another forge is not refused before creation", BC,
     "    if foreign:\n        raise Refused(INVALID, f\"{ref!r} belongs to another forge ",
     "    if False:\n        raise Refused(INVALID, f\"{ref!r} belongs to another forge ",
     T + "::test_on_this_machine_an_address_on_another_forge_makes_no_directory"),
    ("a template into a directory that already exists is not copied", BC,
     "        shutil.copytree(source, where, ignore=shutil.ignore_patterns(\".git\"),\n"
     "                        dirs_exist_ok=True)\n",
     "        if not where.exists():\n"
     "            shutil.copytree(source, where, ignore=shutil.ignore_patterns(\".git\"))\n",
     T + "::test_a_template_fills_a_directory_that_already_exists_and_is_empty"),
    ("an onboarding that does not start is answered in the wrong fields", CAT,
     "                return refused(\n"
     "                    FAILED, f\"{said}. Onboarding did not finish: {onboard_out.message}\",\n"
     "                    project=got.project, repo_path=got.repo_path, entry=got.entry,\n"
     "                    docs_repo=got.docs_repo, listed_now=got.listed_now,\n"
     "                    waiting=list(got.waiting), created=got.created, found=got.found,\n"
     "                    template=got.template, holds=dict(got.holds),\n"
     "                    hold_sources=dict(got.hold_sources), plan=dict(got.plan),\n"
     "                    step=step, onboarding=onboarding_data, onboarding_ok=False)\n",
     "                return Outcome(\n"
     "                    False, f\"{said}. Onboarding did not finish: {onboard_out.message}\",\n"
     "                    onboard_out.code or FAILED,\n"
     "                    {\"project\": got.project, \"repo_path\": got.repo_path,\n"
     "                     \"entry\": got.entry, \"docs_repo\": got.docs_repo,\n"
     "                     \"listed_now\": got.listed_now, \"waiting\": list(got.waiting),\n"
     "                     \"created\": got.created, \"found\": got.found,\n"
     "                     \"template\": got.template, \"holds\": dict(got.holds),\n"
     "                     \"hold_sources\": dict(got.hold_sources), \"plan\": dict(got.plan),\n"
     "                     \"step\": step, \"onboarding\": onboarding_data,\n"
     "                     \"onboarding_ok\": False})\n",
     T + "::test_an_onboarding_that_does_not_start_is_refused_with_its_data"),
    ("an onboarding that failed in the shell is reported as finished", CAT,
     "            if onboard_out.ok and onboard_out.data.get(\"ok\") is not False:\n",
     "            if onboard_out.ok:\n",
     T + "::test_an_onboarding_that_failed_in_the_shell_is_reported_as_not_finished"),
    # 2
    ("what the repository holds is not read from the context document", BC,
     "    from_context, conflict = _holds_from_context(project)\n",
     '    from_context, conflict = {}, ""\n',
     T + "::test_the_context_document_names_what_the_repository_holds_and_the_plan_repeats_it"),
    ("a context document is not read when the caller named every hold", BC,
     "    from_context, conflict = _holds_from_context(project)\n",
     '    from_context, conflict = ({}, "") if all(str(named[k] or "").strip() for k in _HOLDS) '
     "else _holds_from_context(project)\n",
     T + "::test_a_context_document_that_disagrees_with_a_complete_caller_is_refused_by_name"),
    ("a Markdown heading is not read for what the repository holds", BC,
     '    r"^\\s*(?:(?:#{1,6}|[-*+])\\s+)?(?:\\*\\*|__)?(language|framework|build)'
     '(?:\\*\\*|__)?\\s*[:=]\\s*"\n',
     '    r"^\\s*(?:[-*+]\\s+)?(?:\\*\\*|__)?(language|framework|build)'
     '(?:\\*\\*|__)?\\s*[:=]\\s*"\n',
     T + "::test_a_markdown_heading_in_the_context_document_names_what_the_repository_holds"),
    ("a missing hold is guessed instead of refused", BC,
     "    if missing:\n        raise Refused(INVALID, f\"nothing was created:",
     "    if False:\n        raise Refused(INVALID, f\"nothing was created:",
     T + "::test_with_no_document_and_no_names_the_plan_refuses_and_guesses_nothing"),
    # 3
    ("the flag that holds the breakdown until the box is proven is not recorded", REG,
     '    if getattr(getattr(project, "product", None), "awaiting_box_proof", False) and '
     'isinstance(\n'
     '            entry.get("product"), dict):\n',
     '    if False and getattr(getattr(project, "product", None), "awaiting_box_proof", False) '
     "and isinstance(\n"
     '            entry.get("product"), dict):\n',
     T + "::test_create_makes_the_repository_in_the_products_organisation_and_records_it"),
    ("the breakdown does not wait for the box proof and names no missing step", BC,
     '    if not getattr(cfg, "awaiting_box_proof", False):\n        return ""\n',
     '    if True:\n        return ""\n',
     T + "::test_the_breakdown_waits_for_the_box_proof_and_names_the_missing_step"),
    ("a proven box still waits for the manifest on this machine", BC,
     "    proof = box_prove.load(getattr(project, \"name\", \"?\") or \"?\")\n"
     "    if proof is not None and proof.ok and not proof.stale:\n"
     "        return \"\"\n",
     "    proof = box_prove.load(getattr(project, \"name\", \"?\") or \"?\")\n"
     "    if False:\n"
     "        return \"\"\n",
     T + "::test_on_this_machine_a_proven_box_opens_the_breakdown_before_the_manifest_merges"),
    ("onboarding does not run on the created repository", CAT,
     "        if step:\n            onboard_out = await _onboard(",
     "        if False:\n            onboard_out = await _onboard(",
     T + "::test_onboarding_runs_on_the_created_repository_without_touching_the_context"),
    ("the conversation door does not wait for the onboarding box proof", BRK,
     "    if step:\n        log.info(\"BEEVERFORGE_PRODUCT_BREAKDOWN_WAITS_FOR_ONBOARDING",
     "    if False:\n        log.info(\"BEEVERFORGE_PRODUCT_BREAKDOWN_WAITS_FOR_ONBOARDING",
     T + "::test_every_door_into_the_breakdown_says_the_wait_while_the_box_is_unproven"),
    ("the product module sink does not wait for the onboarding box proof", MOD,
     "        step = onboarding_missing_step(self.project)\n        if step:\n",
     "        step = onboarding_missing_step(self.project)\n        if False:\n",
     T + "::test_every_door_into_the_breakdown_says_the_wait_while_the_box_is_unproven"),
    ("the acceptance door does not wait for the onboarding box proof", CAT,
     "    if onboarding_missing_step(proj):\n"
     "        return _with_the_breakdown_waiting(accepted, project=proj, number=num)\n",
     "    if False:\n"
     "        return _with_the_breakdown_waiting(accepted, project=proj, number=num)\n",
     T + "::test_every_door_into_the_breakdown_says_the_wait_while_the_box_is_unproven"),
    ("onboarding is asked to backfill the context that already exists", CAT,
     "            onboard_out = await _onboard(project=found.name, by=by, skip_context=True)\n",
     "            onboard_out = await _onboard(project=found.name, by=by, skip_context=False)\n",
     T + "::test_onboarding_runs_on_the_created_repository_without_touching_the_context"),
    # 4
    ("a second run refuses instead of finding the repository already there", BC,
     "        if not _same_repository(project, kind, ref):\n",
     "        if True:\n",
     T + "::test_a_second_run_finds_the_repository_and_says_so_without_creating_twice"),
    ("a second run prints an empty plan as values of None", CAT,
     '        if not got.plan.get("existing"):\n',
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
