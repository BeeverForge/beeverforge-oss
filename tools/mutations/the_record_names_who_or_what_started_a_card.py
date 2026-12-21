"""The card's record names who, or what, put a card in the queue and started it.

THE CHECK: a move the Tech Lead makes at a person's ask names that person on the record; a comment's
order reaches the Tech Lead in its writer's name; a start is recorded by the start rule once what
the card waited for was delivered, else by who queued it, else by the factory.
"""

TEST = "tests/test_the_record_names_who_or_what_started_a_card.py"
CATALOG = "beeverforge/actions/catalog.py"
COMMENTS = "beeverforge/techlead/comments.py"
STARTED = "beeverforge/lifecycle/started.py"

MUTATIONS = [
    ("the Tech Lead's move names nobody who asked", CATALOG,
     "    return Actor(id=\"techlead\", display=_THROUGH_THE_TECH_LEAD.format(person=person)\n"
     "                 if person else \"the Tech Lead\",",
     "    return Actor(id=\"techlead\", display=\"the Tech Lead\","),
    ("a comment's order reaches the Tech Lead in its own name", COMMENTS,
     "            world = await _live_world(project, Actor(id=by, display=by, via=\"comment\",\n"
     "                                                     roles=frozenset({REQUESTER})),\n",
     "            world = await _live_world(project, Actor(id=\"techlead\", display=\"the Tech "
     "Lead\", via=\"techlead\", admin=True, scopes=None),\n"),
    ("a start is recorded by the factory whatever started it", STARTED,
     "                           by=by or started_by(project, card, tracker=tracker),\n",
     "                           by=by or BY,\n"),
    ("a wait still open is said to have started it", STARTED,
     "        if waited and all(predecessors.read(",
     "        if waited and any(predecessors.read("),
    ("who queued it is not read", STARTED,
     "    return str(found.by) if found is not None and found.by else BY\n",
     "    return BY\n"),
]
