"""#455: what an agent's pass started is gone before the job's next step, or the job parks.

The shipped defect was a box that ended only its shell: a harness's child went on writing to the
checkout the job was committing, validating and pushing. Each row undoes one part of the end (the
two reaches of the kill, the wall, the pass, the container's own sweep), one harness that no longer
goes through it, or one of the places that park the job. Rows that read `/proc` need Linux.
"""

STOPPING = "beeverforge/adapters/sandbox/stopping.py"
BASE = "beeverforge/adapters/sandbox/base.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
MACHINE = "beeverforge/orchestrator/machine.py"
BOXED = "beeverforge/runtime/boxed_job.py"
AGENT = "beeverforge/adapters/agent/"

TEST = "tests/test_nothing_an_agent_started_outlives_its_step.py"
RETURNED = TEST + "::test_a_pass_that_returned_leaves_nothing_running"
WALLED = TEST + "::test_a_command_the_wall_stopped_is_stopped_whole"
SERVICE = TEST + "::test_what_setup_started_is_still_there_after_a_pass"
INTERRUPTED = TEST + "::test_an_interrupted_wait_ends_the_command"
UNENDED = TEST + "::test_a_process_that_cannot_be_ended_is_an_error_and_not_an_answer"
HARNESS = TEST + "::test_every_harness_ends_its_pass_whole"
PARKS = TEST + "::test_a_job_whose_agent_cannot_be_ended_parks_and_says_so"
OPEN_PR = TEST + "::test_a_pass_over_an_open_pull_request_parks_the_same_way"
COMPOSED = TEST + "::test_a_composed_runner_and_its_box_are_told_of_the_stop"
DRIVERS = TEST + "::test_each_driver_that_is_not_the_worker_hands_a_stop"
KILLED = TEST + "::test_a_killed_attended_run_leaves_through_its_endings"
LEFT_BY_SETUP = TEST + "::test_an_interrupted_attended_run_ends_what_its_setup_left"
SWEEP = TEST + "::test_the_sweep_inside_the_box_ends_the_marked_and_only_them"
SAYS = TEST + "::test_the_container_box_says_what_it_could_not_end"

_PASS = "run_the_pass(sandbox, workspace=workspace, command=command"
_RAW = "sandbox.run(workspace=workspace, command=command"

