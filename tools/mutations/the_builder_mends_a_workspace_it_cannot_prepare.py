"""The builder mends a workspace it cannot prepare, once — proven by breaking it.

THE CLAIMS, each held by `tests/test_the_builder_mends_a_workspace_it_cannot_prepare.py`:

  1. **The repository's own failure is the builder's**, for one pass, and the setup is run again.
  2. **A credential, the network and the box are never its**, and spend no pass.
  3. **What it could not mend stops, once, at the operators**, and addresses nobody else.
  4. **The pass is a pass like any other**: charged, committed, listed, and no delivery by itself.
  5. **Nothing it may not see or hide**: no credential, no test removed before the baseline.
"""

TEST = "tests/test_the_builder_mends_a_workspace_it_cannot_prepare.py"

MACHINE = "beeverforge/orchestrator/machine.py"
WHOSE = "beeverforge/orchestrator/setup_failure.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"

MUTATIONS = [
    # ── 1. one pass, then the setup again ──────────────────────────────────────────────────────
    ("no pass is ever given", MACHINE,
     "        if cause != REPOSITORY or self._over_effort() or not failed.agent_may_follow:\n",
     "        if True:\n"),
    ("a job that spent its effort is given one", MACHINE,
     "        if cause != REPOSITORY or self._over_effort() or not failed.agent_may_follow:\n",
     "        if cause != REPOSITORY:\n"),
    ("a job goes on without the setup run again", MACHINE,
     "            self._run_setup(ticket, ws, at_base=at_base and _rc == 0 and not any(\n"
     "                is_a_test_path(p) for p in touched.splitlines()))\n",
     "            pass\n"),
    ("a pass that did not finish is taken as done", MACHINE,
     "        if not rep.ok:\n            return self._unprepared(ticket, branch, said,"
     " cause=cause)\n"
     "        self._commit(ws, ticket)\n", "        self._commit(ws, ticket)\n"),
    ("a pause of the pass is a failure", MACHINE,
     "        if rep.pause_reason:\n            # ITS SESSION",
     "        if False:\n            # ITS SESSION"),
    ("the card's own pass continues the mend's session", MACHINE,
     "                resume_handle=None,\n"
     "                kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS) if on_pull_request else None)\n"
     "        said = f\"{failed}",
     "                resume_handle=rep.resume_handle,\n"
     "                kept=(None, _THE_PULL_REQUEST_IS_AS_IT_WAS) if on_pull_request else None)\n"
     "        said = f\"{failed}"),
    ("the repair of a pull request stops at its own broken setup", MACHINE,
     "                stopped = self._the_builder_mends_the_workspace(\n"
     "                    ticket, ws, branch, exc, on_pull_request=True)\n",
     "                stopped = self._unprepared(ticket, branch, str(exc), cause=REPOSITORY)\n"),

    # ── 2. whose it is ─────────────────────────────────────────────────────────────────────────
    ("a refused credential is the builder's", WHOSE,
     "    if _A_CREDENTIAL.search(out):\n        return CREDENTIAL\n", ""),
    ("a network that does not answer is the builder's", WHOSE,
     "    if _THE_NETWORK.search(out):\n        return NETWORK\n", ""),
    ("a killed process is the builder's", WHOSE,
     " or code in _KILLED or ", " or "),
    ("a timeout is the builder's", WHOSE,
     "    if timed_out(code, out) or ", "    if "),
    ("a tool the box lacks is the builder's", WHOSE,
     "    if unrun and not _a_file_of_the_repository(command, unrun):\n        return BOX\n",
     ""),
    ("the repository's own script is the box's", WHOSE,
     "    if unrun and not _a_file_of_the_repository(command, unrun):\n",
     "    if unrun:\n"),

    # ── 3. the operators, once ─────────────────────────────────────────────────────────────────
    ("the park is whoever's the card is", MACHINE,
     "            ticket, None, why, JobState.FAILED, branch=branch, operators_only=True,\n",
     "            ticket, None, why, JobState.FAILED, branch=branch,\n"),
    ("the card does not say that nobody who asked is asked", MACHINE,
     "            said += \"\\n\\n\" + self._say(\"job.hold.operators-only\")\n",
     "            pass\n"),
    ("the notice names the creator all the same", WORKFLOW,
     "    return f\" @{author}\" if author and not parked.operators_only else \"\"\n",
     "    return f\" @{author}\" if author else \"\"\n"),
    ("the park does not say whose the failure is", MACHINE,
     "            **({\"hold_cause\": PROJECT} if cause == REPOSITORY else {}))\n",
     "            )\n"),
    ("the failure after the pass does not say there was one", MACHINE,
     "ticket, branch, f\"{still}\\n\\nThe builder had one pass to repair it, and it still \"\n"
     "                                f\"fails: {_pass_words(rep)}\", cause=cause)",
     "ticket, branch, f\"{still}\", cause=cause)"),

    # ── 4. a pass like any other ───────────────────────────────────────────────────────────────
    ("the pass is free", MACHINE,
     "        self._mend_cost = rep.cost_usd or 0.0\n", ""),
    ("the pass is not counted", MACHINE,
     "        self._count(rep, \"setup_repair\")\n", ""),
    ("the pull request does not list it", MACHINE,
     "        self._mended = [PassAccount(kind=\"setup repair\", words=_pass_words(rep),"
     " head=head)]\n",
     ""),
    ("a mended lockfile is what the card delivers", MACHINE,
     "        self._started_from = head\n", ""),

    # ── 5. nothing it may not see or hide ──────────────────────────────────────────────────────
    ("the builder is shown what the setup printed, whole", MACHINE,
     "    said = _without_credentials(\"\\n\".join((failed.output or \"\").splitlines()[-80:]))\n",
     "    said = \"\\n\".join((failed.output or \"\").splitlines()[-80:])\n"),
    ("the card is shown it too", MACHINE,
     "        why = _without_credentials(why)   # a preparation",
     "        why = str(why)   # a preparation"),
    ("the baseline is taken after a pass that removed a test", MACHINE,
     "at_base=at_base and _rc == 0 and not any(\n"
     "                is_a_test_path(p) for p in touched.splitlines()))\n",
     "at_base=at_base)\n"),
    ("no baseline is taken after any pass", MACHINE,
     "at_base=at_base and _rc == 0 and not any(\n"
     "                is_a_test_path(p) for p in touched.splitlines()))\n",
     "at_base=False)\n"),
]
