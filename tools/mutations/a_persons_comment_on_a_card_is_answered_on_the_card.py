"""A person's comment on a card is answered on the card — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_persons_comment_on_a_card_is_answered_on_the_card.py`:

  1. **One reply per person's comment**, never to the platform's own or to the Tech Lead's own
     reply, idempotent by the comment's id across rounds.
  2. **The reply says what changed**: a comment that lifts a hold has the card asked for the queue;
     any other is the Tech Lead's own answer; a park's comment stays the park's.
  3. **The card read shows it** as the Tech Lead's, and promises one only where one will come.

When each is answered, and how many in a minute: `a_persons_comment_starts_its_own_answer.py`.
"""

TEST = "tests/test_a_persons_comment_on_a_card_is_answered_on_the_card.py"

COMMENTS = "beeverforge/techlead/comments.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    # ── 1. one reply per person's comment ──────────────────────────────────────────────────────
    ("the platform's own comments are answered", COMMENTS,
     "        if not body.strip() or is_a_reply(body) or by_the_platform(author, body):\n",
     "        if not body.strip() or is_a_reply(body):\n"),

    ("the Tech Lead answers its own replies", COMMENTS,
     "        if not body.strip() or is_a_reply(body) or by_the_platform(author, body):\n",
     "        if not body.strip():\n"),

    ("a comment already answered is answered again", COMMENTS,
     "        if ident in answered:\n            continue\n",
     ""),

    ("the reply is not remembered", COMMENTS,
     "    _remember(str(getattr(project, \"name\", \"\") or \"\"),\n",
     "    len((str(getattr(project, \"name\", \"\") or \"\"),\n",
     "tests/test_a_persons_comment_on_a_card_is_answered_on_the_card.py"),

    # ── 2. the reply says what changed ─────────────────────────────────────────────────────────
    ("a comment that lifts a hold does not ask for the queue", COMMENTS,
     "    held = kind in _LIFTABLE and world.lifted(pending.card, pending)\n",
     "    held = False\n"),

    # re-pinned 2026-12-15: the queue is asked through the one rule's door (`World.act`)
    ("a question lifts the hold, as every comment did", COMMENTS,
     "        if orders.go_on:\n            # AN ORDER TO QUEUE IT, UNDER ITS WRITER'S PERMISSION",
     "        if True:\n            # AN ORDER TO QUEUE IT, UNDER ITS WRITER'S PERMISSION"),

    ("a comment nobody could tell apart lifts the hold", COMMENTS,
     "        if orders is None:\n            return Reply(\" \".join((_say(\"read\", language, card=shown)",
     "        if orders is None:\n            orders = Orders(go_on=True)\n        if False:\n"
     "            return Reply(\" \".join((_say(\"read\", language, card=shown)"),

    # re-pinned 2026-12-15: a comment that does not lift the hold says who may in its place
    ("the answer does not say the card stays held", COMMENTS,
     "        stays = (world.may(pending, LIFT) or _say(\"still_held\", language)) if held "
     "else \"\"\n",
     "        stays = \"\"\n"),

    ("the comment is judged without why the run ended", COMMENTS,
     "why_it_ended(pending.card) or \"it is not recorded\")", "\"it is not recorded\")"),

    ("a comment on a parked card is answered over the park", COMMENTS,
     "    if kind == card_state.PARKED:\n",
     "    if False:\n"),

    ("the reply is in the project's language, not the comment's", COMMENTS,
     "    found = spoken.speaking(body, project=declared, portuguese=installation_portuguese(project))\n",
     "    found = declared\n"),

    ("a hold the comment lifted before the ending counts", COMMENTS,
     "        return newest is not None and when is not None and when > newest\n",
     "        return newest is not None\n"),

    # ── 3. the card read shows it ─────────────────────────────────────────────────────────────
    ("the card read leaves the Tech Lead's reply out", CATALOG,
     "        if is_a_reply(body):\n            out.append(",
     "        if False:\n            out.append("),

    ("the card read never says its comments are answered", CATALOG,
     "                          \"comments_answered\": answered_here(proj),\n",
     ""),

    ("a project whose rounds are off is promised an answer", COMMENTS,
     "    return str(getattr(project, \"rounds\", \"on\") or \"on\") == \"on\"\n",
     "    return True\n"),
]
