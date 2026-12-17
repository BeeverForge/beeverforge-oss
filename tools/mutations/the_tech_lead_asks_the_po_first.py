"""Flow v2 S4: the Tech Lead asks the product role first, and the person only what the record cannot.

The first cuts let an answer through that the record does not hold (the whole point of the rule:
verified citations are the only acceptance). The next break the owner's bounds — one round per
question, two questions per requirement, counts in the ledger. The rest cut the wiring: the three
triggers, what is written on the card, the requeue, the person's answer as a decision, the chase.
"""

TEST = "tests/test_the_tech_lead_asks_the_po_first.py"
ASK = "beeverforge/knowledge/ask.py"
ASKS = "beeverforge/runtime/temporal/asks.py"
ACT = "beeverforge/runtime/temporal/activities.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
TEMPORAL_CHASE = ("tests/test_temporal_workflow.py::test_a_question_nobody_answers_is_chased_once_"
                  "after_48_hours_and_never_again")
TEMPORAL_ASKED = ("tests/test_temporal_workflow.py::test_a_card_the_tech_lead_asked_about_is_"
                  "skipped_and_the_next_card_starts")

MUTATIONS = [
    # ── acceptance: a verified citation, and nothing else ──────────────────────────────────────
    ("an answer that quotes nothing is accepted as an opinion", ASK,
     "    if missing or not found:\n", "    if missing:\n"),

    ("one real passage launders a fabricated one beside it", ASK,
     "    if missing or not found:\n", "    if not found:\n"),

    ("any two words of the record count as a quotation", ASK,
     "MIN_QUOTE = 12", "MIN_QUOTE = 1"),

    ("a role that says the record contradicts itself is taken as an answer", ASK,
     "    if any(line.strip().upper().startswith(CONTRADICTION)",
     "    if False and any(line.strip().upper().startswith(CONTRADICTION)"),

    ("a passage is looked for in nothing: every quotation verifies", ASK,
     "        hit = next((entry for entry, text in folded if wanted and wanted in text), None)",
     "        hit = next(iter(record), None)"),

    ("the glossary stops being part of the record", ASK,
     "        if getattr(fact, \"live\", True):", "        if False:"),

    ("the decision rows stop being part of the record", ASK,
     "            if decision:\n                out.append(Entry(DECISION, ref, decision))",
     "            if False:\n                out.append(Entry(DECISION, ref, decision))"),

    # ── the owner's bounds ─────────────────────────────────────────────────────────────────────
    ("a requirement may spend three questions with the role, not two", ASK,
     "QUESTIONS_PER_REQUIREMENT = 2", "QUESTIONS_PER_REQUIREMENT = 3"),

    ("a requirement is never spent: every question goes to the role", ASK,
     "            and po_rounds(rows, key) < QUESTIONS_PER_REQUIREMENT)", "            and True)"),

    ("the same question goes to the role again and again", ASK,
     "    return (not had_its_round(rows, card, qhash)\n", "    return (True\n"),

    ("the count is shared by every requirement", ASK,
     "    return sum(1 for x in _rounds(rows)\n               if (x.context or {}).get(CTX_REQUIREMENT) == key and x.outcome != PO_NOT_CONSULTED)",
     "    return sum(1 for x in _rounds(rows))"),

    ("the rounds are never written, so a restart resets the counts", ASKS,
     "            if write(project.name, pending + rounds) < len(pending) + len(rounds):",
     "            if False:"),

    ("a trigger looked at every hour asks every hour", ASKS,
     "                if once and had:", "                if False and had:"),

    ("a spent requirement's question leaves no mark, so the hourly trigger asks it again", ASKS,
     "                    if once:\n                        # a mark that",
     "                    if False:\n                        # a mark that"),

    ("the mark of a question not put to the role counts as a round with the role", ASK,
     " and x.outcome != PO_NOT_CONSULTED)", ")"),

    ("a settled park whose resume failed owes nothing, so the job holds its lane", ACT,
     "    return False, [_a_resume_is_due(ticket,", "    return False, [] and [_a_resume_is_due(ticket,"),

    ("the chase waits a day, not two", ASK, "CHASE_AFTER_HOURS = 48.0", "CHASE_AFTER_HOURS = 24.0"),

    ("the sweep chases after a day", ACT, "CARD_QUESTION_CHASE_AFTER_HOURS = 48.0",
     "CARD_QUESTION_CHASE_AFTER_HOURS = 24.0", TEMPORAL_CHASE),

    # ── what reaches the person ────────────────────────────────────────────────────────────────
    ("the comment to the person loses its marker", ASKS,
     "                                    marker=g.marker_for(qhash)),", "                                    marker=\"\"),"),

    ("the person is not mentioned", ASKS,
     "        facts={\"note\": tl_voice.say(tl_voice.NARRATION, \"ask.asked\", lang,\n"
     "                                    mention=_mention(tracker, requester), questions=qs_text,",
     "        facts={\"note\": tl_voice.say(tl_voice.NARRATION, \"ask.asked\", lang,\n"
     "                                    mention=\"\", questions=qs_text,"),

    # re-pinned 2026-12-11 (ready-before-the-lane): a question about a card in the backlog has one
    # of its own
    ("a card that names nobody is parked and asked anyway", ASKS,
     "    if not requester:\n        try:\n", "    if False:\n        try:\n"),

    ("a contradiction goes to the person without its two passages", ASKS,
     "        if (judged is not None and judged.outcome == knowledge_ask.CONTRADICTORY\n",
     "        if (False and judged is not None and judged.outcome == knowledge_ask.CONTRADICTORY\n"),

    # ── what the record settles ────────────────────────────────────────────────────────────────
    ("what the record settled is not written on the card", ASKS,
     "            tracker.update_body(ticket.id, body)", "            pass"),

    ("a card the record settled is left parked, not returned to TO-DO", ASKS,
     "            project, ticket.id, CardEvent.QUESTION_ANSWERED, by=\"the workflow\",",
     "            project, ticket.id, CardEvent.PARKED, by=\"the workflow\","),

    ("the quotation is not a blockquote, so readiness still finds the material uncited", ASK,
     "    return \"> \" + _BLANKS.sub", "    return \"\" + _BLANKS.sub"),

    # ── the triggers ───────────────────────────────────────────────────────────────────────────
    # RETIRED 2026-12-11 (two rows): the pre-flight's material trigger is gone — a card that is
    # not ready is routed by its cause before the lane (ready-before-the-lane), and the product
    # owner is asked through `endings.route`, record first; `ready_before_the_lane.py` holds it.
    # re-pinned 2026-12-11: an unclear sizing is the card's content, routed before the lane
    ("the unclear verdict is not asked about", ACT,
     "    if verdict.verdict == \"unclear\":\n        from beeverforge.product import contract",
     "    if False:\n        from beeverforge.product import contract"),

    ("the requirement park is not asked about", ACT,
     "        if verdict_now.cause == CAUSE_REQUIREMENT_PARK and here is not None:",
     "        if False and verdict_now.cause == CAUSE_REQUIREMENT_PARK and here is not None:"),

    ("an asked card is parked behind the floor instead of skipped", WORKFLOW,
     "        if v.verdict == \"asked\":", "        if v.verdict == \"asked_\":", TEMPORAL_ASKED),

    # ── the person's answer ────────────────────────────────────────────────────────────────────
    ("the person's answer is a fact about nothing, not a decision on the requirement", ASKS,
     "                                  where=where, requirement=number,\n", "                                  where=where,\n"),

    ("the person's answer is not written on the card", ASKS,
     "    write_the_answer_on_the_card(tracker, ref, question=question, answer=answer, who=who,\n"
     "                                 lang=lang)\n",
     "    pass\n"),

    # ── the person's answer to a park resumes the parked job (one site, on the next tick) ──────
    ("the sweep never says a resume is due", ASKS,
     "              if ctx.get(\"trigger\", \"\") == knowledge_ask.REQUIREMENT_PARK else None)",
     "              if False else None)"),

    ("the watch round never pays the resume debt", ACT,
     "    due_rows = await _resume_what_is_due(client, project_name, ledger, parked_now)",
     "    due_rows = []"),

    ("a resume that landed stays due and is sent again", ACT,
     "        outcome = \"resumed\"\n        observed[(loop.kind, loop.subject, loop.about)] = outcome\n",
     "        continue\n"),

    ("a failed resume is closed as if it landed, so it is never retried", ACT,
     "        if not sent:\n            continue\n", ""),

    # ── review of #1052, second round: an unreadable ledger, a round the ledger did not take ──
    ("an unreadable ledger reads as an empty one to the asks", "beeverforge/memory/store.py",
     "        if _RAISES.get():\n            raise\n", ""),
    ("the asks read the ledger as every other reader does", ASKS,
     "        with loop_store.unreadable_raises():\n            rows = list(read(project.name))\n",
     "        if True:\n            rows = list(read(project.name))\n"),
    ("a round the ledger did not take is forgotten", ASKS,
     "            _UNCOUNTED[project.name] = (pending + rounds)[-UNCOUNTED_ROWS:]\n",
     "            pass\n"),
    ("the rounds kept in the process are not read with the ledger", ASKS,
     "    rows += pending\n", ""),
    ("a round the ledger lost is never written again", ASKS,
     "            if write(project.name, pending + rounds) < len(pending) + len(rounds):\n",
     "            if write(project.name, rounds) < len(rounds):\n"),
]
