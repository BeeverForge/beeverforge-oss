"""What the product owner says of a card's place and state is what the board read for the turn says.

THE CHECK: the reply's sentences held against the board, the board's own sentence in their place,
nothing held where the board settles nothing or for a card the reply's own act puts in the queue.
THE RULE: the role reads, beside the board, that the conversation is the past.
"""

TEST = "tests/test_what_the_product_owner_says_of_a_card_is_what_the_board_reads.py"
CLAIMS = "beeverforge/product/board_claims.py"

MUTATIONS = [
    ("the reply is never held against the board", "beeverforge/product/known.py",
     "            _a_card_as_the_board_reads_it(module, answer, text, language)) if x is not None]",
     "            ) if x is not None]"),
    ("a card said first is not checked against its place", CLAIMS,
     "                if self.board.position(card) != 1]\n", "                if False]\n"),
    ("a card said at a number is not checked against it", CLAIMS,
     "            if n and self.board.position(card) != n:\n", "            if False:\n"),
    ("a place after a card that left the queue passes", CLAIMS,
     "            if card in queued or card in self.proposed or "
     "_A_WAIT.match(sentence[m.end():]):\n",
     "            if True:\n"),
    ("an offer to put first the card already first passes", CLAIMS,
     "                for card in cards[:1] if self.board.position(card) == 1]\n",
     "                for card in cards[:1] if False]\n"),
    ("\"cannot tell whether it started\" passes over a state the board has", CLAIMS,
     "            said = self._state(card, self.language)\n", "            said = \"\"\n"),
    ("\"nothing awaits approval\" passes over cards that do", CLAIMS,
     "        if (not awaiting or _asks(sentence) or not _APPROVAL.search(sentence)\n",
     "        if (True or _asks(sentence) or not _APPROVAL.search(sentence)\n"),
    ("a card the reply's own act queues is a claim about now", CLAIMS,
     "            if card and card not in self.proposed and "
     "not _negated_before(sentence, m.start()):\n",
     "            if card and not _negated_before(sentence, m.start()):\n"),
    ("a queue that could not be read settles a place", CLAIMS,
     "        if self.board.queue is None or _asks(sentence) or "
     "not _QUEUE_WORDS.search(sentence):\n",
     "        if _asks(sentence) or not _QUEUE_WORDS.search(sentence):\n"),
    ("the role's prompt does not say the conversation is the past", "beeverforge/product/role.py",
     "                 f\"from the product: say the first, never the second.\", PAST_RULE]",
     "                 f\"from the product: say the first, never the second.\"]"),
    ("the board file does not say it", "beeverforge/product/model.py",
     "             \"which is not the same as absent from the product.\", \"\", "
     "_past_rule(), \"\"]",
     "             \"which is not the same as absent from the product.\", \"\"]"),
]

# A QUEUE GIVEN AS A LIST (the re-check of the same evening): "the order does not change: …" with a
# card that had left the queue
MUTATIONS += [
    # re-pinned 2026-12-15: two checks follow it (`_in_column`, `_off_the_board`)
    ("a queue given as a list is never read", CLAIMS,
     "                      self._queue_listed, self._in_column, self._off_the_board):\n",
     "                      self._in_column, self._off_the_board):\n"),
    ("a list holding a card the queue does not is let through", CLAIMS,
     "            if set(run) <= queued and not reordered:\n",
     "            if not reordered:\n"),
    ("a list in another order than the queue's is let through", CLAIMS,
     "            reordered = bool(_ORDER_SAID.search(sentence)) and places != sorted(places)\n",
     "            reordered = False\n"),
    ("a list of the reply's own order is held as a claim about now", CLAIMS,
     "        out |= {_key(r) for r in getattr(answer, \"order\", None) or ()}\n",
     "        out |= set()\n"),
    ("a list of the cards not in the queue is held", CLAIMS,
     "                or _OUT.search(sentence) or _LISTED_OUT.search(sentence)):\n",
     "                ):\n"),
]
