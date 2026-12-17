"""A merged card its deploy left undelivered is found by a later green run whatever was written
after its park — proven by breaking it.

THE CLAIMS, each held by `tests/test_a_held_card_stays_held_whatever_is_written_after_its_park.py`:

  1. **What follows the park does not unhold the card**: a second park, a question.
  2. **The round reads every card a needs-action column holds** that the record's own rule does
     not hold, by its real state.
  3. **`recheck` says why the earlier look did not deliver.**
  4. **One failed last-stage deploy tells the operators once**, with stage, link and log.
"""

TEST = "tests/test_a_held_card_stays_held_whatever_is_written_after_its_park.py"

READING = "beeverforge/lifecycle/reading.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTS = "beeverforge/runtime/temporal/activities.py"

MUTATIONS = [
    ("a park or a question after the park unholds the card", READING,
     "_AFTER_THE_PARK = frozenset({\"parked\", \"question_asked\", \"question_answered\"})\n",
     "_AFTER_THE_PARK = frozenset()\n"),

    ("only a named card or one the record never held is read by its state", CATALOG,
     "    looked = [c for c in dict.fromkeys([*named, *waiting]) if c not in held]\n",
     "    looked = [c for c in dict.fromkeys([*named, *waiting]) if c not in held and c in named]\n"),

    ("recheck does not say why the earlier look did not deliver", CATALOG,
     "                + (\"\" if bad_pair else \" No later green run was found to contain it\"\n",
     "                + (\"\" if True else \" No later green run was found to contain it\"\n"),

    ("the watch's notice carries no stage, link or log", ACTS,
     "    if inp.delivers and inp.status in (\"failure\", \"timeout\"):\n",
     "    if False:\n"),
]
