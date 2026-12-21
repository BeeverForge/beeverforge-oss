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
     "                    total_cost, handle=rep.resume_handle, account=account)\n"
     "                total_cost += spent\n",
     "                    total_cost, handle=None, account=account)\n"
     "                total_cost += spent\n"),

    ("a review repair's hold drops it", MACHINE,
     "                        total_cost, handle=rep.resume_handle, account=account)\n"
     "                    total_cost += spent\n",
     "                        total_cost, handle=None, account=account)\n"
     "                    total_cost += spent\n"),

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

    # RE-PINNED 2026-12-20: `main`'s merge paths pause through `_paused_as_it_was_read`, which
    # keeps `tip`, says nothing was pushed, and hands over no handle
    ("a credential refused over a conflict pushes to the open pull request", MACHINE,
     "                return self._paused_as_it_was_read(ticket, rep, ws, pr, branch, tip)\n",
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle)\n"),

    ("a credential refused over a red rebase pushes to the open pull request", MACHINE,
     "                return self._paused_as_it_was_read(ticket, rep, ws, pr, branch, "
     "ws.lease or \"\")\n",
     "                return self._paused(ticket, rep.pause_reason, rep.retry_at, branch=branch, "
     "ws=ws,\n"
     "                                    resume_handle=rep.resume_handle)\n"),

    ("a usage limit in a pass on an open pull request pushes it", MACHINE,
     "            if kept is None:\n"
     "                handle = self._preserve_partial(ticket, ws, branch, resume_handle) \\\n",
     "            if True:\n"
     "                handle = self._preserve_partial(ticket, ws, branch, resume_handle) \\\n"),

    ("a usage limit in the mend of an open pull request pushes it", MACHINE,
     "                kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS) if on_pull_request else None)\n",
     "                kept=None)\n",
     "tests/test_the_builder_mends_a_workspace_it_cannot_prepare.py"),

    ("a usage limit in the review after a merge pass pushes the branch again", MACHINE,
     "                kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS) if pr else None)\n",
     "                kept=None)\n",
     "tests/test_what_a_pass_writes_at_the_merge_is_read_before_it_merges.py"),

    ("a new keep call in machine.py has no mutation row of its own", MACHINE,
     "    def _park_on_a_red_gate(",
     "    def _another_keep(self) -> None:\n"
     "        self._kept_for_a_hold(None, None, \"\", None)\n\n"
     "    def _park_on_a_red_gate("),
]
