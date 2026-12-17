"""A person's comment starts its own answer, whatever the size of the board — proven by breaking it.

THE CLAIMS:

  1. **What is read follows what was written**, and what could not be read is never "nobody wrote".
  2. **Acknowledged once**, with when the answer comes.
  3. **The bound is a pace**, what waits is said, and a busy worker is not a failure.
  4. **Never twice**: one workflow per comment, and the mark on the card.
  5. **An order is carried out with its writer's words and under their permission**, or refused
     with its reason and who may.
  6. **A merge authorised for what a pass leaves** is made for that head only, once the review
     finds every criterion met, through the merge button's door.
"""

TEST = "tests/test_a_persons_comment_starts_its_own_answer.py"
ENGINE = "tests/test_ten_comments_on_a_board_of_250_cards_are_answered_in_minutes.py"

COMMENTS = "beeverforge/techlead/comments.py"
WATCH = "beeverforge/techlead/comment_watch.py"
ROOM = "beeverforge/techlead/comment_room.py"
WORK = "beeverforge/runtime/temporal/card_comments.py"
LOCAL = "beeverforge/adapters/tracker/local.py"
GITHUB = "beeverforge/adapters/tracker/github.py"
CATALOG = "beeverforge/actions/catalog.py"
BOARD_DB = "beeverforge/adapters/board_db.py"

