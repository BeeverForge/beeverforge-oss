"""With more than one lane a repository's changes merge one at a time (#1324, ADR-0064) — proven by
breaking it.

THE CLAIMS. Only a project with more than one lane leaves the merge to the job's turn, and only
for a job that can wait. One job at a time has the turn; one that stopped, parked or hangs lets
the next one go, with its automatic merge withdrawn. A job that cannot take its place does not
merge. In its turn a change merges on the base its gates ran on, also when a merge landed meanwhile.
"""

TEST = "tests/test_one_change_of_a_repository_merges_at_a_time.py"

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BOX = "beeverforge/runtime/boxed_job.py"
GITHUB = "beeverforge/adapters/forge/github.py"
LINE = "beeverforge/runtime/temporal/merge_turn.py"
MACHINE = "beeverforge/orchestrator/machine.py"
PASS = "beeverforge/orchestrator/conflict_pass.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
LOCAL_FLOW = "beeverforge/testing/local_flow.py"

MUTATIONS = [
    ("a lane of one waits for a turn too", ACTIVITIES,
     "return inp.merges_in_turn and lanes.lane_of(project) > 1", "return inp.merges_in_turn"),

    ("a job begun before this leaves its merge to nobody", ACTIVITIES,
     "return inp.merges_in_turn and lanes.lane_of(project) > 1",
     "return lanes.lane_of(project) > 1"),

    ("the run merges though its job waits for a turn", MACHINE,
     "                if merges_in_turn:\n", "                if False:\n"),

    ("a replayed job is told it can wait", WORKFLOW,
     "merges_in_turn=workflow.patched(_MERGES_IN_ITS_TURN)", "merges_in_turn=True"),

    ("the job merges without the turn", WORKFLOW,
     "        if not self._my_turn:\n            return await self._waits",
     "        if not self._turns:\n            return await self._waits"),

    ("a turn given to a place the job left is taken", WORKFLOW,
     "(self._turn is not None and self._turn.number == number)\n\n",
     "(self._turn is not None)\n\n"),

    ("a job that cannot ask goes on", WORKFLOW,
     "            self._turn = None\n            return self._not_merged(",
     "            self._turn, self._my_turn = None, True\n"
     "            return None\n            return RunResult("),

    ("a re-ask that fails keeps the job's stale place in the line", WORKFLOW,
     "            await self._gives_up_its_turn(params)\n            self._turn = None\n",
     "            self._turn = None\n"),

    ("a turn with no armed merge withdraws before leaving", WORKFLOW,
     "        if self._armed_in_turn and not merged:\n",
     "        if self._merged_in_turn and not merged:\n"),

    ("a turn pass that pushed before its agent outlived forgets the pull request is open", PASS,
     "merge_refused=True, code_changed=pushed)", "merge_refused=not pushed, code_changed=pushed)"),

    ("a forge refuses the withdraw of an auto merge that was never armed", GITHUB,
     "        self._gh([\"pr\", \"merge\", pr, \"--repo\", self.repo, \"--disable-auto\"])\n",
     "        if self._gh([\"pr\", \"merge\", pr, \"--repo\", self.repo, "
     "\"--disable-auto\"]).returncode:\n"
     "            raise RuntimeError(\"no auto-merge\")\n"),

    ("a resume of a job that could not ask builds the card again", WORKFLOW,
     "                         merge_refused=True, note=note)",
     "                         note=note)"),

    ("a job that waits for a person keeps its turn", WORKFLOW,
     "            await self._gives_up_its_turn(self._params)     #", "            pass     #"),

    ("a merge left armed is not withdrawn", WORKFLOW,
     "        if self._armed_in_turn and not merged:\n", "        if False:\n"),

    ("a merge that could not be withdrawn gives the turn up", WORKFLOW,
     "self._turn_pr, describe(exc, limit=160))\n                return\n",
     "self._turn_pr, describe(exc, limit=160))\n"),

    ("a job asked to let the others pass does not", WORKFLOW,
     "            if self._turn_wanted or (", "            if False and ("),

    ("the named check's merge in a turn skips the pass that puts it on the base", WORKFLOW,
     "                    if result.merges_in_turn and not self._merged_in_turn:\n",
     "                    if False:\n"),

    ("every job in the line has the turn", LINE,
     "            self._line.append(turn)\n        elif",
     "            self._line.insert(0, turn)\n        elif"),

    ("a job that is over keeps the turn", LINE,
     "                if not await self._runs(first):\n                    self.leave(first)\n"
     "                elif", "                if"),

    ("a merge that hangs holds the others for ever", LINE,
     "                    await self._said(first, \"merge_turn_wanted\")\n",
     "                    pass\n"),

    ("a base that did not move is not merged into", PASS,
     "        if held is None and auto and (pushed or in_turn):\n",
     "        if held is None and auto and pushed:\n"),

    ("the base is read once and a later merge is not seen", PASS,
     "for _ in range(_BASES if in_turn else 1):", "for _ in range(1):"),

    ("a change merges on a base that moved under its gates", PASS,
     "        if held is None and in_turn and moved:\n", "        if False:\n"),

    ("a job whose worker went in its turn leaves the merge to a person", WORKFLOW,
     "result.auto_merge = merges, auto and in_turn\n",
     "result.auto_merge = merges, False\n"),

    ("the pass made again is not told of the one that never came back", WORKFLOW,
     "in_turn=in_turn, unread=self._merged_by_the_machine),", "in_turn=in_turn),"),

    ("the head a pass left unread merges on the old verdict", MACHINE,
     "        if written or unread or self._derived_rebuilt:\n",
     "        if written or self._derived_rebuilt:\n"),

    ("a remote box is not told that nobody read the branch", ACTIVITIES,
     "**({\"BEEVERFORGE_UNREAD\": \"1\"} if inp.unread else {}),", "**{},",
     "tests/test_the_merge_watch_gives_a_conflict_a_pass.py"),

    ("a box does not read that nobody read the branch", BOX,
     "unread=os.environ.get(\"BEEVERFORGE_UNREAD\") == \"1\")", "unread=False)"),

    ("the line's test clone reads the machine's transports again", LOCAL_FLOW,
     '        for argv in (gitpin.argv(["clone", "-q", "--no-local", "--bare", "--",',
     '        for argv in ((["clone", "-q", "--no-local", "--bare", "--",',
     "tests/test_a_remote_git_call_uses_only_https_ssh_and_file.py"),
    ("the line's test clone copies its source's objects directory file by file", LOCAL_FLOW,
     '"clone", "-q", "--no-local", "--bare",', '"clone", "-q", "--bare",',
     "tests/test_a_clone_reads_through_the_pack_protocol.py"),
    ("the line's test clone puts its path before the end of options", LOCAL_FLOW,
     'gitpin.argv(["clone", "-q", "--no-local", "--", str(origin), str(repo)])):',
     'gitpin.argv(["clone", "-q", "--no-local", str(origin), str(repo)])):',
     "tests/test_a_value_reaches_git_behind_the_end_of_options_marker.py"),
]
