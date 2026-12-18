"""The floor's status names every card between its merge and its delivery as a deploy being
watched, since when, and says for each thing in flight whether a restart is safe for it — proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/the_status_names_every_deploy_being_watched.py

The claims, each a row:

  1. the engine is asked for the watch's own workflow, running, and each is read back as its card,
     its change and the moment it started;
  2. the floor's read asks for them when told to, alone too, and an unread list stays unread;
  3. the status asks for them and says them, a line a script parses, with whether a restart is
     safe for each thing;
  4. the pause reads them, says them — or that it could not — and hands them to the command line.
"""

TEST = "tests/test_the_status_names_every_deploy_being_watched.py"
VIEW = "beeverforge/runtime/temporal/view.py"
READING = "beeverforge/floor/reading.py"
CLI = "beeverforge/cli.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. the engine's list
    ("the engine is asked for the jobs, never for the watches", VIEW,
     "_WATCHING = 'WorkflowType = \"DeployWatchWorkflow\" AND ExecutionStatus = \"Running\"'\n",
     "_WATCHING = 'WorkflowType = \"JobWorkflow\" AND ExecutionStatus = \"Running\"'\n"),
    ("a watch is said with no time it started", VIEW,
     # RE-PINNED 2026-12-18: the breakdowns' listing spells the same line, so the one before it
     '        rows.append({"workflow_id": wf.id, "project": project, "issue": issue, "change": change,\n'
     '                     "since": wf.start_time.isoformat() if wf.start_time else None})\n',
     '        rows.append({"workflow_id": wf.id, "project": project, "issue": issue, "change": change,\n'
     '                     "since": None})\n'),
    ("a later change's watch is a card of its own", VIEW,
     "    later = _A_LATER_CHANGE.fullmatch(card)\n",
     "    later = None\n"),
    ("a Jira key is read as a card and a change", VIEW,
     '_A_LATER_CHANGE = re.compile(r"(?P<card>.*\\d)-(?P<change>\\d+)")\n',
     '_A_LATER_CHANGE = re.compile(r"(?P<card>.*)-(?P<change>\\d+)")\n'),
    ("0.7's watch is not read", VIEW,
     "    prefix = next((p + _WATCH_ID for p in (_WF_ID_PREFIX, FORMER_WORKFLOW_ID_PREFIX)\n",
     "    prefix = next((p + _WATCH_ID for p in (_WF_ID_PREFIX,)\n"),

    # 2. the floor's read
    ("the floor never lists the watches", READING,
     "        got.watches = await _watches(client)\n",
     "        got.watches = []\n"),
    ("the watches alone reach no engine", READING,
     '    needs_engine = bool({"jobs", "intake", "watches", "breakdowns", "turns"} & set(want))\n',
     '    needs_engine = bool({"jobs", "intake", "breakdowns", "turns"} & set(want))\n'),
    ("a list the engine did not give is said as none", READING,
     '        log.warning("floor: could not list the deploy watches (%s)", str(exc)[:160])\n'
     "        return None\n",
     '        log.warning("floor: could not list the deploy watches (%s)", str(exc)[:160])\n'
     "        return []\n"),

    # 3. the status
    ("the status does not ask for the watches", CLI,
     '    got = asyncio.run(floor.gather(want=("intake", "jobs", "watches", "breakdowns", "turns")))\n',
     '    got = asyncio.run(floor.gather(want=("intake", "jobs", "breakdowns", "turns")))\n'),
    ("the watching line is never said", CLI,
     "    _say_watches(watches)\n",
     ""),
    ("a running build is said safe to restart", CLI,
     '        restart = _RESTART_SAFE_PARKED if job.get("attention") is True else _RESTART_NOT_SAFE\n',
     "        restart = _RESTART_SAFE_PARKED\n"),
    ("a job waiting on a person is said unsafe to restart", CLI,
     '        restart = _RESTART_SAFE_PARKED if job.get("attention") is True else _RESTART_NOT_SAFE\n',
     "        restart = _RESTART_NOT_SAFE\n"),
    ("an unread list of watches is said as none", CLI,
     "    if watches is None:\n"
     '        typer.echo("watching: UNKNOWN',
     "    if False:\n"
     '        typer.echo("watching: UNKNOWN'),
    ("the status line drops when the watch started", CLI,
     "  deploy being watched since {watch.get('since') or '?'}\"",
     "  deploy being watched\""),

    # 4. the pause
    ("the pause does not read the watches", CATALOG,
     '    got = await floor.gather(want=("jobs", "watches", "breakdowns", "turns"))\n',
     '    got = await floor.gather(want=("jobs", "breakdowns", "turns"))\n'),
    ("the pause does not say them", CATALOG,
     "    elif watches:\n",
     "    elif False:\n"),
    ("the pause does not say it could not read them", CATALOG,
     "    if watches is None:\n"
     '        said += (". The deploy watches could not be read',
     "    if False:\n"
     '        said += (". The deploy watches could not be read'),
    ("the pause hands no watch to the command line", CATALOG,
     "                in_flight=running, watching=watches, breaking_down=breaking, answering=answering)\n",
     "                in_flight=running, breaking_down=breaking, answering=answering)\n"),
    ("the pause's command line drops the watches", CLI,
     '    _say_flight(outcome.data["in_flight"], outcome.data.get("watching"),\n'
     '                outcome.data.get("breaking_down", _NOT_ASKED),\n',
     '    _say_flight(outcome.data["in_flight"], None,\n'
     '                outcome.data.get("breaking_down", _NOT_ASKED),\n'),
]
