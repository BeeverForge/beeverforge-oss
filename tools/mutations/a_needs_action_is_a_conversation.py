"""Needs action is a CONVERSATION, not a form (flow v2 lot 5, PBI 76633).

The claims, each held by a test this plan cuts under:

  - a follow-up on the same card or requirement REOPENS the conversation that exists, never a
    new one, and a reopened conversation is open again;
  - the four kinds of block and the three groups are told apart;
  - a needs-action conversation is read by the person asked and the product's admins and by nobody
    else — in the list, and by name;
  - the person's answer in the conversation is a confirmation, never a question to the role; on
    yes it does what the sweep does and the session is settled — and a card the door refused
    leaves the question open;
  - an answer on the card settles the conversation once;
  - a question about a card in Backlog parks nothing and moves nothing;
  - an answered question is no longer open: the model names which ones an answer settles, by
    index, and they move to the answered section; the gate session is settled when none is left;
  - a requirement with open questions in an unsettled gate session is not accepted, unless an
    admin forces it, and the page says why (the second group of rows, run on
    `tests/test_an_answered_question_leaves_the_open_ones_and_the_gate_gates.py`).
"""

TEST = "tests/test_a_needs_action_is_a_conversation.py"
GATE_TEST = "tests/test_an_answered_question_leaves_the_open_ones_and_the_gate_gates.py"
AUTHORING = "beeverforge/product/authoring.py"
MODULE = "beeverforge/product/module.py"
CONFIRM = "beeverforge/product/confirm.py"
SESSIONS = "beeverforge/product/action_sessions.py"
SHARED = "beeverforge/product/shared.py"
ENGINE = "beeverforge/product/engine.py"
ASKS = "beeverforge/runtime/temporal/asks.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a requirement's follow-up from another card is a new conversation", SESSIONS,
     "        for item in mine:\n            if str(item.about.get(\"requirement\") or \"\") == requirement:\n",
     "        for item in mine:\n            if False:\n"),

    ("a conversation that exists is not reused: its key is minted from the card each time",
     SESSIONS,
     "    key = existing.key if existing is not None else shared.action_key(product, seed)\n",
     "    key = shared.action_key(product, seed)\n"),

    ("a reopened conversation keeps its settled mark", SHARED,
     "        merged = {**_about(about)}\n",
     "        merged = {**previous, **_about(about)}\n"),

    ("a card not ready to build is read as a document or a decision", SESSIONS,
     "    if group == GATE or trigger == \"gate\":\n        return NOT_READY\n",
     "    if False:\n        return NOT_READY\n"),

    ("a yes or no is read as a decision", SESSIONS,
     "    if text.endswith(\"?\") and _YES_NO.match(text) and \" or \" not in text.lower():\n",
     "    if False:\n"),

    ("a needs-action conversation is read by everybody in the project", SHARED,
     "    if item.kind != KIND_ACTION:\n        return True\n    if admin:\n        return True\n",
     "    return True\n"),

    ("the product's admins do not read a needs-action conversation", SHARED,
     "    if admin:\n        return True\n    asked =",
     "    asked ="),

    ("a conversation another person may not read is listed anyway", CATALOG,
     "            if not shared.may_read(item, by.id, admin=admin, identity=_tracker_identity(proj, by)):\n                continue\n",
     "            if not shared.may_read(item, by.id, admin=admin, identity=_tracker_identity(proj, by)):\n                pass\n"),

    ("a conversation another person may not read is opened by name", CATALOG,
     "        if not _may_read_it(proj, by, item):\n            return \"\", refused(NOT_FOUND,",
     "        if False:\n            return \"\", refused(NOT_FOUND,"),

    ("a question put to the role is staged as the answer for the Tech Lead", ENGINE,
     "    if text.endswith(\"?\") and not files:\n        return None\n",
     "    pass\n"),

    ("an answer the card refused settles the question anyway", SESSIONS,
     "    if applied.refused:\n        return Given(False, detail=applied.refused, refusal=applied.refusal)\n",
     "    pass\n"),

    ("a gate question's answer goes through the sweep's requeue", SESSIONS,
     "    gate = item.about.get(\"group\") == GATE or not card\n",
     "    gate = False\n"),

    ("an answer on the card settles the conversation again and again", SESSIONS,
     "        if item is None or item.about.get(\"settled_at\"):\n            return []\n",
     "        if item is None:\n            return []\n"),

    ("the sweep never settles the conversation of an answer it read on the card", ACTIVITIES,
     "                action_sessions.settle_card(project, ref, by=hit.author, answer=hit.body,\n                                            language=lang)\n",
     "                pass\n"),

    ("a question about a card in Backlog parks the card", ASKS,
     "    if not park:\n",
     "    if False:\n"),

    # ── an answered question is no longer open; the gate gates ──────────────────────────────────
    ("a decision leaves the questions it settles open", AUTHORING,
     "        updated, moved = settle_questions(updated, settles, day=day, language=language)\n",
     "        moved = []\n", GATE_TEST),

    ("an index of zero names the last question", SESSIONS,
     "        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= len(questions):\n",
     "        if isinstance(n, int) and not isinstance(n, bool) and 0 <= n <= len(questions):\n",
     GATE_TEST),

    ("the open section stays, empty, when its last question moves", AUTHORING,
     "    rebuilt = (head + \"\\n\\n\" + \"\\n\".join(left) + \"\\n\\n\") if still_open else \"\"\n",
     "    rebuilt = (head + \"\\n\\n\" + \"\\n\".join(left) + \"\\n\\n\")\n", GATE_TEST),

    ("the composed answer does not say which questions it settles", SESSIONS,
     "    return {\"record\": said, \"shown\": shown, \"settles\": settled_questions(got, questions),\n",
     "    return {\"record\": said, \"shown\": shown, \"settles\": [],\n", GATE_TEST),

    ("a decision taken in the gate conversation asks which questions it settles", CONFIRM,
     "    settles, spoken = _the_questions_it_settles(project, module, entry, lang)\n",
     "    settles, spoken = [], {}\n", GATE_TEST),

    ("the gate session is not settled when no question is left", SESSIONS,
     "        _settle(project, item, where=\"conversation\", by=by, answer=\"\")\n        return said\n",
     "        return said\n", GATE_TEST),

    ("the gate session goes on listing the questions already answered", SESSIONS,
     "    shared.update_action(_product(project), item.key, question=\" / \".join(left), questions=left)\n",
     "    pass\n", GATE_TEST),

    ("the first answer settles a requirement's gate whatever is left open", SESSIONS,
     "    if not card and number.isdigit():\n",
     "    if False:\n", GATE_TEST),

    ("accept does not look at the gate", MODULE,
     "        if gate is not None and not force:\n",
     "        if False:\n", GATE_TEST),

    ("force is ignored by the module", MODULE,
     "        if gate is not None and not force:\n",
     "        if gate is not None:\n", GATE_TEST),

    ("a forced acceptance is not written in the register", MODULE,
     "            if result.ok and not result.existed and gate is not None:\n",
     "            if False:\n", GATE_TEST),

    ("the refusal does not point at the conversation", MODULE,
     "            return WriteResult(ok=False, refusal=QUESTIONS_OPEN, thread=gate.thread,\n",
     "            return WriteResult(ok=False, refusal=QUESTIONS_OPEN,\n", GATE_TEST),

    ("the action drops the force it was given", CATALOG,
     "        lambda: module.accept(num, actor=by.id, force=_said_yes(force)))",
     "        lambda: module.accept(num, actor=by.id))", GATE_TEST),

    ("the page is told it can always accept", CATALOG,
     "    gate = action_sessions.gate_of(proj, number, str(req.body or \"\"))\n",
     "    gate = None\n", GATE_TEST),
]
