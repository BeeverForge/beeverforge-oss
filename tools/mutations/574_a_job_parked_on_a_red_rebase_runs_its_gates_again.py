"""#574, proven by breaking it — a job parked because its gates failed after a rebase is resumed by
running them again, and merges nothing on red ones.

ROWS 1-3 ARE THE HOLD, which must carry the change and its red gates and nothing else's. ROWS 4-8
ARE THE RESUME: it goes on from the rebase, never merges what no review read, quotes no secret, and
starts over when the pull request was closed. ROWS 9-10 ARE ITS PARK'S CAUSE, which is never what
the gate printed, and a gate that could not run, which failed nothing. ROWS 11-14 ARE THE ACTIONS
AND THE PANEL, which say the same of a job that waits at a gate.
"""

TEST = "tests/test_a_job_parked_on_a_red_rebase_runs_its_gates_again.py"

AGREE = "tests/test_the_actions_agree_on_what_a_job_waits_for.py"

MACHINE = "beeverforge/orchestrator/machine.py"
CATALOG = "beeverforge/actions/catalog.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
VIEW = "beeverforge/runtime/temporal/view.py"

MUTATIONS = [
    ("the hold forgets the change, so its Resume waits for a person's merge with no gate run",
     MACHINE,
     "            held.validations, held.finished = result.validations, left\n",
     "            held.validations = result.validations\n"),
    ("the hold does not carry the gates that were red", MACHINE,
     "            held.validations, held.finished = result.validations, left\n",
     "            held.finished = left\n"),
    ("a merge the forge refused is resumed as red gates", MACHINE,
     "        if not _all_passed(result.validations):\n"
     "            held.validations, held.finished",
     "        if True:\n            held.validations, held.finished"),
    ("THE DEFECT ITSELF: an open pull request is handed back before its gates run", MACHINE,
     "        if delivered is not None and (landing is None or delivered.state is not "
     "JobState.PR_OPEN):\n",
     "        if delivered is not None:\n"),
    ("a change somebody pushed since is merged on the review of the old one", MACHINE,
     "        if self._still_as_reviewed(ticket, ws, left):\n            self._emit(ticket, "
     "\"note\", f\"▶ {pr} stopped",
     "        if True:\n            self._emit(ticket, \"note\", f\"▶ {pr} stopped"),
    ("what somebody pushed goes to the merge with its gates red", MACHINE,
     "        if _all_passed(delivered.validations):\n",
     "        if True:\n"),
    ("the park quotes a secret the gate printed", MACHINE,
     "        said = _failing_gates_said(delivered.validations, self._in_the_gates_reach())\n",
     "        said = _failing_gates_said(delivered.validations)\n"),
    ("a pull request closed since is taken for one left to land", MACHINE,
     "            landing = finished = self._left_to_open = None\n",
     "            landing = None\n"),
    ("what the gate printed decides what the park is", MACHINE,
     "            hold_cause=PROJECT if absent else CODE,\n"
     "            branch=branch, pr_url=pr), delivered, left)\n",
     "            branch=branch, pr_url=pr), delivered, left)\n"),
    ("a gate that could not run there is called the change's fault", MACHINE,
     "            hold_cause=PROJECT if absent else CODE,\n",
     "            hold_cause=CODE,\n"),
    ("a gate that could not run is a park that names no gate", MACHINE,
     "        absent = _never_ran_reason(delivered.validations)\n",
     "        absent = \"\"\n"),
    ("a job that waits for a merge is said to be not parked waiting for anybody", CATALOG,
     "        if at_a_gate:\n",
     "        if False:\n", AGREE),
    ("the refusal of a resume names no way to move the job", CATALOG,
     "                                     f\"Answer it with `{how}`.\")\n",
     "                                     \"\")\n", AGREE),
    ("the panel calls a pull request only a merge moves something else", VIEW,
     "                state = \"merging\" if mw.get(\"auto\") else \"awaiting_your_merge\"\n",
     "                state = \"merging\"\n", AGREE),
    ("the panel drops the state of a job parked on red gates", VIEW,
     "                return (act.get(\"state\") or \"on_hold\"), act, True\n",
     "                return \"running\", act, True\n", AGREE),
    ("the first red-rebase park names no gate or last lines", MACHINE,
     "        shown = \"\" if not red else _failing_gates_said(\n"
     "            validations, self._in_the_gates_reach())\n",
     "        shown = \"\"\n"),
    ("a resume spends the repair bound again and forgets what the repair cost", MACHINE,
     "                reviewed = self._head(ws)\n"
     "                held = self._auto_merge(ticket, ws, pr, base, branch, result, owner)\n"
     "                if held is not None:  # couldn't merge cleanly → held for a human\n"
     "                    return self._with_its_red_gates(\n"
     "                        held, result,\n"
     "                        self._as_finished(ticket, ws, result, body, head=reviewed))\n",
     "                left = self._as_finished(ticket, ws, result, body)\n"
     "                held = self._auto_merge(ticket, ws, pr, base, branch, result, owner)\n"
     "                if held is not None:  # couldn't merge cleanly → held for a human\n"
     "                    return self._with_its_red_gates(held, result, left)\n"),
    ("a later resume forgets the repair the previous resume paid for", MACHINE,
     "            if held is None:\n"
     "                return self._charged(result)\n"
     "            return self._with_its_red_gates(\n"
     "                held, result,\n"
     "                self._as_finished(ticket, ws, result, left.body, head=left.head))\n",
     "            return self._charged(result) if held is None else self._with_its_red_gates(\n"
     "                held, result, left)\n"),
    ("a conflict hold keeps the red gates from before it, so its Resume is taken for them", MACHINE,
     "        if status == \"conflict\":\n"
     "            # NO GATE RAN ON THIS BASE YET: the red gates a carried result holds from an earlier\n"
     "            # rebase are not this stop's, and `_with_its_red_gates` would make it a red-gate park\n"
     "            result.validations = []\n",
     "        if status == \"conflict\":\n"
     "            # NO GATE RAN ON THIS BASE YET: the red gates a carried result holds from an earlier\n"
     "            # rebase are not this stop's, and `_with_its_red_gates` would make it a red-gate park\n"),
    ("the ticket's total is not kept on the finished change for the pull request's Cost line",
     MACHINE,
     "            spent_usd=_the_ticket_cost(self),\n",
     "            spent_usd=None,\n"),
    ("a merge policy switched to a person's while parked is not asked again on resume", MACHINE,
     "        if recheck_policy and not should_auto_merge(\n"
     "                self.manifest, result, profile=getattr(self, \"_profile\", None)):\n",
     "        if False:\n"),
    ("the cost ceiling on a resume forgets what the earlier attempt spent", MACHINE,
     "        cost = _the_ticket_cost(self) or 0.0\n",
     "        cost = self._reported_cost() or 0.0\n"),
    ("a park written before the finished change was recorded goes back to the merge wait", MACHINE,
     "        old_landing = (old_red_rebase_park and delivered is not None and landing is None\n"
     "                       and delivered.state is JobState.PR_OPEN)\n",
     "        old_landing = (False and delivered is not None and landing is None\n"
     "                       and delivered.state is JobState.PR_OPEN)\n"),
    ("a park written before its reviewed head was recorded calls the branch's head reviewed, "
     "so its merge is not a person's", MACHINE,
     "            \"head\": \"\", \"card\": endings.digest(ticket), \"body\": body,\n",
     "            \"head\": self._head(ws), \"card\": endings.digest(ticket), \"body\": body,\n"),
    ("a job parked before the finished change was recorded is resumed without its gates marked",
     WORKFLOW,
     "    if (parked.state is JobState.ON_HOLD and parked.finished is None and parked.pr_url\n"
     "            and \"validations then failed\" in (parked.note or \"\")):\n"
     "        return OLD_RED_REBASE_PARK\n",
     "    if False:\n"
     "        return OLD_RED_REBASE_PARK\n"),
]
