"""A service that did not answer is tried again by the job, and the Tech Lead sends one pass first.

THE FIRST ROWS ARE THE SERVICE: not tried, tried for ever, never passed on, a paid run repeated as
if it were free, the card told at every try, the builder run again for one unread check. THEN WHAT
A RETRY MUST NOT DO: order a merge on a hand's `resume`, or speak over the box. THEN THE TECH LEAD:
no pass, a second one, one nobody budgeted, one after a person answered, and the three things that
are a person's (a decision, a review that did not say, a protected path) sent back all the same.
LAST, THE REPLAY: each of the two taken by a job whose history did not.
"""

TEST = "tests/test_a_service_that_did_not_answer_is_tried_again_by_the_factory.py"
LEAD = "tests/test_the_tech_lead_sends_one_pass_before_a_person_is_asked.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
CLASSIFY = "beeverforge/techlead/classify.py"
MACHINE = "beeverforge/orchestrator/machine.py"
SETTLES = "beeverforge/review/settles.py"
REVIEWER = "beeverforge/adapters/reviewer/base.py"

MUTATIONS = [
    ("a service that did not answer is a person's again", WORKFLOW,
     "                if trying is not None:\n                    act, _, by_a_person",
     "                if False:\n                    act, _, by_a_person"),
    ("a sentence of our own forge is not known for an outage", CLASSIFY,
     "    if services and _NO_ANSWER_RE.search(text):\n", "    if False:\n"),
    ("it is tried for ever", CLASSIFY,
     "    if left <= 0:\n        return None\n", "    if left <= 0:\n        left = 1800\n"),
    ("the first tries are no sooner than the later ones", CLASSIFY,
     "TRY_AGAIN_SECONDS: tuple[int, ...] = (2 * 60, 5 * 60, 10 * 60, 20 * 60)",
     "TRY_AGAIN_SECONDS: tuple[int, ...] = (30 * 60,)"),
    ("a stop whose tries are spent is tried again", CLASSIFY,
     "    if spent > 0 or _EXHAUSTED_LEGACY", "    if _EXHAUSTED_LEGACY"),
    ("a run that paid for an agent is repeated as if it were free", WORKFLOW,
     "ran <= _A_RUN_THAT_COST_NOTHING\n", "True\n"),
    ("the card is told at every try", WORKFLOW,
     'if trying is not None and not trying[1]["tries"]:', "if trying is not None:"),
    ("the card is never told", WORKFLOW,
     'if trying is not None and not trying[1]["tries"]:', "if False:"),
    ("a run that is paid for again is run again in silence", WORKFLOW,
     "                        if soon and not tried:\n", "                        if False:\n"),
    ("whose it is after the tries is not published", WORKFLOW,
     "acting=self._it_passed_to_the_operators() if self._given_up else None)", "acting=None)"),
    ("the tries of an operator's `resume` are the spent ones", WORKFLOW,
     "                self._tries, self._given_up = None, False\n",
     "                self._given_up = False\n"),
    ("a check nobody could read runs the builder again", WORKFLOW,
     "                        resume_into_merge, self._refused_merge = self._refused_merge, None\n"
     "                        if self._ordered is not None and",
     "                        if self._ordered is not None and"),
    ("a merge its person ordered is asked of them again", WORKFLOW,
     "                            self._held_pass = self._ordered\n",
     "                            pass\n"),
    ("a hand on `resume` orders another's merge", WORKFLOW,
     "if self._ordered is not None and not by_a_person:", "if self._ordered is not None:"),
    ("a usage limit keeps its old pace", WORKFLOW,
     "                trying = self._the_next_try(result.retry_at) if soon else None\n",
     "                trying = None\n"),
    ("the hour a limit names is not waited for", WORKFLOW,
     "        named = _the_hour(expires, now)\n", "        named = None\n"),
    ("the box calls a person about what the job tries again", MACHINE,
     "        elif self._the_job_tries_again(reason, state,", "        elif False and (reason, state,"),
    ("a box nothing tries again for calls nobody", MACHINE,
     '(getattr(self, "_tried_again", None) is not None and state == JobState.ON_HOLD',
     "(state == JobState.ON_HOLD"),
    ("the box says a usage limit at every try", MACHINE,
     "        again = state == JobState.PAUSED and bool(", "        again = False and bool("),
    ("a job that recorded the old wait takes the new one", WORKFLOW,
     '        return workflow.patched(f"{_A_SERVICE_IS_TRIED_AGAIN}-{self._service_stops}")',
     "        return True"),
    ("a person is asked before the Tech Lead acts", WORKFLOW,
     "        wanted = settles.by_a_pass(self._as_it_was_last_read(result))\n",
     "        wanted = None\n", LEAD),
    ("the Tech Lead sends a second pass", WORKFLOW,
     "        if (self._lead_passes or self._a_person_answered or",
     "        if (self._a_person_answered or", LEAD),
    ("the Tech Lead acts over a person who answered", WORKFLOW,
     "        if (self._lead_passes or self._a_person_answered or",
     "        if (self._lead_passes or", LEAD),
    ("the Tech Lead's pass is bounded by nothing", WORKFLOW,
     "                or self._adjust_passes >= params.adjust_passes\n"
     '                or (self._verdict or {}).get("stale")):',
     '                or (self._verdict or {}).get("stale")):', LEAD),
    ("nobody is named while the Tech Lead's pass runs", WORKFLOW,
     "        self._lead, reads = acting, self._head_reads\n",
     "        self._lead, reads = None, self._head_reads\n", LEAD),
    ("what the pass left unmet is not said to have been tried", WORKFLOW,
     '            self._lead = {**acting, "who": "person", "doing": "tried", "tries": 1}\n',
     "            pass\n", LEAD),
    ("a criterion that needs a decision is sent back", SETTLES,
     '    if any(c.settled_by != "pass" for c in failed):\n        return None\n', "", LEAD),
    ("a review that did not say is taken for one that said a pass", SETTLES,
     '    if any(c.settled_by != "pass" for c in failed):',
     '    if any(c.settled_by == "decision" for c in failed):', LEAD),
    ("a change that touched a protected path is sent back", SETTLES,
     "    if result.protected_hits or result.floor_unreadable", "    if result.floor_unreadable",
     LEAD),
    ("the reviewer is not asked who can settle it", REVIEWER,
     "`settled_by`", "`x`", LEAD),
    ("a job at its gate that recorded no pass takes one on replay", WORKFLOW,
     '        if not workflow.patched(f"{_ONE_PASS_BEFORE_A_PERSON}-{self._lead_looks}"):',
     "        if False:", LEAD),
]
