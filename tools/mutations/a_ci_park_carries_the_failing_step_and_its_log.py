"""#76564, proven by breaking it — a CI park carries the failing step and its log.

A card parked after two CI repairs said `CI still failing after 2 repair attempt(s) — needs a
human` and nothing else: the typed checks the watch held (name, link, log) were dropped at the one
line that wrote the note, and the Tech Lead diagnosed the main line with no log.

FOUR CLAIMS:

  1. **The note carries the evidence**: check, step, link and the lines that say why, its first
     line unchanged.
  2. **It is bounded and counts the rest.**
  3. **The decision hands the typed checks to the park** and the workflow writes the note from them.
  4. **The diagnosis reads the card's branch and the failing log**, and the screen shows the rest.

The guard is `tests/test_a_ci_park_carries_the_failing_step_and_its_log.py`.
"""

TEST = "tests/test_a_ci_park_carries_the_failing_step_and_its_log.py"

PARK = "beeverforge/runtime/ci_park.py"
CHECKS = "beeverforge/contracts/checks.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
DIAGNOSIS = "beeverforge/techlead/diagnosis.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("THE DEFECT ITSELF: the park writes the old bare sentence again", WORKFLOW,
     "                        note=ci_park.note(attempts, asked),\n",
     '                        note=f"CI still failing after {attempts} repair attempt(s) '
     '— needs a human",\n'),

    ("the decision stops carrying the typed failing checks", CHECKS,
     "            advisory=advisory, failing=fixable[:MOST_KEPT])\n",
     "            advisory=advisory)\n"),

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
     "    for check in failing[:MOST_CHECKS]:\n",
     "    for check in failing:\n"),

    ("the checks left out are not counted", PARK,
     "    if left and shown:\n",
     "    if False:\n"),

    ("the excerpt has no line bound", PARK,
     "    shown = errors[:EXCERPT_LINES]\n",
     "    shown = errors\n"),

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
]
