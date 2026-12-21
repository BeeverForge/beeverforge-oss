"""The factory learns a repository's hot paths (#1304, part c), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1304_the_factory_learns_hot_paths.py

The guards are in tests/test_the_factory_learns_a_repositorys_hot_paths.py: the history reading's
own settings and threshold, too little or unreadable history giving none and saying so (never a
refusal), the knowledge refresh recording it, the scan taking a card to touch the hot paths of the
directories it predicts, the board's lane reading carrying them with how many cards waited behind
each, a declared derived file holding no card at the start (hot or not), and a one-lane project
reading and computing nothing. The claims, each a row:

  1. a hot path is changed in at least the share of the kept changes, with the history reading's
     settings and minimum;
  2. too little history has none and says so, and an unreadable history gives none and says so,
     the hold of (a) standing alone;
  3. the knowledge refresh records the hot paths after its checkout and on its no-context route,
     a one-lane project keeping no map does no extra sync and reads and computes nothing, and a
     project keeping no map whose declared base cannot be synced is still `off`;
  4. the scan reads the record and a card is taken to touch the hot paths of the directories it
     predicts (a file's own directory, a predicted directory's subtree, never a nested one for a
     root file), the board's lane reading carries them with the count behind each, reading none
     with `hold_overlap: false`, and the panel's board draws each path and the count behind it;
  5. a path declared as a derived file holds no card at the start, hot or not;
  6. a one-lane scan reads no hot-path record.
"""

TEST = "tests/test_the_factory_learns_a_repositorys_hot_paths.py"

HOT = "beeverforge/runtime/hot_paths.py"
HISTORY = "beeverforge/observability/lane_history.py"
AREAS = "beeverforge/areas.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
LANES = "beeverforge/runtime/lanes.py"
BOARD_VIEW = "beeverforge/product/board_view.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. the threshold, the settings and the minimum
    ("a hot path must be changed in more than the share", HISTORY,
     "    return sorted(path for path, count in counts.items()\n"
     "                  if count >= limits.hot_share * n)\n",
     "    return sorted(path for path, count in counts.items()\n"
     "                  if count > limits.hot_share * n)\n"),
    ("the minimum of changes is off by one", HOT,
     "    if n < limits.min_changes:\n",
     "    if n <= limits.min_changes:\n"),
    ("the hot-path record ignores the history reading's environment settings", HOT,
     "    limits = settings or lane_history.settings()\n"
     "    ch = [set(c) for c in changes]\n",
     "    limits = settings or lane_history.Settings()\n"
     "    ch = [set(c) for c in changes]\n"),

    # 2. none is never a refusal
    ("a repository with too little history is recorded as having hot paths", HOT,
     "    if n < limits.min_changes:\n",
     "    if False:\n"),
    ("a history that cannot be read is recorded as kept", HOT,
     "        return _empty(UNREAD, why, limits)\n",
     "        return _empty(KEPT, why, limits)\n"),

    # 3. the knowledge refresh records it, the no-context route records it, and one lane
    # does nothing
    ("the knowledge refresh does not record the hot paths", ACTIVITIES,
     "    _record_the_hot_paths(project, Path(repo_path), declared or current_branch(repo_path))\n",
     "    pass\n"),
    ("the refresh's no-context route does not record the hot paths", ACTIVITIES,
     "            if outcome == \"no-context\":\n"
     "                _record_the_hot_paths(inp.project)\n",
     "            if outcome == \"no-context\":\n"
     "                pass\n"),
    ("a project with one lane keeping no map pays for another sync and records hot paths",
     ACTIVITIES,
     "        if not keep_hot_paths:\n",
     "        if False:\n"),
    ("a project with one lane reads and computes hot paths", HOT,
     "        if not overlap.is_on(project, lanes.lane_of(project)):\n",
     "        if False:\n"),
    ("a project keeping no map whose declared base cannot be synced fails the refresh",
     ACTIVITIES,
     "        repo_path = RepoCache().sync(key, url, declared)\n"
     "        if repo_path is None:\n"
     "            if not manifest.knowledge_map:\n",
     "        repo_path = RepoCache().sync(key, url, declared)\n"
     "        if repo_path is None:\n"
     "            if False:\n"),

    # 4. the scan reads the record and expands the predicted directories
    ("the scan does not take a card to touch the hot paths of the directories it predicts",
     ACTIVITIES,
     "        if hot:\n"
     "            predictions[ref] = _hot.touching(predictions[ref], hot, derived=derived)\n",
     "        if False:\n"
     "            predictions[ref] = _hot.touching(predictions[ref], hot, derived=derived)\n"),
    ("a hot path in a nested directory is of a file at the root", HOT,
     "                    (not is_dir and parent == directory):\n",
     "                    (not is_dir and parent.startswith(directory)):\n"),
    ("a predicted directory does not touch the hot paths under it", HOT,
     '            if (is_dir and (clean == directory or '
     'clean.startswith(directory + "/"))) or \\\n',
     "            if (is_dir and False) or \\\n"),
    ("the board's lane reading carries no hot paths", LANES,
     '    return {"hot_paths": [{"path": str(p), "waited": behind.get(str(p), 0)}\n'
     '                          for p in learned.get("paths") or ()]}\n',
     '    return {"hot_paths": []}\n'),
    ("the panel stops drawing the hot paths", "beeverforge/api/panel.html",
     "  if(Number(lane.lane)>1&&hs.length){\n",
     "  if(false){\n"),
    ("the panel drops the count of cards that waited behind a hot path",
     "beeverforge/api/panel.html",
     '  const waited=n=>n===1?"1 card waited":n>0?`${n} cards waited`:"no card waited";\n',
     '  const waited=n=>"";\n'),
    ("the board reads the hot-path record with hold_overlap off", LANES,
     "    if int(lane) <= 1 or _hold_overlap_of(project) is False:\n",
     "    if int(lane) <= 1:\n"),
    ("the board answer drops the hot paths with the jobs unread", BOARD_VIEW,
     '                "read": False, **lanes.hot_paths_shown(project.name, size)}\n',
     '                "read": False}\n'),
    ("the product board answer carries no lane reading", CATALOG,
     '    read["lane"] = await asyncio.to_thread(\n'
     '        board_view.lane_of, proj, None, language=str(getattr(proj, "language", "") or "en"))\n',
     '    read["lane"] = {}\n'),
    ("the board counts no card waiting behind a hot path", LANES,
     "            counts[str(path)] = counts.get(str(path), 0) + 1\n",
     "            counts[str(path)] = 0\n"),

    # 5. a derived file holds no card at the start
    ("a declared derived path is kept in a card's prediction", AREAS,
     "        paths = [p for p in paths if not is_derived(p, derived)]\n",
     "        paths = list(paths)\n"),
    ("a card whose every path is derived is unknown and overlaps everything", AREAS,
     '            return Prediction("none")\n',
     '            return Prediction("unknown")\n'),
    ("a derived file is still taken as a hot path", HOT,
     "    usable = [h for h in hot if not is_derived(str(h), derived)]\n",
     "    usable = list(hot)\n"),

    # 6. one lane: the scan reads no hot-path record
    ("a one-lane scan reads the hot-path record", ACTIVITIES,
     "    if not admitted or not overlap.is_on(project, lane):\n",
     "    if not admitted:\n"),
]
