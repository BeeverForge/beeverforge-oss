"""A pull request a person merged by hand while the job waited for one is said so, and by whom,
whichever look of the job saw the merge first.

THE ASK: the merge watch's own poll no longer settles a merge without asking the forge who made it.
THE ANSWER: a job's own merge stays the workflow's, and a forge that cannot say leaves it to
somebody it could not name, never to the workflow. THE RECORD: the row's `by`, the result's fields
and the panel's sentence follow.
"""

TEST = "tests/test_a_merge_made_by_hand_at_the_gate_names_who.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
VIEW = "beeverforge/runtime/temporal/view.py"

DEFECT = TEST + "::test_THE_DEFECT_the_polls_own_look_names_who_merged_it_by_hand"
OWN = TEST + "::test_the_jobs_own_merge_is_still_said_to_be_the_workflows"
UNNAMED = TEST + "::test_a_forge_that_cannot_say_who_leaves_it_to_somebody_it_could_not_name"

MUTATIONS = [
    ("the merge watch's own poll settles a merge without asking who made it", WORKFLOW,
     "                result.state = JobState.MERGED\n"
     "                await self._a_person_merged_it(params, result)\n"
     "                return result\n            if status == \"closed\":",
     "                result.state = JobState.MERGED\n"
     "                return result\n            if status == \"closed\":",
     DEFECT),
    ("the ending watch's merge is settled without asking who made it", WORKFLOW,
     "                result.state = JobState.MERGED\n"
     "                await self._a_person_merged_it(params, result)\n"
     "                return result\n            return await self._the_pr_ended_outside(",
     "                result.state = JobState.MERGED\n"
     "                return result\n            return await self._the_pr_ended_outside(",
     TEST + "::test_the_ending_watch_winning_the_race_names_who_too"),
    ("a merge the job landed itself is said to have been made by hand", WORKFLOW,
     "        if result.auto_merge or not workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):\n",
     "        if not workflow.patched(_THE_PERSON_WHO_MERGED_IS_NAMED):\n", OWN),
    ("a forge that cannot say who is not said to be somebody unnamed", WORKFLOW,
     "        self._merged_note, self._merged_by = note, who or _UNNAMED\n",
     "        self._merged_note, self._merged_by = note, who\n", UNNAMED),
    ("the person is not handed to the requester's telling", WORKFLOW,
     "                            merged_by=self._merged_by),",
     "                            merged_by=\"\"),",
     DEFECT),
    ("the panel keeps the fixed sentence for a merge made by hand", VIEW,
     '    if state == "merged" and result.get("merged_by_hand"):\n',
     '    if False:\n', DEFECT),
]
