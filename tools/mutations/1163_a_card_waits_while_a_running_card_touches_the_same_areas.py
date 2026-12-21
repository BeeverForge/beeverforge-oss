"""A card waits while a running card touches the same areas (#1163), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1163_a_card_waits_while_a_running_card_touches_the_same_areas.py

With a lane above one the queue started the next card in board order, even when it would change
the files a running card is changing. The claims, each a row:

  1. the decision (`overlap.decide`): every running card is ahead of the queue, a running card
     still in TO-DO is skipped rather than held (review F1), a kept card holds the cards after it,
     a card that depends on a held card is dropped down the chain, `unknown` overlaps everything,
     an unread card is said as unread and names the card that could not be read, and the hold
     names the waiting card's first area that the other card touches;
  2. the setting (`overlap.is_on`): no effect with one lane, unset is on, `false` turns it off;
  3. a card's areas (`areas.of_card`): a person's or the sizer's record wins, else its text against
     the map;
  4. the poller's hold (`_within_the_projects_lane` and `not_beside_an_overlapping_card`): asked
     before the lane's cut, against every running card, an unread running card held on, the hold
     recorded for the board and said as a wait;
  5. the panel's "Scan TO-DO now" asks the same hold, skips the held card and says why (F2);
  6. the board says an overlap in its own sentence, naming the unread card;
  7. the real two-lane queue starts its cards through the poller's own `start_jobs` (F4).
"""

TEST = "tests/test_a_card_waits_while_a_running_card_touches_the_same_areas.py"

OVERLAP = "beeverforge/runtime/overlap.py"
AREAS = "beeverforge/areas.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
SCAN = "beeverforge/actions/catalog.py"
LANES = "beeverforge/runtime/lanes.py"
FLOW = "beeverforge/testing/local_flow.py"

MUTATIONS = [
    # 1. the decision
    ("no running card is ahead of the queue", OVERLAP,
     "    ahead = [str(r) for r in running if r not in (None, \"\")]\n",
     "    ahead: list[str] = []\n"),
    ("REVIEW F1: a running card still in TO-DO is a candidate, held behind an earlier card",
     OVERLAP,
     "        if _bare(ref) in runs:\n            continue\n",
     ""),
    ("a card kept in this scan holds nothing after it", OVERLAP,
     "            ahead.append(ref)\n",
     "            pass\n"),
    ("a card that overlaps is kept anyway", OVERLAP,
     "        if hold is None:\n",
     "        if True:\n"),
    ("a card that depends on a held card goes first", OVERLAP,
     "        if waits_on.get(_bare(ref), set()) & ({_bare(h) for h in held} | dropped):\n",
     "        if False:\n"),
    ("a dropped card lets the card that depends on it go", OVERLAP,
     "            dropped.add(_bare(ref))\n",
     "            pass\n"),
    ("unknown areas overlap nothing", OVERLAP,
     "    if mine.kind == \"unknown\" or theirs.kind == \"unknown\":\n",
     "    if False:\n"),
    ("an unread card is said as unknown", OVERLAP,
     "        return UNREAD, which.cause, which.detail\n",
     "        return UNKNOWN, which.cause, which.detail\n"),
    ("the hold names the last shared area, not the first", OVERLAP,
     "        for area in mine.values:\n            if area in theirs.values:\n",
     "        for area in reversed(mine.values):\n            if area in theirs.values:\n"),
    # re-pinned for #1304: the unread/unread sentence sets `who` before building the Hold
    ("the unread sentence names the wrong card", OVERLAP,
     "                    who = str(ref) if mine.kind == \"unread\" else other\n",
     "                    who = other if mine.kind == \"unread\" else str(ref)\n"),

    # 2. the setting
    ("the hold holds with one lane", OVERLAP,
     "    return int(lane) > 1 and getattr(project, \"hold_overlap\", None) is not False\n",
     "    return getattr(project, \"hold_overlap\", None) is not False\n"),
    ("`hold_overlap: false` does not turn it off", OVERLAP,
     "    return int(lane) > 1 and getattr(project, \"hold_overlap\", None) is not False\n",
     "    return int(lane) > 1\n"),
    ("unset is off", OVERLAP,
     "    return int(lane) > 1 and getattr(project, \"hold_overlap\", None) is not False\n",
     "    return int(lane) > 1 and getattr(project, \"hold_overlap\", None) is True\n"),

    # 3. a card's areas
    ("a person's areas are read from the text instead", AREAS,
     "    if source in SOURCES[:2] or area_map is None:\n",
     "    if area_map is None:\n"),
    ("a card with no record is never read against the map", AREAS,
     "    if source in SOURCES[:2] or area_map is None:\n",
     "    if True:\n"),

    # 4. the poller's hold
    ("the poller's lane does not ask the hold", ACTIVITIES,
     "        admitted, held = await beside(running, lane, admitted)\n",
     "        pass\n"),
    ("the scan hands the lane no hold", ACTIVITIES,
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n"
     "                                              record_waits=record_waits)\n",
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n"),
    ("REVIEW F1: a running card in the queue is not among the running cards", ACTIVITIES,
     "    theirs = [str(r) for r in running if r not in (None, \"\")]\n",
     "    theirs = [str(r) for r in running\n"
     "              if r not in (None, \"\") and str(r) not in admitted]\n"),
    ("a running card that cannot be read is guessed to touch nothing known", ACTIVITIES,
     "            predictions[ref] = None\n",
     "            predictions[ref] = _areas.Prediction(\"unknown\")\n"),
    ("the hold ignores the setting", ACTIVITIES,
     "    if not overlap.is_on(project, lane):\n",
     "    if False:\n"),
    ("the hold is not left for the board", ACTIVITIES,
     "    lanes.record(project_name, waits, held, lane_full=cut_waits)\n",
     "    lanes.record(project_name, waits)\n"),
    ("a held card is not recorded as waiting", ACTIVITIES,
     "    waits = {**{ref: [hold.behind] for ref, hold in held.items()}, **cut_waits}\n",
     "    waits = cut_waits\n"),

    # 5. the panel's scan (F2)
    ("REVIEW F2: the button starts the card the hold held", SCAN,
     "            if issue in overlaps:\n",
     "            if False:\n"),
    ("the button asks the hold against no running card", SCAN,
     "        proj, lane, theirs, candidates, cards, tracker=tracker)\n",
     "        proj, lane, [], candidates, cards, tracker=tracker)\n"),
    ("the button does not say why it held a card", SCAN,
     "    return done(msg + away + unverified + held_said, ",
     "    return done(msg + away + unverified, "),

    # 6. what the board says
    ("the board says an overlap as a lane wait", LANES,
     "        if card in overlaps:  # an overlap",
     "        if False:  # an overlap"),
    # re-pinned for #1323: the card the sentence names is now `who`, which the serial paths'
    # causes name too
    ("the unread sentence names the card ahead, whichever could not be read", LANES,
     "    who = shown(unread or behind)\n",
     "    who = shown(behind)\n"),
    ("the board's record forgets which card could not be read", LANES,
     "                         unread=str(h.get(\"unread\", \"\") or \"\"),\n",
     "                         unread=\"\",\n"),

    # 7. the real queue starts through the poller's start (F4)
    ("REVIEW F4: what the scan returned is taken as started", FLOW,
     "        return await acts.start_jobs(StartJobsInput(project=\"testbed\", "
     "issues=issues[:slots],\n"
     "                                                    sandbox=\"container\"))\n",
     "        return issues[:slots]\n"),
]
