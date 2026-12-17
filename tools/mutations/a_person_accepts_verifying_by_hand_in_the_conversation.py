"""A person allowed to accept that a card is verified by hand says so in the conversation, and it is
recorded on the card — who and when, once.

THE CHECK: the requester's acceptance about a card held for it stages the `manual_verify` question
whoever wrote the card; the yes writes who and when; a card accepted already, or somebody else's
word, stages nothing. The queue asked in the same message is one proposal with it, the acceptance
first, and a queue that is not staged is named, never promised.
"""

TEST = "tests/test_a_person_accepts_verifying_by_hand_in_the_conversation.py"
ENGINE = "beeverforge/product/engine.py"
MODULE = "beeverforge/product/module.py"
QUEUEING = "beeverforge/product/queueing.py"
READINESS = "beeverforge/product/readiness.py"

MUTATIONS = [
    ("the acceptance of a card held for it is never staged", ENGINE,
     "    by_hand = _offer_manual_verify(ex, number, preamble, answer=answer, wanted=wanted)\n"
     "    if by_hand is not None:\n",
     "    by_hand = None\n    if by_hand is not None:\n"),
    ("anybody's word stages the acceptance", MODULE,
     "        if not requester or requester != str(actor or \"\").strip():\n",
     "        if not requester:\n"),
    ("a card accepted already is asked again", MODULE,
     "        if card.manual_verify_accepted_by:\n            return None, manual_verify_already(",
     "        if False:\n            return None, manual_verify_already("),
    ("when it was accepted is not written", READINESS,
     "        f\"\\nmanual_verify_accepted_at: {json.dumps(at)}\" if at else \"\")\n",
     "        \"\")\n"),
    ("the queue asked beside the acceptance is never staged with it", ENGINE,
     "    if wanted and allowed:\n", "    if False:\n"),
    ("the queue is written before the acceptance", ENGINE,
     "\"parts\": [entry, queue],", "\"parts\": [queue, entry],"),
    ("a person who may not authorise the queue has it staged", ENGINE,
     "    if wanted and allowed:\n", "    if wanted:\n"),
    ("a card the reply marked and the person did not ask for is queued", ENGINE,
     "        if act.get(\"select\") or not cards or not all(c in wanted for c in cards):\n",
     "        if act.get(\"select\") or not cards:\n"),
    ("the start check holds the card for the acceptance the same yes writes", QUEUEING,
     "    if not accepted:\n        return tickets\n", "    return tickets\n"),
    ("the reply still promises the queue that was not staged", ENGINE,
     "    kept = board_claims.as_staged(answer.text, wanted, []) if answer.text else \"\"\n",
     "    kept = answer.text or \"\"\n"),
]
