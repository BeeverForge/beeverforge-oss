"""The overlap hold is measured from the cards' records (#1304, part b, first half), proven red.

Each wait for an overlap is one lifecycle record with the card it waited behind and the paths that
held it, written when it begins and when it ends, never once a scan; a card's record keeps its
prediction and the paths its run changed; one function answers per project for the panel and the
command line, too few cards says so instead of a percentage, and a project's records go with it.
The claims, each a row:

  1. a wait for a path is a lifecycle record with its paths, once at each end, and an unknown hold
     too;
  2. the prediction is on the start and the outcome rows and `changed_paths` on the outcome; one
     lane reads and computes neither;
  3. the measurement reads the records: a usable prediction, a changed path nobody predicted
     (directories and areas cover their paths), the minimum of cards, and the share of the time
     cards waited for a lane that was a free lane for an overlap — both causes in the denominator,
     a wait with no free lane out of the numerator, no wait saying so, and not the span of the
     records;
  4. the panel and the command draw that one block, and a project's lane record is forgotten with
     its other records;
  5. the measurement counts only cards whose record holds a prediction, uses the declared area
     map, lets go a wait whose card left the queue, and narrows with `--days`; a wait for a full
     lane is a lifecycle record with cause `lane_full`, once at each end;
  6. a serial hold with no known path records no path, a serial wait left open by the previous
     release is lifted, a one-lane project records and reads no card record, a wait the box gate
     interrupts is lifted, and a wait that began before the `--days` window counts its part inside
     the window;
  7. a wait left open when recording turns off is lifted, a wait only the panel button recorded
     is lifted by a later poller when its card leaves TO-DO, the panel scan lifts the full-lane
     wait of the card it starts and leaves one still waiting, keeps open the wait of a card that
     loses the last free place for the next poller to record its new cause, and a scan holds the
     recorded-waits lock across its read-modify-write.
"""

