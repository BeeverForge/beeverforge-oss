"""A conflict the merge step's passes did not settle starts the card over, once, before a person
(#1303) — proven by breaking it.

THE CLAIMS. Such a hold calls nobody where the job builds again by itself and may spend a build, and
a person otherwise. The second build is one, comes after the pre-flight, starts from the current
base, withdraws an armed merge first and is not made over a person's commit. A job that began before
this replays as it recorded, and a remote box is told both things.
"""

TEST = "tests/test_a_conflict_nothing_settles_builds_the_card_again_once.py"


def only(name: str) -> str:
    return f"{TEST}::{name}"


MACHINE = "beeverforge/orchestrator/machine.py"
WATCH = "beeverforge/runtime/temporal/workflow.py"
BOX = "beeverforge/runtime/boxed_job.py"
RUN = "beeverforge/contracts/run.py"

NOBODY = only("test_what_the_passes_do_not_settle_starts_the_card_over_and_calls_nobody")
A_PERSON = only("test_a_person_is_called_where_a_second_build_would_not_settle_it")

MUTATIONS = [
    ("a hold that starts over calls a person too", MACHINE,
     "        if extra.get(\"starts_over\"):\n", "        if False:\n", NOBODY),

    ("a job that does not build again is left with nobody called", MACHINE,
     "        return (passed and getattr(self, \"_may_start_over\", False)\n",
     "        return (passed\n", A_PERSON),

    ("a job with no budget left builds again", MACHINE,
     "        return (passed and getattr(self, \"_may_start_over\", False)\n"
     "                and not self._why_no_more_passes())\n",
     "        return (passed and getattr(self, \"_may_start_over\", False)\n"
     "                )\n", A_PERSON),

    ("a review that did not run starts the card over", MACHINE,
     "self._starts_over(bool(written) and not unread)", "self._starts_over(bool(written))",
     A_PERSON),

    ("a resolution the review rejects goes to a person at once", MACHINE,
     "self._starts_over(bool(written) and not unread)", "False", NOBODY),

    ("a build that used its repairs is not built again", MACHINE,
     "repair attempt(s) are used)\")\n            used = True\n",
     "repair attempt(s) are used)\")\n", NOBODY),

    ("the second build finds its pull request open and does nothing", MACHINE,
     "        if starts_over:\n            why = \"\"\n", "        if False:\n            why = \"\"\n",
     only("test_the_second_build_starts_from_the_current_base_and_the_first_is_kept_aside")),

    ("an armed merge stands while the card is built again", MACHINE,
     "            if why := why or self._withdrew_the_merge(pr):\n", "            if why:\n",
     only("test_nothing_is_built_under_a_merge_that_could_not_be_withdrawn")),

    ("the armed merge is left until the second build runs", MACHINE,
     "        if why := self._withdrew_the_merge(pr):\n"
     "            return False, f\"\\n\\nPR {pr} {why}\"\n",
     "        if False:\n"
     "            return False, f\"\\n\\nPR {pr} {why}\"\n",
     only("test_the_merge_is_withdrawn_when_the_second_build_is_asked_for")),

    ("a pre-flight stop on the second build still builds the card", WATCH,
     "        if v.verdict == \"not_ready\":\n",
     "        if v.verdict == \"not_ready\" and not again:\n",
     only("test_a_pre_flight_stop_on_the_second_build_ends_skipped_with_the_pull_request_left")),

    ("a person's commit is built over", MACHINE,
     "            elif read.mend is not None:\n",
     "            elif read.mend is ...:\n",
     only("test_a_commit_a_person_made_is_not_built_over")),

    ("a branch that cannot be read is taken as nobody's commit", MACHINE,
     "            if not read.known:\n"
     "                why = (f\"conflicts with the base, and it could not be read whether `{branch}` \"\n",
     "            if False:\n"
     "                why = (f\"conflicts with the base, and it could not be read whether `{branch}` \"\n",
     only("test_a_branch_that_cannot_be_read_is_taken_as_a_persons_and_calls_a_person")),

    ("a pull request no decision was read on fabricates its inputs", RUN,
     "        if self.no_decision:\n            return {}\n",
     "        if False:\n            return {}\n",
     only("test_a_conflict_pass_with_no_decision_behind_it_merges_nothing")),

    ("the job never builds again", WATCH,
     "            if result.state == JobState.ON_HOLD and result.starts_over and",
     "            if False and",
     only("test_the_card_runs_once_more_after_the_pre_flight_and_merges")),

    ("a job may start over every time", WATCH,
     "                self._started_over = self._starts_over = pre_pending = True\n",
     "                self._starts_over = pre_pending = True\n",
     only("test_the_card_runs_once_more_after_the_pre_flight_and_merges")),

    ("the pre-flight does not read the card again", WATCH,
     "                self._started_over = self._starts_over = pre_pending = True\n",
     "                self._started_over = self._starts_over = True\n",
     only("test_a_card_the_base_made_impossible_goes_back_to_be_refined_and_is_not_built")),

    ("a card with an open pull request is split", WATCH,
     "        if again and v.verdict in (\"split\", \"unverified\"):\n",
     "        if False:\n", only("test_a_card_with_an_open_pull_request_is_not_split")),

    ("the watch's pass may not ask for a second build", WATCH,
     "                    decided_from=result.decision_inputs(),\n"
     "                    may_start_over=(workflow.patched(_A_CONFLICT_STARTS_OVER)\n"
     "                                    and not self._started_over)),\n",
     "                    decided_from=result.decision_inputs()),\n",
     only("test_a_conflict_the_watch_could_not_settle_starts_the_card_over")),

    ("a remote box does not read that it starts over", BOX,
     "        starts_over=env.get(\"BEEVERFORGE_STARTS_OVER\") == \"1\",\n", "",
     only("test_a_remote_box_is_told_and_reads_it")),
]
