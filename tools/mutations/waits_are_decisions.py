"""#1025, proven by breaking it — what a card waits for is a decision, never a mention.

THE CLAIMS, each held by `tests/test_a_wait_is_a_decision_never_a_mention.py` unless a row names
another target:

  1. **No door reads a mention as a wait**: the reader reads `depends_on` only.
  2. **Three states on the card**: `depends_on: []` and `none` are "decided: nothing", written even
     when empty, with who decided, when and the sentence — and an old reason never outlives the
     decision it explained.
  3. **The Tech Lead's cards are decided when written**: the breakdown's, and a split's children.
  4. **An undecided card is decided once at its start**, in the sizing call, through the card's
     door with one comment; only for OPEN cards of the same board; never again once decided; half an
     answer is no decision; a judge that cannot run neither starts nor returns the card, and a
     person is asked after a bounded number of tries — at once where nothing sizes it.
  5. **A person overrules, and it sticks**: on any card not started, with their reason, through
     the row, the product owner's act and its yes.
  6. **Every wait says its cause**: the pickup, the board, the Tech Lead's and the product owner's
     files, in both languages.
"""

TEST = "tests/test_a_wait_is_a_decision_never_a_mention.py"
WORKFLOW = ("tests/test_temporal_workflow.py::"
            "test_a_card_that_waits_or_is_undecided_is_skipped_and_stays_queued")
PREFLIGHT = "tests/test_preflight.py::test_preflight_never_resizes_a_split_child"

