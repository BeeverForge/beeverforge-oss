"""#1222 and #1250, proven by breaking them — a repair pass that breaks a gate gets one pass from
what the gate printed, and the park names the gate and the tests.

ROWS 1-7 ARE THE PASS: that there is one, only one, from the gate's own output, counted where the
build's are, and none where the build's loop would make none. ROWS 8-12 ARE THE PARK, and 13-17 the
journal: the names, the bound, and the two ways a credential could reach it. ROWS 18-23 ARE WHAT
THE REVIEW ASKED ABOUT: the cause of the two other parks that show what a gate printed, the gate the
cost ceiling's park names, and the number of tests the journal keeps.
"""

TEST = "tests/test_a_pass_that_breaks_a_gate_is_repaired_and_its_park_names_the_tests.py"

MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the job parks with no pass made", MACHINE,
     "                     if made else self._why_no_gate_repair(ws, result, cost))\n",
     "                     if made or True else \"\")\n"),

    ("the pass is made again and again until the budget is gone", MACHINE,
     "            made = True\n            result.repair_attempts += 1\n",
     "            result.repair_attempts += 1\n"),

    ("the pass is not counted in the build's budget", MACHINE,
     "            made = True\n            result.repair_attempts += 1\n"
     "            attempt = result.repair_attempts\n",
     "            made = True\n            attempt = result.repair_attempts + 1\n"),

    ("a job whose repair attempts are spent gets a pass all the same", MACHINE,
     "        elif result.repair_attempts >= self.manifest.repair_max_attempts:\n"
     "            why = f\"the job's",
     "        elif False:\n            why = f\"the job's"),

    ("a job past its cost ceiling gets a pass all the same", MACHINE,
     "        elif self._over_cost_ceiling(cost):\n            why = self._cost_reason(cost)\n",
     "        elif False:\n            why = self._cost_reason(cost)\n"),

    ("the ceiling is asked without what the breaking pass cost", MACHINE,
     "            why = self._cost_reason(cost)\n        elif self._over_effort():",
     "            why = \"it is spent\"\n        elif self._over_effort():"),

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
     "self._in_the_gates_reach()))\n            result.hold_cause = CODE\n",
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
     "                    \"\\n\\n\".join(x for x in "
     "(self._cost_reason(total_cost), said) if x),\n",
     "                    self._cost_reason(total_cost),\n"),

    ("the park at the cost ceiling declares no cause", MACHINE,
     "                    JobState.ON_HOLD, branch=branch, hold_cause=REQUIREMENT,\n"
     "                )\n",
     "                    JobState.ON_HOLD, branch=branch,\n                )\n"),

    ("the event keeps every failing test's name", MACHINE,
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS], \"failing_count\": count}",
     "{\"failing_tests\": tests, \"failing_count\": count}"),

    ("the event's count is of the names it kept", MACHINE,
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS], \"failing_count\": count}",
     "{\"failing_tests\": tests[:GATE_EVENT_TESTS],\n"
     "                            \"failing_count\": len(tests[:GATE_EVENT_TESTS])}"),
]
