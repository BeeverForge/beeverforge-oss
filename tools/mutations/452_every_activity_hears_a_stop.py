"""#452: a stop reaches every activity that does a job's work, and the task on a remote box.

The shipped gap was five activities that ran a job's work through `_heartbeat_while` with no stop,
and a remote task nobody ended. Each row undoes one call: the stop an activity hands its loop, the
runner that hears it, each step on the forge that asks it, the end of the remote task and the two
cases it must not end, and the keep of a repair that ran past its time limit.
"""

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
MACHINE = "beeverforge/orchestrator/machine.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
VOICE = "beeverforge/techlead/voice.py"
BOXED = "beeverforge/runtime/boxed_job.py"
DOCS = "docs/configuration.md"

TEST = "tests/test_every_activity_hears_a_stop.py"
_LOCAL = TEST + "::test_a_stop_during_a_pass_ends_it_and_publishes_nothing"
_REMOTE = TEST + "::test_a_stop_ends_the_jobs_task_on_its_remote_box"
FORGE = TEST + "::test_the_steps_an_activity_takes_on_the_forge_itself_hear_the_stop"
GOES_ON = TEST + "::test_a_task_whose_job_goes_on_is_left_running"
UNENDED = TEST + "::test_a_task_that_could_not_be_ended_is_said"
NO_LAUNCH = TEST + "::test_a_job_already_stopped_launches_nothing"
PUSH = TEST + "::test_a_repair_stopped_during_its_pass_is_not_pushed"
WITHDRAWN = TEST + "::test_the_merge_is_withdrawn_whenever_the_stop_arrives_and_nobody_is_asked"
RED_BASE = TEST + "::test_a_stop_during_the_withdrawal_for_a_red_base_asks_nobody"
VERDICT = TEST + "::test_a_verdict_read_before_the_stop_is_not_written_after_it"
REVIEW_NOTHING = TEST + ("::test_a_re_review_writes_nothing_to_the_branch_and_only_the_verdict_"
                         "to_the_forge")
PROMOTION_LOCAL = TEST + "::test_a_job_already_stopped_promotes_nothing_on_a_local_kind"
PROMOTION_VOID = TEST + ("::test_a_stop_that_arrives_during_the_promotion_voids_what_it_handed_"
                         "back")
PROMOTION_WAIT = TEST + "::test_a_stop_ends_a_wait_for_a_pending_deploy_at_the_next_slice"
PROMOTION_SLICES = TEST + ("::test_a_wait_for_a_pending_deploy_is_cut_into_slices_a_stop_is_"
                           "heard_between")
PROMOTION_SLEEP = TEST + ("::test_a_promotion_on_a_local_kind_waits_through_the_sleep_that_hears_"
                          "a_stop")
ENGINE_BY_RUN = TEST + ("::test_the_engine_is_asked_about_the_stopped_attempts_own_run_not_a_"
                        "later_one")
EARLIER_BY_RUN = TEST + ("::test_the_earlier_attempt_ends_when_its_own_run_was_terminated_and_a_"
                         "later_run_runs")
KEPT = TEST + "::test_a_timed_out_ci_repair_keeps_its_work_with_the_merge_withdrawn_first"
NOT_PUSHED = TEST + "::test_unfinished_work_that_may_not_reach_the_pull_request_is_said"
LOST = TEST + "::test_unfinished_work_a_box_discards_is_said_lost"
PAGE = ("tests/test_one_attempt_of_a_job_works_at_a_time.py::"
        "test_the_configuration_page_scopes_the_kept_run_to_a_local_box")
NOTHING = TEST + "::test_a_timed_out_repair_that_wrote_nothing_leaves_the_pull_request_as_it_was"
CANCELLED = TEST + "::test_an_activity_cancelled_while_its_thread_waits_takes_no_step_after_it"
ENGINE = ("tests/test_a_stopped_job_ends_its_agent_and_publishes_nothing.py::"
          "test_the_runner_asks_the_engine_through_the_heartbeat_loop")
