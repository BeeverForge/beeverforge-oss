"""The list a person asked for is written by the platform under the reply, never by the model.

THE CHECK: the reply carries the platform's composed list byte for byte, grouped as the list
groups it, in the person's language; a message that asks for no list has none under it; the
role is told to write only the opening.
"""

TEST = "tests/test_the_two_lists_are_answered_from_their_own_facts.py"
TOLD = "beeverforge/product/blockers_told.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("the list is not written under the reply", ENGINE,
     "    return blockers_told.the_list_said(ex.module, ex.lang)\n",
     "    return \"\"\n"),
    ("the list is always in English", ENGINE,
     "    return blockers_told.the_list_said(ex.module, ex.lang)\n",
     "    return blockers_told.the_list_said(ex.module, \"en\")\n"),
    ("every message gets a list", TOLD,
     "    if not asked:\n        return \"\"\n    said = _pick(_LIST_SAID, language)\n",
     "    asked = asked or intents.BUSINESS_REVIEW\n"
     "    said = _pick(_LIST_SAID, language)\n"),
    ("a group is said with another count than its items", TOLD,
     "said[\"group_\" + group].format(n=len(mine))",
     "said[\"group_\" + group].format(n=len(mine) + 1)"),
    ("the column is not composed", TOLD,
     "        if asked == intents.TECH_INTERVENTION:\n"
     "            lines = _tech_said(module, said)\n",
     "        if asked == intents.TECH_INTERVENTION:\n            return \"\"\n"),
    ("an empty column is not said", TOLD,
     "    if not rows:\n        return [said[\"tech_empty\"]]\n",
     "    if not rows:\n        return []\n"),
    ("the role may list the items", TOLD,
     "Never list, count, group ",
     "Do list, count, group "),
]
