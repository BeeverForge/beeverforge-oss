"""#1022, proven by breaking it — a CI park carries the failing step and its log.

A card parked after two CI repairs said `CI still failing after 2 repair attempt(s) — needs a
human` and nothing else: the typed checks the watch held (name, link, log) were dropped at the one
line that wrote the note, and the Tech Lead diagnosed the main line with no log.

FOUR CLAIMS:

  1. **The note carries the evidence**: check, step, link and the lines that say why, its first
     line unchanged.
  2. **It is bounded and counts the rest**, and it names each failing check: one with no log
     beside the ones the repair was about is named with its link.
  3. **The decision hands the typed checks to the park** and the workflow writes the note from them.
  4. **The diagnosis reads the card's branch and the failing log**, and the screen shows the rest.
     When the branch cannot be cloned, the model is told it reads the base, by the base's name; the
     on-demand diagnosis reads the branch of the change that parked.

The guard is `tests/test_a_ci_park_carries_the_failing_step_and_its_log.py`.
"""

TEST = "tests/test_a_ci_park_carries_the_failing_step_and_its_log.py"

PARK = "beeverforge/runtime/ci_park.py"
CHECKS = "beeverforge/contracts/checks.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
DIAGNOSIS = "beeverforge/techlead/diagnosis.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
PANEL = "beeverforge/api/panel.html"
CATALOG = "beeverforge/actions/catalog.py"
BOUND_TEST = "tests/test_a_decision_keeps_the_excerpt_of_a_log_not_the_log.py"
CHANGE_TEST = "tests/test_an_on_demand_diagnosis_reads_the_branch_of_the_change_that_parked.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the park writes the old bare sentence again", WORKFLOW,
     "                        note=ci_park.note(attempts, asked),\n",
     '                        note=f"CI still failing after {attempts} repair attempt(s) '
     '— needs a human",\n'),

    ("the decision stops carrying the typed failing checks", CHECKS,
     "            advisory=advisory,\n"
     "            failing=[c.model_copy(update={\"evidence\": _kept(c.evidence)})\n"
     "                     for c in fixable[:MOST_KEPT]],\n",
     "            advisory=advisory,\n"),

    ("the note drops the link", PARK,
     '    head += f" — {check.url}" if check.url else ""\n',
     '    head += ""\n'),

    ("the note drops the step", PARK,
     '    head = f"{LABEL} \'{check.name}\'" + (f" — step \'{step}\'" if step else "")\n',
     '    head = f"{LABEL} \'{check.name}\'"\n'),

    ("the note drops the log lines", PARK,
     '    return [head] + [f"  {line}" for line in excerpt(check.evidence)]\n',
     "    return [head]\n"),

    ("every failing check is shown, however many", PARK,
     "    for check in typed[:MOST_CHECKS]:\n",
     "    for check in typed:\n"),

    ("the checks left out are not counted", PARK,
     "    if left and shown:\n",
     "    if False:\n"),

    ("the excerpt has no line bound", PARK,
     "most_lines=ERROR_LINES, most_chars=1800,", "most_lines=10**6, most_chars=10**9,"),

    ("the failing step is read from the first line of the log, not from the error's", PARK,
     "    at = next((i for i, line in enumerate(lines) if ERROR_TOKEN in line), None)\n",
     "    at = 0\n"),

    ("the channel alert is cut at 200 characters again", PARK,
     "    return \"\\n\".join(head + [found])[:400]\n",
     "    return (text or \"\")[:200]\n"),

    ("the diagnosis clones the base, not the card's branch", DIAGNOSIS,
     '                                           *(["--branch", branch] if branch else []), "--",\n',
     '                                           "--",\n'),

    ("the diagnosis is not given the failing log", DIAGNOSIS,
     "    if ci_log.strip():\n",
     "    if False:\n"),

    ("the impediment diagnosis is not handed the card's branch", ACTIVITIES,
     "                            tracker=tracker, branch=inp.branch,\n",
     "                            tracker=tracker, branch=\"\",\n"),

    ("the banner keeps one line and hides the evidence", PANEL,
     "        if(ev)fc.innerHTML+=",
     "        if(false)fc.innerHTML+="),

    ("two checks that share one log each repeat its step and lines", PARK,
     "        out += _block(check, shared=bool(evidence) and evidence in seen)\n",
     "        out += _block(check)\n"),

    ("a check with no log is called the same log as an earlier one with none", PARK,
     "        out += _block(check, shared=bool(evidence) and evidence in seen)\n",
     "        out += _block(check, shared=evidence in seen)\n"),

    # a failing check with no log beside a repaired one is named and counted (#1080)
    ("a failing check with no log beside a repaired one is dropped from the decision", CHECKS,
     "            unrepaired=unrepaired,\n",
     ""),

    ("the note names only the checks the repair was about", PARK,
     "    typed = failing + unrepaired\n",
     "    typed = failing\n"),

    ("a check with no log that is left out is not counted", PARK,
     "    names += [c.name for c in unrepaired]\n",
     ""),

    ("a check with no log carries the log it does not have into the history", CHECKS,
     '        unrepaired = [c.model_copy(update={"evidence": ""}) for c in failing\n',
     "        unrepaired = [c for c in failing\n"),

    # a diagnosis on the base says it reads the base (#1080)
    ("a diagnosis on the base is told nothing of it, as if it read the card's code", DIAGNOSIS,
     "the base holds.\\n\\n\" if branch and cloned else\n",
     "the base holds.\\n\\n\" if False else\n"),

    ("the base that stood in is assumed to be main", DIAGNOSIS,
     "    base = checked_out if cloned and not on_branch and checked_out not in (\"\", \"HEAD\") "
     "else \"main\"\n",
     "    base = \"main\"\n"),

    ("a checkout that fell back to the base is taken for the card's branch", DIAGNOSIS,
     "    on_branch = bool(branch) and cloned and checked_out == branch\n",
     "    on_branch = bool(branch) and cloned\n"),

    # the on-demand diagnosis reads the branch of the change that parked (#1080)
    ("the on-demand diagnosis clones the card's first branch again", CATALOG,
     # RE-PINNED (#742): …and the prefix the job was started under
     "                                 branch=job_branch(ref, change=change,\n",
     "                                 branch=job_branch(ref,\n", CHANGE_TEST),

    ("the park stops saying which change it is on (awaiting_action)", WORKFLOW,
     "        return {**payload, \"change\": change} if payload and change else payload",
     "        return payload", CHANGE_TEST),

    ("a change that is no number is taken for the first without a word", CATALOG,
     "        log.warning(\"the park of #%s on %s names a change that is not a number (%r): diagnosing \"\n"
     "                    \"the card's first change's branch\", ref, found.name, act.get(\"change\"))\n",
     "", CHANGE_TEST),

    # a decision keeps the excerpt of a log, not the log (review of the flow-v2 PR)
    ("the decision keeps every kept check's whole log again", CHECKS,
     "            failing=[c.model_copy(update={\"evidence\": _kept(c.evidence)})\n"
     "                     for c in fixable[:MOST_KEPT]],",
     "            failing=fixable[:MOST_KEPT],", BOUND_TEST),

    ("the bound is lifted to the whole of a log", CHECKS,
     "    if len(log) <= limit:\n        return log\n", "    return log\n", BOUND_TEST),

    ("the excerpt drops the heading of the step the first error is in", CHECKS,
     "        keep = sorted(({heading} if heading is not None else set())\n"
     "                      | set(range(",
     "        keep = sorted(set()\n                      | set(range(", BOUND_TEST),

    ("the excerpt of a log with no error line keeps nothing of its end", CHECKS,
     "        keep = list(range(max(0, len(lines) - _TAIL_KEPT), len(lines)))",
     "        keep = []", BOUND_TEST),

    ("a cut is not said", CHECKS,
     "    marker = f\"[{left_out} characters of the log left out]\"",
     "    marker = \"\"", BOUND_TEST),

    ("a minified line is kept whole", CHECKS,
     "    kept = [lines[i][:_LINE_CHARS] for i in keep]", "    kept = [lines[i] for i in keep]",
     BOUND_TEST),

    ("the history keeps the whole log of every failing check in `evidence`", ACTIVITIES,
     "        made = _without_credentials_in(for_the_history(decide(read_checks(forge, inp.pr_url))))\n",
     "        made = _without_credentials_in(decide(read_checks(forge, inp.pr_url)))\n", BOUND_TEST),

    ("the history's decision keeps what the table put in `evidence`", CHECKS,
     "    if not decision.evidence:\n        return decision\n    kept =",
     "    if True:\n        return decision\n    kept =", BOUND_TEST),
]
