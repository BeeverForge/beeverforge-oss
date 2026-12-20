"""Proven by breaking it — a repair is handed why each test failed (#1124, part a).

The brief carried the last 40 lines of a red gate: with several failed tests, the names and not the
assertions.

  1. What pytest says about every failure reaches the brief and the journal, whole.
  2. It is found from the outside in, so a test that ran pytest itself ends nothing.
  3. Past its size the longest parts lose their middle, no name is lost, and it says it was cut.
  4. The card's short tail and what crosses the engine are as they were.
"""

TEST = "tests/test_a_repair_is_handed_every_failed_test.py"

MACHINE = "beeverforge/orchestrator/machine.py"
RUN = "beeverforge/contracts/run.py"
SAID = "beeverforge/orchestrator/failed_tests_said.py"

MUTATIONS = [
    ("the brief carries the last 40 lines", MACHINE,
     "{v.failures or v.output_tail}", "{v.output_tail}"),
    ("the journal keeps the tail alone", MACHINE,
     '                kept["failures"] = whole\n', "                pass\n"),
    ("the failures cross the engine with the result", RUN,
     'failures: str = Field(default="", exclude=True, repr=False)',
     'failures: str = Field(default="", repr=False)'),
    ("the first short summary ends the failures", SAID,
     "    ends = max((i for i, line", "    ends = min((i for i, line"),
    ("the first heading of another section ends them", SAID,
     "for i in range(last_test, ends) if _ABOUT", "for i in range(first, ends) if _ABOUT"),
    ("what is between them and the summary is kept", SAID,
     "_fitted(lines[first:other],", "_fitted(lines[first:ends],"),
    ("the coverage report pytest-cov prints is kept as a failure", SAID,
     '    r"|^-{3,} coverage: .* -{3,}$")',
     '    r"|^-{3,} nothing-matches -{3,}$")'),
    ("a module that does not load is no failure", SAID,
     "(?:FAILURES|ERRORS)", "(?:FAILURES)"),
    ("an output with no such section is handed whole", SAID,
     '    if first is None:\n        return ""\n',
     "    if first is None:\n        return output\n"),
    ("there is no size", SAID,
     "    if len(whole) <= MOST_CHARS:\n", "    if True:\n"),
    ("the size is one short", SAID,
     "    if len(whole) <= MOST_CHARS:\n", "    if len(whole) < MOST_CHARS:\n"),
    ("the short ones are cut as the long ones are", SAID,
     "    while left and left[0] * len(left) <= room:\n", "    while False:\n"),
    ("the end of a traceback is cut, where the assertion is", SAID,
     'text[:head] + cut + (text[-(keep - head):] if keep > head else "")', "text[:keep] + cut"),
    ("it does not say it was cut", SAID,
     '    said = (f"[cut to {MOST_CHARS} characters: every failed test',
     '    said = (f"[every failed test'),
    ("with a thousand failures the names are cut too", SAID,
     "    if most >= _LEAST_OF_ONE:\n"
     "        fitted = [_without_its_middle(t, most) for t in texts]\n"
     "        if all(len(one) <= most for one in fitted):\n",
     "    if True:\n"
     "        fitted = [_without_its_middle(t, most) for t in texts]\n"
     "        if True:\n"),
    ("with a thousand failures not one is shown", SAID,
     "if i < whole_ones else name", "if False else name"),
    ("the names that overflow are sliced off the end of the text, the summary with them", SAID,
     '    return "\\n".join([said, *names[:shown], _and_more(failed - named), summary])\n',
     '    return "\\n".join([said, *names, summary])[:MOST_CHARS]\n',
     TEST + "::test_so_many_failures_that_their_names_overflow_keep_the_summary_"
            "and_count_what_is_left"),
    ("what the names left out are not counted", SAID,
     "_and_more(failed - named), summary])", "_and_more(0), summary])"),
    ("a long summary takes the room of the failures", SAID,
     "    if len(summary) > MOST_CHARS // 4:\n", "    if False:\n"),
    ("a bounded summary that leaves room for all bodies still reduces them to their names", SAID,
     "    if sum(map(len, texts)) <= room:  # the bounded summary left room for every body whole\n",
     "    if False:\n"),
    ("a test name longer than its share pushes the output past the cap", SAID,
     "        if all(len(one) <= most for one in fitted):\n",
     "        if True:\n"),
    ("the card's failing tests are read from the clipped forty-line tail", MACHINE,
     "_tests_named_failing(_withheld(v.failures or v.output_tail, secrets))",
     "_tests_named_failing(_withheld(v.output_tail, secrets))"),
    # RETIRED 2026-12-20: main's park note now counts the failing tests (the #1222/#1250 plan covers it).
]
