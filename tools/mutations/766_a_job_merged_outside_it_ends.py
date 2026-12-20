"""#766: a job whose pull request was merged or closed outside it ends at its next pass, and a person
can always end a job, wherever it waits and wherever its card is.

THREE CLAIMS:

  1. **The next pass ends it.** The workflow remembers the pull request its results named; before a
     pass runs again it reads it, and merged or closed it ends the job — settled, with a note naming
     the pull request and who ended it — instead of running the agent on it. A close seen by the
     merge watch ends the job instead of parking it. The box's rebase holds name their pull request,
     or there is nothing to read.
  2. **A card the door would not move does not stop an ending.** `skip`, `discard` and `stop` end
     the job in the engine alone when the card is delivered, in the backlog or off the board, and
     say where the card was left — but a card that could not be READ still goes through the door.
  3. **A refusal names what works.** `skip` on a job that is not parked names `stop`, or the gate's
     own verbs.

WHAT IS NOT A ROW HERE. Removing the two `workflow.patched` markers cannot be shown red by anything
in this repository: they change only what a replay of a pre-patch history does, and every engine
the suite starts begins from an empty history (as `a_resume_re_enters_the_merge.py` says of its own).
`pr_ended_by` the activity is mocked by every workflow test; its forge reads are cut below.
"""

TEST = "tests/test_a_job_whose_pull_request_was_merged_outside_it_ends.py"

WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
MACHINE = "beeverforge/orchestrator/machine.py"
GITHUB = "beeverforge/adapters/forge/github.py"
CATALOG = "beeverforge/actions/catalog.py"
VIEW = "beeverforge/runtime/temporal/view.py"

_WF = TEST + "::"
MERGED = _WF + "test_a_resume_after_the_pull_request_merged_outside_ends_the_job"
CLOSED = _WF + "test_a_resume_after_the_pull_request_was_closed_outside_ends_the_job"
WATCH = _WF + "test_a_pull_request_closed_during_the_merge_watch_ends_the_job_without_a_park"

HOLD = "tests/test_a_hold_at_the_merge_names_its_pull_request.py"
_HOLD = HOLD + "::"
REBASED = _HOLD + "test_a_hold_after_the_rebase_names_the_pull_request"
MERGED_BY = _HOLD + "test_github_names_who_merged_a_pull_request"

AZURE = "beeverforge/adapters/forge/azure_devops.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
TABLE = "beeverforge/lifecycle/table.py"
BOT_NOTE = _WF + "test_the_merged_note_says_outside_the_job_only_when_it_was"
AZURE_BY = ("tests/test_a_hold_at_the_merge_names_its_pull_request.py::"
            "test_azure_devops_names_who_completed_or_abandoned_a_pull_request")
FACTORY = ("tests/test_a_hold_at_the_merge_names_its_pull_request.py::"
           "test_the_activity_says_whether_the_factory_merged_it")
SETTLED_IN_DONE = "tests/test_a_skipped_job_leaves_a_delivered_card_in_done.py"
_END = "tests/test_a_person_can_always_end_a_job.py::"
ENDS = _END + "test_the_action_for_where_the_job_waits_ends_it"
NAMES_STOP = _END + "test_skip_on_a_running_job_names_stop"
NO_LOOP = _END + "test_no_refusal_names_an_action_that_refuses_in_turn"
ONLY_THOSE = _END + "test_only_the_places_766_is_about_end_a_job_without_the_door"
UNREAD = ("tests/test_a_parked_job_whose_card_left_the_board_can_be_skipped.py::"
          "test_a_card_that_cannot_be_read_is_not_taken_for_one_that_left")

