"""Proven by breaking it — an agent's session runs no whole suite, and no run past its cap (#1125).

Agents started the whole suite in their own session, where it ended with the session's time, beside
a gate that runs the same suite anyway.

  1. A pytest that names no test is refused before anything starts, and prints the command to use.
  2. That command, `--tests-for`, runs the tests that cover a file, and nothing when none is known.
  3. A run past its cap is ended with its workers, says so, and lets the next one start.
  4. The role and the brief name the command, and the gate is held to none of this.
"""

TEST = "tests/test_an_agents_session_runs_no_whole_suite.py"

AGENT = "beeverforge/adapters/agent/base.py"
GUARD = "beeverforge/orchestrator/session_guard.py"
HOST = "beeverforge/orchestrator/session_tests.py"
ROLE = "beeverforge/org_defaults/roles/executor.md"

MUTATIONS = [
    # ── 1: the refusal ────────────────────────────────────────────────────────────────────────
    ("the whole suite is not refused", GUARD,
     "    if not _selects(config):\n", "    if False:\n"),
    ("a folder counts as naming the tests", GUARD,
     'or any("::" in a or os.path.isfile(a) for a in config.option.file_or_dir))',
     "or config.option.file_or_dir)"),
    ("an empty `-k` counts as naming the tests", GUARD,
     '(config.option.keyword or "").strip()', '(config.option.keyword is not None)'),
    ("a `-k` does not count", GUARD,
     '(config.option.keyword or "").strip()\n                or any(', "any("),
    ("the refusal does not say what to run", GUARD,
     'os.environ.get(SCOPED, "pytest --tests-for <file or "\n            "module>")', '"that"'),
    ("the refusal prints another project's command", HOST,
     'SCOPED: "\\n  ".join(_scoped(commands))', 'SCOPED: "pytest"'),

    # ── 2: the scoped command ─────────────────────────────────────────────────────────────────
    ("the option chooses nothing", GUARD,
     "    config.args = named + chosen\n", ""),
    ("the files named beside it are dropped", GUARD,
     "    config.args = named + chosen\n", "    config.args = chosen\n"),
    ("a worker is not told the choice", GUARD,
     "    if config.option.tests_for:\n        _choose",
     "    if config.option.tests_for and not os.environ.get(RUNNING):\n        _choose"),
    ("no test known is the whole suite", GUARD,
     "    if not chosen and not named:\n", "    if False:\n"),
    ("a name that is nothing is passed over", GUARD,
     "        if not found:\n", "        if False:\n"),
    ("a path is read from the root alone", GUARD,
     "scoped.files_named(root, beside) or scoped.files_named(root, name)",
     "scoped.files_named(root, name)"),
    ("the folder the gate names does not bound it", GUARD,
     "              if not folders or any(p.startswith(f + os.sep) for f in folders)]",
     "              ]"),
    ("the option is given to what follows the pytest", HOST,
     "    if end == len(words) and first < len(words):",
     "    if first < len(words):"),
    ("a chained gate loses its pytest arguments", HOST,
     "        own = command[:spans[cut][0]].rstrip()\n",
     '        own = " ".join(words[:first + 1])\n',
     "tests/test_an_agents_session_runs_no_whole_suite.py"
     "::test_the_scoped_command_is_the_gates_own"),
    ("a chained gate re-quotes the words before pytest", HOST,
     "        own = command[:spans[cut][0]].rstrip()\n",
     '        own = " ".join(w if _ends_a_command(w) else shlex.quote(w) '
     "for w in words[:cut])\n",
     "tests/test_an_agents_session_runs_no_whole_suite.py"
     "::test_the_scoped_command_is_the_gates_own"),
    ("a redirection splits the gate command", HOST,
     '        if (cut and words[cut - 1].isdigit() and words[cut][0] in "<>"\n'
     "                and spans[cut][0] == spans[cut - 1][1]):\n"
     "            cut -= 1\n",
     "",
     "tests/test_an_agents_session_runs_no_whole_suite.py"
     "::test_the_scoped_command_is_the_gates_own"),
    ("a few tests are held to the coverage of all", HOST,
     '    no_floor = " --no-cov" if any(w.startswith("--cov") for w in '
     '(runs[0] if runs else [])) else ""\n',
     '    no_floor = ""\n'),

    # ── 3: the cap ────────────────────────────────────────────────────────────────────────────
    ("there is no cap", HOST,
     "CAP: str(SESSION_TEST_SECONDS),", 'CAP: "",'),
    ("a run past its cap goes on", GUARD,
     "    os._exit(ENDED)\n", ""),
    ("a run past its cap does not say so", GUARD,
     "    os.write(stderr, (", "    str(("),
    ("a run past its cap keeps the session", GUARD,
     "    _let_go(held)\n    os._exit(ENDED)\n", "    os._exit(ENDED)\n"),
    ("the cap is of another length", HOST,
     "SESSION_TEST_SECONDS = 600\n", "SESSION_TEST_SECONDS = 6000\n"),

    # ── 4: what is said ───────────────────────────────────────────────────────────────────────
    ("the brief does not give the command", AGENT,
     '                  *(f"  `{_one_line(command, 4000)}`" for command in how.scoped),\n', ""),
    ("the brief still says to run the whole suite here", AGENT,
     "    if how.scoped:\n", "    if False:\n"),
    ("the role does not name the command", ROLE,
     "(`--tests-for <file or module>`)", ""),
]
