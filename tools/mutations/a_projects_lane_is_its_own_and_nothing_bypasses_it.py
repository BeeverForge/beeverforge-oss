"""A project's lane is its own, and nothing starts a card beyond it (#1031), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/a_projects_lane_is_its_own_and_nothing_bypasses_it.py

This plan carries the claims of `473_a_project_runs_only_as_many_cards_as_its_lane.py` re-pinned to
the code the lane lives in now (`runtime/lanes.py`), and adds the new ones. The claims, each a row:

  1. the lane is the project's own, else the deployment's, else ONE; `0` and below are refused when
     the project loads, with the reason, and a deployment value that is not a lane is said;
  2. the poller's cut: this project's running jobs only, by the longest registered name, the
     first cards kept, a running card taking no second place, inside the floor and after the order;
  3. what waits behind what is recorded for the board, and cleared when nothing waits;
  4. the panel's "Scan TO-DO now" button makes the same cut, names what held the queue (#480) and
     holds a card for the cards it `depends_on`, through the poller's own hold;
  5. a start by name waits behind the card that holds the lane and says so; an admin's `force=yes`
     starts it, says so and is recorded; the floor is not lifted by it; a job that runs is the
     engine's to refuse;
  6. the board reads the lane, the running count, the card each waiting card waits behind and the
     parked card that holds the lane, in the project's language, and claims no count of a list it
     did not read;
  7. the configuration reference lists the variable with its default, read from the code.
"""

SUPERSEDES = ("473_a_project_runs_only_as_many_cards_as_its_lane.py",)

TEST = "tests/test_a_projects_lane_is_its_own_and_nothing_bypasses_it.py"
OLD = "tests/test_a_project_runs_only_as_many_cards_as_its_lane.py"
DOCS = "tests/test_the_floor_the_limits_and_the_state_directory_are_documented.py"

LANES = "beeverforge/runtime/lanes.py"
CONTRACT = "beeverforge/contracts/project.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"
STARTER = "beeverforge/runtime/temporal/starter.py"
LADDER = "beeverforge/floor/ladder.py"
READING = "beeverforge/floor/reading.py"
REFERENCE = "docs/reference/configuration.md"

