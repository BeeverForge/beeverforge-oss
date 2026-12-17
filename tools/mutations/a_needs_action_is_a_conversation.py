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
  - an answered question is no longer open: the model names which ones an answer settles, by
    index, and they move to the answered section; the gate session is settled when none is left;
    an entry that names no open question, or a decision that settles none, is said in the log;
  - a requirement with open questions in an unsettled gate session is not accepted, unless an
    admin forces it, and the page says why (the second group of rows, run on
    `tests/test_an_answered_question_leaves_the_open_ones_and_the_gate_gates.py`).
"""

TEST = "tests/test_a_needs_action_is_a_conversation.py"
GATE_TEST = "tests/test_an_answered_question_leaves_the_open_ones_and_the_gate_gates.py"
PT_PT_TEST = "tests/test_a_pt_pt_reader_gets_pt_pt_platform_sentences.py"
VOICE = "beeverforge/product/voice.py"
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
     "    settles, spoken = action_sessions.settles_of(project, module, entry[\"number\"],\n"
     "                                                 entry.get(\""
     "decision\", \"\"), language=lang)\n",
     "    settles, spoken = [], {}\n", GATE_TEST),

    ("the gate session is not settled when no question is left", SESSIONS,
     "            _settle(project, item, where=\"conversation\", by=by, answer=\"\")\n            return said\n",
     "            return said\n", GATE_TEST),

    ("the gate session goes on listing the questions already answered", SESSIONS,
     "        shared.update_action(_product(project), item.key, question=\" / \".join(left),\n"
     "                             questions=left)\n",
     "        pass\n", GATE_TEST),

    ("the first answer settles a requirement's gate whatever is left open", SESSIONS,
     "    if not card and number.isdigit():\n",
     "    if False:\n", GATE_TEST),

    ("accept does not look at the gate", MODULE,
     "        if gate is None:\n"
     "            return None\n"
     "        return WriteResult(ok=False, refusal=QUESTIONS_OPEN, thread=gate.thread,\n",
     "        if True:\n"
     "            return None\n"
     "        return WriteResult(ok=False, refusal=QUESTIONS_OPEN, thread=gate.thread,\n", GATE_TEST),

    ("force is ignored by the module", MODULE,
     "        gate = None if force else action_sessions.gate_of(se"
     "lf.project, int(req.number), req.body)\n",
     "        gate = action_sessions.gate_of(self.project, int(req.number), req.body)\n", GATE_TEST),

    ("a forced acceptance is not written in the register", MODULE,
     "            if result.ok and not result.existed and gate is not None:\n",
     "            if False:\n", GATE_TEST),

    ("the refusal does not point at the conversation", MODULE,
     "        return WriteResult(ok=False, refusal=QUESTIONS_OPEN, thread=gate.thread,\n",
     "        return WriteResult(ok=False, refusal=QUESTIONS_OPEN,\n", GATE_TEST),

    ("the action drops the force it was given", CATALOG,
     "        lambda: module.accept(num, actor=by.id, force=_said_yes(force)))",
     "        lambda: module.accept(num, actor=by.id))", GATE_TEST),

    ("the page is told it can always accept", CATALOG,
     "    gate = action_sessions.gate_of(proj, number, str(req.body or \"\"))\n",
     "    gate = None\n", GATE_TEST),

    # ── step 26 fixes: the gate's refusals and sentences ───────────────────────────────────────
    ("an acceptance goes through with questions open", MODULE,
     "        held = self._held_back(req, actor=actor, force=force)\n"
     "        if held is not None:\n"
     "            return held\n",
     "", GATE_TEST),

    ("an agreed requirement can be accepted again", CATALOG,
     "    if req.is_promise:\n        return {\"can_accept\": False, \"gate_thread\": \"\",",
     "    if False:\n        return {\"can_accept\": False, \"gate_thread\": \"\",", GATE_TEST),

    ("a dropped requirement can be accepted", CATALOG,
     "    if not req.is_live:\n        return {\"can_accept\": False, \"gate_thread\": \"\",",
     "    if False:\n        return {\"can_accept\": False, \"gate_thread\": \"\",", GATE_TEST),

    ("an answer whose registry write failed is reported as failed", SESSIONS,
     "    except Exception as exc:  # noqa: BLE001 - see above\n        log.warning(\"BEEVERFORGE_GATE_NOT_ADVANCED",
     "    except KeyboardInterrupt as exc:  # noqa: BLE001 - see above\n        log.warning(\"BEEVERFORGE_GATE_NOT_ADVANCED", GATE_TEST),

    ("the closing line is Brazilian for a reader in Portugal", VOICE,
     "    \"pt-PT\": \"Todas as perguntas do REQ-{number:04d} estão resolvidas; já pode ser aceite.\",\n",
     "", GATE_TEST),

    ("a forced acceptance with questions open is told in Brazilian to a reader in Portugal", VOICE,
     "    \"pt-PT\": {\"one\": (\"Aceite com 1 pergunta ainda em aberto, por decisão explícita de um \"\n"
     "                      \"administrador.\"),\n"
     "              \"many\": (\"Aceite com {count} perguntas ainda em aberto, por decisão explícita de um \"\n"
     "                       \"administrador.\")},\n",
     "", PT_PT_TEST),

    ("a forced acceptance is told in Brazilian to a reader in Portugal", VOICE,
     "    \"pt-PT\": (\"O REQ-{number:04d} foi aceite com perguntas em aberto, por decisão explícita de um \"\n"
     "              \"administrador; nada aqui fica à espera.\"),\n",
     "", PT_PT_TEST),

    # ── step 26, second review: nothing a decision names is dropped quietly ────────────────────
    ("an entry of the settles that names no question is dropped quietly", SESSIONS,
     "    if unmatched:\n        _said_unmatched(unmatched, len(questions))\n",
     "", GATE_TEST),

    ("a settles that is not a list is dropped quietly", SESSIONS,
     "    if not isinstance(named, list):\n        _said_unmatched([named], len(questions))\n",
     "    if not isinstance(named, list):\n", GATE_TEST),

    ("a question the decision settles that is not open is dropped quietly", AUTHORING,
     "    if len(moved) < len(wanted):\n",
     "    if False:\n", GATE_TEST),

    ("a decision in the gate conversation that settles nothing is not said", SESSIONS,
     "    if not settled:\n"
     "        log.info(\"BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED",
     "    if False:\n"
     "        log.info(\"BEEVERFORGE_GATE_QUESTIONS_NOT_MATCHED", GATE_TEST),

    ("the next question is told in Brazilian to a reader in Portugal", VOICE,
     "    \"pt-PT\": \"Próxima pergunta do REQ-{number:04d}: {question}\",\n",
     "", GATE_TEST),

    ("an answer on an accepted requirement is told it can be accepted", SESSIONS,
     "        ack = _say(\"action.ack.requirement-accepted\" if _is_accepted(module, number)\n",
     "        ack = _say(\"action.ack.requirement-accepted\" if False\n", GATE_TEST),

    ("a requirement that is not accepted is told it stays accepted", SESSIONS,
     "    return getattr(req, \"status\", \"\") == ACCEPTED\n",
     "    return True\n", GATE_TEST),

    ("a requirement that cannot be read is said to be accepted", SESSIONS,
     "                    \"the usual line stands\", number, exc_info=True)\n        return False\n",
     "                    \"the usual line stands\", number, exc_info=True)\n        return True\n",
     GATE_TEST),

    ("the last answer on an accepted requirement closes with \"it can be accepted\"", SESSIONS,
     "                                     accepted=getattr(req, \"status\", \"\") == ACCEPTED)\n",
     "                                     accepted=False)\n", GATE_TEST),

    ("the closing line of an accepted requirement is the usual one", VOICE,
     "    table = _QUESTIONS_SETTLED_ACCEPTED if accepted else _QUESTIONS_SETTLED\n",
     "    table = _QUESTIONS_SETTLED\n", GATE_TEST),

    ("a requirement that is not found is not said in the log", SESSIONS,
     "    if req is None:\n        log.warning(\"BEEVERFORGE_REQUIREMENT_STATUS_UNREAD could not read the "
     "status of REQ-%s \"\n",
     "    if req is None:\n        return False\n        log.warning(\"BEEVERFORGE_REQUIREMENT_STATUS_UNREAD "
     "could not read the status of REQ-%s \"\n", GATE_TEST),

    ("an accepted requirement's answer is not said in Portugal's Portuguese", "beeverforge/techlead/voice.py",
     "        \"pt-PT\": \"Obrigado. Registei a sua resposta como decisão em {card}. Continua aceite.\"},",
     "        \"pt-PT\": \"Obrigado. Registrei a sua resposta como decisão em {card}. Continua aceito.\"},",
     GATE_TEST),
]