TEST = "tests/test_the_overlap_is_measured_from_the_records.py"

ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SERIAL_HOLD = "beeverforge/lifecycle/serial_hold.py"
HANDED_BACK = "beeverforge/lifecycle/handed_back.py"
STARTED = "beeverforge/lifecycle/started.py"
PREDICTION = "beeverforge/lifecycle/lane_prediction.py"
MEASURE = "beeverforge/observability/lane_measure.py"
AUTONOMY = "beeverforge/observability/autonomy.py"
PANEL = "beeverforge/api/panel.html"
CLI = "beeverforge/cli.py"
FORGET = "beeverforge/product/forget.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # 1. the wait is a lifecycle record
    ("a wait for a path is not a lifecycle record", ACTIVITIES,
     "    for ref, hold in held.items():\n        said = lanes.said_overlaps(project.name, "
     "ref, hold.behind, hold.area,\n",
     "    for ref, hold in {}.items():\n        said = lanes.said_overlaps(project.name, "
     "ref, hold.behind, hold.area,\n"),
    ("a wait for a full lane is not a lifecycle record", ACTIVITIES,
     "    for ref, ahead in lane_full.items():\n"
     "        behind = str(ahead[0]) if ahead else \"\"\n",
     "    for ref, ahead in {}.items():\n"
     "        behind = str(ahead[0]) if ahead else \"\"\n"),
    ("a wait for a full lane is recorded with the overlap cause", SERIAL_HOLD,
     '    facts = {"behind": str(behind), "cause": LANE_FULL, "area": "", "path": "",\n',
     '    facts = {"behind": str(behind), "cause": OVERLAP, "area": "", "path": "",\n'),
    ("a wait's facts drop the paths that held it", SERIAL_HOLD,
     '             "detail": detail, "paths": held, "lane_idle": bool(lane_idle)}\n',
     '             "detail": detail, "paths": [], "lane_idle": bool(lane_idle)}\n'),
    ("a wait is written at every scan", SERIAL_HOLD,
     '                and all(last.facts.get(k, "") == facts[k] for k in _THE_WAIT)):\n',
     '                and False):\n'),
    ("a wait that ended is never lifted", ACTIVITIES,
     "    for ref, cause in previous.items():\n        if ref not in current:\n"
     "            if serial_hold.record_lifted(project, ref, tracker=tracker, cause=cause):\n",
     "    for ref, cause in previous.items():\n        if ref not in current and False:\n"
     "            if serial_hold.record_lifted(project, ref, tracker=tracker, cause=cause):\n"),
    ("a wait for a full lane is never lifted", ACTIVITIES,
     "        if serial_hold.record_lane_full(project, ref, behind, said=said, tracker=tracker):\n"
     "            now_open[str(ref)] = serial_hold.LANE_FULL\n",
     "        if serial_hold.record_lane_full(project, ref, behind, said=said, tracker=tracker):\n"
     "            now_open[str(ref)] = serial_hold.OVERLAP\n"),
    ("the paths shared by two predictions are not found", ACTIVITIES,
     "        paths = overlap.shared_paths(predictions.get(ref), predictions.get(hold.behind))\n",
     "        paths = []\n"),
    ("a card that left the queue is never lifted", ACTIVITIES,
     "    for ref, cause in previous.items():\n        if ref not in current:\n",
     "    for ref, cause in previous.items():\n        if ref not in current and ref in admitted:\n"),
    ("an empty TO-DO leaves earlier waits open", ACTIVITIES,
     "        if record_waits is not None:\n"
     "            await record_waits([], {}, {}, [], 1)  # let go every wait the last pass left\n",
     "        if False:\n"
     "            await record_waits([], {}, {}, [], 1)  # let go every wait the last pass left\n"),
    ("a wait outlives the last card leaving TO-DO", ACTIVITIES,
     "    if not candidates:\n"
     "        await _let_go_the_waits(project)\n"
     "        return []\n",
     "    if not candidates:\n"
     "        return []\n"),
    ("a wait the box gate interrupts stays open", ACTIVITIES,
     "        if not _bp.foreign_proofs_recorded(inp.project):\n"
     "            await _let_go_the_waits(project)\n"
     "            return []\n",
     "        if not _bp.foreign_proofs_recorded(inp.project):\n"
     "            return []\n"),
    ("a serial hold whose path is not known records its kind as a path", SERIAL_HOLD,
     "    elif area in SERIAL_KINDS or area in (UNKNOWN, UNREAD):\n        path = \"\"\n",
     "    elif area in (UNKNOWN, UNREAD):\n        path = \"\"\n"),
    ("a serial wait left open by the previous release is never lifted", SERIAL_HOLD,
     "        if actual in overlap.SERIAL_KINDS:\n            actual = OVERLAP\n",
     "        if False:\n            actual = OVERLAP\n"),
    ("a one-lane project records a wait and reads its card record", ACTIVITIES,
     "    if not lane_prediction.recording_on(project):\n        if open_waits:\n"
     "            lifted = _lift_the_waits(project, tracker, open_waits, set())\n",
     "    if False:\n        if open_waits:\n"
     "            lifted = _lift_the_waits(project, tracker, open_waits, set())\n"),
    ("a wait left open when recording turns off is never lifted", ACTIVITIES,
     "        if open_waits:\n"
     "            lifted = _lift_the_waits(project, tracker, open_waits, set())\n",
     "        if False:\n"
     "            lifted = _lift_the_waits(project, tracker, open_waits, set())\n"),
    ("a wait the panel button recorded is not in the last pass", ACTIVITIES,
     "    for ref, cause in open_waits.items():\n"
     "        if not lane_full_was_read and cause == serial_hold.LANE_FULL:\n"
     "            continue\n"
     "        previous[str(ref)] = cause\n",
     "    for ref, cause in {}.items():\n"
     "        if not lane_full_was_read and cause == serial_hold.LANE_FULL:\n"
     "            continue\n"
     "        previous[str(ref)] = cause\n"),
    ("the panel scan lifts a full lane wait of a card still waiting", ACTIVITIES,
     "        if not lane_full_was_read and cause == serial_hold.LANE_FULL:\n"
     "            continue\n",
     "        if False:\n            continue\n"),
    ("the panel scan leaves the wait of the card it starts open", CATALOG,
     "    if started:\n"
     "        await asyncio.to_thread(pickup._lift_the_started_waits, proj, tracker, started)\n",
     "    if started:\n        pass\n"),
    ("the panel scan lifts the overlap wait of a card it leaves waiting for a full lane",
     ACTIVITIES,
     "    for ref in _lift_the_waits(project, tracker, previous, current | keep_open):\n",
     "    for ref in _lift_the_waits(project, tracker, previous, current):\n"),
    ("a scan writes the waits without the lock", ACTIVITIES,
     "    lock = _acquire_the_waits_lock(project)\n"
     "    if lock is None:\n"
     "        return\n"
     "    try:\n"
     "        _record_the_waits_locked(project, tracker, admitted, held, last, predictions,\n"
     "                                 lane_idle=lane_idle, lane_full=lane_full,\n"
     "                                 last_lane_full=last_lane_full, lane=lane)\n"
     "    finally:\n"
     "        lock.release()\n",
     "    _record_the_waits_locked(project, tracker, admitted, held, last, predictions,\n"
     "                             lane_idle=lane_idle, lane_full=lane_full,\n"
     "                             last_lane_full=last_lane_full, lane=lane)\n"),
    ("a wait that began before the window is dropped", MEASURE,
     "    for history in all_histories.values():\n"
     "        for start, end, cause, idle_lane in _waits(history.rows):\n",
     "    for history in histories.values():\n"
     "        for start, end, cause, idle_lane in _waits(history.rows):\n"),
    ("a wait that began before the window is not cut to it", MEASURE,
     "            if floor is not None and start < floor:\n                start = floor\n",
     "            if False:\n                start = floor\n"),

    # 2. the prediction and the run's changed paths are on the record
    ("the start records no prediction", STARTED,
     '                           facts={"note": "", **predicted},\n',
     '                           facts={"note": ""},\n'),
    ("the outcome records no prediction", HANDED_BACK,
     "        facts.update(predicted)\n",
     "        pass\n"),
    ("the outcome records no changed paths", HANDED_BACK,
     "        facts.update(changed)\n",
     "        pass\n"),
    ("a one-lane project reads or computes a prediction", PREDICTION,
     "    if not recording_on(project):\n        return None\n",
     "    if False:\n        return None\n"),
    ("a sizer digest that cannot be read is swallowed as no paths", PREDICTION,
     "    digest = endings.digest(card)\n",
     "    try:\n        digest = endings.digest(card)\n    except Exception:\n        return []\n"),
    ("a lane that cannot be read is silently taken for one lane", PREDICTION,
     '    except Exception as exc:  # noqa: BLE001 — a lane unknown is not a lane above one\n'
     '        log.info("BEEVERFORGE_LANE_PREDICTION_UNREAD project=%s — the lane could not be read '
     '(%s)",\n'
     '                 getattr(project, "name", "?"), str(exc)[:120])\n'
     "        return False\n",
     '    except Exception:  # noqa: BLE001 — a lane unknown is not a lane above one\n'
     "        return False\n"),

    ("a derived path is kept in the recorded prediction", PREDICTION,
     "        prediction = areas.prediction_of(ticket, area_map, sizer_paths=sizer, "
     "derived=derived)\n",
     "        prediction = areas.prediction_of(ticket, area_map, sizer_paths=sizer, "
     "derived=())\n"),
    ("the recorded prediction leaves out the directory's hot paths", PREDICTION,
     "            prediction = hot_paths.touching(prediction, hot, derived=derived)\n",
     "            prediction = prediction\n"),

    # 3. the measurement from the records
    ("an unknown prediction counts as usable", MEASURE,
     '    if kind not in ("paths", "areas") or not values:\n        return False\n',
     "    if False:\n        return False\n"),
    ("a changed path nobody predicted is never counted", MEASURE,
     "                    if any(not _covers(kind, values, path, covered) for path in listed):\n",
     "                    if False:\n"),
    ("a declared areas map does not cover the paths it names", MEASURE,
     "                    if any(not _covers(kind, values, path, covered) for path in listed):\n",
     "                    if any(not _covers(kind, values, path, None) for path in listed):\n"),
    ("a directory prediction misses the files beneath it", MEASURE,
     '            if changed.strip("/") == folder or '
     'changed.strip("/").startswith(folder + "/"):\n',
     '            if changed.strip("/") == folder:\n'),
    ("idle time is not counted", MEASURE,
     "    idle = _union_seconds(idle_for_overlap)\n",
     "    idle = 0.0\n"),
    ("a wait for a full lane is left out of the denominator", MEASURE,
     "            waited.append((start, stop))\n",
     '            if cause == "overlap":\n                waited.append((start, stop))\n'),
    ("no wait gives a zero share instead of no share", MEASURE,
     "    idle_pct = (int(100 * idle // wait_total) if wait_total > 0 else None)\n",
     "    idle_pct = (int(100 * idle // wait_total) if wait_total > 0 else 0)\n"),
    ("no wait is not said as no card waited", MEASURE,
     "        else _say(\"idle.none\", language))\n",
     "        else \"\")\n"),
    ("the share divides by the span of the records", MEASURE,
     "    wait_total = _union_seconds(waited)\n",
     "    _first = min(when for h in histories.values() for r in h.rows\n"
     "                 if (when := _moment(getattr(r, \"ts\", \"\"))) is not None)\n"
     "    wait_total = ((latest - _first).total_seconds() if waited and latest else 0.0)\n"),
    ("overlapping waits are counted twice", MEASURE,
     "        if cur_b is None or a > cur_b:\n",
     "        if True:\n"),
    ("a wait that did not leave the lane idle counts as idle time", MEASURE,
     '            if cause == "overlap" and idle_lane:\n',
     '            if cause == "overlap":\n'),
    ("a full lane records its wait as leaving it idle", ACTIVITIES,
     "    lane_idle = len(kept) < room\n",
     "    lane_idle = True\n"),
    ("a card with no recorded prediction counts in the share", MEASURE,
     "        if prediction is not None:\n            measured.append((history, prediction))\n",
     "        measured.append((history, prediction))\n"),
    ("the days window does not narrow the measurement", AUTONOMY,
     '"lane_measure": lane_measure.measure(mine, project, language=language, since=start),',
     '"lane_measure": lane_measure.measure(mine, project, language=language),'),
    ("too few cards still gives a percentage", MEASURE,
     "    if n < limits.min_cards:\n",
     "    if False:\n"),
    ("the minimum setting is ignored", MEASURE,
     "    return Settings(min_cards=_min_setting(ENV_MIN_CARDS, DEFAULT_MIN_CARDS, low=0))\n",
     "    return Settings(min_cards=DEFAULT_MIN_CARDS)\n"),

    # 4. the surfaces, and forgetting
    ("the panel draws no measurement", PANEL,
     "  const m=a.lane_measure, ms=(m&&m.said)||{}, ml=ms.labels||{};\n",
     "  const m=null, ms={}, ml={};\n"),
    ("the command prints no measurement", CLI,
     '    measured = block.get("lane_measure")\n',
     "    measured = None\n"),
    ("a project's lane record outlives the project", FORGET,
     "    lanes.forget(t.name)\n",
     "    pass\n"),
]
