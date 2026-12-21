"""A job ends at its merge, and the refresh of the code map is bounded, tried again and said.

THE FIRST ROWS ARE THE LANE: the refresh back inside the job, a second merge forgotten while a
refresh runs, the rest of the tick paid for after every merge. THEN THE CAUSE: a round that begins
passes it has no time for, one pass that is never ended, an authoring that takes the whole limit and
leaves nothing to publish with. THEN WHAT RUNNING BESIDE THE NEXT JOB ASKS: a checkout of its own,
and nothing published by a refresh the engine gave up on. THEN THE FAILURE: an outcome again instead
of an error, never tried again, told with no cause. LAST, THE MERGE SEEN LATE: the quick looks of
the merge watch counted from when the gate opened, each thing that makes the pull request move left
out in turn, and the bound that keeps an untouched one slow.
"""

TEST = "tests/test_a_refresh_of_the_code_map_ends_inside_its_time.py"
LANE = "tests/test_the_lane_is_freed_at_the_merge.py"
WATCH = "tests/test_the_merge_watch_is_quick_again_when_the_pull_request_moves.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
ROUNDS = "beeverforge/knowledge/rounds.py"

MUTATIONS = [
    ("the refresh is back inside the job, between the merge and its end", WORKFLOW,
     "            on_its_own = workflow.patched(_THE_MAP_HAS_ITS_OWN_FLIGHT)\n",
     "            on_its_own = False\n", LANE),
    ("a merge that lands while a refresh runs is read by nobody", WORKFLOW,
     "            while self._merged_since:\n", "            while False:\n", LANE),
    ("a merge pays for the whole tick: the conversations and the documents too", WORKFLOW,
     # RE-PINNED (#695): the same line also ends the tick of a project nobody holds
     "        if after or refreshed == \"no-project\":\n            return refreshed ",
     "        if refreshed == \"no-project\":\n            return refreshed ", LANE),
    ("a refresh that failed is not tried again", WORKFLOW,
     "_REFRESH_RETRY = RetryPolicy(maximum_attempts=3,",
     "_REFRESH_RETRY = RetryPolicy(maximum_attempts=1,", LANE),
    ("the operators are told the map is behind with no cause", WORKFLOW,
     "                KnowledgeBehindInput(project=project, issue=after, why=why,\n",
     "                KnowledgeBehindInput(project=project, issue=after, why=\"\",\n", LANE),
    ("a refresh stopped at its limit does not say the limit nor the step", WORKFLOW,
     "    cause = exc.__cause__\n    if isinstance(cause, TimedOut):\n        where",
     "    cause = exc.__cause__\n    if False:\n        where", LANE),
    ("a round begins a pass it has no time for", "beeverforge/onboarding/concepts.py",
     "            if not round_.room_for_a_pass():\n", "            if False:\n"),
    ("what the round did not reach is blamed on the budget", "beeverforge/onboarding/renew.py",
     "        if round_ is not None and round_.ran_out:\n", "        if False:\n"),
    ("one stuck pass runs to the agent's own wall, which is hours", ROUNDS,
     "        bell.start()\n", ""),
    ("the agent pass the renewal builds is bound to no round", "beeverforge/onboarding/onboard.py",
     "        ask_fn = rounds.bounded(\n", "        ask_fn = (lambda ask, *_: ask)(\n"),
    ("the authoring takes the whole limit and leaves nothing to publish with", ROUNDS,
     "    return max(total / 2, total - _KEPT_FOR_THE_REST_SECONDS)\n", "    return total\n"),
    ("a refresh the engine gave up on publishes beside the one that replaced it", ACTIVITIES,
     "        rounds.check()                     # given up", "        # given up"),
    ("the refresh writes in the checkout the jobs' worktrees are cut from", ROUNDS,
     "    return f\"{project_name}-knowledge\"\n", "    return project_name\n"),
    ("two refreshes of one project write in one checkout", ACTIVITIES,
     "        with rounds.running(round_), rounds.alone(inp.project):\n",
     "        with rounds.running(round_):\n"),
    ("a refresh that failed completes as if it had not", ACTIVITIES,
     "    if word == \"failed\":\n", "    if False:\n"),
    ("a code repository nobody could read is a project with no code", ACTIVITIES,
     "    if repo_path is None:\n        return _not_checked_out(repo)\n",
     "    if repo_path is None:\n        return \"no-repo\"\n"),
    ("the quick looks are counted from when the gate opened, whatever happens after", WORKFLOW,
     "        self._quick_from = workflow.now()\n        return True\n", "        return True\n",
     WATCH),
    ("one marker for every move: a job already waiting is never quick again", WORKFLOW,
     "        if not workflow.patched(f\"{_IT_MOVES_SOON}-{self._moves}\"):\n",
     "        if not workflow.patched(f\"{_IT_MOVES_SOON}-1\"):\n", WATCH),
    ("a pass a person asked for pushes, and the watch stays slow", WORKFLOW,
     "        if passed.code_changed is True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n"
     "            self._it_moves_soon()\n",
     "        if passed.code_changed is True:\n"
     "            pushed = _the_head_a_pass_pushed(passed)\n"
     "            if pushed:\n"
     "                result.merge_head = pushed\n"
     "                self._the_factory_moved_the_head = False\n"
     "            else:\n"
     "                self._the_factory_moved_the_head = True\n", WATCH),
    ("a repair pushes, and the watch stays slow", WORKFLOW,
     "                if rep.code_changed:\n"
     "                    pushed = _the_head_a_pass_pushed(rep)\n"
     "                    if pushed:\n"
     "                        result.merge_head = pushed\n"
     "                        self._the_factory_moved_the_head = False\n"
     "                    else:\n"
     "                        self._the_factory_moved_the_head = True\n"
     "                    self._it_moves_soon()\n",
     "                if rep.code_changed:\n"
     "                    pushed = _the_head_a_pass_pushed(rep)\n"
     "                    if pushed:\n"
     "                        result.merge_head = pushed\n"
     "                        self._the_factory_moved_the_head = False\n"
     "                    else:\n"
     "                        self._the_factory_moved_the_head = True\n", WATCH),
    ("a merge is ordered, and the watch stays slow", WORKFLOW,
     "                    self._it_moves_soon()\n                    result.auto_merge = True\n",
     "                    result.auto_merge = True\n", WATCH),
    ("the branch is updated, and the watch stays slow", WORKFLOW,
     "                        else:\n"
     "                            self._the_factory_moved_the_head = True\n"
     "                        self._it_moves_soon()\n",
     "                        else:\n"
     "                            self._the_factory_moved_the_head = True\n"
     "                        pass\n", WATCH),
    ("a person says the conflict is cleared, and the watch stays slow", WORKFLOW,
     "                    if act == \"resume\":\n                        self._it_moves_soon()",
     "                    if act == \"resume\":\n                        pass", WATCH),
    ("a person orders the merge of a base that never settles, and the watch stays slow", WORKFLOW,
     "                                    retry_policy=_RETRY):\n"
     "                                self._it_moves_soon()\n",
     "                                    retry_policy=_RETRY):\n"
     "                                pass\n", WATCH),
    ("a forge that lands none of the machine's orders keeps the watch quick for ever", WORKFLOW,
     "                    if merged_ok and not self._landing_itself:\n",
     "                    if merged_ok:\n", WATCH),
    ("the machine's own order opens nothing", WORKFLOW,
     "                        self._landing_itself = self._it_moves_soon()\n",
     "                        self._landing_itself = True\n", WATCH),
    ("the quick looks never end", WORKFLOW,
     "                    nap = _CI_POLL if elapsed < _CI_FAST_WINDOW else _CI_SLOW_POLL\n",
     "                    nap = _CI_POLL\n", WATCH),
]
