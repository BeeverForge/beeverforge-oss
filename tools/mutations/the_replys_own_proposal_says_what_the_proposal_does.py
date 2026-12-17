"""What the reply over a queue proposal says the proposal does is what the staged proposal does.

THE CHECK: once `queueing.prepare` has staged the moves, every sentence of the reply about a card
its acts name is read against them; one that puts in the queue a card the moves do not take, or
gives it a place they do not give, is left out under the platform's own sentence about the card.
"""

TEST = "tests/test_the_replys_own_proposal_says_what_the_proposal_does.py"
CLAIMS = "beeverforge/product/board_claims.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("the reply over a queue proposal is never read against it", ENGINE,
     "    said = board_claims.as_staged(answer.text, _queue_acts(answer), moves) if answer.text "
     "else \"\"\n",
     "    said = answer.text or \"\"\n"),
    ("the reply beside a wait is not read against the queue it stages", ENGINE,
     "    preamble = _as_staged(answer, moves)\n    told_queue = ",
     "    told_queue = "),
    ("a card the proposal does not take may be said to go in", CLAIMS,
     "                if ((_QUEUE_WORDS.search(sentence) or said) and not "
     "_NEGATED.search(sentence)\n",
     "                if (False and not _NEGATED.search(sentence)\n"),
    ("a place the proposal does not give may be said", CLAIMS,
     "            elif said and not any(_agrees(kind, anchor, self.staged[card])\n",
     "            elif False and not any(_agrees(kind, anchor, self.staged[card])\n"),
    ("a card of a move is not allowed right after the one before it", CLAIMS,
     "                if previous:\n                    ways.add((\"after\", previous))\n",
     "                if False:\n                    ways.add((\"after\", previous))\n"),
    ("a sentence saying a card does not go is left out", CLAIMS,
     "                        and not _OUT.search(sentence)):\n",
     "                        or _OUT.search(sentence)):\n"),
    ("a card named only as where another goes is judged as going in", CLAIMS,
     "                if card in anchors and not said:\n                    continue\n",
     "                if False:\n                    continue\n"),
]
