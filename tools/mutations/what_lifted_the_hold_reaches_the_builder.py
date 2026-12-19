"""What lifted a card's hold reaches the builder — proven by breaking it.

THE CLAIMS, each held by `tests/test_what_lifted_the_hold_reaches_the_builder.py`:

  1. **One function for "what was said since"**: the door's "a person spoke" is its answer; a
     person's comment after the newest ending is carried, the platform's never, an earlier never.
  2. **The next run reads it** from the card's record and thread, from the last ending.
  3. **The brief carries it**, fenced as data with who and when, bounded, saying what it left out.
  4. **The worker hands it to the run**, on its own box and to a remote one.
"""

TEST = "tests/test_what_lifted_the_hold_reaches_the_builder.py"

ENDINGS = "beeverforge/runtime/endings.py"
BASE = "beeverforge/adapters/agent/base.py"
MACHINE = "beeverforge/orchestrator/machine.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BOXED = "beeverforge/runtime/boxed_job.py"
CLI = "beeverforge/cli.py"
BOX = "beeverforge/runtime/boxed_job.py"

MUTATIONS = [
    # ── 1. one function ────────────────────────────────────────────────────────────────────────
    ("the door counts a comment its own way, apart from what the run is handed", ENDINGS,
     "    return bool(said_since(thread, since))\n",
     "    return bool(said_since(thread, since)) or bool(thread)\n"),

    ("what was said since carries a comment from before the ending", ENDINGS,
     "        if cut is None or when is None or when > cut:\n            out.append(said)\n",
     "        out.append(said)\n"),

    ("the platform's own comments are carried as a person's", ENDINGS,
     "    for said in found:\n        when = _when(",
     "    for said in [{\"author\": getattr(c, \"author\", \"\"), \"body\": getattr(c, \"body\", "
     "\"\"), \"created_at\": getattr(c, \"created_at\", \"\")} for c in thread or []]:\n"
     "        when = _when("),

    # ── 2. the next run reads it ───────────────────────────────────────────────────────────────
    ("the next run reads nothing of the thread", ENDINGS,
     # re-pinned 2026-12-13: each comment is handed with its author's standing
     "        return with_their_standing(project, ref, said_since(tracker.comments(ref), since),\n"
     "                                   history=history, tracker=tracker)\n",
     "        return []\n"),

    # A CARD THAT NEVER ENDED IS HANDED WHAT WAS SAID SINCE IT LAST RAN (T1, the rule this row
    # held before: "carries nothing"), held by `test_a_card_in_needs_action_always_has_a_way_out`
    ("a card that never ended carries every comment, whenever it ran", ENDINGS,
     # re-pinned 2026-12-12: the newest trace any run left (`_a_run_left`) is the cut
     "    left = next((when for when in map(_a_run_left, reversed(rows)) if when), \"\")\n",
     "    left = \"\"\n",
     "tests/test_a_card_in_needs_action_always_has_a_way_out.py"),

    ("an unreadable thread is not said", ENDINGS,
     '        log.warning("%s project=%s card=%s (%s) — the run is not handed what people said on '
     'the "',
     '        log.debug("%s project=%s card=%s (%s) — the run is not handed what people said on '
     'the "'),

    # ── 3. the brief ───────────────────────────────────────────────────────────────────────────
    ("the brief leaves the section out", BASE,
     "    parts += said_since_section(context.said_since, nonce)\n",
     ""),

    ("the section is not fenced", BASE,
     # re-pinned 2026-12-13: the two kinds of section are bounded and fenced by one function
     "    out = _fenced(nonce, *reversed(kept), kind=kind)\n",
     "    out = list(reversed(kept))\n"),

    ("the section keeps the oldest, not the newest", BASE,
     "    for c in reversed(said):\n        text = c.text if",
     "    for c in said:\n        text = c.text if"),

    ("the section has no bound", BASE,
     "        if kept and used + len(line) > limit:\n            break\n",
     ""),

    ("what was left out is not said", BASE,
     "    if left:\n        chars = sum(",
     "    if False:\n        chars = sum("),

    # ── 4. the worker hands it ─────────────────────────────────────────────────────────────────
    ("the machine never puts it in the context", MACHINE,
     # RE-PINNED 2026-12-19 (#451): every pass's context, where it was the first one's alone
     "        ctx.said_since = _said_since(getattr(self, \"_said_since\", []))  "
     "# since its last run (K7)\n",
     ""),

    ("the worker never hands it to the run", ACTIVITIES,
     # re-pinned (T7): the outbox is handed on the lines after this one
     "                        **({\"said_since\": said} if said else {}),\n",
     "                        \n"),

    ("a remote box is never told", ACTIVITIES,
     "    return {\"BEEVERFORGE_SAID_SINCE\": json.dumps(kept, ensure_ascii=False)} if kept else {}",
     "    return {}"),

    ("the box never reads it", BOX,
     "        said_since=_said(env.get(\"BEEVERFORGE_SAID_SINCE\")),\n",
     ""),

    ("a thread nobody could read is read as nobody having said anything", ENDINGS,
     '    if found is None:\n        raise Unread("the card\'s thread could not be read")\n',
     ""),

    ("a remote box is launched without what was said", ACTIVITIES,
     "                   **_the_said_env(_said_since(project, inp.issue,\n"
     "                                               _tracker_for_the_card(project, inp.issue)))},",
     "                   },"),

    ("the box does not hand the run what was said", BOXED,
     "                        **({\"said_since\": cfg.said_since} if cfg.said_since else {}),\n",
     ""),

    ("a tracker that cannot be built is not said", ACTIVITIES,
     "        activity.logger.warning(\"BEEVERFORGE_INSTRUCTION_UNREAD card=%s — the card's tracker \"\n",
     "        activity.logger.debug(\"BEEVERFORGE_INSTRUCTION_UNREAD card=%s — the card's tracker \"\n"),

    ("the attended driver runs the card without what was said", CLI,
     "    result = runner.run(issue, **({\"said_since\": said} if said else {}))\n",
     "    result = runner.run(issue)\n"),

    ("a comment left out of the section is also counted as cut", BASE,
     "        if kept and used + len(line) > limit:\n            break\n"
     "        kept.append(line)\n        used += len(line)\n        if text != c.text:\n"
     "            cut += 1      # counted once KEPT: a comment left out is `left`, never also "
     "\"cut\"\n",
     "        if text != c.text:\n            cut += 1\n"
     "        if kept and used + len(line) > limit:\n            break\n"
     "        kept.append(line)\n        used += len(line)\n"),
]
