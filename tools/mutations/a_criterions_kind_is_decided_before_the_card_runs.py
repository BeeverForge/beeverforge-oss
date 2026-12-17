"""A criterion's kind is decided before the card runs, and verified in that kind — proven by
breaking it.

THE CLAIMS, each held by `tests/test_a_criterions_kind_is_decided_before_the_card_runs.py`:

  1. **The kind**: declared by the writer, or decided — a reading only on a document card and only
     for what says nothing about behaviour, in either language; a check otherwise.
  2. **Written before it runs**: the start check writes the kinds nobody declared, keeping the
     declared ones, through the card's door, once, as an annotation that settles nothing; a write
     that failed is said.
  3. **The readings**: the declared ones; the prose-only inference only for a card with no kind.
  4. **The reviewer and the writers**: shown and told each kind; a reading is never unknown
     because nothing executed it.
"""

TEST = "tests/test_a_criterions_kind_is_decided_before_the_card_runs.py"

READINESS = "beeverforge/product/readiness.py"
#: the kind of a criterion is the Core's since 2026-12-12 (ADR-0033: the review's port reads it)
CRITERIA = "beeverforge/contracts/criteria.py"
MACHINE = "beeverforge/orchestrator/machine.py"
KINDS = "beeverforge/product/criterion_kinds.py"
SESSIONS = "beeverforge/product/action_sessions.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
REVIEWER = "beeverforge/adapters/reviewer/base.py"
ROLE = "beeverforge/product/role.py"

MUTATIONS = [
    ("a declared reading is a check", CRITERIA,
     "        return READING if declared else CHECK\n",
     "        return CHECK\n"),

    ("behaviour on a document card is a reading", CRITERIA,
     '    if document and not _BEHAVIOUR.search(str(getattr(criterion, "text", "") or "")):\n',
     "    if document:\n"),

    ("a criterion of a card that delivers code is a reading", CRITERIA,
     '    if document and not _BEHAVIOUR.search(str(getattr(criterion, "text", "") or "")):\n',
     '    if not _BEHAVIOUR.search(str(getattr(criterion, "text", "") or "")):\n'),

    ("behaviour written in Portuguese is not recognised", CRITERIA,
     '_BEHAVIOUR = re.compile(r"\\b(?:" + "|".join(_ABOUT_BEHAVIOUR.values()) + r")\\b", '
     "re.IGNORECASE)\n",
     '_BEHAVIOUR = re.compile(r"\\b(?:" + _ABOUT_BEHAVIOUR["en"] + r")\\b", re.IGNORECASE)\n'),

    # re-pinned 2026-12-12: the decided kinds come from `kinds_of`
    ("the start check overwrites what the writer declared", READINESS,
     '    return [(c.verified_by or "").strip() or kind for c, kind in zip(criteria, decided,\n',
     "    return [kind for c, kind in zip(criteria, decided,\n"),

    ("a card whose every kind was declared is written again", READINESS,
     '    if not criteria or all((c.verified_by or "").strip() for c in criteria):\n',
     "    if not criteria:\n"),

    ("the prose-only inference applies to a card with kinds", READINESS,
     "    if any(kind is not None for kind in declared):\n",
     "    if False:\n"),

    ("a card with no kind has no fallback", READINESS,
     "    return [str(c.text) for c in criteria if document and prose_only is True]\n",
     "    return []\n"),

    ("the platform's annotation settles what the card blocked", SESSIONS,
     '    if how == "corrected" and ((facts or {}).get("annotated") or not _a_person(by)):\n',
     "    if False:\n"),

    ("the kinds are not written on the card", KINDS,
     "            tracker.update_body(ref, body)\n",
     "            pass\n"),

    ("the write is not marked as the platform's annotation", KINDS,
     '                           facts={"note": note, "annotated": True})\n',
     '                           facts={"note": note})\n'),

    ("a write that failed is not said", KINDS,
     '        log.warning("BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN card=%s (%s) — it runs as it is", '
     "ref,\n                    (lost[0]",
     '        log.debug("BEEVERFORGE_CRITERION_KINDS_NOT_WRITTEN card=%s (%s) — it runs as it is", '
     "ref,\n                    (lost[0]"),

    # RE-PINNED 2026-12-12: the kinds are written with the proofs (`_say_how_it_ends`), proven
    # through the real pre-flight
    ("the pre-flight does not write the kinds", ACTIVITIES,
     "    written = criterion_kinds.written_on_the_card(project, issue, tracker=tracker,\n",
     "    written = (lambda *_a, **_k: [])(project, issue, tracker=tracker,\n",
     "tests/test_a_card_starts_only_with_a_proof_for_every_criterion.py"),

    # RETIRED 2026-12-12: since proof at the source every card that starts has its proofs written,
    # a card that delivers code included — the claim is reversed, and pinned by "the proofs are
    # written only on a document card" in a_criterion_is_proven_before_the_card_starts.py

    ("a card that delivers only documents decides its undeclared criteria as checks", CRITERIA,
     "    if documents_only:\n        return READING\n",
     ""),

    ("a card that delivers documents into the context repository is not a document card",
     READINESS,
     "    return bool(delivers_documents(card) or document_in_the_repository(card, folders))\n",
     "    return bool(document_in_the_repository(card, folders))\n"),

    ("the review of a card's documents is shown its criteria as checks",
     "beeverforge/orchestrator/machine.py",
     "                ticket=read_as, diff=diff, validations=[],\n",
     "                ticket=ticket, diff=diff, validations=[],\n"),

    # the kinds are the CALLER's: the machine decides them from the card, the port shows them
    # RE-PINNED 2026-12-12: the kinds the machine hands are the card's proofs (proof at the source)
    ("the machine hands the review no kinds", MACHINE,
     "        if not review_input.kinds:\n",
     "        if False:\n"),

    ("the review's port ignores the kinds its caller decided", REVIEWER,
     "    if not kinds or len(kinds) != len(t.acceptance_criteria):\n",
     "    if True:\n"),

    # RE-PINNED 2026-12-12: each criterion numbered (proof at the source)
    ("the reviewer is not shown each criterion's kind", REVIEWER,
     '    return "\\n".join(c.bullet().replace("- ", f"- {n}. [{kind}] ", 1)\n',
     '    return "\\n".join(c.bullet()\n'),

    # RE-PINNED 2026-12-12: a check is now "from before proofs" (proof at the source)
    ("the reviewer may leave a reading unknown", REVIEWER,
     '    "section) — never `unknown` because nothing executed it. A `[check]` criterion (a card '
     'from "\n',
     '    "section). A `[check]` criterion (a card from "\n'),

    # RE-PINNED 2026-12-12: the five proofs in the breakdown's schema (proof at the source)
    ("the writers are not told they may declare a reading", ROLE,
     "`gate:<name>`: a gate the repositories above declare. `reading`: the CONTENT of a document "
     "the card\n",
     "`gate:<name>`: a gate the repositories above declare. A reading: the CONTENT of a document "
     "the card\n"),
]
