"""What a reply says of a card the turn's board does not hold is held against the tracker.

THE CHECK: `_Reader._off_the_board` asks the tracker (`_closed_reader`) of a card the board does
not hold, said open; `_in_column` holds a card on the board said to be in another column.
"""

TEST = "tests/test_a_claim_about_a_card_off_the_board_is_held_against_the_tracker.py"
CLAIMS = "beeverforge/product/board_claims.py"

MUTATIONS = [
    ("a card the board does not hold is never asked of the tracker", CLAIMS,
     "                      self._queue_listed, self._in_column, self._off_the_board):\n",
     "                      self._queue_listed, self._in_column):\n"),
    ("a closed card is taken for an open one", CLAIMS,
     "        if str(getattr(ticket, \"state\", \"\") or \"open\").lower() != \"closed\":\n"
     "            return \"\"\n        reason",
     "        if True:\n            return \"\"\n        reason"),
    ("a card closed as not delivered is said delivered", CLAIMS,
     "        seen[card] = (\"withdrawn\" if reason in NOT_DELIVERED\n",
     "        seen[card] = (\"delivered\" if reason in NOT_DELIVERED\n"),
    ("a card on the board is asked of the tracker", CLAIMS,
     "                if (not card or card in self.proposed or self._held(card)\n",
     "                if (not card or card in self.proposed\n"),
    ("a card on the board said in another column holds nothing", CLAIMS,
     "                    or not stage or stage in said or _negated_before(sentence, "
     "m.start())):\n",
     "                    or True):\n"),
    ("asked where a closed card is, nothing is said", CLAIMS,
     "                lines += [x for x in (self._closed_said(card, language),) if x]\n",
     "                lines += []\n"),
]
