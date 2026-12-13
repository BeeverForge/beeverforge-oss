"""#1025, proven by breaking it — what a card waits for is a decision, never a mention.

THE CLAIMS, each held by `tests/test_a_wait_is_a_decision_never_a_mention.py` unless a row names
another target:

  2. **Three states on the card**: `depends_on: []` and `none` are "decided: nothing", written even
     when empty, with who decided, when and the sentence — and an old reason never outlives the
     decision it explained.
  3. **The Tech Lead's cards are decided when written**: the breakdown's.
"""

TEST = "tests/test_a_wait_is_a_decision_never_a_mention.py"

PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"

MUTATIONS = [
    # ── 2. three states on the card ────────────────────────────────────────────────────────────
    ("an empty depends_on is read as nobody decided", PARSE,
     "    answered = isinstance(deps, list) or (isinstance(deps, str) and bool(deps.strip()))",
     "    answered = bool(deps) and (isinstance(deps, list) or isinstance(deps, str))"),

    ("a person's `none` is read as a card called none", PARSE,
     "        return [deps] if deps and deps.strip().lower() != _NOTHING else []",
     "        return [deps] if deps else []"),

    ("decided nothing is left out of the fence", AUTHORING,
     "    front[\"depends_on\"] = waits\n    front[DECIDED_BY]",
     "    if waits:\n        front[\"depends_on\"] = waits\n    front[DECIDED_BY]"),

    ("an old reason outlives the decision it explained", AUTHORING,
     "    for key in (\"depends_on\", DECIDED_BY, DECIDED_AT, DECIDED_BECAUSE):\n"
     "        front.pop(key, None)\n    front[\"depends_on\"] = waits",
     "    for key in (\"depends_on\", DECIDED_BY, DECIDED_AT):\n"
     "        front.pop(key, None)\n    front[\"depends_on\"] = waits"),

    # ── 3. the Tech Lead's cards are decided when written ──────────────────────────────────────
    ("a breakdown's card that waits for nothing is written undecided", AUTHORING,
     '        [f"depends_on: {json.dumps(waits, ensure_ascii=False)}"] if waits or waits_by else [])',
     '        [f"depends_on: {json.dumps(waits, ensure_ascii=False)}"] if waits else [])'),
]
