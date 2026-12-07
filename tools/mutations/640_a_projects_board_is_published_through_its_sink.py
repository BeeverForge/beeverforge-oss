"""#640 — a project's board is published through the sink when it changes, and every way it can go
back to publishing every read, reading faster than the board row says, skipping the read after a
card action, or drawing a board that could not be read as an empty one is red.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/640_a_projects_board_is_published_through_its_sink.py

The hash guard (rows 1-3): every read offered again, a hash that does not cover the board, a hash
that survives the marker so the board that comes back is never published. The cadence bound (rows
4-6): a read inside `poll_seconds`, a board with no cadence read on a tick, a round after an action
that obeys the cadence. The after-action publication (row 7): the door that publishes nothing.
The `None` distinction (rows 8-10): a marker that says readable, a board with no cards published as
a board, a read that raises published as a failed round and not as a board that could not be read.
The capability (row 11): a sink that does not take the board is read for anyway. The review (rows
12-18): the door's `after_action`, a busy lock dropping a change, the holder's second read, a board
with no columns drawn as unread, a hosted row never read on the schedule, a split publishing per
child, the scheduled round without the board.
"""

TEST = "tests/test_a_projects_board_is_published_through_its_sink.py"

BOARD = "beeverforge/observability/board_publication.py"
DOOR = "beeverforge/lifecycle/card.py"
PORTS = "beeverforge/lifecycle/ports.py"
ACTS = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    # ── the hash guard ──────────────────────────────────────────────────────────────────────────
    ("every board read is offered again, changed or not", BOARD,
     "    something = bool(state.changed(pub.rows)) or state.header_changed(pub)\n"
     '    pub = pub.model_copy(update={"rows": state.changed(pub.rows)})\n',
     "    something = True\n"),

    ("the hash covers only the key, so a changed board is never published", BOARD,
     "                       rows=[PublishedRow(key=KEY, hash=publication.content_hash(body),\n",
     "                       rows=[PublishedRow(key=KEY, hash=publication.content_hash(KEY),\n"),

    ("the hash of the board before a failed read survives it", BOARD,
     "        state.hashes.pop(KEY, None)\n",
     "        pass\n"),

    # ── the cadence bound ───────────────────────────────────────────────────────────────────────
    ("a scheduled round reads inside the board's poll_seconds", BOARD,
     "        if _too_soon(state, now, cadence_seconds):\n",
     "        if False:\n"),

    ("a board that says no cadence is read on a tick", BOARD,
     "        if cadence_seconds is None:\n",
     "        if False:\n"),

    ("a round after a card action obeys the cadence", BOARD,
     "    if not after_action:\n",
     "    if True:\n"),

    # ── the publication after an action ─────────────────────────────────────────────────────────
    ("the door publishes nothing after a card action", DOOR,
     "            _publish_the_board(ports)\n",
     "            pass\n"),

    # ── "could not be read" is not "empty" ──────────────────────────────────────────────────────
    ("the marker says the board was readable", BOARD,
     "ts=now.isoformat(), unreadable=True)\n",
     "ts=now.isoformat(), unreadable=False)\n"),

    ("a board whose cards could not be read is published as a board", BOARD,
     '    if body.get("columns") is None or body.get("cards") is None:\n'
     "        return unreadable\n",
     ""),

    ("a read that raised is a failed round and not a board that could not be read", BOARD,
     "        view = None\n    pub = _publication(",
     "        raise\n    pub = _publication("),

    # ── the capability ──────────────────────────────────────────────────────────────────────────
    ("a sink that does not take the board is read for anyway", BOARD,
     "    if not publication.takes(sink, MODEL):\n        return RoundResult(project, "
     'said=f"the sink does not take {MODEL}")\n    lock',
     "    if False:\n        return RoundResult(project, "
     'said=f"the sink does not take {MODEL}")\n    lock'),

    # ── the review of the first pass ────────────────────────────────────────────────────────────
    ("the real door stops asking for the round after an action", PORTS,
     "publish_project(self.project, after_action=True)",
     "publish_project(self.project)"),

    ("a publication that finds the lock busy is dropped", BOARD,
     "                dirty.touch()\n",
     "                pass\n"),

    ("the holder does not read again for a mark left while it read", BOARD,
     "            if not _take_dirty(dirty):\n                break\n",
     "            break\n"),

    ("a board with no columns is a board that could not be read", BOARD,
     '    if body.get("columns") is None and body.get("cards") is None and body.get("why"):\n',
     "    if False:\n"),

    ("a board with no cadence is not read on the schedule", BOARD,
     "cadence_seconds=cadence_of(board) or fallback_cadence,",
     "cadence_seconds=cadence_of(board),"),

    ("a split publishes once per child", ACTS,
     'event_id=_this_activitys_event("filed"), publish=False)',
     'event_id=_this_activitys_event("filed"))'),

    ("the scheduled round never publishes the board", ACTS,
     '        parts.append("board: " + board_publication.publish_project(\n'
     "            project, sink=sink, fallback_cadence=WORK_HISTORY_MIN_SECONDS).said)",
     '        parts.append("board: skipped")'),

    # ── the repair: the publication is off the transition's path, on one reused worker ──────────
    ("the door reads the board inline, between its own state changes and its return", DOOR,
     "        board_publication.schedule(str(ports.name), publish)\n",
     "        publish()\n"),

    ("every publication starts a worker of its own", BOARD,
     "        if _worker is None:\n",
     "        if True:\n"),
]
