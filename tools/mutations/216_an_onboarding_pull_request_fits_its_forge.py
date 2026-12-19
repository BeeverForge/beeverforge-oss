"""#216 — an onboarding's pull requests fit the forge that limits a description, and what a person
acts on survives whatever is cut.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/216_an_onboarding_pull_request_fits_its_forge.py

Rows 1-3 hand the forge's limit to the two bodies and count it in its unit. Rows 4-9 are the order
the parts give way in and what each says about the rest. Rows 10-14 are the failing command said in
one line, each an item of its own. Rows 15-17 are the journal, which the description names for
what it leaves out.
"""

TEST = "tests/test_an_onboarding_pull_request_fits_its_forge.py"

ONBOARD = "beeverforge/onboarding/onboard.py"
BODY = "beeverforge/onboarding/pr_body.py"
PROVE = "beeverforge/box_prove.py"
FORGE = "beeverforge/adapters/forge/base.py"

BRIEF = TEST + "::test_a_failing_command_is_said_by_its_first_failing_line_and_a_count"
ORDER = TEST + "::test_the_parts_give_way_in_one_order_and_each_says_so"
COUNTED = (TEST + "::test_questions_over_the_limit_on_their_own_are_counted"
           + "_and_the_instruction_stands")
SAID = TEST + "::test_a_part_that_gave_way_says_how_much_is_shown_and_where_the_rest_is"
CONTEXT = TEST + "::test_the_context_s_pull_request_keeps_what_is_still_to_commit"
JOURNAL = TEST + "::test_the_journal_holds_what_the_description_points_at"
READS = TEST + "::test_a_finding_s_brief_reads_the_output"

MUTATIONS = [
    ("a source's body is not told its forge's limit", ONBOARD,
     "                             sibling=sibling or \"\", ceiling=description_ceiling(forge)))\n",
     "                             sibling=sibling or \"\"))\n",
     TEST + "::test_a_source_s_body_is_fitted_to_the_limit_its_forge_declares"),
    ("the context's body is not told its forge's limit", ONBOARD,
     "                              ceiling=description_ceiling(forge)))\n",
     "                              ceiling=None))\n",
     CONTEXT),
    ("the limit is counted in characters", FORGE,
     '        return measure("\\n".join(compose(*tried))) <= limit\n',
     '        return len("\\n".join(compose(*tried))) <= limit\n',
     TEST + "::test_a_limit_is_counted_in_the_forge_s_own_unit"),

    ("the questions give way before the evidence", FORGE,
     "    for i, whole in enumerate(most):\n",
     "    for i, whole in reversed(list(enumerate(most))):\n",
     ORDER),
    ("a part that gave way is not given back what fits", FORGE,
     "            rooms[i] = longest_that_fits(\n"
     "                lambda n, i=i: fits([*rooms[:i], n, *rooms[i + 1:]]), whole)\n",
     "",
     COUNTED),
    ("the room answered is one past what fits", FORGE,
     "            hi = mid - 1\n    return lo\n",
     "            hi = mid - 1\n    return lo + 1\n",
     COUNTED),
    ("a question is cut to nothing instead of to its first words", BODY,
     "            length = max(question_length, _SHORTEST)\n",
     "            length = max(question_length, 1)\n",
     COUNTED),
    ("what was left out is not counted", BODY,
     "    if room < len(items):\n", "    if False:\n",
     SAID),
    ("a question cut short is not said", BODY,
     "            if short != out.questions:\n", "            if False:\n",
     SAID),

    ("the body carries the commands' output", BODY,
     "    failures = out.failures_in_brief or out.proof_failures\n",
     "    failures = out.proof_failures\n",
     BRIEF),
    ("a failure with no first failing line is said to have one", BODY,
     "f\"Each is said in short: {output}.\"", "f\"Each is said by its first failing line: {output}.\"",
     TEST + "::test_a_failure_said_by_its_own_first_line_is_not_called_the_first_failing_one"),
    ("a setup command that failed has no brief", PROVE,
     "{said}\\n{_tail(out)}\", remedy, brief=_in_brief(said, out))\n",
     "{said}\\n{_tail(out)}\", remedy)\n",
     BRIEF),
    ("a count of no errors is read as a failure", PROVE,
     " and not _NO_FAILURE.search(row)]\n", "]\n",
     READS),
    ("the same failure in another project is another failure", PROVE,
     "    return re.sub(r\"\\s*\\[[^\\]]*\\]$\", \"\", line[said.start():] if said else line)\n",
     "    return line\n",
     BRIEF),

    ("every failing gate is one item, kept or left out whole", ONBOARD,
     "    return [whole for whole, _ in said], [row for _, rows in said for row in rows]\n",
     "    return [whole for whole, _ in said], [\"\\n\".join(rows) for _, rows in said]\n",
     TEST + "::test_each_gate_that_failed_is_an_item_of_its_own"),

    ("the journal does not hold the questions", ONBOARD,
     "            journal.step(repo, done, **asked)\n",
     "            journal.step(repo, done)\n",
     JOURNAL),
    ("the journal does not hold how the backfill ran", ONBOARD,
     "                     backfill=made.backfill, todo=list(made.todo))\n",
     "                     todo=list(made.todo))\n",
     JOURNAL),
    ("the journal does not hold what is still to commit", ONBOARD,
     "                     backfill=made.backfill, todo=list(made.todo))\n",
     "                     backfill=made.backfill)\n",
     JOURNAL),
]
