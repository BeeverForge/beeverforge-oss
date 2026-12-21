"""A conflict nothing settled is asked about in one sentence, with two answers that need no git
(#1303) — proven by breaking it.

THE CLAIMS. The card, the channel, the panel and the merge watch ask the same question; its answers
are the job's own verbs and no text for the builder; trying again in the watch gives the pull
request its passes again; and the Tech Lead's note recommends an answer, never `resume`.
"""

TEST = "tests/test_a_conflict_nothing_settled_is_asked_about_without_git.py"


def only(name: str) -> str:
    return f"{TEST}::{name}"


MACHINE = "beeverforge/orchestrator/machine.py"
JOB = "beeverforge/runtime/temporal/workflow.py"
LEAD = "beeverforge/techlead/diagnosis.py"

THE_CARD = only("test_the_card_and_the_panel_are_asked_one_sentence_with_both_cards_and_the_files")
THE_CHANNEL = only("test_the_channel_and_the_tech_lead_get_the_question_and_its_answers")
THE_NOTE = only("test_the_tech_leads_note_recommends_an_answer_and_no_resume")

MUTATIONS = [
    ("the hold asks nothing", MACHINE,
     "                pr_url=pr, hold_cause=cause, starts_over=starts_over,\n"
     "                decision=self._the_question_about(ticket, met, tried + said + shown))\n",
     "                pr_url=pr, hold_cause=cause, starts_over=starts_over)\n", THE_CARD),

    ("checks red on the new base ask nothing", MACHINE,
     "            decision=self._the_question_about(ticket, met, tried))\n", "        )\n",
     only("test_checks_red_on_the_new_base_are_asked_about_in_the_same_way")),

    ("the card is told what was tried and not what is asked", MACHINE,
     "verb=verb, reason=head + reason)", "verb=verb, reason=reason)", THE_CARD),

    ("the question is asked in English whatever the project speaks", MACHINE,
     "            ticket.id, met, str(getattr(self.project, \"language\", \"\") or \"\"), context=tried)\n",
     "            ticket.id, met, \"en\", context=tried)\n", THE_CARD),

    ("the channel is told to reply with a verb the park refuses", JOB,
     "                        ways = conflict_question.answers(params.language)  # neither verb does\n",
     "                        pass\n", THE_CHANNEL),

    ("the Tech Lead is not told what is asked", JOB,
     "                                          asks=conflict_question.asked_by(parked.decision)),\n",
     "                                          ),\n", THE_CHANNEL),

    ("an answer is handed to the builder as a decision", JOB,
     "act, choice = (\"skip\" if choice == SKIP else act), None",
     "act, choice = (\"skip\" if choice == SKIP else act), choice",
     only("test_trying_again_runs_the_job_and_hands_the_builder_nothing_of_it")),

    ("skipping runs the job again", JOB,
     "act, choice = (\"skip\" if choice == SKIP else act), None", "act, choice = act, None",
     only("test_skipping_ends_the_card_as_skipped")),

    ("the watch asks a person to clear it", JOB,
     "                        params, result, \"dirty\", heard=heard, met=met)\n",
     "                        params, result, \"dirty\", heard=heard)\n",
     only("test_a_conflict_met_again_after_the_passes_is_the_same_question")),

    ("trying again in the watch asks again at once", JOB,
     "                        conflicts, met = 0, None    # or asked for it to be tried again\n", "",
     only("test_a_conflict_met_again_after_the_passes_is_the_same_question")),

    ("the note keeps the command the park refuses", LEAD,
     "        \"suggested_command\": \"\",\n", "", THE_NOTE),

    ("the note does not say how the question is answered", LEAD,
     "f\"{ho.recommendation} {conflict_question.answers(language)}\".strip()",
     "ho.recommendation", THE_NOTE),

    ("every park's note loses its command", LEAD,
     "    if ho is None or not asks:\n", "    if ho is None:\n",
     only("test_any_other_parks_note_keeps_its_command")),

    ("trying again on an auto project waits for a person's merge", JOB,
     "                    if act == \"resume\" and not parked.merge_refused and parked.pr_url:\n"
     "                        retrying_the_conflict = parked.pr_url\n",
     "                    if False:\n"
     "                        retrying_the_conflict = parked.pr_url\n",
     only("test_trying_again_on_an_auto_project_gives_the_pull_request_to_the_machine_again")),

    ("a retried bare pull request is handed to the watch as already merged by the machine", JOB,
     "                            self._retrying_the_conflict_auto = True\n",
     "                            self._retrying_the_conflict_auto = True\n"
     "                            result.auto_merge = True\n",
     only("test_retrying_on_an_auto_project_does_not_merge_a_bare_pull_request_by_itself")),

    ("a note asked for on demand is not told the question",
     "beeverforge/actions/catalog.py",
     "                                 **({\"asks\": asks} if asks else {}),\n", "",
     only("test_the_note_asked_for_on_demand_is_told_the_question_too")),
]
