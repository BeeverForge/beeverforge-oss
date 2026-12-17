"""A card starts only when it is ready (card readiness, S1): the pure check, its floor and its skip.

Each cut breaks one claim: a deliverable that is not code goes to the builder, a card is allowed to
name a card it does not wait on, a delivered card is waited for, a quoted table is still "uncited",
a browser criterion needs no browser gate, a person's acceptance is not needed, an advisory gate
proves things, the floor lets the problems through, the workflow holds the floor.
"""

TEST = "tests/test_a_card_starts_only_when_it_is_ready.py"
READY = "beeverforge/product/readiness.py"
DRAFTED = "tests/test_a_card_is_drafted_and_judged_before_the_yes.py"
WORKFLOW_TEST = ("tests/test_temporal_workflow.py::"
                 "test_a_card_that_is_not_ready_is_skipped_with_its_reason_and_the_next_card_starts")

MUTATIONS = [
    ("a document or a decision is sent to the builder", READY,
     "    if kind in NOT_FOR_THE_BUILDER:\n", "    if False and kind in NOT_FOR_THE_BUILDER:\n"),

    # RETIRED 2026-12-10 (#1025): "a card may name a card it does not declare", "a card is made
    # to wait on work already delivered", "a number the board does not know is taken for a card"
    # and "a requirement a criterion cites is a card the card waits on" cut the refusal of a card
    # another card's text names, which is gone: what a card waits for is its decision, never this
    # check's. The claims that replace them are `waits_are_decisions.py`'s.

    ("a quoted table is still material the builder cannot open", READY,
     "        return ()\n    docs = list(card.relevant_docs or [])",
     "        pass\n    docs = list(card.relevant_docs or [])"),

    # RE-PINNED 2026-12-10: the line also asks the product's documents (builder-has-the-product)
    ("a path the builder cannot open counts as a citation", READY,
     "        if reach is None or reach(path) or (product is not None and product(path)):",
     "        if True:"),

    # RE-PINNED 2026-12-12 (proof at the source): every `test` proof of a look needs a browser
    ("a layout criterion needs no browser gate", READY,
     "            elif not proof.what and _UI.search(criterion.text) and not has_browser:",
     "            elif False:"),

    # RE-PINNED 2026-12-12: the gate a proof names (`proof.what`), proof at the source
    ("a gate the card names but the project lacks proves it anyway", READY,
     "                token and token in g.lower() for g in gates)",
     "                True for g in gates)"),

    # RE-PINNED 2026-12-12: a silent manifest's `test` proofs are unknown, never a project gap
    ("a silent manifest blocks every card", READY,
     "            elif not gates:\n                out[\"unknown\"].append((label, inferred))",
     "            elif not gates:\n                out[\"gap\"].append((label, inferred))"),

    # RE-PINNED 2026-12-12: a role's unnamed proof is the write floor's, never the start's
    ("the no-gate warning stops the start", READY,
     "START_BLOCKS = frozenset(ORDER) - {NO_GATES_KNOWN, NO_PROOF_NAMED}",
     "START_BLOCKS = frozenset(ORDER) - {NO_PROOF_NAMED}"),

    # RE-PINNED 2026-12-12: gates nobody read judge no `test` proof (proof at the source)
    ("gates nobody read are judged as if the project had none", READY,
     "    if gates is None:\n        return out\n",
     "    if False:\n        return out\n"),

    ("a person's acceptance of a manual verification is not needed", READY,
     "    if card.manual_verify_accepted_by:\n        return ()\n    marked",
     "    if False:\n        return ()\n    marked"),

    # RE-PINNED 2026-12-12: a project gap is never the writer's either (proof at the source)
    ("a card marked for manual verification is refused at writing, not accepted later", READY,
     "WRITE_REFUSES = frozenset(ORDER) - {MANUAL_UNACCEPTED, NO_GATES_KNOWN, PROJECT_GAP}",
     "WRITE_REFUSES = frozenset(ORDER) - {NO_GATES_KNOWN, PROJECT_GAP}"),

    ("an advisory gate is taken as proof", READY,
     '            if getattr(gate, "advisory", False):\n                continue',
     "            pass"),

    ("a second person can overwrite the acceptance", READY,
     '        if re.search(r"^manual_verify_accepted_by:", fence, re.MULTILINE):\n            return body',
     "        if False:\n            return body"),

    ("an ADR is read as a business document", READY,
     "            and not _IN_THE_CODE_REPOSITORY.search(title)):", "            and True):"),

    ("a word between the verb and the document no longer makes it code (\"the IAM policy\")",
     READY, '    r"(?:(?:the|a|an|our|o|os|as|um|uma|nosso|nossa)\\s+)?"', '    r"(?:\\S+\\s+){0,3}?"'),

    ("what follows the document is not read (\"contract tests\", \"the policy engine\")", READY,
     '    r"(?=\\s*$|\\s*[:,.;(]|\\s+(?:of|', '    r"(?=|\\s*$|\\s*[:,.;(]|\\s+(?:of|'),

    ("a title that names the code it is about is still a document (an API's contract)", READY,
     "    if (_DOCUMENT_TITLE.match(title) and not _OF_THE_CODE.search(title)\n",
     "    if (_DOCUMENT_TITLE.match(title)\n"),

    ("no title asks for a document any more", READY,
     "    if (_DOCUMENT_TITLE.match(title) and not _OF_THE_CODE.search(title)\n",
     "    if (False and _DOCUMENT_TITLE.match(title) and not _OF_THE_CODE.search(title)\n"),

    # RE-PINNED 2026-12-12: the proofs' kinds sit in the order (proof at the source)
    ("the problems come back in the order they were found, not the card's", READY,
     "ORDER = (NOT_CODE, UNCITED_MATERIAL, NO_PROOF_NAMED, NO_PROOF, NO_CHECK, PROJECT_GAP,\n"
     "         MANUAL_UNACCEPTED, NO_GATES_KNOWN)",
     "ORDER = (NO_GATES_KNOWN, MANUAL_UNACCEPTED, PROJECT_GAP, NO_CHECK, NO_PROOF,\n"
     "         NO_PROOF_NAMED, UNCITED_MATERIAL, NOT_CODE)"),

    ("the fence drops the deliverable", "beeverforge/product/authoring.py",
     '    if deliverable and deliverable != "code":', "    if False:"),

    ("the pre-flight reads no marker from the fence", "beeverforge/adapters/tracker/parse.py",
     '        manual_verify=fm.get("manual_verify") is True,', "        manual_verify=False,"),

    ("an old draft is read as a document", "beeverforge/product/role.py",
     '    deliverable: str = "code"', '    deliverable: str = "document"'),

    ("the floor lets the readiness problems through", "beeverforge/product/cards.py",
     "            if found.kind in readiness.WRITE_REFUSES:", "            if False:", DRAFTED),

    ("a requirement's card is not asked whether it is ready", "beeverforge/product/cards.py",
     # RE-PINNED 2026-12-10: the floor is also handed the product's reach (builder-has-the-product)
     # RE-PINNED 2026-12-11: …and the requirement's text (ready-before-the-lane)
     "                         ready=True, gates=gates, board=board, product_reach=product_reach,",
     "                         ready=False, gates=gates, board=board, product_reach=product_reach,",
     DRAFTED),

    # RE-PINNED 2026-12-11: the start check is the card's contract (ready-before-the-lane), and
    # what it always stopped it stops whichever way the door stands
    ("the pre-flight sizes a card that cannot start", "beeverforge/runtime/temporal/activities.py",
     "    if stops:\n        # WHAT THE START CHECK ALWAYS STOPPED, IT STOPS IN SHADOW TOO",
     "    if False:\n        # WHAT THE START CHECK ALWAYS STOPPED, IT STOPS IN SHADOW TOO"),

    # RE-PINNED 2026-12-10: the return goes through `endings.route` (the card back in the backlog
    # awaiting refinement with the product owner), which answers whether the door took it
    ("the card is left in the queue, to be returned again every poll",
     "beeverforge/runtime/temporal/activities.py",
     "    if done.awaiting:\n        return", "    if True:\n        return"),

    # RE-PINNED 2026-12-11: the start check is the card's contract (ready-before-the-lane)
    ("a failure to ask is a verdict", "beeverforge/runtime/temporal/activities.py",
     '            found["contract"] = contract.Contract()\n        return []',
     '            found["contract"] = contract.Contract()\n'
     '        return [contract.Missing(needed="x")]'),

    ("a card that is not ready holds the floor", "beeverforge/runtime/temporal/workflow.py",
     '        if v.verdict == "not_ready":', '        if False:', WORKFLOW_TEST),

    ("the note of a pass that changed nothing guesses it is a verification task",
     "beeverforge/orchestrator/machine.py",
     "    if kind != \"code\":\n        return (f\"the agent changed nothing",
     "    if False:\n        return (f\"the agent changed nothing"),

    # ── what a backend card may say without being held (#1024's review) ─────────────────────────
    ("`page`, `render` and `align` are a layout's words again", READY,
     '    r"\\b(layouts?|screens?|buttons?|modals?|dialogs?|css|styling|visual(?:ly)?|"',
     '    r"\\b(layouts?|screens?|pages?|render(?:s|ed|ing)?|align(?:s|ed|ment)?|buttons?|modals?|'
     'dialogs?|css|styling|visual(?:ly)?|"'),

    ("`page 2 of the results` is a locator of a document again", READY,
     'r"apendice|annex|figure|figura|clause|cláusula|clausula)")',
     'r"apendice|annex|figure|figura|clause|cláusula|clausula|page|página|pagina)")'),

    ("a public standard or the README is material the builder cannot open", READY,
     " or _PUBLIC.search(sentence):", ":"),

    ("a manual-verify card does not say what clears it", READY,
     'does. A person accepts it by writing "\n'
     '            f"`manual_verify_accepted_by: <name>` in the card\'s front matter.", manual))',
     'does.", manual))'),

    # RE-PINNED 2026-12-10: the note is worded where it is said, only when the door refused
    ("a card the door will not move is told why on every poll",
     "beeverforge/runtime/temporal/activities.py",
     "    _say_on_the_card(project, tracker, ticket.id,\n"
     "                     tl_voice.say(tl_voice.NARRATION, \"preflight.not-ready\", lang, "
     "why=reason))\n",
     "    _queued(project, tracker).comment(\n        ticket.id,\n"
     "        tl_voice.say(tl_voice.NARRATION, \"preflight.not-ready\", lang, why=reason))\n"),

    # ── the start check's refusal is the card's: the backlog and the product owner ──────────────
    ("a card that is not ready goes to the column of the parked jobs again",
     "beeverforge/runtime/endings.py",
     "        moved = transition(project, card, CardEvent.REFUSED, by=by, why=_norm(reason)[:280],",
     "        moved = transition(project, card, CardEvent.PARKED, by=by, why=_norm(reason)[:280],"),

    ("what the start check found is not recorded as the start check's",
     "beeverforge/runtime/temporal/activities.py",
     # RE-PINNED 2026-12-11: a not-ready card is routed by `_route_not_ready`
     "            found_by=endings.START_CHECK, tracker=tracker,\n"
     "            event_id=_this_activitys_event(\"refused\"), box_said=False,\n"
     "            asking=_asking(project, tracker),\n",
     "            tracker=tracker,\n"
     "            event_id=_this_activitys_event(\"refused\"), box_said=False,\n"
     "            asking=_asking(project, tracker),\n"),

    # RE-PINNED 2026-12-11: the start check's refusal is routed by `_route_not_ready` since the
    # door moved before the lane; `_return_unready`, where this row cut, is only reached by a
    # caller that already asked (`ask=False`), so the cut there changed nothing and no test saw it
    ("the product owner is not asked about a card the start check refused",
     "beeverforge/runtime/temporal/activities.py",
     "            asking=_asking(project, tracker),\n"
     "            proposed=contract.proposed_wording(missing, ticket, lang), commits=commits,",
     "            asking=None,\n"
     "            proposed=contract.proposed_wording(missing, ticket, lang), commits=commits,",
     "tests/test_a_card_is_rehearsed_before_the_lane.py::test_the_cards_content_goes_to_the_"
     "product_owner_with_a_proposed_wording"),
]
