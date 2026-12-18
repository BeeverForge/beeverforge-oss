"""A breakdown round whose worker went away is run again — proven by breaking it.

THE CLAIMS:

  1. **A round whose heartbeat stopped, or whose worker was shut down, is run again**, the same
     round, a bounded number of times, and nobody is told.
  2. **What is not the worker's going away is not run again**: an error of the breakdown, the
     round's ceiling, an operator's cancel.
  3. **A card an earlier run wrote and never placed is placed by the run again**; a card with a
     record, or one that stands in a column, is left where it is; an unread record or board changes
     nothing.
"""

TEST = "tests/test_a_breakdown_round_that_lost_its_worker_is_run_again.py"
FILING = "tests/test_a_breakdown_run_again_after_a_partial_filing_files_nothing_twice.py"

WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
MODULE = "beeverforge/product/module.py"

MUTATIONS = [
    # ── 1. a round whose worker went away is run again ─────────────────────────────────────────
    ("a stopped heartbeat is not taken for a worker that went away", WORKFLOW,
     "        return cause.type == TimeoutType.HEARTBEAT\n",
     "        return False\n"),

    ("a worker shut down under the round is not taken for a worker that went away", WORKFLOW,
     "        return cause.type == _WORKER_SHUTDOWN\n",
     "        return False\n"),

    ("a round is run again without a bound", WORKFLOW,
     "if (re_runs_left <= 0 or not _the_worker_went_away(lost)",
     "if (False or not _the_worker_went_away(lost)"),

    ("a round run again is the next round, not the same one", WORKFLOW,
     "                    re_runs_left -= 1\n                    continue\n",
     "                    re_runs_left -= 1\n"
     "                    rounds_left = max(rounds_left - 1, 0)\n"
     "                    continue\n"),

    # ── 2. what is not the worker's going away ────────────────────────────────────────────────
    ("the ceiling of a round is run again too", WORKFLOW,
     "        return cause.type == TimeoutType.HEARTBEAT\n",
     "        return True\n"),

    ("an error the breakdown raised is run again too", WORKFLOW,
     "        return cause.type == _WORKER_SHUTDOWN\n",
     "        return True\n"),

    ("a breakdown an operator cancelled is run again", WORKFLOW,
     "        return task is None or task.cancelling() == 0\n",
     "        return True\n"),

    # ── 3. a card never placed ─────────────────────────────────────────────────────────────────
    ("a card found on the board and never placed stays without a column", MODULE,
     "        if not never_placed:\n            return\n        stands = ",
     "        if True:\n            return\n        stands = ",
     FILING),

    ("a card that has a record is placed again", MODULE,
     "        if not never_placed:\n            return\n        stands = ",
     "        if False:\n            return\n        stands = ",
     FILING),

    ("a record that cannot be read is taken for no record", MODULE,
     "            return\n        if not never_placed:",
     "            never_placed = True\n        if not never_placed:",
     FILING),

    ("a card that stands in a column is pulled out of it", MODULE,
     "        if stands != \"\":\n            return\n",
     "",
     FILING),

    ("a board that could not be read is taken for a card in no column", MODULE,
     "    if on_board is None:\n        return None\n",
     "    if on_board is None:\n        return \"\"\n",
     FILING),

    ("a card the board read does not contain is taken for a card in no column", MODULE,
     "    return on_board[key] if key else None\n",
     "    return on_board[key] if key else \"\"\n",
     FILING),

    ("a card's key is compared as typed, and not as the board read spells it", MODULE,
     "    key = board_key({k: \"here\" for k in on_board}, ref)\n",
     "    key = str(ref).lstrip(\"#\") if str(ref).lstrip(\"#\") in on_board else \"\"\n",
     FILING),

    ("the column of a found card is read from the board again, once per card", MODULE,
     "        stands = _column_on_the_read(on_board, ref)\n",
     "        stands = _column_on_the_read(\n"
     "            {str(t.number): str(getattr(t, \"column\", \"\") or \"\")\n"
     "             for t in self._read_board(whole=True)[0]}, ref)\n",
     "tests/test_breakdown_reuses_what_exists.py"),

    ("the breakdown's board read is not handed to the filing of each front", MODULE,
     "                                                       on_board=on_board))",
     "                                                       on_board=None))",
     FILING),

    ("a card cut before its door is left without a column by the run that finishes the round",
     MODULE,
     "        if stands != \"\":\n            return\n",
     "        if True:\n            return\n",
     "tests/test_a_breakdown_cut_by_a_restart_is_finished_by_the_next_worker.py"),

    ("a card found by the exact title of a card written by the same run is not placed", MODULE,
     "        if written.ok and written.existed and not written.just_asked:\n",
     "        if False:\n",
     FILING),
]
