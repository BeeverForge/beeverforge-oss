"""Every pass that builds a context reads the design records from where they live, proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/every_pass_reads_the_design_records_from_where_they_live.py

The claims, each a row:
  1. the rehearsal is handed the records the run is, opened from where it can open them;
  2. the onboarding's first round lends its box the product, hands its agent and its reviewer the
     records, names no path its box cannot open, and gives back what it was lent;
  3. explain, the doctor and the box proof read the records where they live; a record left behind
     in the code repository is not measured; a checkout of no registered project says where they
     are instead of claiming a job runs without them;
  4. a caller that leaves the records out, or passes a literal None, fails the guard.
"""

TEST = "tests/test_every_pass_reads_the_design_records_from_where_they_live.py"
REHEARSAL = "beeverforge/runtime/rehearsal.py"
FIRST = "beeverforge/onboarding/firstrun.py"
EXPLAIN = "beeverforge/orchestrator/explain.py"
CONTEXT = "beeverforge/orchestrator/context.py"
MATERIAL = "beeverforge/runtime/product_material.py"
DOCTOR = "beeverforge/doctor.py"
BOX = "beeverforge/box_prove.py"

MUTATIONS = [
    ("TODAY'S RUN: the rehearsal's context is built without the records", REHEARSAL,
     "                        records=product_material.lent_records(material, ticket))\n",
     "                        records=None)\n", f"{TEST}::test_the_rehearsal_is_handed_the_records_the_run_is"),
    ("the records are read before the rehearsal knows where it opens them", REHEARSAL,
     "        material.in_box = str(material.host_dir)\n", "        pass\n",
     f"{TEST}::test_the_rehearsal_is_handed_the_records_the_run_is"),
    ("the first round's agent is handed no records", FIRST,
     "                             records=_records(ticket))\n",
     "                             records=None)\n",
     f"{TEST}::test_the_first_round_lends_its_box_the_products_records"),
    ("the first round's reviewer is handed no records", FIRST,
     "                                  records=self.p.records(self.ticket))\n",
     "                                  records=None)\n",
     f"{TEST}::test_the_first_rounds_reviewer_is_handed_the_records"),
    ("the round's box is told of documents it cannot open", FIRST,
     "            material.unread = product_material.opened_in(\n",
     "            product_material.opened_in(\n",
     f"{TEST}::test_a_first_round_whose_box_cannot_open_them_names_no_path_there"),
    ("what the round was lent is never given back", FIRST,
     "            p.give_back()\n", "            pass\n",
     f"{TEST}::test_the_first_rounds_reviewer_is_handed_the_records"),
    ("explain reads the code repository's records alone", EXPLAIN,
     "                                        profile=profile, trace=trace, records=records,\n",
     "                                        profile=profile, trace=trace, records=None,\n",
     f"{TEST}::test_explain_names_the_records_a_run_of_a_registered_project_is_handed"),
    ("explain says a job runs without them where nobody registered the checkout", EXPLAIN,
     "            said[:] = [line for line in said if line != ctx.RECORDS_NOT_LENT]\n", "",
     f"{TEST}::test_explain_of_a_checkout_nobody_registered_says_where_the_records_are"),
    ("a record left behind in the code repository is measured as inlined", CONTEXT,
     # re-pinned for #1008: the skip is a loop, so an unreadable file can be left out by name
     "    for p in _md_files(repo, manifest.docs.constraints):\n"
     "        if p.name in moved:\n",
     "    for p in _md_files(repo, manifest.docs.constraints):\n"
     "        if False:\n",
     f"{TEST}::test_the_documents_are_measured_with_the_records_where_they_live"),
    ("the doctor measures without the records", DOCTOR,
     "        records = records_at_rest(project)\n", "        records = None\n",
     f"{TEST}::test_the_documents_are_measured_with_the_records_where_they_live"),
    ("the box proof measures without the records", BOX,
     "            records = records_at_rest(project)\n", "            records = None\n",
     f"{TEST}::test_the_documents_are_measured_with_the_records_where_they_live"),
    ("a context repository that cannot be read is silence", MATERIAL,
     "        log.warning(\"BEEVERFORGE_PRODUCT_MATERIAL_UNREAD project=%s — %s; its design records are \"\n"
     "                    \"not read here\", name, why)\n", "",
     f"{TEST}::test_a_context_repository_that_cannot_be_read_is_said_and_lends_no_records"),
    ("a new caller that leaves them out", CONTEXT, "",
     "\n\ndef _a_new_pass(manifest, repo_path, ticket):\n"
     "    return build_context(manifest, repo_path, ticket)\n",
     f"{TEST}::test_no_caller_of_a_context_builder_leaves_the_records_out"),
]
