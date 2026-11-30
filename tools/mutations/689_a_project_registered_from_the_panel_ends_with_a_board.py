"""#689: a project registered from the panel's form ends with a board it can place a card on.

Each row undoes one part: the add route reaching the catalogue's project-init steps, the schedules
step, the answer naming a failed step, the answer keeping the project, the unreachable checkout's
skip, the answer's command, and the board read's sentence.
"""

TEST = "tests/test_a_project_registered_from_the_panel_ends_with_a_board.py"
APP = "beeverforge/api/app.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── the add route ──
    ("the add route does not run the project-init steps", APP,
     "        catalog._project_init_steps, body.name, repo_path=body.repo_path,",
     "        lambda *a, **k: actions.Outcome(ok=True, message='', data={}), body.name,"
     " repo_path=body.repo_path,"),

    ("the add route schedules no rounds", APP,
     "        await schedule.schedule_project_rounds(body.name)\n",
     "        pass\n"),

    ("the answer does not say which steps failed", APP,
     '    return {"ok": not failed, "changed": outcome.data["changed"], "failed": failed,',
     '    return {"ok": not failed, "changed": outcome.data["changed"], "failed": [],'),

    ("a failed step takes the registration with it", APP,
     "    steps = await _converge_the_registered(body, outcome)\n",
     "    steps = await _converge_the_registered(body, outcome)\n"
     "    if any(s['state'] == actions.STEP_FAILED for s in steps):\n"
     "        ProjectRegistry().remove(body.name)\n"),

    ("the answer names no command that completes it", APP,
     '            + f". `beeverforge project init {name}` completes what is left.")',
     '            + ".")'),

    # ── the checkout the panel cannot reach ──
    ("a checkout the panel cannot reach is made", CATALOG,
     "    if reach_only and not Path(where).expanduser().is_dir():\n",
     "    if False:\n"),

    # ── the board read ──
    ("a board with no columns answers an empty list", APP,
     "    columnless = names == []\n",
     "    columnless = False\n"),

    ("the board's sentence does not name project init", APP,
     "f\"`beeverforge project init {proj.name}` creates them\"}",
     "f\"it is empty\"}"),
]
