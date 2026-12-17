"""A comment by a person who may decide what a card waits for writes it, and nothing is guessed.

THE CHECK: an explicit card or "no card" is a decision; a question, a condition, a negation, another
card's waits or the card itself is none; the one rule is asked first; the live act is the product
owner's, as the person; the words that match exactly one open card are settled by the Tech Lead.
"""

TEST = "tests/test_a_comment_that_says_what_a_card_waits_for_writes_it.py"
COMMENTS = "beeverforge/techlead/comments.py"
SAID = "beeverforge/techlead/waits_said.py"
WAITS = "beeverforge/runtime/waits.py"

MUTATIONS = [
    ("a question is a decision", SAID,
     "        if not text or text.rstrip(\" \\t*_\\\"'”»)\").endswith(\"?\") or "
     "_CONDITIONAL.search(text):\n",
     "        if not text or _CONDITIONAL.search(text):\n"),
    ("a condition is a decision", SAID,
     "or _CONDITIONAL.search(text):\n",
     "or False:\n"),
    ("another card's waits are this card's", SAID,
     "        if subject and subject != me:\n            continue\n",
     ""),
    ("a negated card is a decision", SAID,
     "        elif found[\"no\"] or me in {r.lstrip(\"#\") for r in refs}:\n",
     "        elif me in {r.lstrip(\"#\") for r in refs}:\n"),
    ("the card may wait for itself", SAID,
     "        elif found[\"no\"] or me in {r.lstrip(\"#\") for r in refs}:\n",
     "        elif found[\"no\"]:\n"),
    ("two different sentences are one decision", SAID,
     "    if not said or any(s != said[0] for s in said):\n",
     "    if not said:\n"),
    ("the one rule is not asked", COMMENTS,
     "        done = world.act(pending, WAITS, refs)\n        if done.refused:\n",
     "        done = world.set_waits(pending, refs)\n        done = Done(*done)\n"
     "        if done.refused:\n"),
    ("a person who may not is allowed", COMMENTS,
     "            return \"\" if person and may_act(project, person, via=\"card\") else "
     "waits_not_yours(",
     "            return \"\" if True else waits_not_yours("),
    ("what is written is not read back", COMMENTS,
     "        if held is None or {canonical_ref(w) for w in held} != "
     "{canonical_ref(r) for r in refs}:\n",
     "        if False:\n"),
    ("the words are settled on a card a job holds", COMMENTS,
     "    if kind in _LIFTABLE:\n        cards, said = world.settle_the_words(",
     "    if True:\n        cards, said = world.settle_the_words("),
    ("several matching cards are settled as one", WAITS,
     "        if len(matches) != 1 or not matches[0].open:\n",
     "        if not matches:\n"),
    ("a delivered card is the one", WAITS,
     "        if len(matches) != 1 or not matches[0].open:\n",
     "        if len(matches) != 1:\n"),
    ("a person's own words are settled over them", WAITS,
     "    if not unread.entries or unread.theirs or unread.board:\n",
     "    if not unread.entries:\n"),
]
