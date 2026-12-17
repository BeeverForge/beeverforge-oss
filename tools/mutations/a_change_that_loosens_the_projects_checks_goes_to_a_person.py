"""A change that loosens the project's own checks never merges without a person, who is told what.

THE CHECK: an ignore added, a threshold lowered, a check tool moved back or removed, a gate step
removed or made non-blocking is read from the diff's lines (`policy/loosened.py`) and holds the
merge whatever the policy; the pull request names each; the workspace's repair is on the record.
"""

TEST = "tests/test_a_change_that_loosens_the_projects_checks_goes_to_a_person.py"
LOOSENED = "beeverforge/policy/loosened.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
MACHINE = "beeverforge/orchestrator/machine.py"
HANDED_BACK = "beeverforge/lifecycle/handed_back.py"

MUTATIONS = [
    ("a loosening does not hold the merge", POLICY,
     "    if result.checks_loosened:\n        return False\n",
     "    if False:\n        return False\n"),
    ("an entry added to an ignore list is not read", LOOSENED,
     "        if _IGNORES.match(key):\n            new = sorted(now - removed.get(key, set()))\n",
     "        if False:\n            new = sorted(now - removed.get(key, set()))\n"),
    ("a check tool moved back is not read", LOOSENED,
     "            elif was and now and _version(now) < _version(was):\n",
     "            elif False:\n"),
    ("a tool moved between dependency files reads as removed", LOOSENED,
     "            now = after.get(tool, after_all.get(tool))\n",
     "            now = after.get(tool)\n"),
    ("a threshold raised reads as lowered", LOOSENED,
     "        if (_MINIMUMS.match(key) and lower) or (_MAXIMUMS.match(key) and not lower):\n",
     "        if True:\n"),
    ("the diff's reading never reaches the result", MACHINE,
     "    result.checks_loosened = loosened_policy.said(diff)\n",
     "    result.checks_loosened = []\n"),
    ("the pull request does not say what was loosened", MACHINE,
     "        if result.checks_loosened:\n            lines += [\"\", "
     "loosened_policy.reason(result.checks_loosened)]\n",
     "        if False:\n            lines += [\"\", "
     "loosened_policy.reason(result.checks_loosened)]\n"),
    ("a push to an armed merge that loosens a check keeps the merge armed", MACHINE,
     "            if supp or loose or hits or unread or unreadable or lost_tests:",
     "            if supp or hits or unread or unreadable or lost_tests:"),
    ("the repair is not on the card's record", HANDED_BACK,
     "        if event in (CardEvent.PR_OPENED, CardEvent.MERGED):\n"
     "            facts.update(the_repair(result))\n",
     "        if False:\n            facts.update(the_repair(result))\n"),
]
