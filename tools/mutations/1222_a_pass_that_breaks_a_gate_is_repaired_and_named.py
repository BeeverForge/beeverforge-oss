"""#1222 and #1250, proven by breaking them — a repair pass that breaks a gate gets one pass from
what the gate printed, and the park names the gate and the tests.

THE PASS COMES FIRST: there is one, only one, from the gate's own output, counted where the
build's are, and none where the build's loop would make none, including a workflow-only failure
that is handed over. THEN THE PARK: its names, its cause, the bound, and the two ways a credential
could reach the journal. THEN THE OTHER PARKS THE REVIEW ASKED ABOUT: the causes after the first
gates and the rebase, the gate the cost ceiling's park names, and the number of tests the journal
keeps.
"""

TEST = "tests/test_a_pass_that_breaks_a_gate_is_repaired_and_its_park_names_the_tests.py"

CONFLICT = "tests/test_a_conflict_gets_a_builder_pass_before_anybody_is_called.py"

MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the job parks with no pass made", MACHINE,
     "                tried, cause = self._why_no_gate_repair(result, cost)\n",
     "                tried, cause = \"No repair pass was made: the gate failed.\", CODE\n"),

    ("the pass is made again and again until the budget is gone", MACHINE,
     "            made = True\n            result.repair_attempts += 1\n",
     "            result.repair_attempts += 1\n"),

    ("the pass is not counted in the build's budget", MACHINE,
     "            made = True\n            result.repair_attempts += 1\n"
     "            attempt = result.repair_attempts\n",
     "            made = True\n            attempt = result.repair_attempts + 1\n"),

    ("a job whose repair attempts are spent gets a pass all the same", MACHINE,
     "        if result.repair_attempts >= self.manifest.repair_max_attempts:\n"
     "            why, cause = (\n"
     "                f\"the job's",
     "        if False:\n"
     "            why, cause = (\n"
     "                f\"the job's"),

    ("a job past its cost ceiling gets a pass all the same", MACHINE,
     "        elif self._over_cost_ceiling(cost):\n"
     "            why, cause = self._cost_reason(cost), REQUIREMENT\n",
     "        elif False:\n"
     "            why, cause = self._cost_reason(cost), REQUIREMENT\n"),

    ("the ceiling is asked without what the breaking pass cost", MACHINE,
     "            why, cause = self._cost_reason(cost), REQUIREMENT\n"
     "        elif self._over_effort():",
     "            why, cause = \"it is spent\", REQUIREMENT\n"
     "        elif self._over_effort():"),

    ("the mended change goes on unseen on the pull request's account", MACHINE,
     "                kind=f\"gate repair {attempt}\", words=_pass_words(mend), "
     "head=self._head(ws)))\n",
     "                kind=f\"CI repair {attempt}\", words=_pass_words(mend), "
     "head=self._head(ws)))\n"),

    ("the park's first line names no gate", MACHINE,
     "            reason = (f\"{broke} broke a gate: {gates}{more}\\n\\n{tried}\\n\\n\"\n",
     "            reason = (f\"{broke} broke a gate\\n\\n{tried}\\n\\n\"\n"),

    ("the park does not say whether a pass was made", MACHINE,
     "            reason = (f\"{broke} broke a gate: {gates}{more}\\n\\n{tried}\\n\\n\"\n",
     "            reason = (f\"{broke} broke a gate: {gates}{more}\\n\\n\"\n"),

    ("the park declares no cause, so what the project printed steers the verdict", MACHINE,
     "                      + _failing_gates_said(result.validations, "
     "self._in_the_gates_reach()))\n        result.hold_cause = cause\n",
     "                      + _failing_gates_said(result.validations, "
     "self._in_the_gates_reach()))\n"),

    ("past the first tests the rest are dropped without a count", MACHINE,
     "            shown.append(f\"…and {count - len(shown)} more\")\n",
     "            pass\n"),

    ("an adjust pass's hold names no test", MACHINE,
     "            + \"\".join(f\"\\n\\n{said}\" for said in [\n",
     "            + \"\".join(\"\" for said in [\n"),

    ("the event of a red gate keeps the exit code and nothing else", MACHINE,
     "                command=cmd, exit_code=rc, **kept,\n",
     "                command=cmd, exit_code=rc,\n"),

    ("the event's tail has no bound", MACHINE,
     "said.splitlines()[-40:])[-GATE_EVENT_TAIL_CHARS:],\n",
     "said.splitlines()[-40:]),\n"),

    ("the event's tail is the start of what was printed and not its end", MACHINE,
     "said.splitlines()[-40:])[-GATE_EVENT_TAIL_CHARS:],\n",
     "said.splitlines()[-40:])[:GATE_EVENT_TAIL_CHARS],\n"),

    ("a credential the gate printed reaches the journal", MACHINE,
     "                said = _withheld(out, reach())   # whole, before any cut splits a "
     "credential\n",
     "                said = out\n"),

    ("a value only the box knows to be a credential reaches the journal", MACHINE,
     "                                              reach=self._in_the_gates_reach)\n",
     "                                              )\n"),

    ("an adjust pass's hold declares no cause, so what the project printed steers it", MACHINE,
     "            JobState.ON_HOLD, hold_cause=PROJECT if absent else REQUIREMENT "
     "if costly else CODE,\n",
     "            JobState.ON_HOLD,\n"),

    ("an adjust pass held for a missing tool is called the change's fault", MACHINE,
     "hold_cause=PROJECT if absent else REQUIREMENT", "hold_cause=CODE if absent else REQUIREMENT"),

    ("an adjust pass held for its price is called the change's fault", MACHINE,
     "else REQUIREMENT if costly else CODE,\n", "else CODE if costly else CODE,\n"),

    ("the park at the cost ceiling says the price and not the gate", MACHINE,
     "                    ticket, owner, \"\\n\\n\".join(\n"
     "                        x for x in (self._cost_reason(total_cost), said, where) if x),\n",
     "                    ticket, owner, self._cost_reason(total_cost),\n"),

    ("the park at the cost ceiling declares no cause", MACHINE,
     "                    spent_turns=self._turns, validations=validations, "
     "repair_attempts=attempts,\n"
     "                    hold_cause=REQUIREMENT,\n"
     "                )\n",
     "                    spent_turns=self._turns, validations=validations, "
     "repair_attempts=attempts,\n"
     "                )\n"),

    ("the event keeps every failing test's name", MACHINE,
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS], \"failing_count\": count}",
     "{\"failing_tests\": tests, \"failing_count\": count}"),

    ("a pytest collection ERROR line is not read as a failing test", MACHINE,
     '_FAILED_TEST = re.compile(r"^(?:FAILED|ERROR) (\\w[\\w./-]*\\.py)(?:::(\\S*))?", re.M)',
     '_FAILED_TEST = re.compile(r"^FAILED (\\w[\\w./-]*\\.py)(?:::(\\S*))?", re.M)'),

    ("a collection error is counted twice from its header and its summary", MACHINE,
     "    counted = [ln for ln in output.splitlines() if _COUNTED.search(ln)]\n"
     "    return sum(int(n) for n in _COUNTED.findall(counted[-1])) if counted else 0\n",
     "    return sum(int(n) for n in _COUNTED.findall(output))\n"),

    ("the event's count is of the names it kept", MACHINE,
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS], \"failing_count\": count}",
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS],\n"
     "                            \"failing_count\": len(tests[:GATE_EVENT_TESTS])}"),

    ("a workflow-only failure after a later repair is parked and not handed over", MACHINE,
     "            if needs_workflow:\n"
     "                return spent, self._hand_over_the_workflow_change(\n",
     "            if False:\n"
     "                return spent, self._hand_over_the_workflow_change(\n"),

    ("a handover after a later repair forgets the later pass it follows", MACHINE,
     "                    account=account, after=broke, gate_repairs=1 if made else 0)\n",
     "                    account=account, gate_repairs=1 if made else 0)\n"),

    ("a handover after a gate repair says no gate repair was spent", MACHINE,
     "                    account=account, after=broke, gate_repairs=1 if made else 0)\n",
     "                    account=account, after=broke)\n"),

    ("a conflict-resolved gate that could not run is called the change's fault", MACHINE,
     "                        declared=PROJECT if absent else None)\n",
     "                        declared=None)\n", CONFLICT),

    ("a stop at the cost ceiling after a later repair is called the change's fault", MACHINE,
     "            why, cause = self._cost_reason(cost), REQUIREMENT\n",
     "            why, cause = self._cost_reason(cost), CODE\n"),

    ("a stop at the effort budget after a later repair is called the change's fault", MACHINE,
     "            why, cause = self._effort_reason(), REQUIREMENT\n",
     "            why, cause = self._effort_reason(), CODE\n"),

    ("a gate that could not run after a later repair is called the change's fault", MACHINE,
     "        if _never_ran(result.validations):\n"
     "            return _never_ran_reason(result.validations), PROJECT\n",
     "        if _never_ran(result.validations):\n"
     "            return _never_ran_reason(result.validations), CODE\n"),

    ("a stop because the repair attempts are used is called the budget's, not the change's",
     MACHINE,
     "                f\"the job's {self.manifest.repair_max_attempts} repair attempt(s) are "
     "used\", CODE)\n",
     "                f\"the job's {self.manifest.repair_max_attempts} repair attempt(s) are "
     "used\",\n"
     "                REQUIREMENT)\n"),

    ("a gate that could not run on the first gates is called the change's fault", MACHINE,
     "                    result.hold_cause = PROJECT\n",
     "                    result.hold_cause = CODE\n"),

    ("the park after a rebase that failed a gate names no gate in its first line", MACHINE,
     "            + (f\": {gates}{more}\" if gates else \"\")\n",
     "            + \"\"\n"),

    ("the park after a rebase that failed a gate names no tests", MACHINE,
     "        shown = \"\" if not red else _failing_gates_said(\n"
     "            validations, self._in_the_gates_reach())\n",
     "        shown = \"\"\n"),

    ("a failing gate beside one that could not run is left unnamed in the rebase park",
     MACHINE,
     "        shown = \"\" if not red else _failing_gates_said(\n"
     "            validations, self._in_the_gates_reach())\n",
     "        shown = \"\" if absent else _failing_gates_said(\n"
     "            validations, self._in_the_gates_reach())\n"),

    ("the park after a rebase that failed a gate declares no cause", MACHINE,
     "            JobState.ON_HOLD, branch=branch, pr_url=pr,\n"
     "            hold_cause=PROJECT if absent else _cause_at_the_merge(said))\n",
     "            JobState.ON_HOLD, branch=branch, pr_url=pr)\n"),

    ("the park after a rebase of a gate that could not run is called the change's fault",
     MACHINE,
     "            hold_cause=PROJECT if absent else _cause_at_the_merge(said))\n",
     "            hold_cause=CODE if absent else _cause_at_the_merge(said))\n"),

    # Q3: a gate that failed with tests beside one that could not run is still named
    ("a failing gate beside one that could not run is left unnamed on the first gates", MACHINE,
     "                red = _failing_gates(validations)\n"
     "                if red:\n",
     "                red = _failing_gates(validations)\n"
     "                if red and not _never_ran(validations):\n"),

    ("a failing gate beside one that could not run is left unnamed in the later park", MACHINE,
     "            reason = f\"{tried} It was run after {broke}.\"\n"
     "            if red:\n",
     "            reason = f\"{tried} It was run after {broke}.\"\n"
     "            if red and not _never_ran(result.validations):\n"),

    ("a failing gate beside one that could not run is left unnamed after a conflict", MACHINE,
     "            return hold(\"the conflict was resolved and merged, and the gates then "
     "failed:\\n\\n\"\n"
     "                        + _never_ran_reason(result.validations), shown,\n",
     "            return hold(\"the conflict was resolved and merged, and the gates then "
     "failed:\\n\\n\"\n"
     "                        + _never_ran_reason(result.validations),\n"
     "                        \"\" if absent else shown,\n", CONFLICT),

    ("a proof repair's gate failure red on the base too parks the card", MACHINE,
     "            if _all_passed(result.validations) or (compared and compared.settled):\n"
     "                return spent, None\n",
     "            if _all_passed(result.validations):\n"
     "                return spent, None\n"),

    # a second gate run after the gate repair, and a rebase repair or a commit git refuses
    ("a gate that could not run after a gate repair pass is called the change's fault", MACHINE,
     "            if made and _never_ran(result.validations):\n",
     "            if False:\n"),

    ("a gate that could not run after a gate repair says no repair was tried", MACHINE,
     "                    _never_ran_reason(result.validations, repaired=True), PROJECT)\n",
     "                    _never_ran_reason(result.validations), PROJECT)\n"),

    ("a gate that could not run after a rebase repair is lost in its park", MACHINE,
     "            said = (\"one repair pass was made, and \"\n"
     "                    + _never_ran_reason(validations, repaired=True)\n"
     "                    if _never_ran(validations)\n"
     "                    else \"one repair pass was made and the gates still fail\")\n",
     "            said = \"one repair pass was made and the gates still fail\"\n"),

    ("a gate that could not run after a rebase repair says no repair was tried", MACHINE,
     "                    + _never_ran_reason(validations, repaired=True)\n",
     "                    + _never_ran_reason(validations)\n"),

    ("the park after a rebase whose repair git refused names no gate", MACHINE,
     "                gate_suffix = f\": {gate_names}{gate_more}\" if failed else \"\"\n",
     "                gate_suffix = \"\"\n"),

    ("the park after a rebase whose repair git refused names no tests", MACHINE,
     "                    + (f\"\\n\\n{details}\" if details else \"\"),\n",
     "                    + \"\",\n"),

    # Q1: every place machine.py runs the gates is named, and a new one is caught
    ("a seventh gate-running method in machine.py goes unnamed", MACHINE,
     "    def _decided_again(\n",
     "    def _another_park(self) -> None:\n"
     "        self._validate(None, None)\n\n"
     "    def _decided_again(\n"),
]
