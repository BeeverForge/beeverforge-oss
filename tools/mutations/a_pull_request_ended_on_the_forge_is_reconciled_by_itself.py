"""A pull request a person completed or abandoned on the forge is reconciled without a command.

THE WATCH: the question put only inside the slow look, a read that keeps the ending waiting, a nap
or a park that does not hear it. THE ANSWER: an unread forge taken for open, a word no forge should
say taken for an answer, a wait that does not say its state is unverified. THE EFFECT: a merge a
parked job sees settled as a delivery with its deploy to come, the same ending acted on twice, what
follows the merge lost on a hold that names its pull request. And a job begun before this, which
must pick the question up at its next look.
"""

TEST = "tests/test_a_pull_request_ended_on_the_forge_is_reconciled_by_itself.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("nothing asks for the ending on its own: the slow watch is all there is", WORKFLOW,
     "        self._ending_task = asyncio.create_task(self._see_it_end(params, pr_url))\n",
     "        self._ending_of = \"\"\n"),
    ("the ending waits for the slow reads of the same look", WORKFLOW,
     "            await workflow.wait([work, over], return_when=asyncio.FIRST_COMPLETED)\n",
     "            await workflow.wait([work], return_when=asyncio.FIRST_COMPLETED)\n"),
    ("a nap of the watch does not wake for the ending", WORKFLOW,
     "                                lambda: self._gate is not None or bool(self._pr_end),\n",
     "                                lambda: self._gate is not None,\n"),
    ("a parked job waits for a command about a pull request that is over", WORKFLOW,
     "            await workflow.wait_condition(lambda: self._answered(hears) or bool(self._pr_end),\n",
     "            await workflow.wait_condition(lambda: self._answered(hears),\n"),
    ("a job already waiting never begins to ask: one marker, answered for ever", WORKFLOW,
     "                f\"{_THE_ENDING_IS_WATCHED}-{self._ending_looks}\")\n",
     "                f\"{_THE_ENDING_IS_WATCHED}-1\")\n"),
    ("a merge a waiting job sees is a delivery, with its deploy still to run", WORKFLOW,
     "            like_any = workflow.patched(_A_MERGE_MADE_OUTSIDE_LANDS_LIKE_ANY)\n",
     "            like_any = False\n"),
    ("the card is not told who merged it", WORKFLOW,
     "            note = f\"{self._merged_note}\\n\\n{note}\"\n", "            pass\n"),
    ("a wait on an unread forge says nothing of it", WORKFLOW,
     "        if not wait or not self._unverified:\n", "        if True:\n"),
    ("a forge that raised is an open pull request", ACTIVITIES,
     "    return PrSeen(status=\"unreadable\", why=why)\n",
     "    return PrSeen(status=\"open\", why=why)\n"),
    ("a word no forge should say is taken for an answer", ACTIVITIES,
     "            if said in (\"merged\", \"closed\", \"open\"):\n", "            if said:\n"),
    ("the question answers at once, so a minute's question is a minute's history", ACTIVITIES,
     "    if ended or (seen.status != inp.known and not inp.only_the_end):\n", "    if True:\n",
     # asked straight of the question: inside a job this never ends, and a hang proves nothing
     TEST + "::test_the_question_is_asked_again_until_the_answer_changes"),
    ("a hold that names its pull request forgets what follows its merge",
     "beeverforge/orchestrator/machine.py",
     "            extra.setdefault(\"post_merge_deploy\",\n"
     "                             getattr(self.manifest, \"post_merge_deploy\", None))\n", "",
     "tests/test_a_hold_at_the_merge_names_its_pull_request.py"),
    ("the card asks for an approval as if it were the merge", "beeverforge/techlead/voice.py",
     "A person completes it. An \"\n                           \"approval alone leaves it open;",
     "A person \"\n                           \"reviews it;"),
]
