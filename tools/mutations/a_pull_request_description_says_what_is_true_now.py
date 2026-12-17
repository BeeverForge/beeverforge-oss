"""A pull request's description says what is true now, and the job asks for it before a merge.

THE READS: the paragraph about the project's own checks taken from the first account and not the
diff as it stands, the review section left as it opened, the setup repair never said undone. THE
PLACE: a review's replacement that takes the paragraphs after it away. THE FIT: the history cut
after the state. THE ASK: no refresh before an armed merge.
"""

TEST = "tests/test_a_pull_request_description_says_what_is_true_now.py"
DESCRIPTION = "beeverforge/orchestrator/description.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

_T = TEST + "::"
UNDONE = _T + ("test_THE_DEFECT_after_a_pass_that_undoes_a_loosening_the_description"
                "_no_longer_says_it")
REVIEW = _T + "test_the_review_line_is_the_latest_verdict"
STILL = _T + "test_what_is_still_loosened_is_said_from_the_diff_as_it_stands_and_nothing_else"
FOLLOWS = _T + "test_what_follows_the_review_is_not_taken_with_it"
FIT = _T + "test_the_state_comes_first_and_the_history_is_cut_first_on_a_forge_with_a_limit"
BEFORE = _T + "test_THE_DEFECT_the_description_is_brought_up_to_date_before_an_automatic_merge"
LATEST = _T + ("test_THE_DEFECT_after_a_re_review_that_approves_each_criterion_shows_the_latest_"
               "verdict")
ASKED_PASS = _T + ("test_THE_DEFECT_a_pass_a_person_asked_for_is_listed_with_who_asked_and_what_"
                   "it_put_back")
ONE_CUT = _T + "test_THE_DEFECT_an_old_cut_note_is_taken_out_and_at_most_one_stands_at_the_end"
PASSES = _T + "test_each_pass_is_listed_with_what_it_changed"

MUTATIONS = [
    ("what the change loosens is taken from the first account, not the diff as it stands",
     DESCRIPTION, "    rows = the_loosening(rows, diff)\n", "", UNDONE),
    ("a change that loosens nothing any more still says it loosens",
     DESCRIPTION, "    return rows[:found[0]] + [NO_LONGER_LOOSENS] + rows[found[1]:]\n",
     "    return rows\n", UNDONE),
    ("the setup repair is never said undone", DESCRIPTION,
     "    undone = bool(repair.changed) and not (set(repair.changed) & _paths(diff))\n",
     "    undone = False\n", UNDONE),
    ("a repair whose files are still in the change is said undone", DESCRIPTION,
     "    undone = bool(repair.changed) and not (set(repair.changed) & _paths(diff))\n",
     "    undone = True\n", STILL),
    ("the review section keeps the verdict it opened with", DESCRIPTION,
     "    rows = the_review(rows, review)\n", "", REVIEW),
    ("a replaced review takes the paragraphs after it away", DESCRIPTION,
     "            if nxt is None or not nxt.startswith((\"- \", \">\")):\n"
     "                return i\n",
     "            if nxt is None or nxt.startswith(\"## \"):\n                return i\n", FOLLOWS),
    ("the passes are not listed", DESCRIPTION, "        rows = with_these_passes(rows, list(passes))\n",
     "        pass\n", PASSES),
    ("the history is not cut to fit the forge's limit", DESCRIPTION,
     "    if ceiling is not None and ceiling[1](\"\\n\".join(rows)) > ceiling[0]:\n",
     "    if False:\n", FIT),
    ("how each criterion is proven keeps the first review's verdicts", DESCRIPTION,
     "    rows = the_criteria(rows, criteria)\n", "", LATEST),
    ("the criteria are never sent to the refresh", WORKFLOW,
     "                                   proof_of=result.model_copy(update={\n"
     "                                       \"agent_account\": \"\", \"agent_passes\": []})),",
     "                                   proof_of=None),", BEFORE),
    ("a pass is never replaced by the line that says who asked", DESCRIPTION,
     "        rows = with_these_passes(rows, list(passes))\n",
     "        rows = _with_passes(rows, list(passes))\n", ASKED_PASS),
    ("a pass asked through the adjust act is not kept for the description", WORKFLOW,
     "            if p.kind != \"adjust\":\n", "            if True:\n", ASKED_PASS),
    ("what the pass put back is not said", WORKFLOW,
     "                said.append(\"put back \"", "                said.append(\"\"", ASKED_PASS),
    ("an old cut note stays in the middle of the description", DESCRIPTION,
     "    rows = without_the_cut_note(body.splitlines())\n", "    rows = body.splitlines()\n",
     ONE_CUT),
    ("an armed auto-merge lands without the description brought up to date", WORKFLOW,
     "            await self._the_description_is_current(params, result, result.pr_url or \"\")\n",
     "            pass\n", BEFORE),
]
