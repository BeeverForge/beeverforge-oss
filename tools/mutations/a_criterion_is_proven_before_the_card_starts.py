"""Every criterion's proof is fixed before the card starts and verified at its end — proven by
breaking it (proof at the source).

THE CLAIMS, each held by the test named on its row:

  1. **The proof** (`tests/test_a_criterion_is_proven_by_one_of_five.py`): one of five, read by
     its form; words outside the set said, never guessed; a judgement undecided; what a run leaves
     a test; a negated deploy never after the merge.
  2. **The start** (`tests/test_a_card_starts_only_with_a_proof_for_every_criterion.py`): a
     criterion nothing can prove stops the card for the product owner; a project gap is the
     operators', told once; the proofs and the ending are written on every card that starts.
  3. **The writers** (`tests/test_a_card_the_roles_write_names_every_proof.py`): a role's card
     names each proof, or it is refused.
  4. **The end** (`tests/test_the_plan_is_verified_not_judged.py`): the plan holds what it says
     and nothing else; one repair pass for a missing test; a reading left out read again.
  5. **The escape** (`tests/test_a_hold_the_start_could_have_known_is_an_escape.py`): counted once,
     read on the floor, unknown never zero.
  6. **The replay** (`tests/test_the_proof_replay.py`).
"""

TEST = "tests/test_a_criterion_is_proven_by_one_of_five.py"

CRITERIA = "beeverforge/contracts/criteria.py"
READINESS = "beeverforge/product/readiness.py"
KINDS = "beeverforge/product/criterion_kinds.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CARDS = "beeverforge/product/cards.py"
PLAN = "beeverforge/review/plan.py"
EVIDENCE = "beeverforge/review/evidence.py"
POLICY = "beeverforge/orchestrator/merge_policy.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ESCAPES = "beeverforge/runtime/escapes.py"
LADDER = "beeverforge/floor/ladder.py"
TOOL = "tools/replay_proofs.py"

START = "tests/test_a_card_starts_only_with_a_proof_for_every_criterion.py"
WRITERS = "tests/test_a_card_the_roles_write_names_every_proof.py"
END = "tests/test_the_plan_is_verified_not_judged.py"
ESCAPED = "tests/test_a_hold_the_start_could_have_known_is_an_escape.py"
REPLAY = "tests/test_the_proof_replay.py"

