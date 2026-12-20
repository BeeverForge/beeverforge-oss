"""#506: a stop ends the job's processes inside its container before the job keeps its work.

The shipped gap was a kill that reached the `docker exec` client alone. Each row undoes one part:
the box that never asks, the window that does not wait for it or drops its answer, the sweep that
misses a process without the mark, and the guard against another process namespace; then the park
of a job whose agent could not be ended, which commits too. The rows on a container need a Docker
daemon.
"""

CONTAINER = "beeverforge/adapters/sandbox/container.py"
STOPPING = "beeverforge/adapters/sandbox/stopping.py"
MACHINE = "beeverforge/orchestrator/machine.py"

TEST = "tests/test_a_stop_ends_what_runs_in_the_container.py"
WINDOW = TEST + "::test_the_window_opens_once_the_inside_is_ended_and_says_whether_it_was"
PERSON = TEST + ("::test_a_persons_stop_asks_nothing_inside_and_one_that_arrives_meanwhile_"
                 "keeps_nothing")
ASKS = TEST + "::test_a_box_that_ran_a_command_ends_everything_inside_and_answers_for_it"
PARKED = TEST + "::test_a_job_is_ended_without_a_stop_and_says_whether_all_of_it_was"
REAL = TEST + "::test_a_timed_out_pass_is_over_inside_its_container_before_its_work_is_kept"
STARTED = TEST + ("::test_a_box_started_as_a_jobs_is_ended_and_the_work_under_a_stale_lock_is"
                  "_pushed")
PARK = ("tests/test_nothing_an_agent_started_outlives_its_step.py"
        "::test_the_work_a_park_keeps_is_committed_once_the_job_runs_nothing")
FOREIGN = TEST + "::test_nothing_is_ended_where_process_1_is_not_the_boxs_own"

MUTATIONS = [
    ("THE FINDING: the stop reaches the `docker exec` client alone", CONTAINER,
     "            stop.inside = self._the_job_is_over\n", "            pass\n", REAL),
    ("the box never ends what runs inside (no daemon needed to see it)", CONTAINER,
     "            stop.inside = self._the_job_is_over\n", "            pass\n", ASKS),
    ("only what still carries the mark is ended", CONTAINER,
     "self._end_inside(_END_THE_JOB)",
     'self._end_inside(_END_THE_COMMAND, f"BEEVERFORGE_JOB_MARK={self.stop.mark}")', REAL),
    ("the box's own process is ended, and the container with it", CONTAINER,
     ' || [ "$pid" = "$box" ]; then continue', "; then continue", REAL),
    ("a `sleep infinity` of the job's passes for the box's own", CONTAINER,
     '[ "$pid" -lt "${box:-99999999}" ]', '[ "$pid" -gt "${box:-0}" ]', REAL),
    ("the box is started with another process 1 than the sweep accepts", CONTAINER,
     '        run_cmd += [self.image, "infinity"]\n', '        run_cmd += [self.image, "86400"]\n',
     STARTED),
    ("the container box does not say that its stop ends what it ran", CONTAINER,
     "    stop_ends_its_processes = True\n", "    stop_ends_its_processes = False\n", STARTED),
    ("processes of another namespace are ended", CONTAINER,
     "echo \"its process 1 is not the box's own\"; exit 3 ;; esac", ";; esac", FOREIGN),
    ("what the container answered is not read", CONTAINER,
     "        return not left\n", "        return True\n", ASKS),
    ("the window drops what the inside answered", STOPPING,
     "            self.kill_clean = self.kill_clean and ended\n            self._keeping",
     "            self._keeping", WINDOW),
    ("a stop that keeps nothing waits for the container", STOPPING,
     "            inside = self.inside if self.keep else None\n",
     "            inside = self.inside\n", PERSON),
    ("a person's stop that arrives meanwhile is not heard", STOPPING,
     "            self._keeping = self.keep\n", "            self._keeping = True\n", PERSON),

    # ── the park beside an agent that could not be ended ─────────────────────────────────────
    ("THE FINDING: a park commits beside the agent", MACHINE,
     "ended = stop is not None and stop.end_the_job()", "ended = stop is not None",
     PARK + "[True]"),
    ("a park that could not confirm it says the job was ended", MACHINE,
     "            if ended:\n                where = f\"Everything",
     "            if True:\n                where = f\"Everything", PARK + "[False]"),
    ("a commit that can be half written is not said to be", MACHINE,
     '            elif self._preserve_outcome not in ("nothing-written", "not-committed"):\n',
     "            elif False:\n", PARK + "[False]"),
    ("a park leaves the lock of the git it killed", MACHINE,
     "            self._clear_the_lock_a_killed_git_left(ws)  # left as it is when not proven "
     "stale\n", "", PARK + "[True]"),
    ("ending the job asks nothing inside the container", STOPPING,
     "        ended = self.inside is None or self.inside()\n", "        ended = True\n", PARKED),
    ("ending the job drops what the container answered", STOPPING,
     "            self.kill_clean = self.kill_clean and ended\n"
     "            return self.kill_clean\n", "            return self.kill_clean\n", PARKED),
]
