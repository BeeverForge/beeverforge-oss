"""A decision with a written answer reads ANSWERED in any order its rows are read in (#814).

A decision the person replied to is closed as `replied`; a written answer later appends a second
closed row with the same key, `answered` with `answered_in`. `fold` kept the last closed row it
read, so a scan that returned `replied` after `answered` showed the decision as REPLIED and a later
conversation asked it again. `fold` now never lets a closed row that does not read ANSWERED replace
a DECISION that does; every other loop keeps "the last closed write wins". Each row below is one
way that guard could come undone, and the guard must go red on each.
"""

TEST = "tests/test_a_written_answer_outlives_any_read_order.py"

_LEDGER = "beeverforge/memory/ledger.py"
_GUARD = ("        if (kept.kind == DECISION\n"
          "                and decision_ended(kept) == ANSWERED\n"
          "                and decision_ended(row) != ANSWERED):\n")

MUTATIONS = [
    ("THE DEFECT: no guard, so a `replied` row read after the `answered` one wins and the "
     "decision reads REPLIED again",
     _LEDGER, _GUARD, "        if False:\n",
     "tests/test_a_written_answer_outlives_any_read_order.py"
     "::test_a_written_answer_reads_answered_in_every_read_order"),

    ("the guard is widened to every kind, so a remedy or a question no longer keeps its last "
     "closed write",
     _LEDGER, "        if (kept.kind == DECISION\n", "        if (True\n",
     "tests/test_a_written_answer_outlives_any_read_order.py"
     "::test_other_loops_keep_the_last_closed_write"),

    ("the kept row is judged by its outcome alone, so a legacy `answered` close with no place "
     "outlives a later cancel",
     _LEDGER, "                and decision_ended(kept) == ANSWERED\n",
     "                and kept.outcome == ANSWERED\n",
     "tests/test_a_written_answer_outlives_any_read_order.py"
     "::test_a_decision_never_answered_keeps_the_last_closed_write"),

    ("the incoming row is skipped whatever it says, so a later written answer no longer replaces "
     "an earlier one",
     _LEDGER, "                and decision_ended(row) != ANSWERED):\n",
     "                and True):\n",
     "tests/test_a_written_answer_outlives_any_read_order.py"
     "::test_a_later_written_answer_replaces_an_earlier_one"),
]
