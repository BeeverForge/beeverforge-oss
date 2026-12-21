"""#510: board read relations and project-level pauses in the card record, proven by breaking them."""

TEST = "tests/test_board_read_carries_a_cards_relations.py"
PAUSES = "tests/test_project_and_quota_pauses_are_in_the_record.py"

APP = "beeverforge/api/app.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
LOCAL = "beeverforge/adapters/tracker/local.py"
DELIVERED = "beeverforge/floor/delivered.py"
CATALOG = "beeverforge/actions/catalog.py"
PROJECT = "beeverforge/lifecycle/project.py"
DOC = "docs/reference/metrics.md"

MUTATIONS = [
    # board read relations
    ("the board read drops the parent", APP,
     '    return {"parent": parent or None,\n', '    return {"parent": None,\n'),
    ("the board read drops the children", APP,
     '            "children": refs(getattr(summary, "children", None)),\n',
     '            "children": [],\n'),
    ("the board read drops a dependency the summary carries", APP,
     '    deps = refs(getattr(summary, "depends_on", None))\n',
     '    deps = []\n'),
    ("a dependency in the body is no longer read", PARSE,
     '    for entry in _depends_on(fm, card_id or "card"):\n',
     '    for entry in []:\n'),
    ("a dependency keeps its decoration", PARSE,
     '        ref = canonical_ref(named) if named else (\n',
     '        ref = named if named else (\n'),
    ("the local board forgets parents", LOCAL,
     '                    parents.setdefault(link["child_ref"], link["parent_ref"])\n',
     '                    pass\n'),
    ("the local board forgets children", LOCAL,
     '                    children.setdefault(link["parent_ref"], []).append(link["child_ref"])\n',
     '                    pass\n'),
    ("a delivered card loses its parent", DELIVERED,
     '                        "parent": canonical_ref(getattr(s, "parent", "") or "") or None,\n',
     '                        "parent": None,\n'),

    # pickup switch in the record
    ("turning pickup off or on records nothing", CATALOG,
     "    if was != bool(enabled):\n", "    if False:\n", PAUSES),
    ("a repeated pickup call records again", CATALOG,
     "    if was != bool(enabled):\n", "    if True:\n", PAUSES),
    ("the person who switched pickup is not recorded", CATALOG,
     '                                by=str(by.id or by))\n',
     '                                by="")\n', PAUSES),

    # vendor quota episode in the record
    ("every low tick records another pause", PROJECT,
     '            if state == "low" and not paused:\n',
     '            if state == "low":\n', PAUSES),
    ("the end of a quota pause is never recorded", PROJECT,
     '            elif state != "low" and paused:\n',
     '            elif False:\n', PAUSES),
    ("the quota event has no by", PROJECT,
     'QUOTA = "quota"\n', 'QUOTA = ""\n', PAUSES),
    ("a failed read-back after a recorded pause fails the tick", PROJECT,
     '            if state == "low" and not paused:\n'
     '                if _remember(sink, name, PAUSED, by=QUOTA, facts={"kind": kind}):\n'
     '                    cache.pop(name, None)\n',
     '            if state == "low" and not paused:\n'
     '                if _remember(sink, name, PAUSED, by=QUOTA, facts={"kind": kind}):\n'
     '                    cache[name] = record.read_events(sink, name)\n', PAUSES),
    ("the record reference forgets the new events", DOC,
     '| `pickup_off` | a project\'s pickup is turned off | the person\'s id who did it, as the panel shows it |\n',
     '', PAUSES),
]
