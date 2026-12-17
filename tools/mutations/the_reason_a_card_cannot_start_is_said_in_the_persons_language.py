"""Why a card cannot start is said from its kind, in the person's language.

THE CHECK: a record's free words are quoted only in their own language (`startable._theirs`), the
reason travels with the queue as what it was said from (`Turned`, `Place.turned_why`), and every
reader says it again in its reader's language (`said_again`).
"""

TEST = "tests/test_the_reason_a_card_cannot_start_is_said_in_the_persons_language.py"
STARTABLE = "beeverforge/runtime/startable.py"
PLACES = "beeverforge/runtime/pickup_order.py"
CLAIMS = "beeverforge/product/board_claims.py"
QUEUEING = "beeverforge/product/queueing.py"
MODEL = "beeverforge/product/model.py"
ASKS = "beeverforge/product/techlead_asks.py"

MUTATIONS = [
    ("a record's words are quoted in any language", STARTABLE,
     "    return _in_their_language(text, language)\n",
     "    return True\n"),
    ("awaiting refinement is said with the record's words whatever the language", STARTABLE,
     "    if not words.strip() or not _theirs(words, language):\n",
     "    if not words.strip():\n"),
    ("a question the check asked is quoted in any language", STARTABLE,
     "        if _theirs(question, language):\n            return QUESTION",
     "        if True:\n            return QUESTION"),
    ("the queue forgets what the reason was said from", PLACES,
     "                             turned_why=tuple(getattr(given, \"whys\", ()) or ()),\n",
     "                             turned_why=(),\n"),
    ("the product owner's reading of the queue forgets it", MODEL,
     "                    \"turned_why\": [w.data() for w in getattr(place, \"turned_why\", ()) "
     "or ()]})\n",
     "                    \"turned_why\": []})\n"),
    ("the board's facts say the operators' sentence", CLAIMS,
     "        if getattr(held, \"whys\", None):\n",
     "        if False:\n"),
    # re-pinned 2026-12-15: the queue's lines are one helper (`_held_line`)
    ("the queue read back says the operators' sentence", QUEUEING,
     "    turned = startable.said_again(place, language)\n    end = ",
     "    turned = str(getattr(place, \"turned_away\", \"\") or \"\")\n    end = "),
    ("the Tech Lead's question quotes the check in any language", ASKS,
     "    if language is not None and not _in_their_language(reason, language):\n",
     "    if False:\n"),
]
