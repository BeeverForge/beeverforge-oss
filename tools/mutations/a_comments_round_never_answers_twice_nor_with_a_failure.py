"""A person's comment is answered once, and the Tech Lead's failure is never the answer — proven by
breaking it.

THE CLAIMS, each held by `tests/test_a_comments_round_never_answers_twice_nor_with_a_failure.py`:

  1. **An unreadable ledger answers nothing**: the read is strict, and an outage is not "never
     asked".
  2. **A ledger that could not be written is said, and the comment is not answered again**: the
     reply's own mark is on the card.
  3. **The Tech Lead's failure is never posted** and never closes the comment.
  4. **A card is answered by what it is**: an engine that could not be asked leaves the comment to
     be tried again.
  5. **The reply is the platform's own** under any identity.
"""

TEST = "tests/test_a_comments_round_never_answers_twice_nor_with_a_failure.py"

COMMENTS = "beeverforge/techlead/comments.py"
STORE = "beeverforge/memory/store.py"
CONVERSATION = "beeverforge/techlead/conversation.py"
BOARD = "beeverforge/product/board.py"

MUTATIONS = [
    ("the ledger is read as empty when it could not be read", COMMENTS,
     "        if ident in answered_ids(loop_store.read(name, strict=True)):\n",
     "        if ident in answered_ids(loop_store.read(name)):\n"),

    ("a strict read of an unreadable ledger returns empty", STORE,
     "        if strict:\n            raise LedgerUnreadable(",
     "        if False:\n            raise LedgerUnreadable("),

    ("a ledger write that landed fewer rows than it was handed is taken as written", COMMENTS,
     "    if landed < len(rows):\n",
     "    if False:\n"),

    ("the mark on the card is not read before the model is asked", COMMENTS,
     "        if pending is None or ident in _marked(thread, _ANSWERED):\n",
     "        if pending is None:\n"),

    ("the Tech Lead's apology is posted as its answer", COMMENTS,
     "        if getattr(given, \"failed\", \"\"):\n",
     "        if False:\n"),

    ("the agent's failure is not marked as a failure", CONVERSATION,
     "                      failed=\"agent\")\n",
     "                      )\n"),

    ("a comment on a card whose engine could not be asked is answered over its park", COMMENTS,
     "    if kind == card_state.UNREADABLE:\n",
     "    if False:\n"),

    ("a card's answer stands in the chat's line", CONVERSATION,
     "    if in_its_own_room:\n",
     "    if False:\n"),

    ("the Tech Lead's reply under a person's token counts as a person's comment", BOARD,
     "    if is_a_reply(body):\n        return True\n",
     "    if False:\n        return True\n"),
]
