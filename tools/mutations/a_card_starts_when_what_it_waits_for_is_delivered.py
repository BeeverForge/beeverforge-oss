"""A card starts when what it waits for is DELIVERED, and an authorisation is who, when, and revocable.

THE ANSWER: a card withdrawn, merged with its deploy to come, split or unread taken for delivered.
WHAT IS SAID: a read that goes on failing said to nobody, and the queue's number beside a card that
will not start. THE AUTHORISATION: given to what names no card, taken back by whoever asks or from a
job that runs, and not heard by a pickup already checking the card.
"""

TEST = "tests/test_a_card_starts_when_what_it_waits_for_is_delivered.py"
PREDECESSORS = "beeverforge/runtime/predecessors.py"
AUTHORISED = "beeverforge/runtime/authorised.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a withdrawn card is a delivered one", PREDECESSORS,
     "        return _every_part(split, read) if split and read is not None else Verdict(WITHDRAWN)\n",
     "        return _every_part(split, read) if split and read is not None else Verdict(DELIVERED)\n"),
    ("a card nobody can find is a delivered one", PREDECESSORS,
     "                return Verdict(MISSING), None\n",
     "                return Verdict(DELIVERED), None\n"),
    ("a merge is the delivery while its watched deploy is still to come", PREDECESSORS,
     "    if history is not None and a_stage_is_still_to_come(history):\n", "    if False:\n"),
    ("a merge is never the delivery, even where nothing follows it",
     "beeverforge/lifecycle/reading.py",
     "    if not merged_and_not_delivered(history):\n        return False\n    for row in",
     "    if merged_and_not_delivered(history):\n        return True\n    for row in"),
    ("a closed card whose record cannot be read is called delivered", PREDECESSORS,
     "        return Verdict(UNREAD, why=unread) if closed else Verdict(OPEN)\n",
     "        return Verdict(DELIVERED) if closed else Verdict(OPEN)\n"),
    ("a split card is delivered by its first part", PREDECESSORS,
     "    for part in parts:\n        found = read(part)\n",
     "    for part in parts[:1]:\n        found = read(part)\n"),
    ("a read that goes on failing is said to nobody", ACTIVITIES,
     "            if looks < UNREAD_LOOKS_SAID:\n", "            if True:\n"),
    ("the pickup starts a card whose authorisation the board still shows", AUTHORISED,
     "            if history is not None and taken_back(history) else \"\")\n",
     "            if False else \"\")\n"),
    ("a card put back by hand stays taken back for ever", AUTHORISED,
     "    return not placed.startswith(\"placed\")\n", "    return True\n"),
    ("a card taken back while it was being checked starts", ACTIVITIES,
     "            why = await asyncio.to_thread(authorised.still_queued, project, issue)\n",
     "            why = \"\"\n"),
    ("…and at the scan button", CATALOG,
     "            if why := await asyncio.to_thread(authorised.still_queued, proj, issue, board=board):\n",
     "            if why := \"\":\n"),
    ("the scan button says the cards that only wait are running", CATALOG,
     # re-pinned for #1163: the line now also names the cards held for an overlap of areas
     "    elif turned_away or not_ready or taken_out or waiting_on_a_card or overlaps:\n",
     "    elif turned_away or not_ready or overlaps:\n"),
    ("a requirement is authorised as if it were a card", AUTHORISED,
     "    named = {canonical_ref(c): c for c in asked if is_card_ref(c, keys)}\n"
     "    words = _words(project)\n"
     "    out = [Given(card=c, ok=False, detail=words[\"not_a_card\"].format(given=c))\n"
     "           for c in asked if not is_card_ref(c, keys)]\n",
     "    named = {canonical_ref(c): c for c in asked}\n"
     "    words = _words(project)\n"
     "    out = []\n"),
    ("anybody takes an authorisation back", AUTHORISED,
     "    if not may_act(project, actor, via=via):\n", "    if False:\n"),
    ("a card that started is said to be taken back", AUTHORISED,
     "    if state.live:\n        return no(\"started\")\n", ""),
    ("a job list nobody could read takes the authorisation back", AUTHORISED,
     "    if state.kind == card_state.UNREADABLE:\n        return no(\"unreadable\")\n", ""),
    ("the queue numbers a card whose predecessor was withdrawn",
     "beeverforge/runtime/pickup_order.py",
     "    elsewhere = ({_key(ref) for ref in open_elsewhere} | closed) - set(in_column)\n",
     "    elsewhere = {_key(ref) for ref in open_elsewhere} - set(in_column)\n"),
    ("the queue numbers a card whose predecessor waits for its deploy",
     "beeverforge/techlead/sight.py",
     "    open_elsewhere += closed_and_still_to_come(project, tickets, read.values())\n", ""),
]
