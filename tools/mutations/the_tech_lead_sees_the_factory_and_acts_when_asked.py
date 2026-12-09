"""The Tech Lead sees the factory, speaks first and acts when asked (S5(b), S5(c); PBI 76578, 76580).

One sentence per cut naming the PROPERTY it breaks. Every row must come out red.
"""

TEST = "tests/test_the_techlead_acts_when_asked.py"
SEES = "tests/test_the_techlead_sees_the_factory_and_speaks_first.py"

FI = "beeverforge/actions/floor_intents.py"
CAT = "beeverforge/actions/catalog.py"
WATCH = "beeverforge/techlead/watch.py"
SIGHT = "beeverforge/techlead/sight.py"

MUTATIONS = [
    # -- acting: the matcher
    ("a negated or ambiguous sentence maps to a verb again (issue #966)", FI,
     "    if doubt_of(body):\n        return None\n    for name, pattern in _PATTERNS:",
     "    for name, pattern in _PATTERNS:"),
    ("a refusal word is no longer a doubt", FI,
     '    if _REFUSES.search(body):\n        return "negated"\n',
     "    if False:\n        return \"negated\"\n"),
    ("two different verbs are no longer ambiguous", FI,
     '    return "ambiguous" if len(verbs) >= 2 else None',
     "    return None"),
    ("a question is read as a doubt and never reaches the Tech Lead", FI,
     '    if not body or "?" in body or len(body) > _DOUBT_CHARS or not _A_REF.search(body):',
     "    if not body or len(body) > _DOUBT_CHARS or not _A_REF.search(body):"),
    ("a production approval is no longer recognised as one", FI,
     '    return bool(_PRODUCTION.search(body)) and "?" not in body and not _REFUSES.search(body)',
     "    return False"),
    # -- acting: the routing
    ("a merge is performed without the one confirmation", CAT,
     "    if confirm_first and intent in _CONFIRMED_ONCE:\n"
     "        return _confirm_once(project, intent, str(issue))\n",
     ""),
    ("a stop is performed without the one confirmation", CAT,
     '        if confirm_first and intent == "stop":\n            return _confirm_once(project, intent, ref)\n',
     ""),
    ("a refusal no longer names who may", CAT,
     '        if outcome.code == DENIED:\n            said += f" {_who_may(project)}"',
     "        pass"),
    ("the result is not said as what was done", CAT,
     '        said = f"I did {intent} {subject}: {outcome.message}"',
     "        said = outcome.message"),
    ("a requeue moves the card to the wrong column", CAT,
     '("card_move", {"column": "todo"})',
     '("card_move", {"column": "backlog"})'),
    ("a typed reorder is performed without its yes", CAT,
     "                                          numbers=numbers, yes=True)",
     "                                          numbers=numbers)"),
    ("the instruction runs with another credential than the asker's", CAT,
     '        outcome = await _acts.perform(row, by=by, project=project, issue=ref, **extra)',
     '        outcome = await _acts.perform(row, by=_acts.SYSTEM, project=project, issue=ref,\n'
     '                                      **extra)'),
    ("a caller that forgets the flag merges, discards or stops unconfirmed", CAT,
     "                                  confirm_first: bool = True) -> Outcome | None:",
     "                                  confirm_first: bool = False) -> Outcome | None:"),
    ("the project's gates are not handed to the start check", SIGHT,
     "gates=gates, builder_reach=None)", "gates=None, builder_reach=None)", SEES),
    # -- speaking first
    ("a stop holding two cards is announced as news", WATCH,
     "HELD_QUEUE_CARDS = 3\n", "HELD_QUEUE_CARDS = 1\n", SEES),
    ("a held queue is said again in every round", WATCH,
     "HELD_QUEUE: 5.0,\n", "HELD_QUEUE: 0.0,\n", SEES),
    ("a card that will stop is said again in every round", WATCH,
     "WILL_STOP: 1e9}", "WILL_STOP: 0.0}", SEES),
    ("a card that passes the start check is announced as one that will stop", SIGHT,
     "            out[ref] = (NotReady(ref=ref, title=str(getattr(card, \"title\", \"\") or \"\"),\n"
     "                                 reason=module.start_reason(blocking, language),\n"
     "                                 kinds=tuple(p.kind for p in blocking),\n"
     "                                 about=tuple(tuple(p.refs) for p in blocking))\n"
     "                        if blocking else None)\n",
     "            out[ref] = (NotReady(ref=ref, title=str(getattr(card, \"title\", \"\") or \"\"),\n"
     "                                 reason=module.start_reason(blocking, language),\n"
     "                                 kinds=tuple(p.kind for p in blocking),\n"
     "                                 about=tuple(tuple(p.refs) for p in blocking))\n"
     "                        if True else None)\n", SEES),
    # -- seeing
    ("an unreadable queue reads as an empty one", SIGHT,
     '    if cards is None:\n        return ("# The TO-DO queue\\n\\nThe queue could not be read"',
     '    if cards is None:\n        cards = []\n    if False:\n'
     '        return ("# The TO-DO queue\\n\\nThe queue could not be read"', SEES),
    ("the product's record is not mounted in the pack", "beeverforge/techlead/pack.py",
     "        if record is not None and Path(record).is_dir():",
     "        if False:", SEES),
    ("the queue, the edges and the holds are not written in the pack", "beeverforge/techlead/pack.py",
     ",\n                           *sorted((extras or {}).items())):", "):", SEES),
    ("the guidance stops sending the Tech Lead to the record", "beeverforge/techlead/conversation.py",
     "under `record/` (requirements,", "under `elsewhere/` (requirements,", SEES),
    ("the role forbids again what the catalogue performs", "beeverforge/org_defaults/roles/techlead.md",
     "- Never say you did something you did not.", "- Never claim to have taken an action.", SEES),
]