_CUT = "tests/test_a_conflict_gets_a_builder_pass_before_anybody_is_called.py::test_an_attempt"
CONFLICT = _CUT + "_that_runs_out_of_time_in_the_pass_pushes_no_half_merge"
FINISHED = _CUT + "_that_runs_out_of_time_after_the_merge_was_checked_keeps_it"


def _unheard(which: str, says: str, test: str, comma: str = "") -> tuple:
    return (f"{which} hears no stop", ACTIVITIES,
            f'        f"{{inp.project}}#{{inp.issue}} {says}", stop=Stop(), box=inp{comma}\n',
            f'        f"{{inp.project}}#{{inp.issue}} {says}"{comma}\n', test)


MUTATIONS = [
    _unheard("a CI repair", "ci-repair", _LOCAL + "[ci-repair]"),
    _unheard("an adjust pass", "adjust", _LOCAL + "[adjust]"),
    _unheard("a re-review", "re-review", _LOCAL + "[re-review]"),
    _unheard("a conflict pass", "conflict", _LOCAL + "[conflict]"),
    _unheard("the staging phase", "staging", _REMOTE + "[staging]", ","),
    _unheard("the release phase", "release", _REMOTE + "[release]", ","),
    ("a job's own run does not name its remote box", ACTIVITIES,
     "        stop=stop, box=inp,\n", "        stop=stop,\n", _REMOTE + "[run]"),
    ("the work is not handed the stop its loop hears", ACTIVITIES,
     "        _THE_STOP.set(stop)\n", "", _LOCAL + "[ci-repair]"),
    ("the repair's runner is not told of the stop", ACTIVITIES,
     "        passed = _hearing_the_stop(build_runner(\n", "        passed = (build_runner(\n",
     _LOCAL + "[ci-repair]"),
    ("the re-review's runner is not told of the stop", ACTIVITIES,
     "        return _hearing_the_stop(build_runner(\n", "        return (build_runner(\n",
     _LOCAL + "[re-review]"),
    ("the conflict pass's runner is not told of the stop", ACTIVITIES,
     "        runner = _hearing_the_stop(build_runner(\n", "        runner = (build_runner(\n",
     _LOCAL + "[conflict]"),
    ("a conflict pass in a remote box is built without the stop", BOXED,
     "        stop=Stop(), **_of_the_change(cfg),\n    ).settle_a_conflict(",
     "        **_of_the_change(cfg),\n    ).settle_a_conflict(",
     TEST + "::test_a_new_pass_cannot_be_written_without_the_stop"),

    # ── the steps on the forge ──
    ("a conflict pass pushes the branch after the stop", MACHINE,
     '            self._unless_stopped("publish_branch after a rebase")\n', "",
     TEST + "::test_a_conflict_pass_merges_nothing_after_the_stop"),
    ("a repair is pushed after the stop", MACHINE,
     'self._unless_stopped("publish_branch after a repair")', "pass", PUSH),
    ("reviewers are asked after the stop", MACHINE,
     'self._unless_stopped("request_reviewers after a repair")', "pass", WITHDRAWN),
    ("the stop is asked before the merge is withdrawn, which then stays armed", MACHINE,
     "                    self.forge.disable_auto_merge(pr=pr_url)\n"
     '                    self._unless_stopped("request_reviewers after a repair")\n',
     '                    self._unless_stopped("request_reviewers after a repair")\n'
     "                    self.forge.disable_auto_merge(pr=pr_url)\n", WITHDRAWN),
    ("reviewers are asked after the stop, on a red base", MACHINE,
     'self._unless_stopped("request_reviewers on a red base")', "pass", RED_BASE),
    ("a verdict is written on the pull request after the stop", MACHINE,
     'self._unless_stopped("edit the pull request\'s body")', "pass", VERDICT),
    ("a re-review pushes the branch after it writes the verdict", MACHINE,
     "            self._republish_review(pr_url, review=review)\n",
     "            self._republish_review(pr_url, review=review)\n"
     "            self.sandbox.publish_branch(workspace=ws, "
     "remote_url=self.forge.push_remote())\n",
     REVIEW_NOTHING),
    ("an activity comments after the stop", ACTIVITIES,
     '    _unless_stopped("comment on the pull request")', "    pass", FORGE),
    ("failed jobs are re-run after the stop", ACTIVITIES,
     '    _unless_stopped("re-run the failed jobs")\n', "", FORGE),
    ("failed jobs are re-run after the pass and the stop", ACTIVITIES,
     '    _unless_stopped("re-run the failed jobs after the pass")\n', "", FORGE),

    # ── the remote box ──
    ("THE FINDING: a stopped job's remote task is not ended", ACTIVITIES,
     "    await _end_the_remote_box(box, detail, details)\n", "", _REMOTE + "[run]"),
    ("a worker's shutdown ends a task whose job goes on", ACTIVITIES,
     '    if box is None or not (getattr(details, "not_found", False)\n'
     '                           or getattr(details, "cancel_requested", False)):\n',
     "    if box is None:\n", GOES_ON + "[deploy]"),
    ("a task that could not be ended breaks the stop and is not said", ACTIVITIES,
     "    except Exception as exc:  # noqa: BLE001 — see the docstring; a timeout is one of them\n",
     "    except TimeoutError as exc:\n", UNENDED),
    ("a stopped job launches its task", ACTIVITIES,
     '    _unless_stopped("launch on the remote box")\n', "", NO_LAUNCH),
    # ── a promotion on this machine (#1438): nothing ends it from outside, so it listens ──
    ("a stopped job starts a promotion on this machine", ACTIVITIES,
     '        _unless_stopped("promote on this machine")\n', "", PROMOTION_LOCAL),
    ("the result of a promotion is applied after the stop", ACTIVITIES,
     '    _unless_stopped("apply what the promotion handed back")  # the job was stopped: it is void\n',
     "", PROMOTION_VOID),
    ("the wait for a pending deploy does not listen for the stop", ACTIVITIES,
     '        _unless_stopped("wait for the stage")\n', "", PROMOTION_WAIT),
    ("the wait for a pending deploy is one sleep the stop cannot interrupt", ACTIVITIES,
     "        time.sleep(min(left, _STOP_LISTENED_FOR_EVERY))\n", "        time.sleep(left)\n",
     PROMOTION_SLICES),
    ("the promotion on this machine waits with the plain sleep", ACTIVITIES,
     "    runner.sleep = _sleeps_hearing_the_stop\n", "", PROMOTION_SLEEP),
    ("what a stopped task handed back is applied to the card", ACTIVITIES,
     '    _unless_stopped("apply what the remote box handed back")'
     '  # its task was ended, or is void\n', "", _REMOTE + "[run]"),
    ("an attempt that is over still takes the step that applies what its box handed back",
     ACTIVITIES, "        return activity.is_cancelled()\n", "        return False\n",
     CANCELLED),
    ("the engine is asked about the workflow id only, not the attempt's run", ACTIVITIES,
     "            handle = client.get_workflow_handle(info.workflow_id, "
     "run_id=info.workflow_run_id)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     "            handle = client.get_workflow_handle(info.workflow_id, run_id=None)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     ENGINE),
    ("the stopped attempt's engine answer reads a later run of the same workflow id", ACTIVITIES,
     "            handle = client.get_workflow_handle(info.workflow_id, "
     "run_id=info.workflow_run_id)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     "            handle = client.get_workflow_handle(info.workflow_id)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     ENGINE_BY_RUN),
    ("the earlier attempt is not seen as stopped by asking about a later run", ACTIVITIES,
     "            handle = client.get_workflow_handle(info.workflow_id, "
     "run_id=info.workflow_run_id)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     "            handle = client.get_workflow_handle(info.workflow_id)\n"
     "            asked = asyncio.run_coroutine_threadsafe(handle.describe(), loop)\n",
     EARLIER_BY_RUN),
    ("the workflow cancels the read it leaves behind while the job goes on", WORKFLOW,
     "            over.cancel()\n", "            work.cancel()\n",
     TEST + "::test_the_workflow_cancels_no_jobs_work_activity_while_the_job_goes_on"),

    # ── a repair that ran past its time limit ──
    ("a timed-out repair keeps nothing", MACHINE,
     "            self._keep_what_the_attempt_wrote(ticket, ws, at=at)\n", "", KEPT),
    ("it is pushed under an armed merge", MACHINE,
     "                self.forge.disable_auto_merge(pr=at.pr_url)\n",
     "                pass\n", KEPT),
    ("it is pushed although the merge could not be withdrawn", MACHINE,
     '                why = "armed"\n',
     "                return True\n", NOT_PUSHED + "[ci-repair-True-could not be withdrawn]"),
    ("a person's unfinished pass is pushed", MACHINE,
     "        if not at.human:\n", "        if True:\n",
     NOT_PUSHED + "[adjust-False-gates did not run]"),
    ("a kept local branch is not said to need pushing before a resume", VOICE,
     '              "`{kept}` on this worker; push it to the forge by hand before resuming, '
     'because a "\n',
     '              "`{kept}` on this worker; keep it there, because a "\n', NOT_PUSHED),
    ("unfinished work the box discards is not said lost", MACHINE,
     '        if kept is None:\n'
     '            where = self._say("job.repair-timed-out.lost")\n'
     "        else:\n"
     '            where = self._say("job.repair-timed-out.local", branch=ws.branch, kept=kept)\n',
     '        where = "" if kept is None else self._say("job.repair-timed-out.local", '
     "branch=ws.branch,\n"
     "                                                  kept=kept)\n", LOST),
    ("the page promises a kept timed-out repair on a remote box too", DOCS,
     "A CI repair on a local box that ran past its time limit is not a stop",
     "A CI repair that ran past its time limit is not a stop", PAGE),
    ("the page does not say nothing is pushed when the merge cannot be withdrawn", DOCS,
     "with the automatic merge withdrawn first; nothing is pushed if it cannot\nbe withdrawn.",
     "with the automatic merge withdrawn first.", PAGE),
    ("the old verdict stands undated over the kept work", MACHINE,
     "                        self._republish_review(at.pr_url, review=None)  # about another head "
     "(#187)\n", "                        pass\n", KEPT),
    ("a pass that wrote nothing withdraws the merge", MACHINE,
     "        if at.head_before and self._head(ws) == at.head_before:\n", "        if False:\n",
     NOTHING),
    ("a merge with its conflicts marked is kept and pushed", MACHINE,
     "                if tip and not merge_conflict.put_back(self.sandbox, ws, tip):\n",
     "                if False:\n", CONFLICT),
    ("the pass on a conflict does not say where it started from", MACHINE,
     "        self._before_the_merge = tip  # where an attempt that runs out of time in here goes "
     "back to\n", "", CONFLICT),
    ("a merge that could not be undone is pushed", MACHINE,
     '                    raise RuntimeError("the merge under way could not be undone")\n',
     "                    pass\n", CONFLICT + "_that_cannot_be_undone"),
    ("a merge that was finished and checked is undone", MACHINE,
     "        ws.base_commit = started.base_sha  # the change is now this branch against the new "
     "base\n"
     '        self._before_the_merge = ""\n',
     "        ws.base_commit = started.base_sha  # the change is now this branch against the new "
     "base\n", FINISHED),
    # RETIRED 2026-12-20: a pass over an open pull request that met its usage limit pushes nothing
    # (#449), so there is no kept work a later keep could drop by putting the tree back.
]