MUTATIONS = [
    # ── the two reaches of the kill ──────────────────────────────────────────────────────────
    ("the command's group is not killed", STOPPING,
     "            if held:\n                _kill_group(proc.pid)\n", "",
     RETURNED + "[in_its_group]"),
    ("the command's mark is not swept", STOPPING,
     "        marked = _kill_marked(needle.encode())\n        try:\n",
     "        marked = True\n        try:\n", RETURNED + "[in_a_session_of_its_own]"),
    ("a command carries the job's mark alone", STOPPING,
     "        return {**self._stop.env(), COMMAND_VAR: self.mark}\n",
     "        return self._stop.env()\n", RETURNED + "[in_a_session_of_its_own]"),
    ("a pass ends every process of the job", STOPPING,
     'self._stop.end(self.proc, f"{COMMAND_VAR}={self.mark}")',
     'self._stop.end(self.proc, f"{MARK_VAR}={self._stop.mark}")', SERVICE),
    ("a process that survived the kill is not said", STOPPING,
     "        return marked and gone\n", "        return True\n", UNENDED),

    # ── when it is ended ─────────────────────────────────────────────────────────────────────
    ("THE FINDING: a pass that returned ends nothing", BASE,
     '    left = end() if callable(end) else ""\n', '    left = ""\n',
     RETURNED + "[in_its_group]"),
    ("what could not be ended is not an error", BASE,
     "    if left:\n        raise AgentStillRunning(",
     "    if False:\n        raise AgentStillRunning(",
     UNENDED),
    ("THE FINDING: the wall ends the shell alone", BASE,
     "            if end is not None:\n                end()\n            # With no",
     "            # With no",
     WALLED + "[in_its_group]"),
    ("the worktree box does not hand the wall its end", WORKTREE,
     "                end=started.end if started is not None else None,\n", "",
     WALLED + "[in_its_group]"),
    ("an interrupted wait leaves the command running", BASE,
     "    except BaseException:\n        if end is not None:\n            end()\n        raise\n",
     "", INTERRUPTED),

    # ── the container box ────────────────────────────────────────────────────────────────────
    ("a command in the container carries no mark", CONTAINER,
     '            env_flags += ["-e", f"{name}={mark}"]\n', "            pass\n", SAYS),
    ("nothing is ended inside the container", CONTAINER,
     'self._end_inside(_END_THE_COMMAND, f"{COMMAND_VAR}={started.mark}")', '""', SAYS),
    ("a box that is gone is said to hold a process", CONTAINER,
     '        if running[0] == 0 and running[1].strip() == "false":\n',
     "        if False:\n", SAYS),
    ("a search that could not be made is said as an answer", CONTAINER,
     "        if rc == 3:", "        if False:", SAYS),
    ("the sweep finds and does not kill", CONTAINER,
     'found="$found ${d#/proc/}"; kill -9 "${d#/proc/}" 2>/dev/null', 'found=""', SWEEP),

    # ── every harness goes through it ────────────────────────────────────────────────────────
    ("the Claude harness's pass ends nothing", AGENT + "claude_code.py", _PASS, _RAW,
     HARNESS + "[claude_code]"),
    ("the Codex harness's pass ends nothing", AGENT + "codex.py", _PASS, _RAW, HARNESS + "[codex]"),
    ("the Kimi harness's pass ends nothing", AGENT + "kimi.py", _PASS, _RAW, HARNESS + "[kimi]"),
    ("the OpenCode harness's pass ends nothing", AGENT + "opencode.py", _PASS, _RAW,
     HARNESS + "[opencode]"),
    ("the reviewer's pass ends nothing", "beeverforge/adapters/reviewer/claude_code.py",
     "run_the_pass(\n            sandbox,\n", "sandbox.run(\n", HARNESS + "[the_reviewer]"),

    # ── the job parks ────────────────────────────────────────────────────────────────────────
    ("a run beside a live agent is an error, not a park", MACHINE,
     "return self._beside_a_running_agent(ticket, owner, ws, branch, exc, keeps=building)",
     "raise exc", PARKS),
    ("the work of a run that parks so is lost", MACHINE,
     "            building = True\n", "", PARKS),
    ("a repair beside a live agent is an error, not a park", MACHINE,
     "return as_left(self._beside_a_running_agent(ticket, owner, ws, branch, exc,\n"
     "                                                        pr_url=pr_url, merge_refused=True))",
     "raise exc", OPEN_PR + "[repair_ci]"),
    ("a review beside a live agent is an error, not a park", MACHINE,
     "return self._beside_a_running_agent(ticket, self._owner_of(ticket_ref), ws, branch,\n"
     "                                                exc, pr_url=pr_url, merge_refused=True,\n"
     "                                                code_changed=False)",
     "raise exc", OPEN_PR + "[review_pr]"),

    # ── who can end what they started ────────────────────────────────────────────────────────
    ("an interrupted attended run leaves what its setup started", "beeverforge/cli.py",
     '        stop.request("the attended run was interrupted")\n', "", LEFT_BY_SETUP),
    ("a composed runner is not told of its stop", "beeverforge/factory.py",
     "        runner.hears(stop)\n", "        pass\n", COMPOSED),
    ("the attended driver hands no stop", "beeverforge/cli.py",
     "review=review, stop=stop, merge_watch=False)\n", "review=review, merge_watch=False)\n",
     DRIVERS + "[attended]"),
    ("the box's own run has no stop", BOXED,
     "        stop=Stop(), **_of_the_change(cfg),\n    )\n    result = runner.run(",
     "        **_of_the_change(cfg),\n    )\n    result = runner.run(", DRIVERS + "[boxed_run]"),
    ("the box's own repair has no stop", BOXED,
     "        stop=Stop(), **_of_the_change(cfg),\n    ).repair_ci(",
     "        **_of_the_change(cfg),\n    ).repair_ci(", DRIVERS + "[boxed_repair]"),
    ("the box's own review has no stop", BOXED,
     "        stop=Stop(), **_of_the_change(cfg),\n    ).review_pr(",
     "        **_of_the_change(cfg),\n    ).review_pr(", DRIVERS + "[boxed_review]"),
    ("a killed attended run leaves its agent", "beeverforge/cli.py",
     "    previous = _stop_on_signals()\n", "    previous = {}\n", KILLED),
]
