"""What the review of the waits found, proven by breaking it.

Each row breaks one guard added after the review and must turn its test red:

  1. A person's decision equal to the one on the card is theirs: re-stamped with who, when, why;
     the same person saying the same thing writes nothing and says it was so.
  2. A breakdown that gave no readable answer about what a card waits for files it undecided.
  3. `none` inside a `depends_on` list is no card; a shape that is no ref and no list is no
     decision.
  4. A reason longer than the dictated limit is refused in a sentence at every door.
  5. A stopped pass that changed files and said what it lacked is judged by its change.
"""

WAITS = "tests/test_a_wait_is_a_decision_never_a_mention.py"
LACKS = "tests/test_what_the_builder_lacks_is_said.py"
TEST = WAITS

MODULE = "beeverforge/product/module.py"
CONFIRM = "beeverforge/product/confirm.py"
CATALOG = "beeverforge/actions/catalog.py"
ROLE = "beeverforge/product/role.py"
AUTHORING = "beeverforge/product/authoring.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
MACHINE = "beeverforge/orchestrator/machine.py"

MUTATIONS = [


    # ── 1. a person's decision is theirs ──────────────────────────────────────────────────────────
    ("a person's decision equal to the Tech Lead's writes nothing", MODULE,
     "            if waits != old_waits or undecided or not was_theirs:\n",
     "            if waits != old_waits or undecided:\n"),

    ("a key typed in lowercase is a card the board does not hold", MODULE,
     "        spelled = {str(t.number).upper(): t.number for t in tickets}",
     "        spelled: dict[str, str] = {}"),

    ("the same person saying the same thing again writes again", MODULE,
     "            if waits != old_waits or undecided or not was_theirs:\n",
     "            if True:\n"),

    ("a yes to what the card already says claims a write", CONFIRM,
     "                       already=bool(result.existed), language=lang),",
     "                       already=False, language=lang),"),

    ("the row says 'corrected' for a write that changed nothing", CATALOG,
     '    if getattr(result, "ok", False) and getattr(result, "existed", False):\n',
     "    if False:\n"),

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

    ("the row records a reason of any length", CATALOG,
     "    if len(why) > DICTATED_LIMIT:\n        return refused(INVALID, f\"nothing was changed: the reason is",
     "    if False:\n        return refused(INVALID, f\"nothing was changed: the reason is"),

    ("a stopped pass that wrote half a document ends as material missing", MACHINE,
     "        return rc == 0 and not status.strip() and self._unchanged(ws, base)",
     "        return True", LACKS),

    ("a stopped pass with a commit on its branch is taken for one that changed nothing", MACHINE,
     "        return rc == 0 and not status.strip() and self._unchanged(ws, base)",
     "        return rc == 0 and not status.strip()", LACKS),
]
