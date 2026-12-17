"""`beeverforge records where` says a move is half done (a sandbox check of 2026-12-13): the records
in both repositories, the card that finishes it, and no command for a move already made."""

TEST = "tests/test_beeverforge_records_where_says_where_every_projects_records_live.py"
WHERE = "beeverforge/onboarding/records_where.py"
MOVE = "beeverforge/onboarding/move_records.py"

MUTATIONS = [
    ("THE DEFECT: records in both places are said to be in the code repository", WHERE,
     "        _half_done(project, found, code=code, context=context)\n",
     "        pass\n"),

    ("a move with something left to take is called half done", WHERE,
     "        if planned.refused or not planned.half_done:\n",
     "        if planned.refused:\n"),

    ("the card that finishes it is not asked for", WHERE,
     "        move_records.the_card_that_finishes(project, planned)\n",
     ""),

    ("a tracker that could not answer reads as no card filed", MOVE,
     "    if tracker is None:\n        return None, \"\"\n    try:\n",
     "    if tracker is None:\n        return \"\", \"\"\n    try:\n"),

    ("a half-done move is not counted among those the code repository still holds", WHERE,
     "    held = [w for w in found if w.state in (CODE, HALF)]\n",
     "    held = [w for w in found if w.state == CODE]\n"),

    ("the move's command is printed for a move already made", WHERE,
     "                if self.state == CODE and self.context_repo else \"\")\n",
     "                if self.state in (CODE, HALF) and self.context_repo else \"\")\n"),
]
