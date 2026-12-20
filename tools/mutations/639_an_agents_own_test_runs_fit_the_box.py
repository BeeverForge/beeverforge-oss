"""Proven by breaking it — an agent's own test runs are no larger than the project's gate (#639).

An executor on a box of 2 CPUs and 3.6 GiB had three suites running at once, 20 pytest-xdist
workers between them, over a project whose own gate runs one. The gates were bounded. What the
agent typed into its shell was not, and its brief did not say which command the box can hold.

TWO GUARDS:

  1. **The brief says it**: the project's own test command, focused runs otherwise, one at a time,
     in the brief every shipped harness row builds for a first pass and for a repair.
  2. **The box holds it**: every command of a coding pass carries a pytest plugin that cuts the
     number of workers to the project's own, whatever flag asks for more, and refuses a second run
     while one lasts. The gates do not carry it, and a project that does not run pytest has none.
"""

TEST = "tests/test_an_agents_own_test_runs_fit_the_box.py"

AGENT = "beeverforge/adapters/agent/base.py"
CONTEXT = "beeverforge/orchestrator/context.py"
GUARD = "beeverforge/orchestrator/session_guard.py"
HOST = "beeverforge/orchestrator/session_tests.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ROLE = "beeverforge/org_defaults/roles/executor.md"

