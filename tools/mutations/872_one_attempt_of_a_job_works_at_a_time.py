"""#872: a run's ceiling counts its whole pipeline, and one attempt of a job works at a time.

The shipped gap was a ceiling of one agent call and half an hour over an activity that also runs
the setup, the gates and the repairs; and an attempt the engine had given up that went on working
in the box its successor used. Each row undoes one term of the sum or one part of the wait.
"""

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
TIMEOUTS = "beeverforge/adapters/sandbox/timeouts.py"
DOCS = "docs/configuration.md"

TEST = "tests/test_one_attempt_of_a_job_works_at_a_time.py"
SUM = TEST + "::test_the_ceiling_is_the_sum_of_the_walls_the_run_really_gives_its_steps"
ENDS = TEST + "::test_an_earlier_attempt_ends_and_keeps_its_work_before_a_new_one_starts"
TOLD = TEST + "::test_an_attempt_already_told_is_waited_for_and_not_told_again"
STOPPED = TEST + "::test_a_stopped_jobs_attempt_keeps_nothing_when_the_card_starts_again"
REFUSES = TEST + "::test_an_attempt_that_will_not_end_refuses_the_new_one_by_name"
OTHER = TEST + "::test_another_card_waits_for_nobody"
REMOTE = TEST + "::test_a_remote_retry_takes_up_the_task_and_a_stopped_jobs_is_waited_for"

_SUM = "    return _SETUP + agent + (1 + _REPAIRS) * _GATES * _GATE + _REPAIRS * agent\n"
_WAIT = "        await _the_earlier_attempt_ends(box, detail)\n"

MUTATIONS = [
    ("THE FINDING: the ceiling counts the agent's call alone", TIMEOUTS,
     _SUM, "    return agent\n", SUM),
    ("the setup is not counted", TIMEOUTS, _SUM, _SUM.replace("_SETUP + ", ""), SUM),
    ("the repairs' validations are not counted", TIMEOUTS,
     _SUM, _SUM.replace("(1 + _REPAIRS) * ", ""), SUM),
    ("the repairs' agent calls are not counted", TIMEOUTS,
     _SUM, _SUM.replace(" + _REPAIRS * agent", ""), SUM),
    ("the launcher gives up before the pipeline it waits for", TIMEOUTS,
     "LAUNCHER_TIMEOUT = pipeline_seconds() + _BOX_OVERHEAD\n",
     "LAUNCHER_TIMEOUT = AGENT_TIMEOUT + _BOX_OVERHEAD\n", SUM),
    ("the page promises a kept run on a remote box too", DOCS,
     "A run on a local box that goes past it is ended", "A run that goes past it is ended",
     TEST + "::test_the_configuration_page_scopes_the_kept_run_to_a_local_box"),

    ("THE FINDING: a new attempt starts beside the earlier one", ACTIVITIES, _WAIT, "", ENDS),
    ("an attempt's thread is not seen at work", ACTIVITIES,
     "        fn = _at_work(box, stop, fn)\n", "",
     TEST + "::test_this_file_sees_the_loops_own_work"),
    ("an attempt is let go of when it is told, not when it ended", ACTIVITIES,
     "        if await asyncio.to_thread(earlier.over.wait, _A_LOOK):\n",
     "        if True:\n", TOLD),
    ("the earlier attempt is not told to end", ACTIVITIES,
     "    if not earlier.stop.requested:\n", "    if False:\n", ENDS),
    ("it is told as a stop, and its work is lost", ACTIVITIES,
     '        await asyncio.to_thread(earlier.stop.request, "a new attempt of its job started",\n'
     "                                keep=True)\n",
     '        await asyncio.to_thread(earlier.stop.request, "a new attempt of its job started")\n',
     ENDS),
    ("one that is keeping its work is told again", ACTIVITIES,
     "    if not earlier.stop.requested:\n", "    if True:\n", TOLD),
    ("the engine is not asked whether a person stopped the earlier attempt's job", ACTIVITIES,
     "    stopped = await asyncio.to_thread(earlier.stop.confirm) and not earlier.stop.keep\n",
     "    stopped = False\n", STOPPED),
    ("one that will not end is worked beside", ACTIVITIES,
     "    raise ApplicationError(\n        \"an earlier attempt of this job is still at work",
     "    return\n    raise ApplicationError(\n        \"an earlier attempt of this job is still "
     "at work", REFUSES),
    ("the engine tries the refused attempt again by itself", ACTIVITIES,
     'type="EarlierAttemptAtWork", non_retryable=True)', 'type="EarlierAttemptAtWork")', REFUSES),
    ("one card waits for another's", ACTIVITIES,
     '    return box.project, str(box.issue).lstrip("#")\n', '    return box.project, ""\n', OTHER),
    ("a card named with its mark is another card", ACTIVITIES,
     '    return box.project, str(box.issue).lstrip("#")\n',
     "    return box.project, str(box.issue)\n", ENDS),
    ("a remote retry ends the task it should take up", ACTIVITIES,
     "    if not stopped and installed_box_traits(box.sandbox or default_sandbox()).remote:\n",
     "    if False:\n", REMOTE),
    ("a stopped job's remote attempt is not waited for", ACTIVITIES,
     "    if not stopped and installed_box_traits(box.sandbox or default_sandbox()).remote:\n",
     "    if installed_box_traits(box.sandbox or default_sandbox()).remote:\n", REMOTE),
    ("an attempt that ended stays at work for ever", ACTIVITIES,
     "                if _AT_WORK.get(job) is mine:  # a remote retry may be at work beside it by "
     "now\n", "                if False:\n", ENDS),
]
