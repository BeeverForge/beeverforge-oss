"""#449, proven by breaking it — every hold behind a repair pass keeps what the agent wrote: pushed
to the job's branch, with the handle its Resume continues from.

ROWS 1-3 ARE THE HOLDS, one for each call, and 4-5 the session each Resume continues. ROWS 6-7 ARE
THE OPEN PULL REQUEST, which a pass that did not finish never rewrites. Rows 8-9 keep what the
gate printed from deciding what kind of stop it is, and 10-12 are the three other passes made over
an open pull request whose credential may be refused.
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

    ("a suppression repair's hold drops the session, so its Resume starts cold", MACHINE,
     "                    total_cost, rep.resume_handle)\n                total_cost += spent\n",
     "                    total_cost, None)\n                total_cost += spent\n"),

    ("a review repair's hold drops it", MACHINE,
     "                        total_cost, rep.resume_handle)\n"
     "                    total_cost += spent\n",
     "                        total_cost, None)\n                    total_cost += spent\n"),

    ("a refused credential pushes an unfinished pass over an open pull request", MACHINE,
     "                                            kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS)))\n",
     "                                            kept=None))\n"),

    ("the card does not say that a pass that stopped pushed nothing", MACHINE,
     "                                   f\"\\n\\n{_THE_PULL_REQUEST_IS_AS_IT_WAS}\",\n",
     "                                   \"\",\n"),

    ("the cost hold does not say which gate is still red", MACHINE,
     "                        x for x in (self._cost_reason(total_cost), said, where) if x),\n",
     "                        x for x in (self._cost_reason(total_cost), where) if x),\n"),

    ("the cost hold declares no cause", MACHINE,
     "                    hold_cause=REQUIREMENT,\n                )\n\n"
     "            result = RunResult(",
     "                )\n\n            result = RunResult("),

    ("a credential refused in an adjust's gate repair leaves the card without a word", MACHINE,
     "                    ticket, fix.pause_reason, fix.retry_at, branch=branch,\n"
     "                    kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS)), fixes, ()\n",
     "                    ticket, fix.pause_reason, fix.retry_at, branch=branch), fixes, ()\n"),

    ("a credential refused over a conflict pushes to the open pull request", MACHINE,
     "                merge_conflict.put_back(self.sandbox, ws, tip)\n"
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle,\n"
     "                                    kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS))\n",
     "                merge_conflict.put_back(self.sandbox, ws, tip)\n"
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle)\n"),

    ("a credential refused over a red rebase pushes to the open pull request", MACHINE,
     "                # a refused credential pushes nothing over an open pull request (#449)\n"
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle,\n"
     "                                    kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS))\n",
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle)\n"),
]
