"""#506: a stop ends the job's processes inside its container before the job keeps its work.

The shipped gap was a kill that reached the `docker exec` client alone. Each row undoes one part:
the box that never asks, the window that does not wait for it or drops its answer, the sweep that
misses a process without the mark, and the guard against another process namespace. The rows on a
container need a Docker daemon.
"""

CONTAINER = "beeverforge/adapters/sandbox/container.py"
STOPPING = "beeverforge/adapters/sandbox/stopping.py"

TEST = "tests/test_a_stop_ends_what_runs_in_the_container.py"
WINDOW = TEST + "::test_the_window_opens_once_the_inside_is_ended_and_says_whether_it_was"
PERSON = TEST + "::test_a_persons_stop_asks_nothing_inside_and_one_that_arrives_meanwhile_keeps_nothing"
ASKS = TEST + "::test_a_box_that_ran_a_command_ends_everything_inside_and_answers_for_it"
REAL = TEST + "::test_a_timed_out_pass_is_over_inside_its_container_before_its_work_is_kept"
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
     '    [ "$line" = sleepinfinity ] && continue\n', "", REAL),
    ("processes of another namespace are ended", CONTAINER,
     "echo \"its process 1 is not the box's own\"; exit 3 ;; esac", ";; esac", FOREIGN),
    ("what the container answered is not read", CONTAINER,
     "        return not left\n", "        return True\n", ASKS),
    ("the window drops what the inside answered", STOPPING,
     "            self.kill_clean = self.kill_clean and ended\n", "", WINDOW),
    ("a stop that keeps nothing waits for the container", STOPPING,
     "            inside = self.inside if self.keep else None\n",
     "            inside = self.inside\n", PERSON),
    ("a person's stop that arrives meanwhile is not heard", STOPPING,
     "            self._keeping = self.keep\n", "            self._keeping = True\n", PERSON),
]
