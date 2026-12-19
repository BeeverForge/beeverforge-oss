"""#587, #586 — an onboarding proves in the box asked for, and one the worker gave up on stops.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/586_587_an_onboarding_proves_where_asked_and_stops_when_abandoned.py

Rows 1-2 are the box: handed to the image and not to the proof, and the command naming `container`
when nobody named a box. (The worker asking about the box asked for is a row of
`237_onboard_is_a_catalogue_row.py`.) Rows 3-17 are the abandonment: each place the run looks
before it starts something, the proof cut short that must not be recorded, the box that must be
told, the agent pass in flight, and the two hand-offs of the event from the activity down.
"""

TEST = "tests/test_onboard_is_a_catalogue_row.py"
REPO_TEST = "tests/test_onboard_proposes_a_measured_setup.py"
BACKFILL_TEST = "tests/test_the_backfill_reads_every_source.py"

ONBOARD = "beeverforge/onboarding/onboard.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    ("the proof is taken in the default box, whatever was asked", ONBOARD,
     "                        sandbox=sandbox, abandoned=abandoned) as probes:\n",
     "                        abandoned=abandoned) as probes:\n",
     REPO_TEST + "::test_the_proof_runs_in_the_box_asked_for_not_in_the_default_one"),

    ("the command names `container` when nobody named a box", CLI,
     "                           sandbox=_box_kind(sandbox), with_preview=with_preview,\n",
     "                           sandbox=sandbox or \"container\", with_preview=with_preview,\n",
     TEST + "::test_the_verb_proves_in_the_deployment_s_box_unless_one_is_named"),

    ("the next repository is started after the ceiling", ONBOARD,
     "        _go_on(abandoned, f\"onboarding {repo}\")\n", "",
     TEST + "::test_an_onboarding_abandoned_between_two_repositories_never_starts_the_second"),

    ("the context is started after the ceiling", ONBOARD,
     "        _go_on(abandoned, \"the context repository\")\n", "",
     TEST + "::test_an_onboarding_abandoned_in_its_last_repository_never_starts_the_context"),

    ("a preview is proposed after the ceiling", ONBOARD,
     "            _go_on(abandoned, f\"proposing the preview of {repo}\")\n", "",
     TEST + "::test_an_abandoned_onboarding_opens_no_preview"),

    ("the abandoned run's last word is not journaled", ONBOARD,
     "        journal.emit(\"error\", detail, ok=False)\n", "",
     TEST + "::test_an_onboarding_abandoned_between_two_repositories_never_starts_the_second"),

    ("a proof is started after the ceiling", ONBOARD,
     "        _go_on(abandoned, f\"proving {repo}'s box\")\n", "",
     REPO_TEST + "::test_an_onboarding_abandoned_during_its_clone_starts_no_proof"),

    ("a pull request is opened after the ceiling", ONBOARD,
     "        _go_on(abandoned, f\"proposing anything to {repo}\")\n", "",
     REPO_TEST + "::test_an_onboarding_abandoned_during_its_proof_records_and_proposes_nothing"),

    ("a proof cut short is recorded", ONBOARD,
     "            return \"skipped: the onboarding was abandoned while it ran\", [], []\n",
     "            pass\n",
     REPO_TEST + "::test_an_onboarding_abandoned_during_its_proof_records_and_proposes_nothing"),

    ("the box is not told the run was given up", ONBOARD,
     "                        sandbox=sandbox, abandoned=abandoned) as probes:\n",
     "                        sandbox=sandbox) as probes:\n",
     REPO_TEST + "::test_an_onboarding_abandoned_during_its_proof_records_and_proposes_nothing"),

    ("the backfill reads the next source after the ceiling", ONBOARD,
     "            _go_on(abandoned, f\"reading {repo} for the context\")\n", "",
     BACKFILL_TEST
     + "::test_an_abandoned_backfill_reads_no_other_source_and_publishes_nothing"),

    ("the backfill describes the next source after the ceiling", ONBOARD,
     "            _go_on(abandoned, f\"describing {repo} for the context\")\n", "",
     BACKFILL_TEST
     + "::test_an_abandoned_backfill_reads_no_other_source_and_publishes_nothing"),

    ("a backfill finished after the ceiling is published", ONBOARD,
     "        _go_on(abandoned, f\"proposing anything to {docs_repo}\")\n", "",
     BACKFILL_TEST + "::test_a_backfill_abandoned_at_its_end_is_not_published"),

    ("the agent pass in flight outlives the onboarding", ONBOARD,
     "                round_.give_up()\n", "                pass\n",
     TEST + "::test_the_agent_pass_in_flight_ends_with_the_onboarding"),

    ("the context half is onboarded outside the round that ends its passes", ONBOARD,
     "            with _passes_end_with(abandoned):\n",
     "            with _passes_end_with(None):\n",
     TEST + "::test_the_context_is_onboarded_where_its_passes_can_be_ended"),

    ("the activity no longer hands the event to the body", ACTIVITIES,
     "    return await _turning(lambda abandoned: _do_onboard(inp, abandoned),\n",
     "    return await _turning(lambda _abandoned: _do_onboard(inp),\n",
     TEST + "::test_the_worker_hands_the_run_the_event_its_cancellation_sets"),

    ("the body no longer hands the event to the onboarding", ACTIVITIES,
     "        abandoned=abandoned)\n    activity.logger.info(\"BEEVERFORGE_ONBOARD",
     "        )\n    activity.logger.info(\"BEEVERFORGE_ONBOARD",
     TEST + "::test_the_worker_s_body_hands_the_event_to_the_onboarding"),
]
