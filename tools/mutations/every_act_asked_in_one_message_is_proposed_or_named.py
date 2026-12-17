"""Every act a person asks for in one message is proposed, or named with why it is not.

THE COMPARISON: the cards the person's message asks to queue, read by the platform, against what
the reply staged; the reply written again once, a card still left out named. THE NAMING: an act one
proposal cannot hold is named, with why, and the role's own "one at a time" is never said.
"""

TEST = "tests/test_every_act_asked_in_one_message_is_proposed_or_named.py"
ENGINE = "beeverforge/product/engine.py"
QUEUEING = "beeverforge/product/queueing.py"

MUTATIONS = [
    ("a queue the reply left out is not asked for again", ENGINE,
     '    if missing and getattr(answer, "gesture", "") in ("waits", "queue"):\n',
     '    if False:\n'),
    ("the person's message is not read for the cards it asks to queue", ENGINE,
     "    asked = queueing.asked_to_queue(ex.text)\n", "    asked = []\n"),
    ("a card still left out is not named", ENGINE,
     "        answer.asked_not_staged = list(missing)\n", "        pass\n"),
    ("the role's own one-at-a-time is said", ENGINE,
     "        answer.text = _without_one_at_a_time(answer.text)\n", "        pass\n"),
    ("beside what cards wait for, what is left out is not named", ENGINE,
     "    told_waits = _later(ex, answer) + told_waits\n", ""),
    ("a queue beside another kind of act is not kept to be named", "beeverforge/product/role.py",
     "                         queue_left=named if act and not beside else [],\n",
     "                         queue_left=[],\n"),
    ("a question that asks is read as a request", QUEUEING,
     "        if sentence.rstrip(\" \\t*_\\\"'”»)\").endswith(\"?\") and not "
     "_ASKS_FOR.search(sentence):\n",
     "        if False:\n"),
    ("a negation is read as a request", QUEUEING,
     "            if _NOT.search(sentence[:m.start()]):\n", "            if False:\n"),
    ("a card named as the place of another is asked for itself", QUEUEING,
     "                if _ANCHORED.search(span[:card.start(which)][-24:]):\n",
     "                if False:\n"),
    ("an order of the backlog is read as cards to queue", QUEUEING,
     "            if group == \"rest\" and not _THE_QUEUE.search(sentence):\n",
     "            if False:\n"),
    ("the queue is a verb before any word", QUEUEING,
     "queue(?=\\s+(?:up\\s+)?(?:#|[A-Za-z]\\w*-\\d|[\\w.-]+/))|", "queue|"),
]