MUTATIONS = [
    # ── guard 1: what the agent is told ───────────────────────────────────────────────────────
    ("the context carries no word on tests", CONTEXT,
     "        how_to_test=how_to_test(manifest),\n", ""),
    ("the brief leaves the section out", AGENT,
     "    parts += how_to_test_section(context.how_to_test)\n", ""),
    ("the brief no longer says one command at a time", AGENT,
     '"- Run one test command at a time. Never start another, in the background or "',
     '"- Never start another, in the background or "'),
    ("the brief no longer says to run focused tests", AGENT,
     '"- Otherwise run focused tests: name the test files your change touches."', '""'),
    ("the brief names one worker for a gate that names none, while the box reads the "
     "configuration", HOST,
     '        told.workers = workers_declared(commands) or "configured"\n',
     '        told.workers = workers_declared(commands) or "1"\n',
     "tests/test_an_agents_own_test_runs_fit_the_box.py"
     "::test_a_gate_with_no_number_is_told_the_box_reads_the_configuration_for_it"),
    ("every gate is offered as the test command", HOST,
     '            if test_gates([f"{name}: {command}"]):', "            if command:"),
    ("a component's own test gate is not read", HOST,
     "    for touched in ([], *([name] for name in manifest.components)):",
     "    for touched in ([],):"),
    ("the role does not send the executor to the section", ROLE,
     "`## Running this project's tests in this session`", "the last section"),

    # ── guard 2: what the box holds it to ─────────────────────────────────────────────────────
    ("the first pass is handed the bare box", MACHINE,
     "self.agent.execute(sandbox=self._agents_box(), workspace=ws,",
     "self.agent.execute(sandbox=self.sandbox, workspace=ws,"),
    ("the planner is handed the bare box", MACHINE,
     "plan_result = self.agent.plan(sandbox=self._agents_box(), workspace=ws, context=ctx)",
     "plan_result = self.agent.plan(sandbox=self.sandbox, workspace=ws, context=ctx)"),
    ("a repair is handed the bare box", MACHINE,
     "self.agent.repair(sandbox=self._agents_box(), workspace=ws, context=context,\n"
     "                                    failure_log=brief.words",
     "self.agent.repair(sandbox=self.sandbox, workspace=ws, context=context,\n"
     "                                    failure_log=brief.words"),
    ("a repair by a harness that takes one text is handed the bare box", MACHINE,
     "self.agent.repair(sandbox=self._agents_box(), workspace=ws, context=context,\n"
     '                                    failure_log=f"{brief.instruction}',
     "self.agent.repair(sandbox=self.sandbox, workspace=ws, context=context,\n"
     '                                    failure_log=f"{brief.instruction}'),
    ("a recovery by a harness that takes the instruction is handed the bare box", MACHINE,
     "                sandbox=self._agents_box(), workspace=ws, context=context,\n",
     "                sandbox=self.sandbox, workspace=ws, context=context,\n"),
    ("a recovery is handed the bare box", MACHINE,
     "        return self._take_the_names(ask(sandbox=self._agents_box(), workspace=ws,",
     "        return self._take_the_names(ask(sandbox=self.sandbox, workspace=ws,"),
    ("`-n` is not cut", GUARD,
     "            option.maxprocesses = min(option.maxprocesses or most, most)\n",
     "            option.maxprocesses = None\n"),
    ("an xdist without `--maxprocesses` is not capped", GUARD,
     "            option.numprocesses = min(asked, most)\n",
     "            option.numprocesses = asked\n",
     "tests/test_an_agents_own_test_runs_fit_the_box.py"
     "::test_a_pytest_xdist_without_maxprocesses_is_still_held_to_the_bound"),
    ("a `--maxprocesses` of the agent's own wins", GUARD,
     "min(option.maxprocesses or most, most)", "option.maxprocesses or most"),
    ("workers asked for with `--tx` are not cut", GUARD,
     "option.tx, cut = _the_tx_specs(option.tx or [], most)",
     "cut = len(option.tx) > most"),
    ("`--tx 8*popen` counts as one worker", GUARD,
     "    if not star or not times.isdigit():\n        return [spec]\n",
     "    if True:\n        return [spec]\n"),
    ("a second multiplier in `--tx` is left for xdist to expand", GUARD,
     '    repeated = _tx_workers(rest, most) if "*" in rest else [rest]\n',
     "    repeated = [rest]\n"),
    ("a run that was cut does not say so", GUARD,
     "    if cut:\n", "    if False:\n"),
    ("the bound is read from the agent's own pytest configuration again", GUARD,
     "    return max(1, int(declared)) if declared.isdigit() else 1\n",
     "    if not declared:\n"
     "        words = [str(a) for a in config.getini(\"addopts\")]\n"
     "        declared = (words[words.index(\"-n\") + 1]\n"
     "                    if \"-n\" in words and words.index(\"-n\") + 1 < len(words) else \"\")\n"
     "    return max(1, int(declared)) if declared.isdigit() else 1\n"),
    ("the configured number is not read from the base checkout", HOST,
     "    most = workers_declared(commands) or configured_workers(commands, repo_path)\n",
     "    most = workers_declared(commands)\n",
     "tests/test_an_agents_own_test_runs_fit_the_box.py"
     "::test_a_gate_with_no_number_takes_the_one_the_project_configured"),
    ("a second run is not refused", GUARD,
     # re-pinned for #1125: the guard refuses other things too
     '        raise pytest.UsageError(\n            "beeverforge: another test run',
     '        return None\n        raise pytest.UsageError(\n            "another test run'),
    ("a run inside a run is refused as a second one", GUARD,
     "    if os.environ.get(RUNNING) or any(", "    if any("),
    ("asking what there is counts as a run", GUARD,
     " or any(getattr(config.option, o, None) for o in _RUNS_NOTHING):", ":"),
    ("the lock is kept after the run", GUARD,
     "        _let_go(held)\n", "        config._held = held\n"),
    ("the largest number the gates declare is the bound", HOST,
     "             for command in commands for run in pytest_arguments(command)}\n"
     "    numbers = sorted(int(n) for n in named if n.isdigit() and int(n) > 0)\n"
     '    return str(numbers[0]) if numbers',
     "             for command in commands for run in pytest_arguments(command)}\n"
     "    numbers = sorted(int(n) for n in named if n.isdigit() and int(n) > 0)\n"
     '    return str(numbers[-1]) if numbers'),
    ("a gate that sets PYTHONPATH gets the guard, and loses it", HOST,
     "            and not any(re.search(r\"(?<!\\w)PYTHONPATH=\", c) for c in commands))",
     "            )"),
    ("the bound is not exported", HOST,
     # re-pinned for #1125: the bound is one of the limits
     "for k, v in self._limits.items())", "for k, v in self._limits.items() if k != WORKERS)"),
    ("a guard that could not be staged is not logged", HOST,
     'log.warning("BEEVERFORGE_SESSION_UNGUARDED the', 'log.debug("the'),
    ("a guard that could not be staged stops the pass", HOST,
     '            armed = ""\n', '            armed = "exit 1; "\n'),
    ("the guard is staged again for every command", HOST,
     '            vars(self)["_armed"] = armed\n', "            return armed\n"),
]