MUTATIONS = [
    # ── 1. what is read ────────────────────────────────────────────────────────────────────────
    ("a row that can name the commented cards is asked for the board", WATCH,
     "    if not callable(ask):\n", "    if True:\n"),

    ("the platform's own notes name a card", LOCAL,
     "                    \"AND c.author != ? ORDER BY c.ref\",\n",
     "                    \"AND c.author != ? || 'x' ORDER BY c.ref\",\n"),

    ("a comment on a pull request names a card", GITHUB,
     "select(.html_url | contains(\"/pull/\") | not) | ", ""),

    ("an unanswered read of what was commented is nothing commented", WATCH,
     "    if refs is None:\n", "    if False:\n"),

    ("a card whose thread could not be read is forgotten", WATCH,
     "                then=replace(then, owed=frozenset(unread)))\n",
     "                then=then)\n"),

    ("a card whose answer could not be started is forgotten", WATCH,
     "        look.then, owed=look.then.owed | frozenset(left))\n",
     "        look.then, owed=look.then.owed)\n"),

    ("a card seen at its stamp is opened again", WATCH,
     "               and (not r.updated_at or place.opened.get(r.ref) != r.updated_at)]\n",
     "               ]\n"),

    # ── 2. acknowledged ────────────────────────────────────────────────────────────────────────
    ("a comment is acknowledged twice", COMMENTS,
     "    if pending is None or ident in _marked(thread, _READ) | _marked(thread, _ANSWERED):\n",
     "    if pending is None or ident in _marked(thread, _ANSWERED):\n"),

    ("a comment is acknowledged under its answer", COMMENTS,
     "    if pending is None or ident in _marked(thread, _READ) | _marked(thread, _ANSWERED):\n",
     "    if pending is None or ident in _marked(thread, _READ):\n"),

    # RE-PINNED 2026-12-17: when the answer comes is counted from what is ahead in the line
    # (`comment_room.Room.place`), never a fixed five minutes plus the wait; the claim here is the
    # half this file holds — nothing ahead, no number. The rest is in
    # `comment_answers_take_turns_between_projects.py`.
    ("a comment with nothing ahead of it is promised minutes", COMMENTS,
     "    said.append(_say(\"comes_shortly\", language) if not ahead else\n",
     "    said.append(_say(\"comes_shortly\", language) if False else\n"),

    ("the page goes on showing the note beside the answer", CATALOG,
     "        if body in done:\n            continue\n", ""),

    # ── 3. the bound ───────────────────────────────────────────────────────────────────────────
    # RE-PINNED 2026-12-17: the pace is counted in the line, as turns taken when they come
    # (`comment_room.Room`), no longer as minutes handed out by the look (`comment_watch.Turns`).
    ("every comment starts in the same minute", ROOM,
     "                free = min(free, int(self._turns + 1e-9))\n", "                pass\n"),

    ("a quiet hour buys an hour of turns", ROOM,
     "            self._turns = min(float(self._per_minute),\n",
     "            self._turns = max(float(self._per_minute),\n"),

    ("a turn never comes again once the first are taken", ROOM,
     "                              self._turns + (now - self._counted) * self._per_minute "
     "/ 60.0)\n",
     "                              self._turns)\n"),

    ("what waits is not said", COMMENTS,
     "    notice.notify(project, seen=_say(\"more_wait\", language, n=PER_MINUTE),\n",
     "    dict(project=project, seen=_say(\"more_wait\", language, n=PER_MINUTE),\n"),

    ("a worker with no room works the answer out all the same", COMMENTS,
     "    if ahead is not None:\n        return _busy(ahead)\n",
     "    if False:\n        return _busy(ahead)\n"),

    ("a comment nobody could answer is left in silence", WORK,
     "        if worked is None:\n            await workflow.execute_activity(\n"
     "                give_up_card_comment, inp, start_to_close_timeout=timedelta(minutes=2),\n"
     "                retry_policy=_TRACKER)\n",
     "        if worked is None:\n", ENGINE),

    # ── 4. never twice ─────────────────────────────────────────────────────────────────────────
    ("the mark of the reply is not read when the ledger holds nothing", COMMENTS,
     "    answered = answered | _marked(thread, _ANSWERED)\n", ""),

    ("what the release before answered is answered again", COMMENTS,
     "    for c in list(thread or [])[_answered_before_the_marks(thread):]:\n",
     "    for c in list(thread or []):\n"),

    ("a note that answers no comment hides the ones before it", COMMENTS,
     "                and NOTE not in body and not _MARKED.search(body)), default=0)\n",
     "                and not _MARKED.search(body)), default=0)\n"),

    ("what is written with the shared credential is never answered", COMMENTS,
     "        if not (author or operator):\n", "        if not author:\n"),

    ("a comment nobody's door vouches for is answered", COMMENTS,
     "        if not (author or operator):\n", "        if False:\n"),

    ("a reply already on the card is posted again", COMMENTS,
     "    there = ident in _marked(thread, _ANSWERED)\n", "    there = False\n"),

    ("a comment whose answer ended is started again by a worker that restarted", WORK,
     "                id_reuse_policy=WorkflowIDReusePolicy.ALLOW_DUPLICATE_FAILED_ONLY,\n",
     "                id_reuse_policy=WorkflowIDReusePolicy.TERMINATE_IF_RUNNING,\n", ENGINE),

    # ── 5. an order ────────────────────────────────────────────────────────────────────────────
    ("an order on a card at its merge is only described", COMMENTS,
     "    if orders.change:\n", "    if False:\n"),

    ("not being able to tell is read as no order", COMMENTS,
     "    if orders is None:\n        return Reply(",
     "    if orders is None:\n        orders = Orders()\n    if False:\n        return Reply("),

    ("an answer that is neither yes nor no is an answer", COMMENTS,
     "        if not isinstance(said, dict) or any(not isinstance(said.get(k), bool) for k in "
     "wanted):\n",
     "        if not isinstance(said, dict):\n"),

    ("an option nobody offered is an answer", COMMENTS,
     "cls(option=key) if key in options else None\n", "cls(option=key)\n"),

    ("the pass carries less than the person wrote", COMMENTS,
     "        result = module().send_back(pending.card, actor=person, instruction=pending.body,\n",
     "        result = module().send_back(pending.card, actor=person,\n"
     "                                    instruction=pending.body[:200],\n"),

    ("an order is taken at a production approval", COMMENTS,
     "        return (need if need in _ORDERED else \"\"), \"\", {}\n",
     "        return \"merge\", \"\", {}\n"),

    ("everybody who comments is an operator", COMMENTS,
     "        if pending.operator or (person and authz.is_admin(\n",
     "        if True or (person and authz.is_admin(\n"),

    ("anybody's comment sends a card back", COMMENTS,
     "                                    vouched=pending.operator)\n        if not result.ok:\n",
     "                                    vouched=True)\n        if not result.ok:\n"),

    ("anybody's comment sends stopped work on", COMMENTS,
     "                                        vouched=pending.operator)\n",
     "                                        vouched=True)\n"),

    ("an operator's comment has no more standing than a stranger's", LOCAL,
     "                 body or \"\", when, 1 if operator else 0))\n",
     "                 body or \"\", when, 0))\n"),

    ("the door does not say it admitted an operator", CATALOG,
     "**({\"operator\": _vouched(by)} if knows else {}))", "**({} if knows else {}))"),

    ("a login spelled like a person's id is that person", COMMENTS,
     "    return who if callable(ask) and ask(who) == who else \"\"\n",
     "    return who\n"),

    ("a name its writer may change is proof of who they are", COMMENTS,
     "    if not who or getattr(tracker, \"signs_with_a_display_name\", False) is True:\n",
     "    if not who:\n"),

    # re-pinned 2026-12-15: whether they may is the one rule's (`live_world.may`)
    ("anybody may start a card by a comment", COMMENTS,
     "            return \"\" if vouched or may_act(project, person, via=\"card\") else (\n",
     "            return \"\" if True else (\n"),

    # re-pinned 2026-12-15: only an order the reply was offered is carried out
    ("an answer that names no order queues the card", COMMENTS,
     "    if act != _START or act not in can:\n", "    if not can:\n"),

    ("an old board file is not given the column", BOARD_DB,
     "    (\"comments\", \"by_operator\", \"INTEGER NOT NULL DEFAULT 0\"),\n", ""),

    # ── 6. the merge a person authorised ───────────────────────────────────────────────────────
    ("a merge is authorised for nobody to make", COMMENTS,
     "    return Reply(f\"{read}\\n\\n{said}\\n\\n{then}\", \"sent_back\", -1 if who else left)\n",
     "    return Reply(f\"{read}\\n\\n{said}\\n\\n{then}\", \"sent_back\", -1)\n"),

    ("who may not merge authorises a merge", COMMENTS,
     "    return Reply(f\"{read}\\n\\n{said}\\n\\n{then}\", \"sent_back\", -1 if who else left)\n",
     "    return Reply(f\"{read}\\n\\n{said}\\n\\n{then}\", \"sent_back\", left)\n"),

    ("a merge is made over a criterion not met", COMMENTS,
     "    why = what_is_missing((gate or {}).get(\"review\"), language)\n", "    why = \"\"\n"),

    ("a criterion only seen after the merge is one the review found met", COMMENTS,
     "    met = tally[\"verified\"] + tally[\"read\"]\n",
     "    met = tally[\"verified\"] + tally[\"read\"] + tally[\"after_merge\"]\n"),

    ("a reading from before the pass admits the merge", COMMENTS,
     "    if review.get(\"stale\") or not total:\n", "    if not total:\n"),

    ("the authorisation stands for another pass's head", COMMENTS,
     "    if now_left < left:\n", "    if False:\n"),

    ("the merge is made before its pass", COMMENTS,
     "            or now_left > left:\n", "            or False:\n"),

    # re-pinned 2026-12-15: the one rule, asked of the merge (`World.may`)
    ("the permission is not asked again when the pass ends", COMMENTS,
     "    who = world.may(pending, MERGE)\n    if who:\n        return Reply(f\"{read} {_say(",
     "    who = \"\"\n    if who:\n        return Reply(f\"{read} {_say("),

    ("a pass never seen to end is left in silence", COMMENTS,
     "    if came == WAITS and last:\n", "    if False:\n"),

    ("nobody waits for the pass whose merge was authorised", WORK,
     "        if worked[\"merge_at\"] >= 0:\n", "        if False:\n", ENGINE),

    ("the comment waits for the minute", CATALOG,
     "    await _the_comment_is_read_now(proj)\n", ""),
]
