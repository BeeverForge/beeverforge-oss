"""A conversation the platform opened to ask somebody always answers them — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_needs_action_conversation_always_answers.py`:

  1. **The core's definition has a fourth way**: a message in a conversation the platform opened to
     ask its speaker is addressed to the role whatever it mentions, and the conversation reads an
     arrival by that one rule.
  2. **The door decides it from what the conversation is**: the needs-action registry and who may
     answer in it (the person asked, a product admin), settled or not — nobody else, and no other
     conversation.
  3. **Through the socket**: the panel's message naming nobody in a needs-action conversation starts
     a turn and is answered; in an ordinary room it is overheard and the acknowledgement says so.
  4. **No silence**: a message that can only be kept is acknowledged as overheard even when the
     conversation is slow to say where it stands.
"""

TEST = "tests/test_a_needs_action_conversation_always_answers.py"

ADDRESSING = "beeverforge/product/addressing.py"
DOOR = "beeverforge/product/door.py"
SESSIONS = "beeverforge/product/action_sessions.py"
WORKFLOW = "beeverforge/runtime/temporal/conversation.py"
SOCKET = "beeverforge/api/product_chat.py"

MUTATIONS = [
    # ── 1. the fourth way ──────────────────────────────────────────────────────────────────────
    ("a conversation the platform opened to ask is not a reason", ADDRESSING,
     "    if asked:\n        return ASKED\n",
     ""),

    ("an arrival's asked is not read", ADDRESSING,
     'takes_part=takes_part, asked=bool(getattr(arrival, "asked", False)))',
     "takes_part=takes_part, asked=False)"),

    ("the conversation reads an arrival by the old rule, without asked", WORKFLOW,
     "        why = addressing.why_it_is_addressed(arrival,\n",
     "        why = addressing.why_addressed(direct=arrival.direct, mentioned=arrival.mentions_role,"
     " in_reply_to=arrival.in_reply_to, takes_part=self._joined or arrival.took_part) or "
     "(lambda *_a, **_k: \"\")(arrival,\n"),

    # ── 2. the door decides it ─────────────────────────────────────────────────────────────────
    ("the door never says asked", DOOR,
     "                       kind=kind if event else \"\", asked=asked)",
     "                       kind=kind if event else \"\", asked=False)"),

    ("any shared conversation is read as one the platform opened to ask", SESSIONS,
     "    item = session_of(project, conversation)\n    return item is not None and may_answer(",
     "    item = shared.get(_product(project), conversation)\n    return item is not None and "
     "(lambda *_a, **_k: True)("),

    ("the page that opens a needs-action conversation reads it for anybody", SOCKET,
     "    return may_answer(project, item, str(getattr(actor, \"id\", \"\") or \"\"),\n"
     "                      via=getattr(actor, \"via\", \"\") or \"api\")\n",
     "    return True\n"),

    ("anybody may answer in a needs-action conversation", SESSIONS,
     "    return shared.may_read(item, person, admin=may_act(project, person, via=via or \"api\"),",
     "    return True or shared.may_read(item, person, admin=may_act(project, person, "
     "via=via or \"api\"),"),

    ("a settled needs-action conversation is read by the room's rule", SESSIONS,
     "    item = session_of(project, conversation)\n",
     "    item = session_of(project, conversation)\n"
     "    item = None if item is None or item.about.get(\"settled_at\") else item\n"),

    # ── 4. no silence ──────────────────────────────────────────────────────────────────────────
    ("a message that can only be kept is told nothing certain when the engine is slow", DOOR,
     "    if stands is None and not event and _only_kept(arrival):\n",
     "    if False:\n"),
]
