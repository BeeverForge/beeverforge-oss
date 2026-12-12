"""A project runs only as many cards at once as its lane allows (#473), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/473_a_project_runs_only_as_many_cards_as_its_lane.py

The floor is shared by every project and the poller takes TO-DO cards in board order until it is
full, so one project could take every slot and its dependent cards started together. The claims,
each a row:

  1. `scan_todo` answers through the lane;
  2. the lane counts only this project's running jobs, by the longest registered name;
  3. the room is the lane minus what runs, never below none, cut in board order;
  4. no lane (unset, blank, `0`, below `0`, not a number) is the floor alone, and a value that is
     not a number is said in the log;
  5. the configuration reference lists the variable with its default, read from the code.
  6. the panel's "Scan TO-DO now" button makes the same cut, counting this project's jobs as
     the poller does, and says when the lane is what held the queue, the whole of it or the cards
     left after a start (#480);
  7. the lane sits inside the floor: the scan cuts what the lane let through to the slots free now
     (#614), and a lane that cannot be counted raises instead of letting every card through;
  8. the lane cuts the queue after `pickup_priority` has ordered it (#845), so it keeps the cards
     the order puts first;
  9. a card whose job already runs is counted once: it takes no second place in the lane, in the
     poller's cut or under the button, and a job started since the button counted still takes
     its place.
"""

SUPERSEDED_BY = "a_projects_lane_is_its_own_and_nothing_bypasses_it.py"  # the lane is the project's own now

TEST = "tests/test_a_project_runs_only_as_many_cards_as_its_lane.py"
DOCS = "tests/test_the_floor_the_limits_and_the_state_directory_are_documented.py"

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
FLOOR = "beeverforge/runtime/temporal/__init__.py"
REFERENCE = "docs/reference/configuration.md"
SCAN = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. the poller's read goes through the lane
    ("TODAY'S DEFECT: scan_todo answers every admitted card", ACTIVITIES,
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n",
     "    pass\n"),

    # 2. whose jobs count
    ("every running job takes this project's lane", ACTIVITIES,
     "        if name == project_name:\n",
     "        if True:\n"),
    ("a job is read without the registered names (its last hyphen decides)", ACTIVITIES,
     "\n        name, ref = parse_job_id(wf.id, known_projects=names)\n",
     "\n        name, ref = parse_job_id(wf.id, known_projects=[])\n"),

    # 3. the room
    ("running jobs do not reduce the room", ACTIVITIES,
     "    room = max(0, lane - len(running))\n",
     "    room = lane\n"),
    ("the lane is one wider than it says", ACTIVITIES,
     "    room = max(0, lane - len(running))\n",
     "    room = max(0, lane + 1 - len(running))\n"),
    ("the cut takes the last cards, not the first", ACTIVITIES,
     "    return waiting[:room]\n",
     "    return waiting[len(waiting) - room:]\n"),
    ("the lane holds cards back and does not say so in the log", ACTIVITIES,
     "    if room < len(waiting):\n",
     "    if False:\n"),
    ("the lane says it holds cards back when it holds none", ACTIVITIES,
     "    if room < len(waiting):\n",
     "    if True:\n"),

    # 4. no lane
    ("no lane cuts everything", ACTIVITIES,
     "    if lane <= 0 or not admitted:\n        return admitted\n",
     "    if not admitted:\n        return admitted\n"),
    ("a negative lane is a lane", FLOOR,
     "        return max(0, int(raw))\n",
     "        return int(raw)\n"),
    ("a value that is not a number is read as one job", FLOOR,
     "            raw)\n        return 0\n",
     "            raw)\n        return 1\n"),
    ("a value that is not a number is not said", FLOOR,
     '        logging.getLogger("beeverforge.runtime.temporal").warning(\n',
     '        (lambda *a: None)(\n'),
    ("the lane is read from another variable", FLOOR,
     '    raw = (os.environ.get("BEEVERFORGE_JOBS_PER_PROJECT") or "").strip()\n',
     '    raw = (os.environ.get("BEEVERFORGE_JOBS_PER_REPO") or "").strip()\n'),

    # 5. the reference
    ("the reference drops the lane's row", REFERENCE,
     "| `BEEVERFORGE_JOBS_PER_PROJECT` | the lane:",
     "| JOBS_PER_PROJECT | the lane:",
     DOCS),
    ("the reference says a default the code does not have", REFERENCE,
     "| `0` (no lane: the floor alone decides) |",
     "| `1` (no lane: the floor alone decides) |",
     DOCS),

    # 6. the scan button (#480)
    ("TODAY'S DEFECT (#480): the scan button counts the floor alone", SCAN,
     "        slots = min(slots, max(0, lane - mine))\n",
     "        pass\n"),
    ("the button counts every running job as this project's", SCAN,
     "                                        for wf_id in ids) if name == proj.name]\n",
     "                                        for wf_id in ids) if True]\n"),
    ("the button reads a job without the registered names", SCAN,
     "        theirs = [ref for name, ref in (tv.parse_job_id(wf_id, known_projects=names)\n",
     "        theirs = [ref for name, ref in (tv.parse_job_id(wf_id, known_projects=[])\n"),
    ("the button's lane is one wider than it says", SCAN,
     "        slots = min(slots, max(0, lane - mine))\n",
     "        slots = min(slots, max(0, lane + 1 - mine))\n"),
    ("the button's lane replaces the floor", SCAN,
     "        slots = min(slots, max(0, lane - mine))\n",
     "        slots = max(0, lane - mine)\n"),
    ("the button blames the floor when the lane held the queue", SCAN,
     "                if lane > 0 and mine >= lane else",
     "                if False else"),
    ("the button blames the lane when the floor is full", SCAN,
     "                if lane > 0 and mine >= lane else",
     "                if lane > 0 and mine > 0 else"),
    ("the button does not name the lane that held the cards it left", SCAN,
     '                    if lane > 0 and lane - mine <= floor_free else "one at a time")\n',
     '                    if False else "one at a time")\n'),
    ("the button names the lane when the floor was the narrower", SCAN,
     '                    if lane > 0 and lane - mine <= floor_free else "one at a time")\n',
     '                    if lane > 0 else "one at a time")\n'),

    # 7. inside the floor, and never guessed
    ("the scan answers what the lane let through, past the floor's free slots", ACTIVITIES,
     "    return await _no_more_than_the_floor_has_free(admitted)\n",
     "    return admitted\n"),
    ("a lane that cannot be counted lets every card through", ACTIVITIES,
     "    async for wf in engine_client().list_workflows(\n"
     "            'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "        name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "        if name == project_name:\n"
     "            running.append(ref)\n",
     "    try:\n"
     "        async for wf in engine_client().list_workflows(\n"
     "                'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'):\n"
     "            name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "            if name == project_name:\n"
     "                running.append(ref)\n"
     "    except Exception:\n"
     "        return admitted\n"),

    # 8. after the order
    ("the lane cuts before pickup_priority orders the queue, so it keeps the board's first card",
     ACTIVITIES,
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n",
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"),

    # 9. a running card is counted once
    ("a card whose job already runs takes the lane's next place", ACTIVITIES,
     "    waiting = [ref for ref in admitted if ref not in running]\n",
     "    waiting = list(admitted)\n"),
    ("under the button, a card whose job already runs takes a second place", SCAN,
     "            if issue in already:\n",
     "            if False:\n"),
    ("a job started since the button counted takes no place", SCAN,
     "                    claimed += 1  # this ticket already holds a slot — don't hand it to "
     "another\n",
     "                    pass\n"),
]