MUTATIONS = [
    # ── 1. the next pass ends it ──────────────────────────────────────────────────────────────
    ("a resume runs the agent again on a pull request a person already merged", WORKFLOW,
     # RE-PINNED 2026-12-14: an ending already seen is acted on whatever the marker says
     "                if result is None and self._job_pr and (self._pr_end or workflow.patched(",
     "                if False and (self._pr_end or workflow.patched(", MERGED),

    ("the workflow forgets the pull request its results named, so it has nothing to read",
     WORKFLOW,
     "            if result.pr_url:\n                self._job_pr = result.pr_url\n",
     "            if False:\n                self._job_pr = result.pr_url\n", MERGED),

    ("a pull request closed outside the job is read as open, and the job runs again", WORKFLOW,
     '        if status not in ("merged", "closed"):\n',
     '        if status != "merged":\n', CLOSED),

    ("the job ends on a merge made outside it and the card is not settled", WORKFLOW,
     "        note = after_merge.watching_a_deploy(cfg) if cfg else after_merge.NOTHING_FOLLOWS\n"
     "        await self._settle(params, JobState.DONE, note)\n",
     "        note = after_merge.watching_a_deploy(cfg) if cfg else after_merge.NOTHING_FOLLOWS\n"
     "        pass\n", MERGED),

    ("the note does not say who merged the pull request", WORKFLOW,
     '        by = f" by {who}" if who else " by an account the forge does not name"\n',
     '        by = ""\n', MERGED),

    ("the factory's own auto-merge is said to be a merge made outside the job", WORKFLOW,
     '        when = ", outside this job," if mine is False else " while the job waited,"\n',
     '        when = ", outside this job,"\n', BOT_NOTE),

    ("the note no longer says the merge was the factory's own account", WORKFLOW,
     "        if mine is True:\n            by += ", "        if False:\n            by += ", BOT_NOTE),

    ("the activity never says whether the factory's account merged it", ACTIVITIES,
     '    return {"who": who, "by_the_factory": (who.lower() == login) if who and login else '
     'None}',
     '    return {"who": who, "by_the_factory": None}', FACTORY),

    ("a pull request closed during the merge watch parks the job for a person again", WORKFLOW,
     "                if workflow.patched(_A_CLOSE_ENDS_THE_WATCH):\n",
     "                if False:\n", WATCH),

    ("the rebase-conflict hold no longer names its pull request", MACHINE,
     'f"settle it\\n\\n{tried}{said}{shown}{why}", JobState.ON_HOLD, branch=branch,\n'
     '                pr_url=pr, hold_cause=cause, starts_over=starts_over,',
     'f"settle it\\n\\n{tried}{said}{shown}{why}", JobState.ON_HOLD, branch=branch,\n'
     '                hold_cause=cause, starts_over=starts_over,', REBASED),

    # RE-PINNED 2026-12-20: the park now names the gate and its tests and declares its cause
    ("the hold after a rebase whose gates failed no longer names its pull request", MACHINE,
     "            JobState.ON_HOLD, branch=branch, pr_url=pr,\n"
     "            hold_cause=PROJECT if absent else _cause_at_the_merge(said),\n",
     "            JobState.ON_HOLD, branch=branch,\n"
     "            hold_cause=PROJECT if absent else _cause_at_the_merge(said),\n", REBASED),

    # re-pinned 2026-12-15: `closedBy` is read through `_identity_named`, then read again
    ("Azure DevOps never says who completed or abandoned a pull request", AZURE,
     '        who = _identity_named(data.get("closedBy"))\n',
     '        who = ""\n', AZURE_BY),

    ("Azure DevOps names whoever last touched an active pull request", AZURE,
     '        if status not in ("completed", "abandoned"):\n',
     "        if False:\n", AZURE_BY),

    # re-pinned 2026-12-15: a close without a merge is named by its event after this
    ("GitHub never says who merged a pull request", GITHUB,
     '        merged = str(((data or {}).get("mergedBy") or {}).get("login") or "")\n',
     '        merged = ""\n', MERGED_BY),

    # ── 2. a card the door would not move does not stop an ending ─────────────────────────────
    ("skip sends a card in Done or the backlog through the door again, which refuses it", CATALOG,
     "    if _the_door_does_not_take(seen, CardEvent.SKIPPED):\n",
     "    if False:\n", ENDS),

    ("discard refuses a job at its merge gate whose card is delivered", CATALOG,
     "    if _the_door_does_not_take(seen, CardEvent.DISCARDED):\n",
     "    if False:\n", ENDS),

    ("stop refuses a running job whose card is delivered", CATALOG,
     "    if _the_door_does_not_take(seen, CardEvent.STOPPED):\n",
     "    if False:\n", ENDS),

    # A card that could not be read has no place (`state` None), and the table refuses none of
    # these events there, so it goes through the door without a guard of its own — the cut of
    # one survived (2026-12-01), and the guard was removed as dead. #46's own test still holds it:
    ("a card back in TO-DO is left there, where the poller picks it up as a new job", CATALOG,
     '    if getattr(seen.state, "value", "") != "todo":\n        return _left_where_it_is(seen, '
     'issue)\n',
     '    if True:\n        return _left_where_it_is(seen, issue)\n', ENDS),

    ("the engine-only ending reaches every place the table refuses, not only #766's", CATALOG,
     '    return (getattr(seen.state, "value", "") in _LEFT_AS_IT_IS\n',
     "    return (True\n", ONLY_THOSE),

    ("a stop that ends the job without the door leaves its journal one event short", CATALOG,
     "        await asyncio.to_thread(_journal_the_stop, found, issue, by=by, why=why)\n",
     "", ENDS),

    ("a discard under a delivered card claims a close of a pull request that may have merged",
     CATALOG,
     '        if getattr(seen.state, "value", "") == "delivered":\n', "        if False:\n", ENDS),

    ("a skip settled on a delivered card moves it out of Done", TABLE,
     "    CardEvent.SKIPPED: frozenset({State.RUNNING, State.WAITING_ON_A_PERSON}),\n",
     "    CardEvent.SKIPPED: frozenset({State.RUNNING, State.WAITING_ON_A_PERSON, "
     "State.DELIVERED}),\n", SETTLED_IN_DONE),

    ("a card that could not be read is taken for one the door would not move", CATALOG,
     "            and allowed(seen.state, event, open_card=seen.open) is not None)\n",
     "            or True)\n", UNREAD),

    ("the ending no longer says where the card was left", CATALOG,
     '    return f"Its card is {where}, and was left there."\n',
     '    return ""\n', ENDS),

    # ── 3. a refusal names what works ─────────────────────────────────────────────────────────
    ("a parked job's refusal sends a person to `discard`, which refuses in turn", CATALOG,
     '    "awaiting_action": ("a person\'s decision", "resume` or `skip"),',
     '    "awaiting_action": ("a person\'s decision", "resume`, `skip` or `discard"),', NO_LOOP),

    ("skip on a running job says only that there is nothing to skip", CATALOG,
     'if action == "skip" and isinstance(exc, tv.NotParked) else "")',
     'if False else "")', NAMES_STOP),

    ("the engine's not-parked refusal loses its own type, so nothing names what ends the job", VIEW,
     '        raise NotParked("job is not parked',
     '        raise RuntimeError("job is not parked', NAMES_STOP),

    ("a running job is not named as one `stop` ends", CATALOG,
     '            return " It is running and waits on nobody — `stop` ends it."\n',
     '            return ""\n', NAMES_STOP),
]
