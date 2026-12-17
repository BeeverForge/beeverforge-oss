"""Asked what happened on a card, the product owner is handed an account built from its record: the
workspace repair, each pass with who asked and what it changed or put back, the reviews, the merge.
"""

TEST = "tests/test_what_happened_on_a_card_is_told_from_its_record.py"
STORY = "beeverforge/lifecycle/story.py"
ENGINE = "beeverforge/product/engine.py"
CLAIMS = "beeverforge/product/board_claims.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the account leaves out what a pass changed", STORY,
     "                (_the_pass(facts) or \"what it changed was not recorded\") + \".\") if x)",
     "                \"\") if x)"),
    ("the account leaves out the workspace's repair", STORY,
     "            extra += [_repaired(facts), ", "            extra += [\"\", "),
    ("the account forgets who asked for a pass", STORY,
     "            + (f\" (asked by {by})\" if event == \"adjusted\" and by else \"\"))",
     "            + \"\")"),
    ("the account is not in the order things happened", STORY,
     "    for row in rows_:\n        event = str(getattr(row, \"event\", \"\") or \"\")\n"
     "        facts = getattr(row, \"facts\", None) or {}\n        what = _ACCOUNT",
     "    for row in reversed(rows_):\n        event = str(getattr(row, \"event\", \"\") or \"\")\n"
     "        facts = getattr(row, \"facts\", None) or {}\n        what = _ACCOUNT"),
    ("the story keeps no pass", STORY,
     "        if event == \"adjusted\":\n            found[\"passes\"]",
     "        if event == \"never\":\n            found[\"passes\"]"),
    ("a question about what happened asks for no story", CLAIMS,
     "        if _ASKS_STORY.search(sentence):\n            out.story += cards\n", ""),
    ("the role is not handed the account", ENGINE,
     "    carried = _with_the_story(carried, _the_story_of(ex))\n", ""),
    ("an account is handed for any message", ENGINE,
     "    cards = list(dict.fromkeys(board_claims.asked(ex.text).story))[:3]\n",
     "    cards = list(dict.fromkeys(board_claims.asked(ex.text).story or [\"107\"]))[:3]\n"),
    ("a pass claims every file it touched was put back", MACHINE,
     "        put_back = ([p for p in touched if p in paths_before and p not in after]\n",
     "        put_back = ([p for p in touched if p in paths_before]\n"),
    ("a pass nobody measured is recorded as having changed nothing", ACTIVITIES,
     "if inp.measured else {})},", "if True else {})},"),
]
