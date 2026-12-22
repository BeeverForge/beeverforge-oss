"""#507 — forwarded job and card-record telemetry keeps an explicit allowlist and a job's numbers.

The allowlist (rows 1-4): `title` on a job row, `why` on a card record, a new local field sent
before it is added to the allowlist, and an effect outcome row sent as a transition.
`queue_position` absent (row 5): a position nobody read sent as 0. The numbers (rows 6-13): repair
passes counting recovery, a zero repair pass becoming None, review rounds, recoveries, turns
total taken from one attempt instead of the ticket, effort budget, lanes and queue position missing
or zero. The local store (rows 14-15): the cell's store and panel losing the title or `why`.
Other kinds (row 16): an `agent_run` row forwarded as if it were a job row.
The missing manifest (row 17): charging a park reads a manifest the runner may not have.
An outcome row and an older payload (rows 18-19): an effect outcome forwarded as a transition,
and an absent `spent_turns` read as 0. The pickup and the drivers (rows 20-26): a card numbered by
the cards started rather than its place among every waiting card (at each pickup door), a pickup
door or driver dropping the position, turns or budget, and a parked result forgetting the turns
it spent.
"""

TEST = "tests/test_forwarded_telemetry_carries_the_jobs_numbers_and_no_free_text.py"
FORWARDING = "beeverforge/observability/forwarding.py"
JOB_RECORD = "beeverforge/observability/job_record.py"
CARD_RECORD = "beeverforge/lifecycle/record.py"
MACHINE = "beeverforge/orchestrator/machine.py"
CLI = "beeverforge/cli.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
IO = "beeverforge/runtime/temporal/io.py"

