"""#1025, proven by breaking it — what a card waits for is a decision, never a mention.

THE CLAIMS, each held by `tests/test_a_wait_is_a_decision_never_a_mention.py` unless a row names
another target:

  1. **No door reads a mention as a wait**: the reader reads `depends_on` only.
  2. **Three states on the card**: `depends_on: []` and `none` are "decided: nothing", written even
     when empty, with who decided, when and the sentence — and an old reason never outlives the
     decision it explained.
  3. **The Tech Lead's cards are decided when written**: the breakdown's, and a split's children.
"""

TEST = "tests/test_a_wait_is_a_decision_never_a_mention.py"

WAITS = "beeverforge/runtime/waits.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CARDS_MD = "beeverforge/org_defaults/roles/techlead_cards.md"

MUTATIONS = [
    # ── 1. no door reads a mention as a wait ───────────────────────────────────────────────────
    ("a card that declares nothing waits for the cards its text names again", WAITS,
     '                        NOT_A_CARD, where or "?", cut)\n    return out\n',
     '                        NOT_A_CARD, where or "?", cut)\n'
     '    return out or [ref for ref, _ in named_in(card)]\n'),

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

    ("a split's child is not the Tech Lead's decision", ACTIVITIES,
     "        front[DECIDED_BY] = TECH_LEAD\n",
     ""),

    ("the writer of the cards is no longer told to decide for every card a text names", CARDS_MD,
     "leave it out. `\"depends_on\": []` says the card waits for no card of the board, and that is "
     "an\nanswer, not an omission.",
     "leave it out."),

    # ── what the review of the pull request found (2026-12-13) ─────────────────────────────────
    ("a wait written with a space after the hash is dropped as no card", WAITS,
     "    return bool(_A_CARD.fullmatch(canonical_ref(value)))",
     "    return bool(re.fullmatch(rf\"\\s*#?{REF_AS_WRITTEN}\\s*\", str(value or \"\")))"),

    ("a judgement that says neither yes nor no is taken for a no", WAITS,
     "            if isinstance(a, dict) and isinstance(a.get(\"waits\"), bool)}",
     "            if isinstance(a, dict)}"),
]
