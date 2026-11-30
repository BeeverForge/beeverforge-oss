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
     # re-pinned by #815's review: the route performs the `project_init` row
     "        \"project_init\", by=by, project=body.name, repo_path=body.repo_path,",
     "        \"project_status\", by=by, project=body.name, repo_path=body.repo_path,"),

    ("the add route schedules no rounds", APP,
     "        await schedule.schedule_project_rounds(body.name)\n",
     "        pass\n"),

    ("the answer does not say which steps failed", APP,
     '    return {"ok": not failed, "changed": outcome.data["changed"], "failed": failed,',
     '    return {"ok": not failed, "changed": outcome.data["changed"], "failed": [],'),

    ("a failed step takes the registration with it", APP,
     "    steps = await _converge_the_registered(body, outcome, by=_actor(request))\n",
     "    steps = await _converge_the_registered(body, outcome, by=_actor(request))\n"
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

    # ── the review of #815 ──
    ("the form says 'project registered' when a step is left", "beeverforge/api/panel.html",
     '    else if(d&&(d.left||[]).length)toast(b.name,"registered, not set up — "+(d.message||""),"warn");\n',
     ""),
    ("a skip by design is reported as left", "beeverforge/api/app.py",
     "            if s[\"state\"] == actions.STEP_FAILED or (s[\"state\"] == actions.STEP_SKIPPED\n"
     "                                                     and s.get(\"left\"))]",
     "            if s[\"state\"] in (actions.STEP_FAILED, actions.STEP_SKIPPED)]"),
    ("a disabled project's rounds are not said", "beeverforge/api/app.py",
     "            steps.append(actions.step(\"schedules\", actions.STEP_SKIPPED,\n",
     "            (lambda *a: None)(actions.step(\"schedules\", actions.STEP_SKIPPED,\n"),
    ("the unreachable checkout is not left to the person", "beeverforge/actions/catalog.py",
     "                     left=True), \"main\"",
     "                     ), \"main\""),
]
