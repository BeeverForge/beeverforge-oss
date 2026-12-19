"""#215 — what an onboarding's agent passes may cost is said and approved before the first one.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/215d_an_onboarding_says_its_cost_before_the_first_pass.py

Rows 1-4 are the estimate. Rows 5-8 are the consent, at each door. Rows 9-12 are what the run keeps
of it, and the total.
"""

TEST = "tests/test_an_onboarding_says_its_cost_before_the_first_pass.py"

SPEND = "beeverforge/onboarding/spend.py"
ONBOARD = "beeverforge/onboarding/onboard.py"
ROWS = "beeverforge/actions/catalog.py"
CLI = "beeverforge/cli.py"

RANGE = TEST + "::test_the_range_is_what_this_project_s_backfill_passes_did_cost"
UNKNOWN = TEST + "::test_a_cost_nobody_can_tell_is_said_unknown_and_never_free"
NO_YES = TEST + "::test_without_the_yes_the_repositories_and_the_cost_are_said_and_nothing_starts"
SCREEN = TEST + "::test_a_screen_asks_for_the_estimate_and_nothing_starts"
BEFORE = TEST + "::test_the_estimate_and_who_approved_it_are_on_record_before_the_first_pass"
TOTAL = TEST + "::test_the_total_is_said_at_the_end"

MUTATIONS = [
    ("the concepts' passes are not counted", SPEND,
     "    passes = len(repos) * (1 + concepts)\n", "    passes = len(repos)\n", RANGE),
    ("another project's costs are taken for this one's", SPEND,
     "        if not costs and rows is not None:\n", "        if rows is not None:\n", RANGE),
    ("a first onboarding has no number to read", SPEND,
     "        if not costs and rows is not None:\n", "        if False:\n",
     TEST + "::test_a_first_onboarding_is_measured_by_the_other_projects"),
    ("a cost nobody can tell is free", SPEND,
     "        money = (\"cost unknown\" if self.usd_low is None\n",
     "        money = (\"US$ 0.00\" if self.usd_low is None\n", UNKNOWN),

    ("the command asks for the yes without the cost", CLI,
     "        typer.echo(f\"The agent passes: {asked.data['expected']['said']}\")\n", "", NO_YES),
    ("the estimate is followed by the onboarding", ROWS,
     "    if estimate:\n        costs =", "    if False:\n        costs =", SCREEN),
    ("a word read as false starts the spending", ROWS,
     "                   estimate: bool = False", "                   estimate: object = False",
     TEST + "::test_a_word_that_is_not_true_or_false_never_starts_the_spending"),
    ("who approved the spend is not handed on", ROWS,
     "            approved_by=by.display or by.id, resume=resume)\n",
     "            resume=resume)\n",
     TEST + "::test_the_yes_a_script_gives_approves_both_as_it_did"),

    ("the estimate is not on the run's record", ONBOARD,
     "    record.expects({**asdict(costs), \"said\": costs.sentence(), \"approved_by\": approved_by})\n",
     "", BEFORE),
    ("the total is not in the run's last word", ONBOARD,
     "        said += f\" ({summed(spend)} in total)\"\n", "        pass\n", TOTAL),
    ("a run with no backfill expects passes", ONBOARD,
     "    if skip_context:\n        return Expected(0,", "    if False:\n        return Expected(0,",
     TEST + "::test_an_onboarding_that_leaves_the_context_for_later_expects_no_pass"),
    ("a record from before the estimate cannot be read", "beeverforge/onboarding/job.py",
     "    if said.get(\"expected\"):\n", "    if said[\"expected\"]:\n",
     "tests/test_an_onboarding_s_status_is_read_from_anywhere.py"
     "::test_a_record_written_before_the_passes_were_counted_is_read"),
]
