"""#449, proven by breaking it — every hold behind a repair pass keeps what the agent wrote: pushed
to the job's branch, with the handle its Resume continues from.

ROWS 1-4 ARE THE HOLDS, one for each call, and 5-6 the session each Resume continues. ROWS 7-11 ARE
THE OPEN PULL REQUEST, where a push is also a danger: unread work under an armed merge, or over a
head a person's reviewer read. The last two keep what the gate printed from deciding what kind of
stop it is.
"""

TEST = "tests/test_a_hold_after_a_repair_keeps_the_work.py"

MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("the cost ceiling after the gate repairs pushes nothing", MACHINE,
     "                handle, where = self._kept_for_a_hold(\n"
     "                    ticket, ws, branch, rep.resume_handle if attempts\n"
     "                    else agent_result.resume_handle)\n",
     "                handle, where = None, \"\"\n"),

    ("a later repair that left a gate red pushes nothing", MACHINE,
     "        result.resume_handle, where = self._kept_for_a_hold(ticket, ws, branch, session)\n",
     "        result.resume_handle, where = None, \"\"\n"),

    ("a refused credential pushes nothing", MACHINE,
     "                kept = self._kept_for_a_hold(ticket, ws, branch, resume_handle, "
     "by_hand=\"\")\n",
     "                kept = None\n"),

    ("a CI repair that stopped pushes nothing", MACHINE,
     "            if rep.pause_reason != \"rate_limit\" and (rep.pause_reason or not rep.ok):\n"
     "                kept =",
     "            if False:\n                kept ="),

    ("a suppression repair's hold drops the session, so its Resume starts cold", MACHINE,
     "                    total_cost, rep.resume_handle)\n                total_cost += spent\n",
     "                    total_cost, None)\n                total_cost += spent\n"),

    ("a review repair's hold drops it", MACHINE,
     "                        total_cost, rep.resume_handle)\n"
     "                    total_cost += spent\n",
     "                        total_cost, None)\n                    total_cost += spent\n"),

    ("an unfinished pass is pushed under an armed merge", MACHINE,
     "        if pr_url:\n            try:\n                self.forge.disable_auto_merge(pr=pr_url)\n",
     "        if pr_url:\n            try:\n                pass\n"),

    ("a merge that could not be withdrawn is pushed under all the same", MACHINE,
     "                return None, (\"Nothing was pushed: the pull request's automatic merge",
     "                _ = None, (\"Nothing was pushed: the pull request's automatic merge"),

    ("a pass that wrote nothing disarms the merge and says the work is on the branch", MACHINE,
     "            wrote = not head_before or self._head(ws) != head_before\n",
     "            wrote = True\n"),

    ("a person's pass is pushed with no gate run on it", MACHINE,
     "        if human:\n            return None, \"\"\n",
     "        if False:\n            return None, \"\"\n"),

    ("work that never reached the forge is said to have changed the pull request", MACHINE,
     "                if kept is not None and not kept[0] and not human:\n",
     "                if False:\n"),

    ("the cost hold does not say which gate is still red", MACHINE,
     "                        x for x in (self._cost_reason(total_cost), said, where) if x),\n",
     "                        x for x in (self._cost_reason(total_cost), where) if x),\n"),

    ("the cost hold declares no cause", MACHINE,
     "                    hold_cause=REQUIREMENT,\n                )\n\n            result = RunResult(",
     "                )\n\n            result = RunResult("),
]
