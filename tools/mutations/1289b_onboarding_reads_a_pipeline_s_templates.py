"""#1289 — onboarding reads the templates a pipeline delegates to, and says which it did not.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1289b_onboarding_reads_a_pipeline_s_templates.py

The reading comes first: the parameters, the neighbour, the job in one piece and in order, the
rank, the citation. Then what is under a condition, and the steps a pipeline hands to a template.
Then which repositories may be read, at which ref, once, and removed. The last two rows are the
onboarding's half.
"""

TEST = "tests/test_onboarding_reads_a_pipeline_s_templates.py"

INFER = "beeverforge/onboarding/infer.py"
READER = "beeverforge/onboarding/templates.py"
FORGES = "beeverforge/adapters/forge/registry.py"
ONBOARD = "beeverforge/onboarding/onboard.py"

PROPOSED = TEST + "::test_the_commands_of_a_template_in_another_repository_are_proposed_and_cited"
ONE_JOB = TEST + "::test_a_job_whose_steps_are_in_several_templates_is_one_job_in_the_order_it_runs"
BESIDE = TEST + "::test_a_template_is_found_beside_the_file_that_includes_it"
SAID = TEST + "::test_a_template_that_was_not_read_is_said_with_its_reason"
AT_REF = TEST + "::test_a_declared_repository_is_read_at_the_ref_the_pipeline_names_and_removed"
NAMES = TEST + "::test_an_azure_name_is_matched_whichever_side_says_the_project"
HANDED = TEST + "::test_the_steps_a_pipeline_hands_to_a_template_are_read_where_they_are_written"
UNREADABLE = TEST + "::test_a_declared_repository_that_cannot_be_read_says_why"

