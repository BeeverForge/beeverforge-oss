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

    ("a card may name a card it does not declare", READY,
     "            if ref == own or ref in declared or ref in out:",
     "            if ref == own or ref in out:"),

    ("a card is made to wait on work already delivered", READY,
     '            if states.get(ref, "") in _CLOSED:', "            if False:"),

    ("a number the board does not know is taken for a card", READY,
     '            if not ref.startswith("REQ-") and known is not None and ref not in known:',
     "            if False:"),

    ("the requirement a card executes is a dependency of it", READY,
     '        declared.add(f"REQ-{int(executes.group(1))}")', "        pass"),

    ("a quoted table is still material the builder cannot open", READY,
     "        return ()\n    docs = list(card.relevant_docs or [])",
     "        pass\n    docs = list(card.relevant_docs or [])"),

    ("a path the builder cannot open counts as a citation", READY,
     "        if reach is None or reach(path):", "        if True:"),

    ("a layout criterion needs no browser gate", READY,
     "        elif not named and _UI.search(criterion.text) and not has_browser:",
     "        elif False:"),

    ("a gate the card names but the project lacks proves it anyway", READY,
     "                token and token in g.lower() for g in gates)",
     "                True for g in gates)"),

    ("a silent manifest blocks every card", READY,
     "        elif not gates:\n            unknown.append(label)",
     "        elif not gates:\n            blocking.append(label)"),

    ("the no-gate warning stops the start", READY,
     "START_BLOCKS = frozenset(ORDER) - {NO_GATES_KNOWN}", "START_BLOCKS = frozenset(ORDER)"),

    ("gates nobody read are judged as if the project had none", READY,
     "    if gates is None:\n        return (), ()",
     "    if False:\n        return (), ()"),

    ("a person's acceptance of a manual verification is not needed", READY,
     "    if card.manual_verify_accepted_by:\n        return ()\n    marked",
     "    if False:\n        return ()\n    marked"),

    ("a card marked for manual verification is refused at writing, not accepted later", READY,
     "WRITE_REFUSES = frozenset(ORDER) - {MANUAL_UNACCEPTED, NO_GATES_KNOWN}",
     "WRITE_REFUSES = frozenset(ORDER) - {NO_GATES_KNOWN}"),

    ("an advisory gate is taken as proof", READY,
     '            if getattr(gate, "advisory", False):\n                continue',
     "            pass"),

    ("a second person can overwrite the acceptance", READY,
     '        if re.search(r"^manual_verify_accepted_by:", fence, re.MULTILINE):\n            return body',
     "        if False:\n            return body"),

    ("an ADR is read as a business document", READY,
     "            and not _IN_THE_CODE_REPOSITORY.search(title)):", "            and True):"),

    ("the problems come back in the order they were found, not the card's", READY,
     "ORDER = (NOT_CODE, UNDECLARED_REFERENCE, UNCITED_MATERIAL, NO_CHECK, MANUAL_UNACCEPTED,\n"
     "         NO_GATES_KNOWN)",
     "ORDER = (NO_GATES_KNOWN, MANUAL_UNACCEPTED, NO_CHECK, UNCITED_MATERIAL,\n"
     "         UNDECLARED_REFERENCE, NOT_CODE)"),

    ("the fence drops the deliverable", "beeverforge/product/authoring.py",
     '    if deliverable and deliverable != "code":', "    if False:"),

    ("the pre-flight reads no marker from the fence", "beeverforge/adapters/tracker/parse.py",
     '        manual_verify=fm.get("manual_verify") is True,', "        manual_verify=False,"),

    ("an old draft is read as a document", "beeverforge/product/role.py",
     '    deliverable: str = "code"', '    deliverable: str = "document"'),

    ("the floor lets the readiness problems through", "beeverforge/product/cards.py",
     "            if found.kind in readiness.WRITE_REFUSES:", "            if False:", DRAFTED),

    ("a requirement's card is not asked whether it is ready", "beeverforge/product/cards.py",
     "                         ready=True, gates=gates, board=board)",
     "                         ready=False, gates=gates, board=board)", DRAFTED),

    ("the pre-flight sizes a card that cannot start", "beeverforge/runtime/temporal/activities.py",
     "    if unready:\n        # S4: material", "    if False:\n        # S4: material"),

    ("the card is left in the queue, to be returned again every poll",
     "beeverforge/runtime/temporal/activities.py",
     "        if not moved.refused:\n            return", "        if True:\n            return"),

    ("a failure to ask is a verdict", "beeverforge/runtime/temporal/activities.py",
     '                                       f"it is sized as before", logging.WARNING)\n        return []',
     '                                       f"it is sized as before", logging.WARNING)\n'
     '        return [readiness.Problem(readiness.NOT_CODE, "x")]'),

    ("a card that is not ready holds the floor", "beeverforge/runtime/temporal/workflow.py",
     '        if v.verdict == "not_ready":', '        if False:', WORKFLOW_TEST),

    ("the note of a pass that changed nothing guesses it is a verification task",
     "beeverforge/orchestrator/machine.py",
     "    if kind != \"code\":\n        return (f\"the agent changed nothing",
     "    if False:\n        return (f\"the agent changed nothing"),
]
