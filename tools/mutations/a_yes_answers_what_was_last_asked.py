"""A "yes" answers the question that was just asked, never another one waiting — proven by breaking
it.

THE CLAIMS, each held by `tests/test_a_yes_answers_what_was_last_asked.py` unless a row names
another target:

  1. **Each line records what it asked**: the platform's acceptance by its subject (the door's
     announcement, the delivery's), a staged act by its buttons, a yes refused out loud still
     asking its act, everything else as nothing the platform settles.
  2. **One "what was last asked here"**: the newest line of the role or the platform before the
     message, read by every settler.
  3. **An acceptance is settled by a bare yes only when it was asked last — that one**; one the
     person names is settled whatever was asked last.
  4. **Every other settler asks the same**: a staged act and its refusal, a lapsed draft, an
     expired notice, a card's held question, the decisions a reply closes.
  5. **A mistaken settle is undone**: reopened once, idempotently, a release refused; by the
     operators' row and by the role's act.
  6. **The receipt is in the message's language.**
"""

TEST = "tests/test_a_yes_answers_what_was_last_asked.py"

ENGINE = "beeverforge/product/engine.py"
MODULE = "beeverforge/product/module.py"
FOLLOWUP = "beeverforge/product/followup.py"
LAST = "beeverforge/product/last_asked.py"
TRANSCRIPT = "beeverforge/memory/transcript.py"
DOOR = "beeverforge/product/door.py"
ROLE = "beeverforge/product/role.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
EVENTS = "beeverforge/product/events.py"
CONFIRM = "beeverforge/product/confirm.py"
LOOPS = "beeverforge/lifecycle/loops.py"

