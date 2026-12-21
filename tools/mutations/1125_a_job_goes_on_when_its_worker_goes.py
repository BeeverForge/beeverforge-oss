"""Proven by breaking it — a job whose worker went away goes on, and does not park on it (#1125).

Every install restarts the worker, and the card whose run it held parked as if it had failed.

  1. The step that lost its worker is done again: the run as it was, or the open pull request with
     the bounds it had and what a person had asked for.
  2. The second such end in a row parks and names the cause. Two that are not in a row do not.
  3. Everything else parks as it did, and a job in flight when this is installed replays.
"""

TEST = "tests/test_a_job_goes_on_when_its_worker_goes.py"

W = "beeverforge/runtime/temporal/workflow.py"
ACTS = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── 1: the step again ─────────────────────────────────────────────────────────────────────
    ("a job parks when its worker goes, as it did", W,
     "                if (step or watched is not None) and _the_job_lost_its_worker(exc) \\\n",
     "                if False and _the_job_lost_its_worker(exc) \\\n"),
    ("a watch that lost its worker parks", W,
     "                if (step or watched is not None) and _the_job_lost_its_worker(exc) \\\n",
     "                if step and _the_job_lost_its_worker(exc) \\\n"),
    ("a watch that lost its worker runs the builder again", W,
     "                        resume_into_merge, result = watched, None\n",
     "                        resume_into_merge, result = None, None\n"),
    ("a re-review done again is answered by the one that was lost", W,
     "                                change=params.change,\n"
     "                                done_again=self._done_again,\n",
     "                                change=params.change,\n"),
    ("a filing that lost its worker is taken for the watch before it", W,
     "        except Exception as exc:  # noqa: BLE001 — a filing that could not run is one that",
     "        except ZeroDivisionError as exc:  # noqa: BLE001 — a filing that could not run is"),
    ("what a person asked for goes with the worker", W,
     "            self._held_pass, self._review_passes, self._adjust_passes = self._in_hand\n", ""),
    ("an answer is dropped when its worker goes while the seal is checked", W,
     "                        gate.get(\"seal\") or \"\", keep_on_a_lost_worker=True)\n",
     "                        gate.get(\"seal\") or \"\")\n"),
    ("a seal check that lost its worker keeps the answer but stops the job", W,
     "                    if self._gate is None:\n"
     "                        self._gate = gate  # the next worker checks the same answer"
     " (#1125)\n",
     "                    pass\n"),
    ("a review re-run that lost its worker parks the job on a person", W,
     "                if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):\n"
     "                    raise  # the worker went, not the forge: "
     "the next one runs this step again\n",
     ""),
    ("a new head read that lost its worker leaves it unread", W,
     "            if _the_job_lost_its_worker(exc) and workflow.patched(_A_JOB_GOES_ON):\n"
     "                raise  # the worker went, not the read: the next one reads the same head\n",
     ""),
    ("a pass that was lost is counted as made", W,
     "self._held_pass, self._review_passes, self._adjust_passes = self._in_hand\n",
     "self._held_pass = self._in_hand[0]\n"),
    ("the second run is the first one to a launcher", W,
     "                        attempt += 1 if step else 0", "                        attempt += 0"),
    ("the decision and the handle are spent by the run that was lost", W,
     "                    step = \"run\"\n",
     "                    step, kept = \"run\", resume_handle\n"
     "                    resume_handle = None if lost_in_a_row else kept\n"),
    ("an answer whose watch has ended is acted on again", W,
     "            self._in_hand = self._bounds = None     # an",
     "            self._bounds = None     # an"),
    ("a watch that goes on has its repairs again", W,
     "            deadline, attempts, pause_resumes, rebases, conflicts = self._bounds_kept\n",
     "            deadline = self._bounds_kept[0]\n"),
    ("a watch that goes on starts its deadline again", W,
     "            deadline, attempts, pause_resumes, rebases, conflicts = self._bounds_kept\n",
     "            _, attempts, pause_resumes, rebases, conflicts = self._bounds_kept\n"),
    ("the pass done again says it is the first", W,
     "        self._done_again += 1\n", ""),
    ("a launcher answers the pass done again with the task that was lost", ACTS,
     '    return f"{name}-w{inp.done_again}" if inp.done_again else name\n', "    return name\n"),

    # ── 2: in a row ───────────────────────────────────────────────────────────────────────────
    ("it goes on for ever", W,
     "                    if lost_in_a_row == 1:\n", "                    if lost_in_a_row:\n"),
    ("a run that finished between does not count", W,
     '                    step, lost_in_a_row = "", 0\n', '                    step = ""\n'),
    ("a watch that ended by itself does not count", W,
     'trying the merge again"))\n                    lost_in_a_row = 0\n',
     'trying the merge again"))\n'),
    ("a watch of days is the same row", W,
     "workflow.now() - began > _A_WATCH_THAT_HELD:\n", "False:\n"),
    ("the park after the second reads as a failure of the job", W,
     "                if lost_in_a_row > 1:\n", "                if False:\n"),

    # ── 3: the rest ───────────────────────────────────────────────────────────────────────────
    ("a harness error is run again", W,
     "    return (isinstance(exc, ActivityError) and not isinstance(exc.cause, TimedOut)\n"
     "            and _the_worker_went_away(exc))\n",
     "    return isinstance(exc, ActivityError) and not isinstance(exc.cause, TimedOut)\n"),
    ("a worker that fell silent is taken for one that stopped", W,
     "    return (isinstance(exc, ActivityError) and not isinstance(exc.cause, TimedOut)\n",
     "    return (isinstance(exc, ActivityError)\n"),
    ("a job somebody cancelled is run again", W,
     "        return task is None or task.cancelling() == 0\n", "        return True\n"),
    ("an activity cancelled while its job goes on is not run again", W,
     "    if is_cancelled_exception(cause):\n"
     "        task = asyncio.current_task()\n"
     "        return task is None or task.cancelling() == 0\n",
     "    if is_cancelled_exception(cause):\n"
     "        return False\n"),
    ("a job in flight is changed under its history", W,
     "                        and workflow.patched(_A_JOB_GOES_ON):\n",
     "                        and True:\n"),
    ("the post-merge tail is inside the lost-worker handler", W,
     "            break  # resolved (merged / pr_open) → deploy-watch + promotion below\n",
     "            pass  # resolved (merged / pr_open) → deploy-watch + promotion below\n",
     "tests/test_a_job_goes_on_when_its_worker_goes.py"
     "::test_no_post_merge_step_runs_inside_the_lost_worker_handler"),
]
