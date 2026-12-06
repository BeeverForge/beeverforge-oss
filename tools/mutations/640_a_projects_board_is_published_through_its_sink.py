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
The capability (row 11): a sink that does not take the board is read for anyway.
"""

TEST = "tests/test_a_projects_board_is_published_through_its_sink.py"

BOARD = "beeverforge/observability/board_publication.py"
DOOR = "beeverforge/lifecycle/card.py"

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
     "        _publish_the_board(ports)\n        return Transition(",
     "        return Transition("),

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
]
