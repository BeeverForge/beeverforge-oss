"""The calls of 2026-12-11 and 2026-12-12, proven by breaking them — a role tells the factory's
operators what only they can fix, and never sends the person.

THE CLAIMS, each held by `tests/test_a_role_tells_the_operators_and_never_sends_the_person.py`:

  1. **The act is read and performed at once**: the reply's reader takes the notice, the engine
     and the Tech Lead tell the operators, and the person reads one line.
  2. **The notice holds what was seen, the card, the person's words, scrubbed**, and is written
     where operators look: the log line, the inbox, the card's comment.
  3. **Once a day per defect, bounded per day**, and the operator's answer is told back.
  4. **No prompt and no sentence sends the person away**, and the prompt gives the act.
"""

TEST = "tests/test_a_role_tells_the_operators_and_never_sends_the_person.py"

ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
NOTICE = "beeverforge/ops/notice.py"
APP = "beeverforge/api/app.py"
ACTS = "beeverforge/product/acts.py"
CONVERSATION = "beeverforge/techlead/conversation.py"
IDENTITY = "beeverforge/org_defaults/roles/product_dialogue.md"

MUTATIONS = [
    # ── 1. read and performed ──────────────────────────────────────────────────────────────────
    ("the reply's reader drops the notice", ROLE,
     # RE-PINNED 2026-12-12: the reader takes the notices and leaves the unreadable for the net
     "    notices, text = taken_notices(text)\n", "    notices = []\n"),

    ("the engine never tells the operators", ENGINE,
     # RE-PINNED 2026-12-12: the line after it says what no reader could take
     # …and 2026-12-14: the evidence of a card's tests is read after it
     # …and what somebody outside has to do is written down beside it
     "    notices = [*_tell_the_operators(ex, answer), *_write_what_is_outside(ex, answer)]\n"
     "    # THE EVIDENCE OF A CARD'S TESTS", "    notices = []\n"
     "    # THE EVIDENCE OF A CARD'S TESTS"),

    ("the person is not told it was reported", ENGINE,
     '    answer.text = "\\n\\n".join(x for x in (str(answer.text or "").strip(), *lines) if x)',
     "    answer.text = str(answer.text or \"\")"),

    ("the Tech Lead's answer never tells the operators", CONVERSATION,
     "    text, told = tell_the_operators(project, text, question=question, thread=thread,\n"
     "                                    language=language)",
     "    told = []"),

    # ── 2. what it holds, where it goes ────────────────────────────────────────────────────────
    ("a credential reaches the notice", NOTICE,
     "    return scrub_credentials(said)[:at_most]", "    return said[:at_most]"),

    ("the person's words are left out", NOTICE,
     "    words = _clean(words, WORDS_CHARS)\n", '    words = ""\n'),

    ("the notice never reaches the inbox", NOTICE,
     "        landed = messages.ask(name, text, token=token, approve=resolved, reject=not_ours,",
     "        landed = False and messages.ask(name, text, token=token, approve=resolved, "
     "reject=not_ours,"),

    ("the card is not told", NOTICE,
     "    if card and not again:\n        _on_the_card(", "    if False:\n        _on_the_card("),

    ("the log line is not written", NOTICE,
     '        log.warning("BEEVERFORGE_OPERATOR_NOTICE project=%s role=%s id=%s card=%s "',
     '        log.debug("BEEVERFORGE_OPERATOR_NOTICE project=%s role=%s id=%s card=%s "'),

    # ── 3. once a day, bounded, answered back ──────────────────────────────────────────────────
    ("the same defect is filed again", NOTICE,
     "            again = today is not None and token in today\n",
     "            again = False\n"),

    ("a card's notice is keyed by its words, not its card", NOTICE,
     '    same = f"card:{card}" if card else f"said:{conversation}|{_fold(seen)}"',
     '    same = f"said:{conversation}|{_fold(seen)}"'),

    ("the day's bound is not kept", NOTICE,
     "            bounded = not again and today is not None and len(today) >= PER_DAY",
     "            bounded = False"),

    ("an operator's answer is not told back", NOTICE,
     "        return door.announce_now(project, id=f\"{token}:{answer}\", "
     "conversation=conversation,",
     "        return False and door.announce_now(project, id=f\"{token}:{answer}\", "
     "conversation=conversation,"),

    ("the inbox's answer door does not tell the person", APP,
     "    _tell_who_raised_the_notice(project, token=token, answer=answer, by=by)\n", ""),

    # ── 4. the prompt ──────────────────────────────────────────────────────────────────────────
    ("the act has no file", ACTS,
     '    "report": (_report,),\n', ""),

    ("the identity sends the person to find who can again", IDENTITY,
     "- When you cannot do something, never send the person to find who can: what only the "
     "operators can fix is the `report` act; else say what you need from them in plain terms.",
     "- When you cannot do something, tell them to ask the platform team, or say what you need "
     "from them in plain terms."),
]
