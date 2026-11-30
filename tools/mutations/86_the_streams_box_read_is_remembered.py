"""#86: the panel's stream reads each project's box at most once a minute, not on every tick.

One row per check: the stream reads the box on every tick, the window never ends, a proof, a
registration, an edit or a toggle leaves the old verdict, a removed project is still served, and a
failed read is kept.
"""

TEST = "tests/test_the_streams_box_read_is_remembered.py"
APP = "beeverforge/api/app.py"

MUTATIONS = [
    ("the stream reads every box on every tick", APP,
     "    box_of = _stream_box_health if _box_remembered.get() else _box_health",
     "    box_of = _box_health"),

    ("the window never ends", APP,
     "    if held is not None and now < held[0]:",
     "    if held is not None:"),

    ("an action through the generic route leaves the old verdict", APP,
     '    _forget_after((name or "").strip().lower(), body.params)\n',
     ""),

    ("a proof through the generic route leaves the old verdict", APP,
     '{"box_prove", ', '{'),

    ("an edit through the generic route leaves the old verdict", APP,
     'or action.startswith("project_")', 'or False'),

    ("a read in flight when a project is forgotten is stored", APP,
     "        if forgets == _box_forgets:\n", "        if True:\n"),

    ("a toggle leaves the old verdict", APP,
     "    _forget_box(name)\n    _raise_unless_ok(outcome)\n    return {\"ok\": True, \"enabled\"",
     "    _raise_unless_ok(outcome)\n    return {\"ok\": True, \"enabled\""),

    ("a registration leaves the old verdict", APP,
     "    _forget_box(body.name)\n", ""),

    ("a project that is gone is still served", APP,
     "    if _box_remembered.get():\n        _forget_removed_boxes({p.name for p in projects})\n",
     "    if False:\n        _forget_removed_boxes({p.name for p in projects})\n"),

    ("a failed read is kept for the window", APP,
     '        return {"state": "unknown", "detail": "the box could not be read from here",\n'
     '                "gate": "", "image": "", "at": ""}\n    with _box_memo_lock:',
     '        read = {"state": "unknown", "detail": "the box could not be read from here",\n'
     '                "gate": "", "image": "", "at": ""}\n    with _box_memo_lock:'),

    ("every reader is handed the remembered verdict itself, so one caller's edit reaches the rest",
     "beeverforge/api/app.py",
     "        return copy.deepcopy(held[1])   # every reader its own: a caller's edit never reaches the memo",
     "        return held[1]"),
]
