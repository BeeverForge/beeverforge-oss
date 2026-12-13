"""What the review of the waits found, proven by breaking it.

Each row breaks one guard added after the review and must turn its test red:

  2. A breakdown that gave no readable answer about what a card waits for files it undecided.
  3. `none` inside a `depends_on` list is no card; a shape that is no ref and no list is no
     decision.
"""

WAITS = "tests/test_a_wait_is_a_decision_never_a_mention.py"
TEST = WAITS

ROLE = "beeverforge/product/role.py"
AUTHORING = "beeverforge/product/authoring.py"
PARSE = "beeverforge/adapters/tracker/parse.py"

MUTATIONS = [

    # ── 2. a breakdown with no answer decided nothing ─────────────────────────────────────────────
    ("a missing answer is read as 'waits for nothing'", ROLE,
     "               for i in items):\n            return None\n        return [f\"#{item}\"",
     "               for i in items):\n            return []\n        return [f\"#{item}\""),

    ("a card is stamped decided whatever the draft answered", AUTHORING,
     "    decided = draft.depends_on is not None or bool(depends_on)\n",
     "    decided = True\n"),

    ("a wait on a card of the same breakdown is filed with nobody's name", AUTHORING,
     "    decided = draft.depends_on is not None or bool(depends_on)\n",
     "    decided = draft.depends_on is not None\n"),

    # ── 3. the fence ─────────────────────────────────────────────────────────────────────────────
    ("none inside a list is a card called none", PARSE,
     "        return [d for d in deps if str(d).strip().lower() != _NOTHING]",
     "        return list(deps)"),

    ("a shape that is no ref and no list is a decision when a decider is named", PARSE,
     "    if deps is not None and not isinstance(deps, (list, str)):\n        return None",
     "    if False:\n        return None"),
]