MUTATIONS = [
    # ── 1. each line records what it asked ─────────────────────────────────────────────────────
    ("no role line records what it asked", TRANSCRIPT,
     '        if role != "person":\n            # WHAT THE LINE ASKED (K2)',
     '        if False:\n            # WHAT THE LINE ASKED (K2)'),

    ("the door's announcement drops what it asks", DOOR,
     "                                text=said, channel=room, message_id=id, kind=ANNOUNCEMENT,\n"
     "                                asks=asks)",
     "                                text=said, channel=room, message_id=id, kind=ANNOUNCEMENT)"),

    ("a reply with buttons is recorded as asking nothing", ENGINE,
     "        return last_asked.staged(options.token)\n    return (getattr(ex",
     "        return last_asked.SAID\n    return (getattr(ex"),

    ("an executor's next act is not what its reply asks", ENGINE,
     "        return Settled(said, waiting, asks=(last_asked.staged(proposal_token(waiting_key, "
     "still))",
     "        return Settled(said, waiting, asks=(\"\" if still is not waiting else "
     "last_asked.staged(proposal_token(waiting_key, still))",
     "tests/test_the_conversation_is_pinned.py"),

    ("a yes refused out loud stops asking its act", ENGINE,
     "        return Settled(said, waiting, asks=(last_asked.staged(proposal_token(waiting_key, "
     "still))",
     "        return Settled(said, waiting, asks=(\"\" and last_asked.staged(proposal_token("
     "waiting_key, still))", "tests/test_the_conversation_is_pinned.py"),


    # ── 2. one "what was last asked here" ──────────────────────────────────────────────────────
    ("in a room, a line that answered somebody else is read as asked of this person", LAST,
     "        if speaker and answered and answered not in theirs:\n            of_others = True\n"
     "            continue",
     "        if False:\n            of_others = True\n            continue",
     "tests/test_the_speaker_and_the_reply.py"),

    ("an admin's yes right after a requester's act was offered does not confirm it", ENGINE,
     "    if (not staged_last and waiting is not None\n"
     "            and (may_act(project, user, via=via) or _is_requester(waiting, user))):\n",
     "    if (False and waiting is not None\n"
     "            and (may_act(project, user, via=via) or _is_requester(waiting, user))):\n",
     "tests/test_the_conversation_is_pinned.py"),

    ("an act offered before the person was last asked counts as offered since", LAST,
     "        return last is None or max(offered) >= last",
     "        return True",
     "tests/test_a_yes_answers_what_was_last_asked.py"),

    ("the oldest line is read as the last", LAST,
     "        if newest is None or when >= newest[0]:",
     "        if newest is None or when <= newest[0]:"),

    ("any kind of question answers every kind", LAST,
     "        if asked.kind != kind:\n            return False",
     "        if False:\n            return False"),

    ("which act was asked is not compared", LAST,
     "        return not ref or not asked.ref or asked.ref == str(ref)",
     "        return True"),

    ("a record that cannot say blocks every settler", LAST,
     "        if not asked.known:\n            return True\n        if asked.kind",
     "        if not asked.known:\n            return False\n        if asked.kind"),

    # ── 3. the acceptance ──────────────────────────────────────────────────────────────────────
    ("a bare yes reaches the acceptance whatever was asked last", ENGINE,
     "    if not staged_last and (asked.answers(last_asked.ACCEPTANCE) or names_an_acceptance(text)):",
     "    if not staged_last:"),

    ("the module settles a bare yes to another question", MODULE,
     "            # A BARE \"SIM\" TO ANOTHER QUESTION (K2): the role asked something else last. A\n"
     "            # requirement's number alone is not a verdict (\"sim, pode quebrar o requisito 8\")\n"
     "            return None",
     "            pass"),

    ("an acceptance asked last that is not open settles the newest open one", MODULE,
     "            if just_asked is None and named is None:\n",
     "            if False:\n"),

    ("a requirement's number alone names an acceptance", FOLLOWUP,
     "    return bool(_HOW_IT_WENT.search(text or \"\"))\n",
     "    return bool(_HOW_IT_WENT.search(text or \"\")) or bool(requirements_named(text))\n"),

    ("a present-tense word names an acceptance", FOLLOWUP,
     "    r\"\\b(resolveu|resolveram|funcionou|funcionaram|worked|solved)\\b\", re.IGNORECASE)",
     "    r\"\\b(resolveu|resolveram|funcionou|funcionaram|worked|solved|works|working|funciona)\\b\", "
     "re.IGNORECASE)"),

    ("the newest acceptance is settled, not the one asked last", MODULE,
     "        loop = named or just_asked or max(open_acc, key=lambda x: x.ts)",
     "        loop = named or max(open_acc, key=lambda x: x.ts)"),

    ("an acceptance named by how it went is not settled after another question", FOLLOWUP,
     "    return bool(_HOW_IT_WENT.search(text or \"\"))\n",
     "    return False\n"),

    ("the delivery's announcement asks nothing", LOOPS,
     "                                    asks=last_asked.mark(last_asked.ACCEPTANCE, loop.subject)):",
     "                                    asks=\"\"):"),

    # ── 4. every other settler ─────────────────────────────────────────────────────────────────
    ("a staged act is confirmed by a yes to another question", ENGINE,
     "    staged_last = waiting is not None and asked.answers(\n",
     "    staged_last = waiting is not None and True or asked.answers(\n"),

    ("a lapsed draft comes back on a yes to another question", ENGINE,
     "            if ((is_yes(text, project=project) and asked.answers(last_asked.STAGED))\n",
     "            if ((is_yes(text, project=project))\n"),

    ("the expiry notice answers a yes to another question", ENGINE,
     "            and asked.answers(last_asked.STAGED)\n            and _expired_recently(",
     "            and _expired_recently("),

    ("a card's held question takes an answer to another", ENGINE,
     "    if held is not None and not ex.last_asked.answers(_last_asked.CARD):",
     "    if False:"),

    ("a reply to the platform's question closes the role's decisions", ENGINE,
     "        if not self.last_asked.the_roles_own():",
     "        if False:"),

    # ── 5. reopening ───────────────────────────────────────────────────────────────────────────
    # re-pinned 2026-12-11: the reopening lives in `module.py`, the write apart from the release
    ("an open acceptance is reopened a second time", MODULE,
     "    if any(x.waiting for x in mine):\n        return _said(fu.STILL_OPEN)",
     "    if False:\n        return _said(fu.STILL_OPEN)"),

    ("a release is reopened", MODULE,
     "    if _a_release_question(last):\n        return _said(fu.A_RELEASE)",
     "    if False:\n        return _said(fu.A_RELEASE)"),

    ("a reopened acceptance is not asked again", MODULE,
     "    asked = _ask_again(project, fresh) if ask else True",
     "    asked = True"),

    ("the re-asking line asks nothing", MODULE,
     "                        conversation=where, text=text,\n"
     "                        asks=last_asked.mark(last_asked.ACCEPTANCE, loop.subject))",
     "                        conversation=where, text=text, asks=\"\")"),

    ("the role's act is not read", ROLE,
     "    reopen = [m.group(\"what\").strip() for m in _REOPEN_RE.finditer(text)]",
     "    reopen = []"),

    ("the role's act is not performed", ENGINE,
     "    reopened = _reopen_what_was_settled(ex, answer)\n",
     "    reopened = None\n"),

    # ── 6. the receipt ─────────────────────────────────────────────────────────────────────────
    ("the receipt is in the project's language", DOOR,
     "    lang = language or getattr(project, \"language\", None)",
     "    lang = getattr(project, \"language\", None)"),

    # ── 6. the producers mark what they ask; the click records it; the reopening says what happened
    ("the reminder asks nothing", ACTIVITIES,
     "        asks = mark(ACCEPTANCE, loop.subject)\n        where = str((loop.context or {})",
     "        asks = \"\"\n        where = str((loop.context or {})",
     "tests/test_acceptance_loop.py"),

    ("the room's release question asks nothing", ACTIVITIES,
     "            asks = mark(ACCEPTANCE, f\"release-{issue.lstrip('#')}\")\n",
     "            asks = \"\"\n",
     "tests/test_staging_belongs_to_the_requester.py"),

    ("the requester's copy of the release question asks nothing", EVENTS,
     "            asks=mark(ACCEPTANCE, f\"release-{str(card).lstrip('#')}\")):",
     "            asks=\"\"):",
     "tests/test_staging_belongs_to_the_requester.py"),

    ("a clicked yes records nothing of what its answer asks", CONFIRM,
     "                              asks=asks, filed=getattr(sentence, \"filed\", None),\n",
     "                              asks=last_asked.SAID, filed=getattr(sentence, \"filed\", None),\n"),

    ("a busy room's window is read as unknown", LAST,
     "        return Asked(kind=SAID) if (of_others and len(rows) >= ROWS) else UNKNOWN",
     "        return UNKNOWN"),

    ("an unreadable ledger reads as nothing to reopen", MODULE,
     "        rows = loop_store.read(name, strict=True)\n",
     "        rows = loop_store.read(name)\n"),

    ("a row the store did not take is said reopened", MODULE,
     "    if landed != 1:\n",
     "    if False:\n"),

    ("a question that could not be asked again is said asked", MODULE,
     "    reopened = _said(fu.REOPENED if asked else \"reopened_unasked\", was=was)",
     "    reopened = _said(fu.REOPENED, was=was)"),

    ("anybody in the room has the role undo another person's answer", MODULE,
     "    if speaker is not None:\n",
     "    if False:\n"),

    ("the role's act reopens as nobody in particular", ENGINE,
     "                                          ask=False, language=ex.lang, speaker=ex.user,\n",
     "                                          ask=False, language=ex.lang,\n"),
]
