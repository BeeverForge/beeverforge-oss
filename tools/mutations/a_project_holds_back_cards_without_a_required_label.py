"""A project holds back TO-DO cards that carry none of its required labels.

The hold is three claims, and each cut breaks one: the filter itself, its place before the
free-slot cut, and the log line said once while a card stays held. Every cut must go RED.
"""

ACTS = "beeverforge/runtime/temporal/activities.py"
TEST = "tests/test_a_project_holds_back_cards_without_a_required_label.py"

MUTATIONS = [
    ("the filter is dropped: every card is admitted whatever it carries", ACTS,
     "    kept = [ref for ref in admitted if carries_any(labels_of.get(ref, []), required)]",
     "    kept = list(admitted)"),

    # RE-PINNED on the integration tree: between the hold and the free-slot cut the scan now
    # also asks how the card last ended (`not_unchanged_since_it_ended`), so the anchor spans it
    ("the hold runs after the free-slot cut instead of before it", ACTS,
     "    admitted = _without_the_cards_missing_a_required_label(inp.project, admitted, labels_of,\n"
     "                                                           required)\n"
     "    # A CARD ANOTHER DEPLOYMENT CLAIMED IS NOT WAITING (#749): left out here, before the lane and\n"
     "    # the floor count it, so it takes no slot this deployment could give a card nobody works\n"
     "    admitted = await _not_claimed_elsewhere(project, admitted)\n"
     "    # …AND ONE WHOSE AUTHORISATION A PERSON TOOK BACK is in the queue only until the board "
     "moves it\n"
     "    admitted = await _not_taken_back(project, admitted)\n"
     "    # ONE ORDER AT EVERY START DOOR — the pickup, the manual scan, a start by name, the ask to\n"
     "    # queue: HOW THE CARD LAST ENDED IS ASKED FIRST, then what it waits for, then the lane and the\n"
     "    # floor; the first that refuses says its one sentence and nothing after it is asked. Whether\n"
     "    # the card is READY is the door before the lane's (`ready.before_the_lane`: the start check,\n"
     "    # `_what_stops_it`, then the rehearsal): before the card is queued at the ask to queue, and\n"
     "    # at the three doors that start a job before any job of it exists (`ready_to_start`).\n"
     "    #\n"
     "    # A CARD UNCHANGED SINCE ITS LAST RUN ENDED WITHOUT DELIVERING IS NOT STARTED: it is turned\n"
     "    # away to the backlog with one comment, and never takes the lane. BEFORE WHAT IT WAITS FOR: a\n"
     "    # card awaiting refinement that also waits for another was told only that it waits, sat in the\n"
     "    # queue looking ready but for that, and was turned away the day its prerequisite landed\n"
     "    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,\n"
     "                                                  board=board)\n"
     "    admitted = await _not_while_a_prerequisite_is_open(inp.project, open_refs, admitted, read,\n"
     "                                                       tracker=tracker)\n"
     "    # THE ORDER, THEN THE PROJECT'S LANE, THEN THE FLOOR (#473). Each cut keeps the FIRST cards of\n"
     "    # `admitted`, so the lane keeps the cards `pickup_priority` puts first, as the floor's cut does.\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n"
     "    return await _no_more_than_the_floor_has_free(admitted)\n",
     "    # A CARD ANOTHER DEPLOYMENT CLAIMED IS NOT WAITING (#749): left out here, before the lane and\n"
     "    # the floor count it, so it takes no slot this deployment could give a card nobody works\n"
     "    admitted = await _not_claimed_elsewhere(project, admitted)\n"
     "    # …AND ONE WHOSE AUTHORISATION A PERSON TOOK BACK is in the queue only until the board "
     "moves it\n"
     "    admitted = await _not_taken_back(project, admitted)\n"
     "    # ONE ORDER AT EVERY START DOOR — the pickup, the manual scan, a start by name, the ask to\n"
     "    # queue: HOW THE CARD LAST ENDED IS ASKED FIRST, then what it waits for, then the lane and the\n"
     "    # floor; the first that refuses says its one sentence and nothing after it is asked. Whether\n"
     "    # the card is READY is the door before the lane's (`ready.before_the_lane`: the start check,\n"
     "    # `_what_stops_it`, then the rehearsal): before the card is queued at the ask to queue, and\n"
     "    # at the three doors that start a job before any job of it exists (`ready_to_start`).\n"
     "    #\n"
     "    # A CARD UNCHANGED SINCE ITS LAST RUN ENDED WITHOUT DELIVERING IS NOT STARTED: it is turned\n"
     "    # away to the backlog with one comment, and never takes the lane. BEFORE WHAT IT WAITS FOR: a\n"
     "    # card awaiting refinement that also waits for another was told only that it waits, sat in the\n"
     "    # queue looking ready but for that, and was turned away the day its prerequisite landed\n"
     "    admitted = await not_unchanged_since_it_ended(project, admitted, read, tracker=tracker,\n"
     "                                                  board=board)\n"
     "    admitted = await _not_while_a_prerequisite_is_open(inp.project, open_refs, admitted, read,\n"
     "                                                       tracker=tracker)\n"
     "    # THE ORDER, THEN THE PROJECT'S LANE, THEN THE FLOOR (#473). Each cut keeps the FIRST cards of\n"
     "    # `admitted`, so the lane keeps the cards `pickup_priority` puts first, as the floor's cut does.\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted, beside=beside,\n                                              record_waits=record_waits)\n"
     "    admitted = await _no_more_than_the_floor_has_free(admitted)\n"
     "    return _without_the_cards_missing_a_required_label(inp.project, admitted, labels_of,\n"
     "                                                       required)\n"),

    ("the said-once check is dropped: a held card is named on every scan", ACTS,
     "        if ref not in said:\n            activity.logger.info(\"BEEVERFORGE_PICKUP_HELD",
     "        if True:\n            activity.logger.info(\"BEEVERFORGE_PICKUP_HELD"),
]
