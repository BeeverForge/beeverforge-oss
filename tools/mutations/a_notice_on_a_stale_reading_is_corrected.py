"""A notice raised on a card state that has since changed is never repeated as current: withdrawn
when that state was its whole cause, shown beside the state now when only a side of it went stale,
and never raised on a card that closed since the role read it.
"""

TEST = "tests/test_a_notice_on_a_stale_reading_is_corrected.py"
NOTICE = "beeverforge/ops/notice.py"
BLOCKERS = "beeverforge/product/blockers.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("a notice keeps no state of the cards it names", ENGINE,
     "                             rests_on=_what_it_rests_on(ex, card, said))",
     "                             rests_on=None)"),
    ("the card a notice is about is not read again before it is raised", ENGINE,
     "        past = _moved_past(ex, card, now)\n        if past:\n            log.warning",
     "        past = \"\"\n        if past:\n            log.warning"),
    ("a card a notice only names is a cause that withdraws it", NOTICE,
     "    return bool(own) and any(c.card == own and c.over for c in moved)\n",
     "    return any(c.over for c in moved)\n"),
    ("the state now is not put before what the notice said", BLOCKERS,
     "        seen = _now_of_what_it_names(f, one, words) + (seen or words[\"why\"])\n",
     "        seen = seen or words[\"why\"]\n"),
    ("a change since it was raised is not said", BLOCKERS,
     "    if moved:\n        said.append(words[\"changed\"]",
     "    if False:\n        said.append(words[\"changed\"]"),
    ("an old notice's text is not said to be from when it was raised", BLOCKERS,
     "    elif not one.get(\"rests_on\"):\n", "    elif False:\n"),
    ("a notice whose whole cause moved is never withdrawn", NOTICE,
     "        if not moved or not whole_cause(record, moved):\n", "        if True:\n"),
    ("a notice only partly stale is withdrawn too", NOTICE,
     "        if not moved or not whole_cause(record, moved):\n", "        if not moved:\n"),
    ("whoever was told in another conversation is not told", NOTICE,
     "            _told_there(project, token, where, said)\n", "            pass\n"),
]
