"""A card in a needs-action column always has a way out, and every control tells the truth about
its state — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_card_in_needs_action_always_has_a_way_out.py`:

  1. **One function for the real state** (`runtime/card_state.py`): a live job first, else the
     card's record, else not started; an engine that could not be asked is never "no job".
  2. **The doors ask it**: retry and send-back-to-work put a card no job holds back in the queue
     through the start doors, the instruction written on it; a decision or a correction on it is
     taken; the ask to queue takes it; a card a live job holds is still refused.
  3. **Nothing stays stranded**: a card a needs-action column holds with nothing behind it is
     moved to the backlog with one comment, by the act that finds it and by `settle_stranded`.
  4. **What was said reaches the next run**, whether or not the card ever ended.
"""

TEST = "tests/test_a_card_in_needs_action_always_has_a_way_out.py"

STATE = "beeverforge/runtime/card_state.py"
CATALOG = "beeverforge/actions/catalog.py"
MODULE = "beeverforge/product/module.py"
ASKS = "beeverforge/product/techlead_asks.py"
TABLE = "beeverforge/lifecycle/table.py"
ENDINGS = "beeverforge/runtime/endings.py"
BOARD = "beeverforge/product/board_view.py"

MUTATIONS = [
    # ── 1. one function ────────────────────────────────────────────────────────────────────────
    ("a parked job is read as running", STATE,
     "        if _parked(job):\n",
     "        if False:\n"),

    ("an engine that could not be asked reads as no job", STATE,
     "    if rows is None:\n        log.warning(\"%s %s#%s — the engine could not be asked",
     "    if rows is None:\n        rows = []\n    if False:\n        log.warning(\"%s %s#%s — the "
     "engine could not be asked"),

    ("a merged change whose delivery is to come reads as not started", STATE,
     "    if (move is not None and str(move.after or \"\") in _DELIVERY_TO_COME) \\\n"
     "            or reading.merged_and_not_delivered(history):\n",
     "    if False:\n"),

    ("a question waiting on the card is not read", STATE,
     "        if asked:\n            kind = ASKED\n",
     "        if False:\n            kind = ASKED\n"),

    ("a card nothing is behind is not stranded", STATE,
     "                and self.kind in (NOT_STARTED, ENDED, AWAITING_REFINEMENT))\n",
     "                and self.kind in ())\n"),

    # ── 2. the doors ───────────────────────────────────────────────────────────────────────────
    ("retry on a card with no job says it is not parked again", CATALOG,
     "    if not choice:\n        sent = await _back_to_the_queue(project, issue, by=by, floor=True)\n",
     "    if False:\n        sent = await _back_to_the_queue(project, issue, by=by, floor=True)\n"),

    ("send back to work on a card with no job refuses it as not parked", CATALOG,
     "    sent = await _back_to_the_queue(\n        project, ref, by=by,\n",
     "    sent = None and await _back_to_the_queue(\n        project, ref, by=by,\n"),

    ("the instruction is not written on the card", CATALOG,
     "    if write is not None:\n        written = await asyncio.to_thread(write)\n",
     "    if False:\n        written = await asyncio.to_thread(write)\n"),

    ("a correction of a card no job holds is refused as started", MODULE,
     "        if state.live:\n            return started, column\n",
     "        if True:\n            return started, column\n"),

    ("the ask to queue refuses a card no job holds as not in the backlog", ASKS,
     "    if stage not in WAITING_ON_A_PERSON_KEYS or not callable(state_of):\n",
     "    if True:\n"),

    ("the ask to queue takes a card a live job holds", ASKS,
     "    if state.started or state.kind in (card_state.ASKED, card_state.UNREADABLE,\n"
     "                                       card_state.UNKNOWN, card_state.CLOSED):\n",
     "    if False:\n"),

    # ── 3. nothing stays stranded ──────────────────────────────────────────────────────────────
    ("a stranded card is left where it is", STATE,
     "    if not state.stranded:\n        return \"\"\n    from beeverforge.lifecycle import",
     "    if True:\n        return \"\"\n    from beeverforge.lifecycle import"),

    ("the door refuses a stranded card out of its park", TABLE,
     "    CardEvent.REORDERED: frozenset({State.BACKLOG, State.TODO, State.WAITING_ON_A_PERSON}),",
     "    CardEvent.REORDERED: frozenset({State.BACKLOG, State.TODO}),"),

    ("the settling move says nothing on the card", TABLE,
     # re-pinned 2026-12-12 (merged with the door before the lane): a card the factory cannot do
     # yet carries its comment on the same move
     "        said = (Comment(),) if ((facts.get(TURNED_AWAY) or facts.get(CANNOT_YET)\n"
     "                                 or facts.get(\"settled\"))\n",
     "        said = (Comment(),) if ((facts.get(TURNED_AWAY) or facts.get(CANNOT_YET))\n"),

    ("the operator command lists a card a live job holds as moved", CATALOG,
     "        else:\n            stays.append({**row, \"column\": column})\n",
     "        else:\n            moved.append({**row, \"column\": column})\n"),

    ("the board read does not say whether a job is behind a needs-action card", BOARD,
     "        card[\"has_job\"] = None if live is None else card[\"ref\"] in live\n",
     "        card[\"has_job\"] = False\n"),

    ("the card view offers no way out", CATALOG,
     "    way_out = (\"answer\" if state.kind == card_state.PARKED else\n",
     "    way_out = (\"\" if True else\n"),

    # ── 4. what was said reaches the next run ──────────────────────────────────────────────────
    ("a card that never ended is handed nothing again", ENDINGS,
     "        since = since_the_last_run(history) if history is not None else \"\"\n"
     # re-pinned 2026-12-13: each comment is handed with its author's standing
     "        return with_their_standing(project, ref, said_since(tracker.comments(ref), since),",
     "        since = since_the_last_ending(history) if history is not None else None\n"
     "        if since is None:\n            return []\n"
     "        return with_their_standing(project, ref, said_since(tracker.comments(ref), since),"),

    # ── an install without the engine's client ─────────────────────────────────────────────────
    ("a deployment with no engine reads as could not tell", STATE,
     "    return [] if not ENGINE.declared() else None\n",
     "    return None\n"),

    ("the board says nothing when the jobs were not read", BOARD,
     "        gaps.append(\"whether a job is behind a card that needs action could not be read\")\n",
     "        pass\n"),
]
