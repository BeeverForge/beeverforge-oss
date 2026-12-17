"""A needs-action conversation settles when what it blocked moved on — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_needs_action_settles_when_what_it_blocked_moved_on.py`:

  1. **At the card's door**: a transition that moves the card on — queued, delivered, closed,
     corrected — settles its open needs-action conversations, with the Tech Lead's line saying why,
     and `settled_where` says how; a settled one is not settled again; another card's is untouched.
  2. **A start is observed where the job runs**: the run's activity settles them as started.
  3. **Only what moves it on**: a move back to the backlog or a filing settles nothing.
  4. **Never fails the move**: a registry that cannot be read is said by name.
  5. **The requirement**: accepted or dropped settles its open conversations about no card.
"""

TEST = "tests/test_a_needs_action_settles_when_what_it_blocked_moved_on.py"

SESSIONS = "beeverforge/product/action_sessions.py"
CARD = "beeverforge/lifecycle/card.py"
MODULE = "beeverforge/product/module.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the door never settles what the card blocked", CARD,
     "        _settle_what_it_blocked(project, card, event, by=by, facts=known, language=language)\n",
     ""),

    ("a move that does not move the card on settles it too", SESSIONS,
     '    how = MOVED_ON.get(str(getattr(event, "value", event) or ""), "")\n',
     '    how = MOVED_ON.get(str(getattr(event, "value", event) or ""), "closed")\n'),

    ("a queue does not settle it", SESSIONS,
     'MOVED_ON = {"promoted": "queued", "picked_up": "started",',
     'MOVED_ON = {"picked_up": "started",'),

    ("a correction does not settle it", SESSIONS,
     '            "removed": "closed", "edited": "corrected",',
     '            "removed": "closed",'),

    ("a delivered close is said as a close", SESSIONS,
     '    if how == "closed" and (facts or {}).get("delivered"):\n        return "delivered"',
     '    if False:\n        return "delivered"'),

    ("a start is not observed where the job runs", ACTIVITIES,
     "    _a_job_started(ProjectRegistry().get(inp.project), inp.issue)\n",
     ""),

    ("a settled conversation is settled again", SESSIONS,
     '            if (item.kind != shared.KIND_ACTION or about.get("settled_at")\n'
     '                    or ref not in',
     '            if (item.kind != shared.KIND_ACTION\n'
     '                    or ref not in'),

    ("no line says why", SESSIONS,
     "            _record(project, item.key, \"techlead\",\n"
     "                    _say(f\"action.ack.moved.{how}\", _spoken_in(project, item, language),\n"
     "                         card=_shown(ref)),\n"
     "                    actor=\"techlead\", offset=10)\n",
     ""),

    ("a registry that cannot be read is not said", SESSIONS,
     '        log.warning("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s event=%s (%s) — the card '
     'moved "',
     '        log.debug("BEEVERFORGE_NEEDS_ACTION_NOT_SETTLED card=%s event=%s (%s) — the card '
     'moved "'),

    ("an accepted or dropped requirement settles nothing", SESSIONS,
     '            if _settle(project, item, where=f"requirement-{how}", by=by or "the platform",\n'
     '                       answer=""):\n                done.append(item.key)',
     "            pass"),

    ("the module does not settle a dropped requirement's conversation", MODULE,
     '                action_sessions.settle_requirement(self.project, number, how="dropped",\n',
     '                (lambda *_a, **_k: None)(self.project, number, how="dropped",\n'),

    ("an edit the platform made settles it as a correction", SESSIONS,
     '    if how == "corrected" and ((facts or {}).get("annotated") or not _a_person(by)):\n',
     '    if how == "corrected" and (facts or {}).get("annotated"):\n'),

    ("a drag on the vendor's board settles the gate as queued by somebody who may", SESSIONS,
     '    if how == "queued" and str(by or "").strip().lower() == "observed":\n',
     "    if False:\n"),

    ("an accept whose write failed settles the conversation", MODULE,
     "            if result.ok:\n"
     "                # WHAT THE REQUIREMENT WAS BLOCKED ON IS SETTLED (K4): its open needs-action\n",
     "            if True:\n"
     "                # WHAT THE REQUIREMENT WAS BLOCKED ON IS SETTLED (K4): its open needs-action\n"),

    ("a drop whose write failed settles the conversation", MODULE,
     "            if dropped.ok:\n",
     "            if True:\n"),
]
