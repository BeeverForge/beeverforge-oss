"""A pull request a person holds is said while cards wait behind it on the lane — proven by breaking
it.

THE CLAIMS, each held by `tests/test_a_held_lane_is_said_while_cards_wait_behind_it.py`:

  1. **The knob**: `BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS`, default 4, bounded 1 to 72.
  2. **When**: past the knob, with cards behind it on the lane's record; again every 24 hours; at
     most 7 times, the seventh saying it is the last; never for a gate with no card behind it.
  3. **What**: the requester hears how many wait, the first three, and to accept the change or say
     what to change; the operators read it on the card, and the log names it.
"""

TEST = "tests/test_a_held_lane_is_said_while_cards_wait_behind_it.py"

LANES = "beeverforge/runtime/lanes.py"
EVENTS = "beeverforge/product/events.py"
VOICE = "beeverforge/product/voice.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("the knob's default is the 48 hours again", LANES,
     "HELD_TELL_DEFAULT = 4.0\n", "HELD_TELL_DEFAULT = 48.0\n"),

    ("the knob is not bounded", LANES,
     "    return min(max(hours, low), high)\n", "    return hours\n"),

    ("the cards behind a card are not read", LANES,
     '            if mine and mine in {str(a).strip().lstrip("#") for a in ahead}]\n',
     "            if False]\n"),

    ("a gate with no card behind it is said", EVENTS,
     "                if not waiting:\n                    continue\n", ""),

    ("it is said before the set time", EVENTS,
     "                if (now - first < first_after if times == 0\n",
     "                if (False if times == 0\n"),

    ("it is said on every round", EVENTS,
     "                        else now - last_at < LANE_HELD_AGAIN_HOURS * 3600):\n",
     "                        else False):\n"),

    ("it is said without end", EVENTS,
     "                if times >= LANE_HELD_TIMES:\n                    continue\n", ""),

    ("the last telling does not say it is the last", EVENTS,
     '"last": times + 1 == LANE_HELD_TIMES,', '"last": False,'),

    ("how often it was said is not kept", EVENTS,
     '    data["lane_held"] = dict(sorted(held.items(), key=lambda kv: float(kv[1].get("at") or 0))\n'
     "                             [-_KEEP:])\n",
     '    data["lane_held"] = {}\n'),

    ("every card behind is named, not the first three", VOICE,
     "    first = \", \".join(ref_label(str(b)) for b in behind[:3]) + (\n",
     "    first = \", \".join(ref_label(str(b)) for b in behind) + (\n"),

    ("the requester is not told what to do", VOICE,
     '                       "projeto esperam por ele: {first}. Aceite a mudança, ou diga o que mudar "\n',
     '                       "projeto esperam por ele: {first}. "\n'),

    ("the operators are not told on the card", ACTIVITIES,
     "            _the_lane_is_held(project, held)\n", "            pass\n"),

    ("the held lane is not named in the log", ACTIVITIES,
     '    activity.logger.warning("BEEVERFORGE_LANE_HELD %s #%s — %s has waited %d h for a person\'s "\n',
     '    activity.logger.debug("BEEVERFORGE_LANE_HELD %s #%s — %s has waited %d h for a person\'s "\n'),
]
