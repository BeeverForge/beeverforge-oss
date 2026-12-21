"""A pull request that conflicts after it opened gets the merge step's pass before a person (#1303)
— proven by breaking it.

THE CLAIMS. The watch asks for the pass, within its bound, and a job already parked on the old
question keeps it. Nothing unread is pushed under an armed merge, the watch merges no head the pass
did not say it read, and the merge is asked for only where the machine merges. The card's own tests
are still there, the description says what is true now, and a box runs the pass it was launched for.
"""

TEST = "tests/test_the_merge_watch_gives_a_conflict_a_pass.py"

WATCH = "beeverforge/runtime/temporal/workflow.py"
MACHINE = "beeverforge/orchestrator/machine.py"
PASS = "beeverforge/orchestrator/conflict_pass.py"
BOX = "beeverforge/runtime/boxed_job.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("a conflict parks for a person at once", WATCH,
     "                    if conflicts < _CONFLICT_PASS_MAX and workflow.patched(_A_CONFLICT",
     "                    if False and workflow.patched(_A_CONFLICT"),

    ("the passes have no bound", WATCH, "_CONFLICT_PASS_MAX = 2\n", "_CONFLICT_PASS_MAX = 10**6\n"),

    ("a job parked before this is given the pass on a replay", WATCH,
     "workflow.patched(_A_CONFLICT_GETS_A_PASS):\n", "True:\n"),

    ("a pass that paused counts as one made", WATCH,
     "                            conflicts -= 1\n", "                            conflicts += 1\n"),

    ("two launches share one number", WATCH,
     "        self._conflict_runs += 1\n", "        self._conflict_runs = 1\n"),

    ("a resume after a pass that settled nothing builds the card again", WATCH,
     "comes back to this watch\n                            "
     "self._refused_merge = result if rep.merge_refused else None\n",
     "comes back to this watch\n                            self._refused_merge = None\n"),

    ("the watch merges a head the pass did not say it read", WATCH,
     " = merges and rep.auto_merge, False\n", " = merges, False\n"),

    ("a head pushed before the limit is read by nobody", WATCH,
     "                        if rep.code_changed and rep.review is None:\n",
     "                        if False:\n"),

    ("the description is refreshed from the reading before the pass", WATCH,
     "            result.review, result.validations = rep.review, list(rep.validations)\n", ""),

    ("a cancelled job goes on to another pass", WATCH,
     "            if is_cancelled_exception(exc) or _the_job_lost_its_worker(exc):\n",
     "            if _the_job_lost_its_worker(exc):\n"),

    ("a pass whose worker went is a pass that broke", WATCH,
     "            if is_cancelled_exception(exc) or _the_job_lost_its_worker(exc):\n",
     "            if is_cancelled_exception(exc):\n"),

    ("the armed merge stands while an unread head is pushed", MACHINE,
     "            if watched and (said := self._withdrew_the_merge(pr)):\n",
     "            if False and (said := self._withdrew_the_merge(pr)):\n"),

    ("the machine merges what a person was to merge", PASS,
     "        if held is None and auto and (pushed or in_turn):\n",
     "        if held is None and (pushed or in_turn):\n"),

    ("a pass that was read again leaves the merge unarmed", PASS,
     "        if held is None and auto and (pushed or in_turn):\n", "        if False:\n"),

    ("a person's pull request holds because the policy does not merge it", MACHINE,
     "        theirs = watched and not result.auto_merge  #", "        theirs = False  #"),

    ("the tests the card added may go", PASS,
     "        job._census_before = tuple(t for t in job._inventory if in_the_file(t)[0] not in mine)",
     "        pass"),

    ("a pause in the review hides that the card's tests are gone", MACHINE,
     "        if gone and held is not None and held.state is JobState.PAUSED:\n",
     "        if False:\n"),

    ("the description is written again from what this job knows", MACHINE,
     "        elif watched:  # its description", "        elif False:  # its description"),

    ("a pass that pushed nothing is built again on a resume", PASS,
     "\"code_changed\": pushed, \"merge_refused\": True}",
     "\"code_changed\": pushed, \"merge_refused\": False}"),

    ("a guard-refused hold that pushed is built again on a resume", PASS,
     "\"code_changed\": pushed, \"merge_refused\": True}",
     "\"code_changed\": pushed, \"merge_refused\": not pushed}"),

    ("a run whose worker went is done again as the first one", WATCH,
     "                        attempt += 1 if step else 0  # a launcher starts this one, not the last\n",
     "                        attempt += 0  # a launcher starts this one, not the last\n"),

    ("the park after the second loss reads as a failure of the job", WATCH,
     "                if lost_in_a_row > 1:\n", "                if False:\n"),

    ("a box runs the repair whose flag it also carries", BOX,
     "        elif os.environ.get(\"BEEVERFORGE_CONFLICT\"):\n", "        elif False:\n"),

    ("a remote box is not told who merges", ACTIVITIES,
     "\"BEEVERFORGE_CONFLICT\": \"auto\" if inp.auto else \"person\"",
     "\"BEEVERFORGE_CONFLICT\": \"auto\""),

    ("the passes are given again to a watch another worker goes on with", WATCH,
     "            self._bounds = (deadline, attempts, pause_resumes, rebases, conflicts)\n",
     "            self._bounds = (deadline, attempts, pause_resumes, rebases, 0)\n"),

    ("the watch merges a head pushed by a pass whose worker went", WATCH,
     "                self._merged_by_the_machine, result.auto_merge = merges, auto and in_turn\n",
     ""),

    ("a pass made again leaves the merge to a person", WATCH,
     "        merges = bool(result.auto_merge) or self._merged_by_the_machine\n",
     "        merges = bool(result.auto_merge)\n"),

    ("a pass whose agent still runs fails the step", PASS,
     "    except AgentStillRunning as exc:", "    except ZeroDivisionError as exc:"),

    ("the job's own merge pushes what such a pass left", MACHINE,
     "        except AgentStillRunning as exc:  # and its",
     "        except ZeroDivisionError as exc:  # and its"),
]