MUTATIONS = [
    ("a job row's title is on the allowlist", FORWARDING,
     '    "state", "wall_s", "total_cost_usd", "knowledge",\n',
     '    "state", "title", "wall_s", "total_cost_usd", "knowledge",\n'),
    ("a card record's why is on the allowlist", FORWARDING,
     '    "event", "before", "after", "effects",\n',
     '    "event", "why", "before", "after", "effects",\n'),
    ("a new local field is copied without being on the allowlist", FORWARDING,
     "    for field in fields:\n",
     "    for field in plain:\n"),
    ("a card transition is sent with no field read from extra", FORWARDING,
     "        elif field in extra:\n            value = extra[field]\n",
     "        elif False:\n            value = None\n"),
    ("an unread queue_position is sent as None instead of being absent", FORWARDING,
     '        if field == "queue_position" and value is None:\n            continue\n',
     "        if False:\n            continue\n"),
    ("a recovery counts as a repair pass", JOB_RECORD,
     '    return role == "repair" or role.endswith("_repair")\n',
     '    return role in {"repair", "recovery"} or role.endswith("_repair")\n'),
    ("a job with no repair pass records None instead of 0", JOB_RECORD,
     '        "repair_passes": sum(1 for role in roles if _is_repair_pass(role)),\n',
     '        "repair_passes": sum(1 for role in roles if _is_repair_pass(role)) or None,\n'),
    ("review rounds are counted from the wrong role", JOB_RECORD,
     '        "review_rounds": sum(1 for role in roles if role == "review"),\n',
     '        "review_rounds": sum(1 for role in roles if role == "planner"),\n'),
    ("recoveries are not counted as their own passes", JOB_RECORD,
     '        "recoveries": sum(1 for role in roles if role == "recovery"),\n',
     '        "recoveries": sum(1 for role in roles if role == "planner"),\n'),
    ("turns_total is one attempt's turns, not the ticket's spent turns", JOB_RECORD,
     '        "turns_total": _whole(spent_turns) if spent_turns is not None else turns,\n',
     '        "turns_total": turns,\n'),
    ("the job row drops the effort budget it ran against", JOB_RECORD,
     "            **numbers, effort_budget_turns=int(effort_budget_turns), lanes=int(lanes),\n",
     "            **numbers, effort_budget_turns=None, lanes=int(lanes),\n"),
    ("the job row drops its lane", JOB_RECORD,
     "            **numbers, effort_budget_turns=int(effort_budget_turns), lanes=int(lanes),\n",
     "            **numbers, effort_budget_turns=int(effort_budget_turns), lanes=None,\n"),
    ("the job row drops the position the pickup placed it at", JOB_RECORD,
     "            queue_position=None if queue_position is None else int(queue_position)))\n",
     "            queue_position=None))\n"),
    ("the local store loses the title the panel shows", JOB_RECORD,
     "            state=state, title=title, wall_s=wall_s, total_cost_usd=total_cost_usd,\n",
     '            state=state, title="", wall_s=wall_s, total_cost_usd=total_cost_usd,\n'),
    ("the card record loses the why the panel shows", CARD_RECORD,
     '        extra={"event_id": row.event_id, "event": row.event, "by": row.by, "why": row.why,\n',
     '        extra={"event_id": row.event_id, "event": row.event, "by": row.by, "why": "",\n'),
    ("an agent_run row is forwarded as a job row", FORWARDING,
     "    else:\n        return None\n    extra = plain.get(\"extra\")\n",
     "    else:\n        return {**plain}\n    extra = plain.get(\"extra\")\n"),
    ("charging a park reads a manifest the runner may not have", MACHINE,
     "        manifest = getattr(self, \"manifest\", None)\n"
     "        if manifest is not None:\n"
     "            result.effort_budget_turns = int(manifest.effort_budget_turns)\n",
     "        result.effort_budget_turns = int(self.manifest.effort_budget_turns)\n"),
    ("an effect outcome row is forwarded as if it were a transition", FORWARDING,
     '    if kind == CARD_TRANSITION and not (plain.get("event") or extra.get("event")):\n'
     "        return None\n",
     ""),
    ("an older payload without spent_turns records zero turns", IO,
     "    spent_turns: int | None = None\n",
     "    spent_turns: int | None = 0\n"),
    ("the poller numbers a card by the cards it started, not its place in the waiting queue",
     ACTIVITIES,
     "                          queue_position=position),\n",
     "                          queue_position=len(started) + 1),\n"),
    ("the poller starts a card without the pickup position", ACTIVITIES,
     "                          adjust_passes=project.adjust_passes, shared_board=claims_first,\n"
     "                          queue_position=position),\n",
     "                          adjust_passes=project.adjust_passes, shared_board=claims_first"
     "),\n"),
    ("the manual scan numbers a card by the cards it started, not its place in the waiting queue",
     CATALOG,
     "                              queue_position=position),  # #507, #749\n",
     "                              queue_position=len(started) + 1),  # #507, #749\n"),
    ("the manual scan starts a card without the pickup position", CATALOG,
     "                              shared_board=shared_board(proj),\n"
     "                              queue_position=position),  # #507, #749\n",
     "                              shared_board=shared_board(proj)),  # #507, #749\n"),
    ("the attended driver records a job without its ticket-wide turns", CLI,
     "               spent_turns=getattr(result, \"spent_turns\", None),\n"
     "               effort_budget_turns=getattr(result, \"effort_budget_turns\", None))\n",
     "               effort_budget_turns=getattr(result, \"effort_budget_turns\", None))\n"),
    ("the metrics activity records a job without its ticket-wide turns", ACTIVITIES,
     "                   spent_turns=inp.spent_turns, "
     "effort_budget_turns=inp.effort_budget_turns,\n",
     "                   effort_budget_turns=inp.effort_budget_turns,\n"),
    ("the workflow records a job without the pickup position", WORKFLOW,
     "                        queue_position=params.queue_position,\n",
     ""),
    ("a parked result forgets the turns the ticket spent", MACHINE,
     "        turns = int(getattr(self, \"_turns\", 0) or 0)\n"
     "        if turns:\n"
     "            result.spent_turns = max(int(getattr(result, \"spent_turns\", 0) or 0), turns)\n",
     ""),
]