MUTATIONS = [
    ("what the call site passes is not written in", INFER,
     "    values = {**_defaults(doc), **given}\n", "    values = _defaults(doc)\n", PROPOSED),
    ("a parameter's default is not written in", INFER,
     "        return {str(p[\"name\"]): p[\"default\"] for p in declared\n",
     "        return {str(p[\"name\"]): None for p in declared\n", PROPOSED),
    ("a parameter written with brackets is not read", INFER,
     "_PARAMETER = re.compile(r\"\\$\\{\\{\\s*parameters(?:\\.([\\w-]+)|\\[\\s*'([^']+)'\\s*\\])\\s*\\}\\}\")",
     "_PARAMETER = re.compile(r\"\\$\\{\\{\\s*parameters(?:\\.([\\w-]+)|(never))\\s*\\}\\}\")",
     PROPOSED),
    ("a template in another repository is cited as a file of this one", INFER,
     "cites=f\"{repository.name}:\",", "cites=\"\",", PROPOSED),
    ("a template is looked for at the root only", INFER,
     "        tries = [os.path.normpath(os.path.join(os.path.dirname(rel), name)), name]\n",
     "        tries = [name]\n", BESIDE),
    ("`@self` is the repository of the template", INFER,
     "        there = at.home or at\n", "        there = at\n",
     TEST + "::test_self_is_the_repository_the_run_began_in"),
    ("a job is only as long as its file", INFER,
     "            if (c.pipeline or c.evidence.path) == (test_cmd.pipeline or "
     "test_cmd.evidence.path)\n",
     "            if c.evidence.path == test_cmd.evidence.path\n", ONE_JOB),
    ("the steps of several files are ordered by their line in each", INFER,
     "                             key=lambda c: (c.order, c.evidence.line or 0, c.command))\n",
     "                             key=lambda c: (c.evidence.line or 0, c.command))\n", ONE_JOB),
    ("a template's steps are in no job", INFER,
     "pipeline=call.pipeline, given=values, job=job or call.job,",
     "pipeline=call.pipeline, given=values, job=\"\",",
     TEST + "::test_a_template_s_steps_are_in_the_job_that_includes_it"),
    ("a template is ranked as a pipeline nobody triggers", INFER,
     "            lines=(*call.lines, _line_of(ref) or 0), rank=rank))\n",
     "            lines=(*call.lines, _line_of(ref) or 0)))\n",
     TEST + "::test_a_template_runs_where_the_pipeline_that_includes_it_runs"),

    ("a step under a condition is passed over in silence", INFER,
     "    if _under_a_condition(doc, handed):\n", "    if False:\n", SAID),
    ("a template under a condition is followed", INFER,
     "                if not _is_expression(key):\n", "                if True:\n", SAID),
    ("a template under a condition is passed over in silence", INFER,
     "                                         or _template_refs(value) or puts_in(value)))\n",
     "                                         or puts_in(value)))\n", SAID),
    ("the steps handed to a template are dropped", INFER,
     "            for key, value in obj[\"parameters\"].items():\n",
     "            for key, value in ():\n",
     HANDED),
    ("the steps handed to the template a pipeline extends are dropped", INFER,
     "        for key in (\"extends\", \"stages\",", "        for key in (\"stages\",", HANDED),
    ("a default is read beside the steps handed in its place", INFER,
     "for k, v in _defaults(doc).items() if k not in given}",
     "for k, v in _defaults(doc).items()}", HANDED),
    ("steps put under a condition are not said", INFER,
     "        return any(m and (m[1] or m[2]) in handed for m in found)\n",
     "        return False\n",
     TEST + "::test_steps_a_template_puts_under_a_condition_are_said"),
    ("steps handed to a template and looped over with each are not said", INFER,
     "    return any((_is_expression(key) and (names_a_handed(key) or _ado_steps(value)\n",
     "    return any((_is_expression(key) and (_ado_steps(value)\n",
     TEST + "::test_steps_a_template_puts_under_a_condition_are_said"),
    ("steps handed to a template run in the caller's job, not the template's", INFER,
     "                    cmd.job = spot_job\n", "                    pass\n",
     TEST
     + "::test_the_steps_a_pipeline_hands_to_a_template_run_in_the_job_the_template_puts_them_in"),
    ("steps handed to a template are ordered by the caller's lines", INFER,
     "                    cmd.order = spot_order\n", "                    pass\n",
     TEST
     + "::test_the_steps_a_pipeline_hands_to_a_template_run_in_the_job_the_template_puts_them_in"),
    ("a path may leave the repository", INFER,
     "        if not target.is_relative_to(top) or not target.is_file():\n",
     "        if not target.is_file():\n", SAID),

    ("any repository a pipeline names is cloned", READER,
     "        if not repo:\n            return None, (f\"`{wanted.name}` is not",
     "        repo = repo or wanted.name\n        if not repo:\n"
     "            return None, (f\"`{wanted.name}` is not",
     TEST + "::test_a_repository_the_product_does_not_declare_is_never_asked_for"),
    ("the product's `sources:` are not read", READER,
     "            self._read_the_sources()\n", "            pass\n",
     TEST + "::test_the_declaration_in_the_context_repository_counts"),
    ("the template is read at the default branch", READER,
     "        return self._checkout(repo, wanted.ref or \"refs/heads/main\")\n",
     "        return self._checkout(repo, \"\")\n", AT_REF),
    ("with no ref the default branch is read", READER,
     "wanted.ref or \"refs/heads/main\")\n", "wanted.ref)\n",
     TEST + "::test_with_no_ref_a_template_is_read_at_main_as_azure_reads_it"),
    ("each use clones the repository again", READER,
     "        if (repo, base) not in self._clones:\n", "        if True:\n", AT_REF),
    ("the clones stay on the disk", READER,
     "                shutil.rmtree(checkout, ignore_errors=True)\n",
     "                pass\n", AT_REF),
    ("a bare name is in no project", READER,
     "            return f\"{home}/{known}\" if home and known and \"/\" not in known else known\n",
     "            return known\n", NAMES),
    ("another project's repository of the same name is taken for it", READER,
     "if wanted and whole(r) == wanted), \"\")",
     "if wanted and whole(r).rpartition(\"/\")[2] == wanted.rpartition(\"/\")[2]), \"\")", NAMES),
    ("the Azure project is read from the forge's options alone", FORGES,
     "    organization, home = coordinates(project, ref=forge)\n",
     "    organization, home = (str(forge.options.get(k) or \"\")\n"
     "                          for k in (\"organization\", \"project\"))\n", NAMES),
    ("the organisation is put in the address twice", READER,
     "            at = self._without_organisation(repo) if home_of(self.project)[0] else repo\n",
     "            at = repo\n",
     TEST + "::test_an_azure_repository_is_cloned_from_where_it_is_however_it_is_declared"),
    ("a repository of another host is asked of this forge", READER,
     "        if wanted.kind and serves and wanted.kind.lower() != serves:\n",
     "        if False:\n", UNREADABLE),

    ("the onboarding reads one checkout", ONBOARD,
     "            proposal = infer(checkout, templates=templates)\n",
     "            proposal = infer(checkout)\n",
     TEST + "::test_the_onboarding_proposes_what_the_declared_template_runs"),
    ("the run's other repositories are not declared", ONBOARD,
     "                                          declared=repos)\n",
     "                                          declared=())\n",
     TEST + "::test_the_run_s_other_repositories_are_declared"),
]
