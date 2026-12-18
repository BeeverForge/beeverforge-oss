"""The restart report names a running breakdown and a running turn — proven by breaking it.

THE CLAIMS, each held by the test file of the same name:

  1. **"in flight: nothing" only when nothing runs**: no job, no breakdown, no turn; an unread
     list is UNKNOWN, never nothing; the pause says the same.
  2. **Whether a restart is safe is read from the tree it runs in**: a breakdown is safe only
     where the workflow runs a round again; a turn on its second try is not safe.
  3. **The floor reads them**: each by name, a turn only when its activity is pending, the describes
     within a bound of their own and a bounded number together, an unreadable list unread.
"""

TEST = "tests/test_the_restart_report_names_a_running_breakdown_and_a_running_turn.py"

CLI = "beeverforge/cli.py"
CATALOG = "beeverforge/actions/catalog.py"
READING = "beeverforge/floor/reading.py"
VIEW = "beeverforge/runtime/temporal/view.py"
IO = "beeverforge/runtime/temporal/io.py"

MUTATIONS = [
    # ── 1. nothing only when nothing runs ─────────────────────────────────────────────────────
    ("a breakdown or a turn running is said as nothing in flight", CLI,
     "    if not counted:\n        typer.echo(\"in flight: nothing\")",
     "    if not running:\n        typer.echo(\"in flight: nothing\")"),

    ("a list of breakdowns or turns that could not be read is said as nothing", CLI,
     "    if not counted and unread:\n",
     "    if False:\n"),

    ("the status does not ask for the breakdowns and the turns", CLI,
     "floor.gather(want=(\"intake\", \"jobs\", \"watches\", \"breakdowns\", \"turns\"))",
     "floor.gather(want=(\"intake\", \"jobs\", \"watches\"))"),

    ("the pause says nothing is in flight over a breakdown or a turn", CATALOG,
     "    elif breaking or answering or breaking is None or answering is None:\n",
     "    elif False:\n"),

    ("the pause does not hand the breakdowns and the turns on", CATALOG,
     "breaking_down=breaking, answering=answering)",
     "breaking_down=None, answering=None)"),

    # ── 2. safe or not, read from the tree ────────────────────────────────────────────────────
    ("a restart is promised safe for a breakdown whatever the workflow does", CLI,
     "    if not (times := breakdown_re_runs()):\n",
     "    if not (times := 3):\n"),

    ("the bound of a re-run is read as 3 whatever the tree says", IO,
     "    return int(globals().get(\"BREAKDOWN_RE_RUNS\", 0))\n",
     "    return 3\n"),

    ("the pause promises a re-run whatever the workflow does", CATALOG,
     "                    if breakdown_re_runs() else\n",
     "                    if True else\n"),

    ("a turn on its second try is said safe", CLI,
     "{_RESTART_NOT_SAFE_TURN if second else _RESTART_SAFE_TURN}",
     "{_RESTART_SAFE_TURN}"),

    ("the pause calls a turn on its second try safe", CATALOG,
     "        second = [t for t in answering if int(t.get(\"attempt\") or 1) > 1]\n",
     "        second = []\n"),

    # ── 3. the floor's read ───────────────────────────────────────────────────────────────────
    ("a breakdown is not named by its id", VIEW,
     "        project, number = parse_breakdown_id(wf.id)\n",
     "        project, number = None, None\n"),

    ("a conversation that is not answering a turn is listed as a turn", VIEW,
     "            if pending.activity_type.name == _A_TURN:\n",
     "            if True:\n"),

    ("the attempt of a turn is always the first", VIEW,
     "\"attempt\": int(pending.attempt or 1),",
     "\"attempt\": 1,"),

    ("the describes run inside the engine's own read bound", VIEW,
     "        return await asyncio.wait_for(_answering(client, ids), _TURNS_SECONDS)\n",
     "        return await _within(\"the conversation turns\", _answering(client, ids))\n"),

    ("the describes are not bounded in how many run together", VIEW,
     "    gate = asyncio.Semaphore(_DESCRIBED_TOGETHER)\n",
     "    gate = asyncio.Semaphore(10**6)\n"),

    ("a list the engine could not give is read as empty", READING,
     "                    str(exc)[:160])\n        return None\n\n\nasync def _intake",
     "                    str(exc)[:160])\n        return []\n\n\nasync def _intake"),
]