WAITS = "beeverforge/runtime/waits.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
AUTHORING = "beeverforge/product/authoring.py"
MODULE = "beeverforge/product/module.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
WORKFLOW_PY = "beeverforge/runtime/temporal/workflow.py"
TECHLEAD = "beeverforge/adapters/agent/techlead.py"
BOARD = "beeverforge/product/board_view.py"
SIGHT = "beeverforge/techlead/sight.py"
ASKS = "beeverforge/product/techlead_asks.py"
MODEL = "beeverforge/product/model.py"
CATALOG = "beeverforge/actions/catalog.py"
ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
CARDS_MD = "beeverforge/org_defaults/roles/techlead_cards.md"
SIZER_MD = "beeverforge/org_defaults/roles/sizer.md"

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

    ("the harness brief drops the question", TECHLEAD,
     "    parts += waits_section(context.waits_to_judge)\n",
     ""),

    ("the sizer's instructions no longer ask the question", SIZER_MD,
     "**must that card be delivered before this one can be done and proven?** ",
     ""),

    ("the decision is written with no comment", ACTIVITIES,
     '                           facts={"note": comment}, act=act, tracker=tracker,',
     '                           facts={}, act=act, tracker=tracker,'),

    ("half an answer is taken for a decision", WAITS,
     "    if not asked or any(_key(ref) not in said for ref, _ in asked):",
     "    if not asked:"),

    ("a decided card is judged again", ACTIVITIES,
     "    if ticket is None or waits.decided(ticket):\n        return []",
     "    if ticket is None:\n        return []"),

    ("a closed card the text names is asked about", ACTIVITIES,
     '        if str(getattr(named, "state", None) or "open").lower() != "closed":',
     "        if True:"),

    ("a card the board does not hold is asked about", ACTIVITIES,
     "            if _not_found(exc):\n                activity.logger.info(\"BEEVERFORGE_WAITS_NAMED_NOT_ON_THE_BOARD",
     "            if False:\n                activity.logger.info(\"BEEVERFORGE_WAITS_NAMED_NOT_ON_THE_BOARD"),

    ("another repository's card is asked about", WAITS,
     "                if owner and here and owner.lower() != here:",
     "                if False:"),

    ("the card a child was split from is asked about", WAITS,
     "                if key in (own, parent) or key in seen:",
     "                if key in (own,) or key in seen:",
     PREFLIGHT),

    ("a judge that cannot run lets the card start unsized", ACTIVITIES,
     "        if to_judge():\n            return _the_judge_could_not_run(",
     "        if False:\n            return _the_judge_could_not_run("),

    ("a judge that cannot run never reaches a person", ACTIVITIES,
     "    if not never and tries < JUDGE_TRIES:",
     "    if not never:"),

    ("a project that never sizes retries instead of asking a person", ACTIVITIES,
     "                                            reason, lang=_lang, never=reason in _NEVER_JUDGED)",
     "                                            reason, lang=_lang, never=False)"),

    ("the workflow starts a card the Tech Lead decided waits", WORKFLOW_PY,
     '        if v.verdict == "waits":',
     '        if False:',
     WORKFLOW),

    # ── 5. a person overrules, and it sticks ───────────────────────────────────────────────────
    ("the waits of a card typed on the board cannot be corrected", MODULE,
     "        only_the_waits = criteria is None and not verified_by and depends_on is not None",
     "        only_the_waits = False"),

    ("a person's none on a card nobody decided for writes nothing", MODULE,
     "            if waits != old_waits or undecided or not was_theirs:",
     "            if waits != old_waits:"),

    ("the person is not written as who decided", MODULE,
     "                    body = with_depends_on(body, waits, by=actor, at=_now_utc(),",
     "                    body = with_depends_on(body, waits, by=\"tech-lead\", at=_now_utc(),"),

    ("the row drops the person's reason", CATALOG,
     "        verified_by=how or None, **({\"because\": why} if why else {})))",
     "        verified_by=how or None))"),

    ("a second repository's queued card is listed as the default repository's", SIGHT,
     "            cards.append(card if \"/\" not in ref or \"/\" in str(card.id)",
     "            cards.append(card if True"),

    ("a wait already on the card, on a card the board does not show, refuses the rest", MODULE,
     "    known = {*held, *(canon(w) for w in stood)}",
     "    known = set(held)"),

    ("a wait the card already carries is never checked again, a circle included", MODULE,
     "    for ref in waits:\n        if canon(ref) == this:",
     "    waits = [w for w in waits if w not in stood]\n    for ref in waits:\n"
     "        if canon(ref) == this:"),

    ("a second repository's card on the board is not found there", MODULE,
     "    held = {canon(t.number): t for t in tickets}",
     "    held = {t.number: t for t in tickets}"),

    ("a move that breaks a wait on another repository's card is made", ASKS,
     "    return {_shown(canonical_ref(w)) for w in waits_of(card)}",
     "    return {f\"#{canonical_ref(w)}\" for w in waits_of(card)}"),

    ("the product owner has no act for a wait", ROLE,
     '    (WAITS_MARKER, _WAITS_RE, "waits", "waits"),\n',
     ""),

    ("the act's `nenhum` is not read as nothing", ENGINE,
     "        refs = [] if nothing else _cards_waited_for(asked)",
     "        nothing, refs = False, refs_written(asked)"),

    ("none followed by a card is staged as a wait on that card", ENGINE,
     "        if refs and any(re.match(rf\"{re.escape(w)}\\b\", asked.lower())",
     "        if False and any(re.match(rf\"{re.escape(w)}\\b\", asked.lower())"),

    ("the act stages a reason of any length", ENGINE,
     "        reason = \" \".join(str(captures.get(\"reason\") or \"\").split())\n"
     "        if len(reason) > DICTATED_LIMIT:",
     "        reason = \" \".join(str(captures.get(\"reason\") or \"\").split())\n"
     "        if False:"),

    ("the yes writes the decision without the person's reason", CONFIRM,
     "    result = module.correct_split(entry[\"number\"], actor=user, depends_on=waits,\n"
     "                                  **({\"because\": reason} if reason else {}))",
     "    result = module.correct_split(entry[\"number\"], actor=user, depends_on=waits)"),

    # ── 6. every wait says its cause ───────────────────────────────────────────────────────────
    ("the pickup says a wait without its cause", ACTIVITIES,
     "                           decision=getattr(read.get(ref), \"waits_decided\", None),",
     "                           decision=None,"),

    ("the board drops the cause beside waits_for", BOARD,
     '        card["waits_cause"] = causes.get(card["ref"])',
     '        card["waits_cause"] = None'),

    ("a cause never says how to change the wait", WAITS,
     '    return f"{said} {change.format(card=_shown(card), first=_shown(first))}"',
     "    return said"),

    ("the Tech Lead is not told that a wait is a decision with a door", SIGHT,
     '    lines = ["# What waits for what", "", _WAITS_ARE_DECISIONS, ""]',
     '    lines = ["# What waits for what", ""]'),

    ("the product owner's card file says nothing of the wait", MODEL,
     "             _waits_line(card, names),\n",
     ""),

    ("a wait is said in English to every project", WAITS,
     "    return _pick(_SAID, language)",
     '    return _SAID["en"]'),

    ("a held card of a second repository is named as the default repository's", ACTIVITIES,
     "                           card=ref))\n",
     "                           card=getattr(read.get(ref), \"id\", None) or ref))\n"),

    ("a Jira key typed in lower case is another card to a move that breaks its wait", ASKS,
     "    return _shown(ref).upper()",
     "    return _shown(ref)"),

    ("a person's id is written in the role's file of a card", MODEL,
     "        decision = decision.model_copy(update={\"by\": YOU if mine else SOMEONE})\n",
     "        pass\n"),

    ("a count among words is staged as a card", ENGINE,
     "    if words and any(r.isdigit() for r in re.findall(REF_AS_WRITTEN, asked)):\n",
     "    if False:\n"),
]
