"""What moved on before the settle existed is settled, once, by a command — proven by breaking it.

THE CLAIMS, each held by `tests/test_what_moved_on_before_the_settle_existed_is_settled_once.py`:

  1. **A move since it was asked**: a transition the card's record holds after the conversation
     was asked, that moves a card on, settles it with the door's `settled_where` and line, by
     whoever moved the card; a move older than the question, or one that moves nothing, leaves it.
  2. **Where the card is, when the record holds nothing**: closed or delivered settles it as that;
     an open card is left.
  3. **A requirement and no card**: accepted or dropped now settles it, with its line.
  4. **Said, and once**: what is left is listed with why, an unreadable record by name in the log;
     a settled conversation is not read again, and the second run says "nothing to do".
"""

TEST = "tests/test_what_moved_on_before_the_settle_existed_is_settled_once.py"

SESSIONS = "beeverforge/product/action_sessions.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a settled conversation is read and settled again", SESSIONS,
     '        if item.kind != shared.KIND_ACTION or about.get("settled_at"):\n'
     "            continue\n        opened = _at(",
     "        if item.kind != shared.KIND_ACTION:\n            continue\n        opened = _at("),

    ("a move older than the question settles it", SESSIONS,
     "        if opened is None or when is None or when <= opened:\n            continue\n",
     ""),

    ("a move that does not move the card on settles it", SESSIONS,
     "        how = moved_on(row.event, row.facts, by=row.by)\n",
     '        how = moved_on(row.event, row.facts, by=row.by) or "corrected"\n'),

    ("the settle is said as the platform's, not as whoever moved the card", SESSIONS,
     '            return how, row.by or "the platform", ""',
     '            return how, "the platform", ""'),

    ("a card closed with no row in its record is left", SESSIONS,
     "    if not seen.open and seen.state in (State.DELIVERED, State.CLOSED, State.REMOVED):",
     "    if False:"),

    ("an open card is read as closed", SESSIONS,
     "    if not seen.open and seen.state in (State.DELIVERED, State.CLOSED, State.REMOVED):",
     "    if True:"),

    ("a delivered card is settled as closed", SESSIONS,
     '        return ("delivered" if seen.state is State.DELIVERED else "closed"), "the platform", ""',
     '        return "closed", "the platform", ""'),

    ("no line says why the card's conversation settled", SESSIONS,
     "            _record(project, item.key, \"techlead\",\n"
     "                    _say(f\"action.ack.moved.{how}\", _spoken_in(project, item, language),\n"
     "                         card=_shown(card)), actor=\"techlead\", offset=10)\n",
     ""),

    ("an accepted requirement settles nothing", SESSIONS,
     '    if status == ACCEPTED:\n        return "accepted", ""',
     '    if False:\n        return "accepted", ""'),

    ("a dropped requirement settles nothing", SESSIONS,
     '    if status == DROPPED:\n        return "dropped", ""',
     '    if False:\n        return "dropped", ""'),

    ("no line says why the requirement's conversation settled", SESSIONS,
     "        _record(project, item.key, \"techlead\",\n"
     "                _say(f\"action.ack.requirement.{how}\", _spoke"
     "n_in(project, item, language),\n"
     "                     requirement=f\"REQ-{int(requirement):04d"
     "}\"), actor=\"techlead\", offset=10)\n",
     ""),

    ("a record that cannot be read is not said", SESSIONS,
     '                    log.warning("BEEVERFORGE_NEEDS_ACTION_UNREAD card=%s thread=%s (%s) — left "',
     '                    log.debug("BEEVERFORGE_NEEDS_ACTION_UNREAD card=%s thread=%s (%s) — left "'),

    ("the command does not list what it left", CATALOG,
     "    lines += [f\"{_named(e)}: left open — {e['why']}\" for e in left]\n",
     ""),

    ("the second run does not say nothing to do", CATALOG,
     '            else "Nothing to do: no open needs-action conversation is about something that '
     'moved "',
     '            else "Done: no open needs-action conversation is about something that moved "'),

    ("a project nobody registered is swept as none", CATALOG,
     "        if project not in {p.name for p in registry.list()}:\n"
     "            return refused(NOT_FOUND, f\"no project named {project!r} is registered.\")\n"
     "        projects = [p for p in projects if p.name == project]\n",
     "        projects = [p for p in projects if p.name == project]\n"),
]