MUTATIONS = [
    # 1. which lane
    ("the project's own lane is ignored", LANES,
     "    if own is not None:\n        return int(own)\n",
     "    if False:\n        return int(own)\n"),
    ("a project that says nothing has no lane of one but of two", LANES,
     "DEFAULT_LANE = 1\n", "DEFAULT_LANE = 2\n"),
    ("the deployment's lane is not read", LANES,
     '    raw = (os.environ.get(LANE_ENV) or "").strip()\n',
     '    raw = ""\n'),
    ("a deployment value that is not a lane is not said", LANES,
     '        log.warning("BEEVERFORGE_LANE_REFUSED %s=%r: %s — the lane is %d", LANE_ENV, raw, exc,\n'
     "                    DEFAULT_LANE)\n",
     "        pass\n", OLD),
    ("a project that says nothing carries a lane of its own", CONTRACT,
     "    lane: int | None = None\n", "    lane: int | None = 1\n"),
    ("a lane of zero loads", CONTRACT,
     "    if lane < 1:\n", "    if lane < 0:\n"),
    ("a lane of true loads as one", CONTRACT,
     "    if isinstance(value, bool) or not isinstance(value, int | str):\n",
     "    if not isinstance(value, int | str):\n"),
    ("the refusal does not say zero is not unlimited", CONTRACT,
     "): 0 is not 'unlimited' — a project \"\n", "): a project \"\n"),
    ("the project does not refuse a lane when it loads", CONTRACT,
     "        return refuse_a_lane(v)\n", "        return v\n"),

    # 2. the poller's cut
    ("TODAY'S DEFECT: scan_todo answers every admitted card", ACTIVITIES,
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n",
     "    pass\n", OLD),
    ("the poller reads the deployment's default and not the project's lane", ACTIVITIES,
     "        lane = lanes.lane_of(ProjectRegistry().get(project_name))\n    except KeyError:\n",
     "        lane = lanes.DEFAULT_LANE\n    except KeyError:\n"),
    ("every running job takes this project's lane", ACTIVITIES,
     "        if name == project_name:\n            running.append(ref)\n",
     "        if True:\n            running.append(ref)\n", OLD),
    ("a job is read without the registered names (its last hyphen decides)", ACTIVITIES,
     "        name, ref = parse_job_id(wf.id, known_projects=names)\n"
     "        if name == project_name:\n            running.append(ref)\n",
     "        name, ref = parse_job_id(wf.id, known_projects=[])\n"
     "        if name == project_name:\n            running.append(ref)\n", OLD),
    ("running jobs do not reduce the room", LANES,
     "    room = max(0, lane - len(running))\n", "    room = lane\n", OLD),
    ("the lane is one wider than it says", LANES,
     "    room = max(0, lane - len(running))\n", "    room = max(0, lane + 1 - len(running))\n", OLD),
    ("the cut takes the last cards, not the first", LANES,
     "    kept, held = waiting[:room], waiting[room:]\n",
     "    kept, held = waiting[len(waiting) - room:], waiting[:len(waiting) - room]\n", OLD),
    ("a card whose job already runs takes the lane's next place", LANES,
     "    waiting = [ref for ref in admitted if ref not in running]\n",
     "    waiting = list(admitted)\n", OLD),
    ("the lane holds cards back and does not say so in the log", ACTIVITIES,
     '    if waits:\n        activity.logger.info("BEEVERFORGE_PROJECT_LANE',
     '    if False:\n        activity.logger.info("BEEVERFORGE_PROJECT_LANE', OLD),
    ("the lane says it holds cards back when it holds none", ACTIVITIES,
     '    if waits:\n        activity.logger.info("BEEVERFORGE_PROJECT_LANE',
     '    if True:\n        activity.logger.info("BEEVERFORGE_PROJECT_LANE', OLD),
    ("the scan answers what the lane let through, past the floor's free slots", ACTIVITIES,
     "    return await _no_more_than_the_floor_has_free(admitted)\n",
     "    return admitted\n", OLD),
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
     "        return admitted\n", OLD),
    ("the lane cuts before pickup_priority orders the queue, so it keeps the board's first card",
     ACTIVITIES,
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n",
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n", OLD),

    # 3. what waits behind what is left for the board
    ("the poller leaves nothing for the board", ACTIVITIES,
     "    lanes.record(project_name, waits, held, lane_full=cut_waits)\n", "    pass\n"),
    ("a project with nothing waiting keeps the board saying a card waits", ACTIVITIES,
     "        lanes.record(project_name, {})  # nothing waits: the board must not keep saying it "
     "does\n", "        pass\n"),
    ("a waiting card does not wait behind the card that runs", LANES,
     "    ahead = [str(r) for r in (*running, *kept) if r]\n",
     "    ahead = [str(r) for r in kept if r]\n"),
    ("the record holds nothing", LANES,
     '            "at": time.time(), "waits": waits,\n',
     '            "at": time.time(), "waits": {},\n'),
    ("the record is read as empty", LANES,
     '    waits = data.get("waits") if isinstance(data, dict) else None\n',
     "    waits = None\n"),

    # 4. the scan button (#480)
    ("TODAY'S DEFECT (#480): the scan button counts the floor alone", CATALOG,
     "    slots = min(slots, max(0, lane - mine))\n", "    pass\n", OLD),
    ("the button counts every running job as this project's", CATALOG,
     "                                    for wf_id in ids) if name == proj.name]\n",
     "                                    for wf_id in ids) if True]\n", OLD),
    ("the button reads a job without the registered names", CATALOG,
     "    theirs = [ref for name, ref in (tv.parse_job_id(wf_id, known_projects=names)\n",
     "    theirs = [ref for name, ref in (tv.parse_job_id(wf_id, known_projects=[])\n", OLD),
    ("the button's lane is one wider than it says", CATALOG,
     "    slots = min(slots, max(0, lane - mine))\n",
     "    slots = min(slots, max(0, lane + 1 - mine))\n", OLD),
    ("the button's lane replaces the floor", CATALOG,
     "    slots = min(slots, max(0, lane - mine))\n",
     "    slots = max(0, lane - mine)\n", OLD),
    ("the button blames the floor when the lane held the queue", CATALOG,
     "                if mine >= lane else f\"Floor busy", "                if False else f\"Floor busy",
     OLD),
    ("the button blames the lane when the floor is full", CATALOG,
     "                if mine >= lane else f\"Floor busy", "                if mine > 0 else f\"Floor busy",
     OLD),
    ("the button does not name the lane that held the cards it left", CATALOG,
     '                    if lane - mine <= floor_free else "one at a time")\n',
     '                    if False else "one at a time")\n', OLD),
    ("the button names the lane when the floor was the narrower", CATALOG,
     '                    if lane - mine <= floor_free else "one at a time")\n',
     '                    if True else "one at a time")\n', OLD),
    ("under the button, a card whose job already runs takes a second place", CATALOG,
     "            if issue in already:\n", "            if False:\n", OLD),
    ("a job started since the button counted takes no place", CATALOG,
     "                    claimed += 1  # this ticket already holds a slot — don't hand it to "
     "another\n", "                    pass\n", OLD),

    # 5. a start by name
    ("TODAY'S DEFECT: a start by name reads neither the floor nor the lane", CATALOG,
     "    bad, forced_note = await _the_lane_of_a_start(client, found, issue, by=by, force=force)\n"
     "    if bad is not None:\n        return bad\n",
     "    forced_note = \"\"\n"),
    ("a detached start (no `durable`) reads neither the lane nor the floor", CATALOG,
     "        bad, forced_note = await _the_lane_of_a_start(client, found, issue, by=by,\n"
     "                                                      force=_said_yes(force))\n"
     "        if bad is not None:\n            return bad\n",
     "        forced_note = \"\"\n"),
    ("a detached start with no engine says nothing of what it did not check", CATALOG,
     "    if client is None:\n        unchecked = (",
     "    if client is None:\n        unchecked = \"\" and ("),
    ("a lane that cannot be asked of a lost project fails the activity", ACTIVITIES,
     "    except KeyError:\n        # a project dropped from the registry",
     "    except ZeroDivisionError:\n        # a project dropped from the registry"),
    ("the hint tells a refused card it is in TO-DO", LANES,
     '"en": "Put it in TO-DO and it starts in its turn, or an admin',
     '"en": "It starts in its turn from TO-DO, or an admin'),
    ("a start by name never finds the lane full", LANES,
     "    if len(mine) >= lane:\n        return LANE_FULL, mine\n",
     "    if False:\n        return LANE_FULL, mine\n"),
    ("another project's job holds this project's lane for a start by name", LANES,
     "        if name == project_name:\n            out.append(ref)\n",
     "        if True:\n            out.append(ref)\n"),
    ("a start for a card whose job runs is told it waits behind itself", LANES,
     "    if str(card) in mine:\n        return \"\", mine\n", "    pass\n"),
    ("a start that waits does not say how to go on", CATALOG,
     "        return refused(CONFLICT, f\"{said} {lanes.said_how_to_go_on(language=language)}\",\n",
     "        return refused(CONFLICT, f\"{said}\",\n"),
    ("anybody may force a start", CATALOG,
     "    if not may_force:\n",
     "    if False:\n"),
    ("a forced start is not recorded", CATALOG,
     "    log.warning(\"%s %s #%s started beyond its lane of %d (%d running) — %s forced it\",\n"
     "                lanes.LANE_FORCED, found.name, issue, lane, len(mine), by)\n",
     "    pass\n"),
    ("a forced start does not say it was forced", CATALOG,
     "    note = lanes.said_forced(found.name, lane, issue, str(by), language=language)\n",
     "    note = \"\"\n"),
    ("a forced start lifts the floor", CATALOG,
     "    if held == lanes.FLOOR_FULL:\n        return refused(CONFLICT,",
     "    if held == lanes.FLOOR_FULL and not force:\n        return refused(CONFLICT,"),
    ("a start by name reads no floor", LANES,
     "    if slots >= 1 and len(list(wf_ids)) >= slots:\n        return FLOOR_FULL, mine\n",
     "    if False:\n        return FLOOR_FULL, mine\n"),
    # the command line (review of #1053, F10): the same answer, and --force lifts only the lane
    ("the command line starts a card past a full floor", STARTER,
     "    if held == lanes.FLOOR_FULL:\n        raise logs.exiting(",
     "    if False:\n        raise logs.exiting("),
    ("--force on the command line lifts the floor", STARTER,
     "    if held == lanes.FLOOR_FULL:\n        raise logs.exiting(",
     "    if held == lanes.FLOOR_FULL and not args.force:\n        raise logs.exiting("),
    ("the command line does not wait behind the lane", STARTER,
     "    if held == lanes.LANE_FULL:\n        if not args.force:\n",
     "    if False:\n        if not args.force:\n"),
    ("a forced command-line start is not recorded", STARTER,
     "        log.warning(\"%s %s #%s started beyond its lane of %d (%d running) — forced from the \"\n",
     "        log.info(\"%s %s #%s started beyond its lane of %d (%d running) — forced from the \"\n"),
    ("the force the caller gave never reaches the start", CATALOG,
     # re-pinned 2026-12-10: the start also carries what a forced restart said
     # re-pinned 2026-12-11 (ready-before-the-lane): a forced start beside it is the door's
     "promote=promote,\n                                    force=_said_yes(force), as_it_is=as_it_is,\n",
     "promote=promote,\n                                    force=False, as_it_is=as_it_is,\n"),
    ("the force the caller gave never reaches a detached start", CATALOG,
     "                                                      force=_said_yes(force))\n        if bad",
     "                                                      force=False)\n        if bad"),

    # 4b. the button holds a card for what it depends on, as the poller does
    ("TODAY'S DEFECT: the button starts a dependent card beside its prerequisite", CATALOG,
     "            if issue in waiting_on_a_card:\n", "            if False:\n"),
    # RE-PINNED 2026-12-10 (both): the button asks how a card last ended BEFORE what it waits
    # for, so the cards it turned away are no longer asked about their waits
    ("the button finds no card waiting on a card", CATALOG,
     "    waiting_on_a_card = {ref for ref in open_refs\n"
     "                         if ref not in ready and ref not in turned_away}\n",
     "    waiting_on_a_card = set()\n"),
    ("the button does not ask its own engine which jobs run", CATALOG,
     "authorised_still, cards, tracker=tracker, engine=client))\n    waiting_on_a_card",
     "authorised_still, cards, tracker=tracker, engine=None))\n    waiting_on_a_card"),

    # 6. the board says it
    # re-pinned 2026-12-10: the roles' reading of the lane (`told`) filters the same way below it
    ("the board reads another project's jobs as this lane's", LANES,
     '    live = [j for j in jobs if j.get("project") == project and j.get("status") == "running"]\n'
     '    cards = [str(j.get("issue")) for j in live if j.get("issue") not in (None, "")]\n',
     '    live = [j for j in jobs if j.get("status") == "running"]\n'
     '    cards = [str(j.get("issue")) for j in live if j.get("issue") not in (None, "")]\n'),
    ("a parked card is not said to hold the lane", LANES,
     '    parked = [str(j.get("issue")) for j in live if waits_on_a_person(j)\n',
     '    parked = [str(j.get("issue")) for j in live if False and waits_on_a_person(j)\n'),
    ("a card that has started is still said to wait", LANES,
     "               for card, behind in waits.items() if card not in cards]\n",
     "               for card, behind in waits.items() if True]\n"),
    ("the waiting sentence is not the one the voice table holds", LANES,
     '        "en": "{project} runs {lane} at a time; {card} is waiting behind {behind}.",\n',
     '        "en": "{project} is busy; {card} is waiting.",\n'),
    ("the Portuguese waiting sentence is lost", LANES,
     '        "pt-BR": "{project} roda {lane} por vez; {card} está esperando atrás de {behind}.",\n',
     '        "pt-BR": "{project} runs {lane} at a time; {card} is waiting behind {behind}.",\n'),
    ("a card is shown without its hash", LANES,
     '    return text if "#" in text else f"#{text}"\n', "    return text\n"),
    ("a lane of two is said as one card", LANES,
     "    return one if lane == 1 else many.format(n=lane)\n", "    return one\n"),
    ("the floor's project read hands the ladder no lane", READING,
     '                     "lane": lanes.lane_of(p), "lane_waits": lanes.recorded(p.name),\n',
     '                     "lane": None, "lane_waits": {},\n'),
    ("the ladder carries no lane", LADDER,
     '        if p.get("lane") is not None and inputs.jobs is not None:\n',
     "        if False:\n"),
    ("the ladder claims a running count of a list nobody read", LADDER,
     '        if p.get("lane") is not None and inputs.jobs is not None:\n',
     '        if p.get("lane") is not None:\n'),

    # 7. the reference
    ("the reference drops the lane's row", REFERENCE,
     "| `BEEVERFORGE_JOBS_PER_PROJECT` | the lane a project has",
     "| JOBS_PER_PROJECT | the lane a project has", DOCS),
    ("the reference says a default the code does not have", REFERENCE,
     "| `1` (one card at a time; it was no lane,",
     "| `0` (one card at a time; it was no lane,", DOCS),
]
