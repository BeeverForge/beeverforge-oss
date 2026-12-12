"""Needs action is a CONVERSATION, not a form (#1033).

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
  - (second review of #1060) its lines are recalled, searched, distilled and put on an agenda for
    nobody outside it; only the person asked stages and confirms the answer, an admin included;
    a line is never stamped before one already written (the CI of #1061).
"""

TEST = "tests/test_a_needs_action_is_a_conversation.py"
SESSIONS = "beeverforge/product/action_sessions.py"
SHARED = "beeverforge/product/shared.py"
ENGINE = "beeverforge/product/engine.py"
ASKS = "beeverforge/runtime/temporal/asks.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a card takes the conversation of another card of its requirement", SESSIONS,
     "    if requirement and not card:\n",
     "    if requirement:\n"),

    ("a requirement with no card finds none of its own conversations", SESSIONS,
     "    if requirement and not card:\n",
     "    if False:\n"),

    # RETIRED (review of #1060, checked again with the requirement's conversation): "a conversation
    # that exists is not reused: its key is minted from the card each time" cuts `existing.key` for
    # `shared.action_key(product, seed)`. `find` returns a card's own conversation for a card and a
    # conversation about no card for a requirement, and each was opened under the key of that same
    # seed, so the cut mints the key it would have reused: an equivalent mutant, not a guard.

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
     "    if not park:\n        return _asked_of_a_card_in_the_backlog(",
     "    if False:\n        return _asked_of_a_card_in_the_backlog("),

    # ── review of #1060 ─────────────────────────────────────────────────────────────────────────
    ("a gate question is posted on the card again with every queue request", ASKS,
     "        if not repeat:\n",
     "        if True:\n"),

    ("the gate comment promises the card goes back in the queue", ASKS,
     "tl_voice.NARRATION, \"ask.asked-gate\", lang,",
     "tl_voice.NARRATION, \"ask.asked\", lang,"),

    ("a gate question the record settles puts the card back in TO-DO", ASKS,
     "        if not park:\n            # A CARD IN THE BACKLOG IS NOT PARKED",
     "        if False:\n            # A CARD IN THE BACKLOG IS NOT PARKED"),

    ("a needs-action conversation says everybody in the project can read it", SHARED,
     "    if found.kind == KIND_ACTION:\n        return {\"audience\": \"requester\"",
     "    if False:\n        return {\"audience\": \"requester\""),

    ("the socket opens a needs-action conversation for a stranger", "beeverforge/api/product_chat.py",
     "        if known.kind == shared.KIND_ACTION and not _reads_the_action(project, actor, known):\n",
     "        if False:\n"),

    # ── second review of #1060 ──────────────────────────────────────────────────────────────
    ("a needs-action conversation's lines are recalled into the room", "beeverforge/memory/recall.py",
     "    kept = [h for h in kept if not is_action_key(h.said.where) or h.said.where == own]\n",
     "    kept = list(kept)\n"),

    ("a needs-action conversation's lines are in everybody's search",
     "beeverforge/product/index/sync.py",
     "            if is_action_key(str(line.where or \"\")):\n",
     "            if False:\n"),

    ("a needs-action conversation is distilled into the client's record",
     "beeverforge/product/distil.py",
     "        if not where or is_action_key(where):\n",
     "        if not where:\n"),

    ("what a needs-action conversation owes is on the room's agenda", "beeverforge/product/agenda.py",
     "        if is_action_key(where):\n",
     "        if False:\n"),

    ("a chat's key is read as a needs-action conversation's", SHARED,
     "_ACTION_KEY = re.compile(rf\"^{re.escape(PREFIX)}a[0-9a-f]{{11}}$\")\n",
     "_ACTION_KEY = re.compile(rf\"^{re.escape(PREFIX)}[0-9a-f]{{8,12}}$\")\n"),

    ("an admin's words in the conversation are staged as the answer of the person asked", ENGINE,
     "    if not action_sessions.is_the_person_asked(ex.project, session, ex.user):\n",
     "    if False:\n"),

    ("an admin confirms the answer they staged themselves", "beeverforge/product/confirm.py",
     "        return \"\" if _their_own_answer(entry, user) and _asked_them(project, entry, user) else (\n",
     "        return \"\" if _their_own_answer(entry, user) else (\n"),

    ("a line written in the seed's breath is stamped before the seed's lines", SESSIONS,
     "        if _LAST_STAMPED is not None and moment <= _LAST_STAMPED:\n",
     "        if False:\n"),
]