MUTATIONS = [
    # ── 1. the proof ────────────────────────────────────────────────────────────────────────────
    ("a writer's words outside the set are guessed as a test", CRITERIA,
     "        return Decided(None, UNRECOGNISED, said=words)\n",
     "        return Decided(Proof(TEST), DECLARED, said=words)\n"),

    ("the platform's own legacy word is taken as a writer's", CRITERIA,
     "    if not words or words.lower() in _LEGACY:\n",
     "    if not words:\n"),

    ("a person's judgement is decided a test", CRITERIA,
     "    if _JUDGEMENT.search(text):\n        return Decided(None, JUDGEMENT)\n",
     "    if False:\n        return Decided(None, JUDGEMENT)\n"),

    ("what a run leaves is confirmed by a green run", CRITERIA,
     "        if _WHAT_A_RUN_DOES.search(text):\n",
     "        if False:\n"),

    ("a negated deploy is seen after the merge", CRITERIA,
     "        if _NEGATED.search(text[:found.start()][-40:]):\n",
     "        if False:\n"),

    ("a check described in words is a reading", CRITERIA,
     "    return proof is not None and proof.kind in (READING, MANUAL_VERIFY)\n",
     "    return bool(_READING.search(named))\n"),

    ("a code card's criterion no word points anywhere is a reading", CRITERIA,
     "    return Decided(Proof(TEST), CODE_CARD)\n",
     "    return Decided(Proof(READING), CODE_CARD)\n"),

    ("a file under a tests folder is not a test", CRITERIA,
     '    r"(?:^|/)(?:tests?|specs?|__tests__|e2e|testing)/|',
     '    r"(?:^|/)(?:specs?|__tests__|e2e|testing)/|'),

    # ── 2. the start ────────────────────────────────────────────────────────────────────────────
    ("a criterion nothing can prove starts", READINESS,
     # re-pinned 2026-12-13: after the merge, each problem says how it was found
     "            # card rehearsed (`stops_the_start`); its writer is told at writing\n"
     "            out[\"none\"].append((label, True))\n",
     "            # card rehearsed (`stops_the_start`); its writer is told at writing\n"
     "            continue\n", START),

    ("a test no gate of the project runs starts", READINESS,
     "            elif not runs_tests(gates):\n"
     "                out[\"gap\"].append((label, inferred))\n",
     "            elif not runs_tests(gates):\n                pass\n", START),

    ("something seen after the merge starts where nothing is watched", READINESS,
     # re-pinned 2026-12-13: a named artefact on a forge that cannot list one is a gap too
     "        elif proof.kind == AFTER_MERGE and (watch is False or (\n",
     "        elif proof.kind == AFTER_MERGE and (False or (\n", START),

    # RE-PINNED 2026-12-13: a project gap is routed by its cause through the door's contract
    ("a project gap is the product owner's", "beeverforge/product/contract.py",
     "    readiness.PROJECT_GAP: (OPERATORS, refinement.PLATFORM_CAPABILITY),\n",
     "    readiness.PROJECT_GAP: (PRODUCT_OWNER, refinement.CARD_CONTENT),\n", START),

    # RE-PINNED 2026-12-13: a reading is read by the review, of whatever it reads — it needs a
    # review the project runs, and nothing else
    ("a reading starts where the project runs no review", READINESS,
     "        elif proof.kind == READING and review is False:\n",
     "        elif False:\n", START),

    ("a card that writes a document is not known by its own words", READINESS,
     "    return any(_WRITTEN_DELIVERABLE.search(t) for t in texts)\n",
     "    return False\n", START),

    ("a card a person verifies is told it merges by itself", READINESS,
     "    if by_hand:\n        return words[\"by_hand\"]",
     "    if False:\n        return words[\"by_hand\"]", START),

    ("a card with an undecided proof is told how it ends", READINESS,
     "    if not decided or any(d.proof is None for d in decided):\n        return \"\"\n",
     "    if not decided:\n        return \"\"\n", START),

    ("the proofs are written only on a document card", KINDS,
     "        if not proofs:\n            return []\n",
     "        if not proofs or not readiness.is_a_document_card(ticket):\n            return []\n",
     START),

    ("the door's comment does not say how the card ends", KINDS,
     "                        ends=how_it_ends(project, ticket, manifest, folders)).strip()\n",
     "                        ends=\"\").strip()\n", START),

    # RETIRED 2026-12-13: the project gap's own telling left with the door's routing, which tells
    # the operators once per card and digest (`endings.tell_the_operators_and_the_requester`)

    ("a card whose every proof was named is never told how it ends", ACTIVITIES,
     "    if ends:\n        _say_on_the_card(project, tracker, issue, tl_voice.say(",
     "    if False:\n        _say_on_the_card(project, tracker, issue, tl_voice.say(", START),

    # ── 3. the writers ──────────────────────────────────────────────────────────────────────────
    # re-pinned 2026-12-13: the write floor asks through the door's contract
    ("the write floor asks a role's card the hand-written question",
     "beeverforge/product/contract.py",
     "                                folders=reach.docs_folders, written=writing)\n",
     "                                folders=reach.docs_folders, written=False)\n", WRITERS),

    ("a role's unnamed proof is decided at writing", READINESS,
     "    unnamed = _proofs_named(card) if written else ()\n",
     "    unnamed = ()\n", WRITERS),

    # ── 4. the end ──────────────────────────────────────────────────────────────────────────────
    ("a test is proven with no test in the change", PLAN,
     "            elif not tests_changed:\n"
     "                out[\"not_proven\"].append((i, NO_TEST))\n",
     "            elif False:\n                out[\"not_proven\"].append((i, NO_TEST))\n", END),

    ("a reading the review did not answer passes", PLAN,
     "        return bool(self.not_met or self.not_proven or self.by_hand or self.undecided\n"
     "                    or self.unread)\n",
     "        return bool(self.not_met or self.not_proven or self.by_hand or self.undecided)\n",
     END),

    ("a finding tied to no criterion passes", PLAN,
     "            out[\"not_met\"].append((-1, str(getattr(check, \"evidence\", \"\") or \"\")))\n",
     "            pass\n", END),

    ("a check answers the criterion its neighbour left", PLAN,
     "    if not found and len(checks) == len(criteria):\n",
     "    if len(found) < len(criteria) and len(checks) == len(criteria):\n", END),

    ("a declared manual verification passes", PLAN,
     "            out[\"by_hand\"].append(i)\n",
     "            out[\"proven\"].append((i, \"by hand\"))\n", END),

    ("the plan does not hold the merge", POLICY,
     # re-pinned for #1200: a named check that passed may settle what the plan could not verify
     "        if the_plan_holds(result) and not (check_settles and manifest.merge_verified_by\n",
     "        if False and not (check_settles and manifest.merge_verified_by\n", END),

    ("a reading the older door's review left out passes", POLICY,
     "    return all(i in answered for i in range(len(result.reading_criteria)))\n",
     "    return True\n", END),

    ("a planned test is executed only by the reviewer's citation", EVIDENCE,
     # re-pinned 2026-12-13: what happened is the named test's, or the change's per card
     "            if proof.kind == TEST and all_passed and happened:\n",
     "            if False:\n", END),

    ("a missing test earns no repair pass", MACHINE,
     "        if not plan.repairable or self._over_cost_ceiling(total_cost):\n"
     "            return None\n",
     "        if True:\n            return None\n", END),

    ("a reading the review left out is not read again", MACHINE,
     "        if not result.proofs or not plan_of(result).unread:\n            return None\n",
     "        if True:\n            return None\n", END),

    ("the plan is made up at the end for a card that carries none", MACHINE,
     "    decided = fixed_at_the_start(card)[:CRITERIA_KEPT]\n",
     "    decided = __import__(\"beeverforge.product.readiness\", fromlist=[\"x\"]).proofs_of(\n"
     "        card, folders)[:CRITERIA_KEPT]\n", END),

    ("the pull request does not say how each criterion is proven", MACHINE,
     "        lines += _plan_lines(result) if result.proofs else []\n",
     "        lines += []\n", END),

    # ── 5. the escape ───────────────────────────────────────────────────────────────────────────
    ("a criterion no proof was fixed for is not an escape", ESCAPES,
     "    out = [(i, NO_PROOF) for i in plan.undecided]\n",
     "    out = []\n", ESCAPED),

    ("an escape is counted every time it is seen", ESCAPES,
     "                key=f\"{_PREFIX}{card}#{i + 1}#{why[:40]}\"))\n",
     "                key=f\"{_PREFIX}{card}#{i + 1}#{why[:40]}#{at}\"))\n", ESCAPED),

    ("counters that could not be read read as zero", ESCAPES,
     "    if sink is None:\n        return None\n",
     "    if sink is None:\n        return {\"escaped\": 0, \"rows\": []}\n", ESCAPED),

    ("a held merge counts no escape", MACHINE,
     "                escapes.count(str(getattr(self.project, \"name\", \"\") or \"\"), ticket.id, "
     "result)\n",
     "                pass\n", ESCAPED),

    ("the floor shows an unread counter", LADDER,
     "        if isinstance(p.get(\"start_check\"), dict):\n",
     "        if True:\n", ESCAPED),

    # ── 6. the replay ───────────────────────────────────────────────────────────────────────────
    ("a merged card the rule keeps from starting is not counted", TOOL,
     "    kept = [c for c in merged if not c.started]\n",
     "    kept = []\n", REPLAY),

    ("an undecided criterion is not listed", TOOL,
     "        if d.proof is None:\n            out.undecided.append(",
     "        if False:\n            out.undecided.append(", REPLAY),
]
