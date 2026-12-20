"""Proven by breaking it — a run that ended with no result event is continued once (#1125, part a).

Two cards parked on "no result event in agent output": the harness had been killed in the middle of
its work, its session was intact, and the one missing line was read as the end of the job.

  1. The session that was cut goes on from its own handle, once, on a job's passes and no other's.
  2. The second miss parks, with the stream note, and nothing else runs on that box first.
  3. The two runs are one pass: what both did and spent is counted.
  4. A run that said it failed, a usage limit and a CLI that never began go where they always did.
  5. A person's Stop is not continued in its session.
  6. Only a planner cut twice parks; its dollars, like its tokens, are unknown when either run
     reported none; both real boxes carry the stop the adapter reads.
"""

TEST = "tests/test_a_run_with_no_result_event_is_continued_once.py"

ADAPTER = "beeverforge/adapters/agent/claude_code.py"
MACHINE = "beeverforge/orchestrator/machine.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"

MUTATIONS = [
    ("a stream with no result event is not marked as one", ADAPTER,
     "            missed_results=1,\n", ""),
    ("a cut run is continued for as long as it is cut", ADAPTER,
     "if (res.missed_results and cut is None and res.pause_reason is None",
     "if (res.missed_results and res.pause_reason is None"),
    ("a usage limit with no result event is run into again", ADAPTER,
     "if (res.missed_results and cut is None and res.pause_reason is None",
     "if (res.missed_results and cut is None"),
    ("a CLI that never began is run again", ADAPTER,
     "                    and res.resume_handle and phase in _CONTINUED_AFTER_A_CUT\n"
     "                    and not _stopped(sandbox)):",
     "                    and phase in _CONTINUED_AFTER_A_CUT\n"
     "                    and not _stopped(sandbox)):"),
    ("a role that answers somebody is asked twice", ADAPTER,
     "                    and res.resume_handle and phase in _CONTINUED_AFTER_A_CUT\n"
     "                    and not _stopped(sandbox)):",
     "                    and res.resume_handle\n"
     "                    and not _stopped(sandbox)):"),
    ("a run a person stopped is continued in its session", ADAPTER,
     "                    and res.resume_handle and phase in _CONTINUED_AFTER_A_CUT\n"
     "                    and not _stopped(sandbox)):",
     "                    and res.resume_handle and phase in _CONTINUED_AFTER_A_CUT):"),
    ("a repair is not continued", ADAPTER,
     '_CONTINUED_AFTER_A_CUT = ("plan", "execute", "repair")',
     '_CONTINUED_AFTER_A_CUT = ("plan", "execute")'),
    ("the second run is a new session", ADAPTER,
     "                cut, resume_session = res, res.resume_handle\n",
     "                cut, resume_session = res, None\n"),
    ("what the cut run did is dropped", ADAPTER,
     "    res.actions = [*cut.actions, *res.actions]\n", ""),
    ("what the cut run spent is dropped", ADAPTER,
     "            setattr(res, spent, None if before is None or after is None else before + after)\n",
     "            pass\n"),
    ("the dollars of a cut pass are the continued run's alone", ADAPTER,
     '    for spent in ("cost_usd", "input_tokens", "output_tokens", "cache_read_tokens",\n'
     '                  "cache_creation_tokens"):\n',
     '    for spent in ("input_tokens", "output_tokens", "cache_read_tokens",\n'
     '                  "cache_creation_tokens"):\n'),
    ("a real box does not carry the stop the adapter reads", CONTAINER,
     "        #: A job's stop (#44), set by `JobRunner.hears` on a job's box only; see `run`.\n"
     "        self.stop: Stop | None = None\n",
     ""),
    ("the token total is the known run alone when the other did not report", ADAPTER,
     "        if before is not None or after is not None:\n"
     "            setattr(res, spent, None if before is None or after is None else before + after)\n",
     "        if before is not None:\n"
     "            setattr(res, spent, before + (getattr(res, spent) or 0))\n"),
    ("the second miss counts as the first", ADAPTER,
     "        res.missed_results += cut.missed_results\n", ""),
    ("the park does not say the session was continued", ADAPTER,
     '        res.summary += " (its session had been continued once, after ending the same way)"\n',
     ""),
    ("a planner's second miss is built from as its plan", MACHINE,
     "                if (not plan_result.ok and not plan_result.walled\n"
     "                        and plan_result.missed_results >= 2):\n",
     "                if False:\n"),
    ("a walled planner on a harness read-only by policy is parked", MACHINE,
     "                if (not plan_result.ok and not plan_result.walled\n"
     "                        and plan_result.missed_results >= 2):\n",
     "                if not plan_result.ok:\n",
     "tests/test_a_kimi_planner_that_writes_holds_the_job_before_its_edit_reaches_a_commit.py"
     "::test_a_walled_planner_whose_cli_holds_it_read_only_runs_on_as_today"),
    ("every failed planner parks, on every harness", MACHINE,
     "                if (not plan_result.ok and not plan_result.walled\n"
     "                        and plan_result.missed_results >= 2):\n",
     "                if not plan_result.ok and not plan_result.walled:\n"),
    ("a planner cut once without a session to continue parks", MACHINE,
     "                        and plan_result.missed_results >= 2):\n",
     "                        and plan_result.missed_results >= 1):\n"),
    ("the second miss goes up the recovery ladder", MACHINE,
     "                   and agent_result.missed_results < 2\n", ""),
    ("the first miss parks, as it did", MACHINE,
     "                   and agent_result.missed_results < 2\n",
     "                   and agent_result.missed_results < 0\n"),
]
