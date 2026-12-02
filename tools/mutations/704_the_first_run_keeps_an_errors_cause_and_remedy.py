"""#704, proven by breaking it — the first run keeps an error's cause and its own remedy.

TWO CLAIMS:

  1. **Six places keep the cause** of the error they report when a long path leads its text: the
     box that could not be started, the workspace, the executor, the gate loop and the reviewer
     (its records and its pass). The cut is in the middle, and the message stays bounded.
  2. **An error that carries its own remedy** (a `gitowner.Refused`) keeps it and is not given the
     rehearsal's leftover-container remedy; every other error still gets the rehearsal's.

The guard under test is `tests/test_the_first_run_keeps_an_errors_cause_and_remedy.py`.
"""

TEST = "tests/test_the_first_run_keeps_an_errors_cause_and_remedy.py"

FIRSTRUN = "beeverforge/onboarding/firstrun.py"

MUTATIONS = [
    ("the box that could not be started cuts the end of its error",
     FIRSTRUN,
     'the {kind} box could not be started: {_cause(exc)}"',
     'the {kind} box could not be started: {str(exc)[:300]}"'),

    ("the workspace that could not be made cuts the end of its error",
     FIRSTRUN,
     'could not make a workspace: {_cause(exc)}"',
     'could not make a workspace: {str(exc)[:300]}"'),

    ("the executor's error is cut at its end",
     FIRSTRUN,
     'the executor raised: {_cause(exc)}"',
     'the executor raised: {str(exc)[:300]}"'),

    ("the gate loop's error is cut at its end",
     FIRSTRUN,
     'the gate loop raised: {_cause(exc)}"',
     'the gate loop raised: {str(exc)[:300]}"'),

    ("the reviewer's unreadable records are cut at their end",
     FIRSTRUN,
     '_fail("review", _cause(exc),',
     '_fail("review", str(exc)[:300],'),

    ("the reviewer's own error is cut at its end",
     FIRSTRUN,
     'the reviewer raised: {_cause(exc)}"',
     'the reviewer raised: {str(exc)[:300]}"'),

    ("a very long error is kept whole, so the message is unbounded",
     FIRSTRUN,
     "    if len(text) <= limit:\n        return text\n",
     "    return text\n"),

    ("an error's own remedy is replaced by the rehearsal's leftover-container one",
     FIRSTRUN,
     "    if isinstance(carried, str) and carried.strip():\n        return carried\n",
     ""),

    ("any other error is left with no remedy of the rehearsal's own",
     FIRSTRUN,
     "    return _START_REFUSED_BY_GIT_REMEDY if isinstance(exc, gitowner.Refused) else own\n",
     "    return _START_REFUSED_BY_GIT_REMEDY\n"),

    ("a refusal whose cause was not identified is given the leftover-container remedy",
     FIRSTRUN,
     "    return _START_REFUSED_BY_GIT_REMEDY if isinstance(exc, gitowner.Refused) else own\n",
     "    return own\n"),

    ("a refusal's remedy is said twice, in its message too",
     FIRSTRUN,
     "    if isinstance(exc, gitowner.Refused) and exc.reason:\n",
     "    if False:\n"),

    ("a refusal's long reason is cut in its middle with its detail, losing the cause",
     FIRSTRUN,
     "        reason = _bounded(exc.reason)\n",
     "        return _bounded(exc.reason + ' — ' + exc.detail)\n        reason = ''\n",
     "tests/test_the_first_run_keeps_an_errors_cause_and_remedy.py::"
     "test_a_refusals_long_reason_is_kept_before_its_detail"),

    ("an unidentified refusal at start is given #331's in-the-box remedy",
     FIRSTRUN,
     "    return _START_REFUSED_BY_GIT_REMEDY if isinstance(exc, gitowner.Refused) else own\n",
     "    return _GIT_REFUSED_REMEDY if isinstance(exc, gitowner.Refused) else own\n"),
]
