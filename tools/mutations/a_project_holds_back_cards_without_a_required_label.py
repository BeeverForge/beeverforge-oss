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

    ("the hold runs after the free-slot cut instead of before it", ACTS,
     "    admitted = _without_the_cards_missing_a_required_label(inp.project, admitted, "
     "labels_of,\n"
     "                                                           required)\n"
     "    # A CARD ANOTHER DEPLOYMENT CLAIMED IS NOT WAITING (#749): left out here, before the "
     "lane and\n"
     "    # the floor count it, so it takes no slot this deployment could give a card nobody "
     "works\n"
     "    admitted = await _not_claimed_elsewhere(project, admitted)\n"
     "    admitted = await _not_while_a_prerequisite_is_open("
     "inp.project, open_refs, admitted, read,\n"
     "                                                       tracker=tracker)\n"
     "    # THE ORDER, THEN THE PROJECT'S LANE, THEN THE FLOOR (#473). Each cut keeps the FIRST "
     "cards of\n"
     "    # `admitted`, so the lane keeps the cards `pickup_priority` puts first, as the floor's "
     "cut does.\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n"
     "    return await _no_more_than_the_floor_has_free(admitted)\n",
     "    admitted = await _not_claimed_elsewhere(project, admitted)\n"
     "    admitted = await _not_while_a_prerequisite_is_open("
     "inp.project, open_refs, admitted, read,\n"
     "                                                       tracker=tracker)\n"
     "    if priority:\n"
     "        admitted = _in_pickup_order(open_refs, admitted, labels_of, read, priority)\n"
     "    admitted = await _within_the_projects_lane(inp.project, admitted)\n"
     "    admitted = await _no_more_than_the_floor_has_free(admitted)\n"
     "    return _without_the_cards_missing_a_required_label(inp.project, admitted, labels_of,\n"
     "                                                       required)\n"),

    ("the said-once check is dropped: a held card is named on every scan", ACTS,
     "        if ref not in said:\n            activity.logger.info(\n"
     "                \"BEEVERFORGE_PICKUP_HELD",
     "        if True:\n            activity.logger.info(\n"
     "                \"BEEVERFORGE_PICKUP_HELD"),
]
