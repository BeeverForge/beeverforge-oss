"""#823, proven by breaking it — the first run's later stages keep a git refusal's remedy, and an
error's own remedy is said once.

TWO CLAIMS:

  1. **A `gitowner.Refused` raised in a later stage** — the executor, the gate loop, the
     reviewer's records or its pass — gives its own remedy as the stage's remedy; any other error
     there keeps that stage's own.
  2. **An error that carries a remedy its text also says** says it once, as the stage's remedy:
     the message keeps the rest of its text, never an empty cause.

The guard under test is `tests/test_the_first_run_later_stages_keep_a_refusals_remedy.py`.
"""

TEST = "tests/test_the_first_run_later_stages_keep_a_refusals_remedy.py"

FIRSTRUN = "beeverforge/onboarding/firstrun.py"

MUTATIONS = [
    ("the executor's refusal is given the harness remedy, its own said nowhere",
     FIRSTRUN,
     '_remedy_for(exc, "this is the harness itself, not your code — "\n',
     '("this is the harness itself, not your code — "\n'),

    ("the gate loop's refusal is given the validation-runner remedy, its own said nowhere",
     FIRSTRUN,
     '_remedy_for(exc, "this is the platform\'s own validation runner, "\n',
     '("this is the platform\'s own validation runner, "\n'),

    ("the reviewer's unreadable records give the constraints remedy, a refusal's own said nowhere",
     FIRSTRUN,
     '_remedy_for(exc, "check the paths `docs.constraints` names and the "\n',
     '("check the paths `docs.constraints` names and the "\n'),

    ("the reviewer's refusal is given the reviewer-harness remedy, its own said nowhere",
     FIRSTRUN,
     '_remedy_for(exc, "the reviewer is its own harness pass — check "\n',
     '("the reviewer is its own harness pass — check "\n'),

    ("an error's carried remedy is kept in its message too, so it is said twice",
     FIRSTRUN,
     "    return _bounded(_without_its_remedy(str(exc), _carried_remedy(exc)))\n",
     "    return _bounded(str(exc))\n"),

    ("the separator before a removed remedy is left dangling",
     FIRSTRUN,
     '    if before.endswith("—"):\n        before = before[:-1].rstrip()\n',
     '    if False:\n        before = before[:-1].rstrip()\n'),

    ("the separator after a removed remedy is left dangling",
     FIRSTRUN,
     '    elif after.startswith("—"):\n        after = after[1:].lstrip()\n',
     '    elif False:\n        after = after[1:].lstrip()\n'),

    ("an error whose text is only its remedy is left with an empty cause",
     FIRSTRUN,
     '    return f"{before} {after}".strip() or text\n',
     '    return f"{before} {after}".strip()\n'),

    ("a text that does not say the remedy is still trimmed of a trailing separator",
     FIRSTRUN,
     "    if not remedy or remedy not in text:\n",
     "    if not remedy:\n"),

    ("an error carrying a blank remedy is split on it",
     FIRSTRUN,
     "    if not remedy or remedy not in text:\n",
     "    if remedy not in text:\n"),
]
