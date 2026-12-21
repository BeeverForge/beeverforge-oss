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
     (directories and areas cover their paths), the minimum of cards, and the union of the waits
     over the recorded time;
  4. the panel and the command draw that one block, and a project's lane record is forgotten with
     its other records;
  5. the measurement counts only cards whose record holds a prediction, uses the declared area
     map, lets go a wait whose card left the queue, keeps a wait for a full lane out of idle time,
     and narrows with `--days`.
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

MUTATIONS = [
    # 1. the wait is a lifecycle record
    ("a wait for a path is not a lifecycle record", ACTIVITIES,
     "        if hold is not None:\n",
     "        if hold is not None and hold.area in overlap.SERIAL_KINDS:\n"),
    ("a wait's facts drop the paths that held it", SERIAL_HOLD,
     '             "detail": detail, "paths": held, "lane_idle": bool(lane_idle)}\n',
     '             "detail": detail, "paths": [], "lane_idle": bool(lane_idle)}\n'),
    ("a wait is written at every scan", SERIAL_HOLD,
     '                and all(last.facts.get(k, "") == facts[k] for k in _THE_WAIT)):\n',
     '                and False):\n'),
    ("only a serial-path wait is ever lifted", ACTIVITIES,
     "        elif last is None or was is not None:\n",
     "        elif last is None or (was is not None and was.area in overlap.SERIAL_KINDS):\n"),
    ("the paths shared by two predictions are not found", ACTIVITIES,
     "            paths = overlap.shared_paths(predictions.get(ref), "
     "predictions.get(hold.behind))\n",
     "            paths = []\n"),
    ("a card that left the queue is never lifted", ACTIVITIES,
     "    refs = list(admitted)\n    if last:\n        seen = set(refs)\n"
     "        refs.extend(ref for ref in last if ref not in seen)\n",
     "    refs = list(admitted)\n"),
    ("an empty TO-DO leaves earlier waits open", ACTIVITIES,
     "        if beside is not None:\n"
     "            await beside([], 1, [])  # still let go any wait the last pass left on a card's "
     "record\n",
     ""),
    ("a wait outlives the last card leaving TO-DO", ACTIVITIES,
     "        last = lanes.last_holds(project.name)\n        if last:\n"
     "            left = _tracker_for(project)\n"
     "            await asyncio.to_thread(_record_the_serial_waits, project, left, [], {}, last, "
     "None)\n            lanes.record(project.name, {})\n        return []\n",
     "        return []\n"),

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
     "        idle = _union_seconds(closed, span_start, span_end)\n",
     "        idle = 0.0\n"),
    ("overlapping waits are counted twice", MEASURE,
     "        if cur_b is None or a > cur_b:\n",
     "        if True:\n"),
    ("a wait that did not leave the lane idle counts as idle time", MEASURE,
     '            if facts.get("lane_idle", True) is False:\n',
     "            if False:\n"),
    ("a full lane records its wait as leaving it idle", ACTIVITIES,
     "    lane_idle = len(kept) < room\n",
     "    lane_idle = True\n"),
    ("a card with no recorded prediction counts in the share", MEASURE,
     "        if prediction is not None:\n            measured.append((history, prediction))\n",
     "        measured.append((history, prediction))\n"),
    ("the idle span includes rows before the hold was recorded", MEASURE,
     "    for history, _ in measured:\n        for row in history.rows:\n"
     '            when = _moment(getattr(row, "ts", ""))\n'
     "            if when is not None:\n                moments.append(when)\n",
     "    for history in histories.values():\n        for row in history.rows:\n"
     '            when = _moment(getattr(row, "ts", ""))\n'
     "            if when is not None:\n                moments.append(when)\n"),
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
