"""What the factory itself writes on a card never moves the cut of "what people said since" —
proven by breaking it.

THE CLAIMS, each held by
`tests/test_what_the_factory_writes_on_a_card_never_hides_what_a_person_said.py`:

  1. **The platform's own hand moves no cut**: after the start check's writes — each criterion's
     kind, what the card delivers, what it waits for — what a person said still reaches the run.
  2. **A person's edit still does**, and a role's edit on a person's confirmed word.
  3. **Who wrote decides, in one place** (`voice.who_wrote`): the platform's own names,
     the actor of the paths with no subject, nobody at all — and never the two names that stand
     for a person.
  4. **Every place that writes a card's text is walked**: one that writes under a name that is not
     the platform's own fails.
  6. **One rule for who wrote** (`voice.who_wrote`): the cut and what settles a needs-action
     question read the same function, for every way a record names a writer.
  5. **After a run, the next one is handed what was said since it**: the cut is the newest trace
     any run left — a row a job wrote, an ending whoever recorded it — never an ending from
     before a later run.
"""

TEST = "tests/test_what_the_factory_writes_on_a_card_never_hides_what_a_person_said.py"

ENDINGS = "beeverforge/runtime/endings.py"
VOICE = "beeverforge/product/voice.py"
KINDS = "beeverforge/product/criterion_kinds.py"

WRITES = TEST + ("::test_after_the_start_checks_own_writes_what_a_person_said_still_reaches_the_"
                 "run")
NAMES = TEST + ("::test_an_edit_under_any_name_of_the_platform_moves_no_cut_and_a_persons_stand_"
                "in_does")
ONE_RULE = TEST + "::test_who_wrote_is_one_rule_for_the_cut_and_for_what_settles_a_question"

MUTATIONS = [
    ("what the platform writes on a card cuts what people said on it", ENDINGS,
     "            and not platforms_own_hand(str(getattr(row, \"by\", \"\") or \"\")))",
     "            )", WRITES),

    ("a person's own edit of the card no longer moves the cut", ENDINGS,
     "    row = next((r for r in reversed(rows) if _a_person_wrote_its_text(r)), None)\n",
     "    row = None\n",
     TEST + "::test_a_persons_edit_after_the_comment_still_moves_the_cut"),

    ("a role's edit on a person's word is the platform's, and moves nothing", ENDINGS,
     "            and not platforms_own_hand(str(getattr(row, \"by\", \"\") or \"\")))",
     "            and False)",
     TEST + "::test_a_roles_edit_on_a_persons_confirmed_word_moves_it_as_that_persons"),

    ("the platform's own names are a person's", VOICE,
     "    if low in _ITS_OTHER_NAMES or low in {k.lower() for k in _PLATFORM_ACTORS}:\n"
     "        return PLATFORM\n",
     "", NAMES),

    ("someone on the board itself is read as the platform", VOICE,
     "    if low in STANDS_FOR_A_PERSON:\n        return SOMEBODY\n",
     "", NAMES),

    ("the actor of the paths with no subject is a person", VOICE,
     "    if not name or via == SYSTEM.via or low in (SYSTEM.id.lower(), SYSTEM.display.lower()):\n"
     "        return PLATFORM\n",
     "", NAMES),

    # ── 6. one rule for who wrote ─────────────────────────────────────────────────────────────
    ("a bot's login is a person's, for the cut and for what settles a question", VOICE,
     "    return PLATFORM if by_the_platform(name, \"\") else PERSON",
     "    return PERSON", ONE_RULE),

    ("the Tech Lead's actor id is a person's", VOICE,
     "    if low in _ITS_OTHER_NAMES or low in {k.lower() for k in _PLATFORM_ACTORS}:",
     "    if low in {k.lower() for k in _PLATFORM_ACTORS}:", ONE_RULE),

    ("a person nobody named settles a needs-action question", "beeverforge/product/"
     "action_sessions.py",
     "    return voice.who_wrote(by) == voice.PERSON",
     "    return voice.who_wrote(by) != voice.PLATFORM", ONE_RULE),

    ("the platform's own edit settles a needs-action question", "beeverforge/product/"
     "action_sessions.py",
     "    return voice.who_wrote(by) == voice.PERSON",
     "    return voice.who_wrote(by) != voice.SOMEBODY", ONE_RULE),

    ("a name is read by its case", VOICE,
     "    low = name.lower()\n",
     "    low = name\n", ONE_RULE),

    ("the start check writes a card's kinds under a person's name", KINDS,
     "CardEvent.EDITED, by=BY,",
     "CardEvent.EDITED, by=\"a person\",",
     TEST + "::test_every_place_that_writes_a_cards_text_is_walked_and_none_of_the_platforms_"
            "moves_the_cut"),

    # ── 5. after a run, the next one is handed what was said since it ──────────────────────────
    ("an ending from before a delivered run is read from again", ENDINGS,
     "                    lifts_after=_the_cut(history, endings)).since\n"
     "    return None\n",
     "                    lifts_after=_the_cut(history, endings)).since\n"
     "    for row in reversed(getattr(history, \"rows\", ()) or ()):\n"
     "        found = (row.facts or {}).get(ENDED)\n"
     "        if isinstance(found, dict) and found.get(\"outcome\") in OUTCOMES:\n"
     "            return str(found.get(\"at\") or row.ts or \"\")\n"
     "    return None\n",
     TEST + "::test_a_run_after_a_delivered_run_is_handed_what_was_said_since_it_never_before"),

    ("what a job wrote on the card is no trace of a run", ENDINGS,
     "    if str(getattr(row, \"event\", \"\")) in _A_RUN_WROTE:\n"
     "        return str(getattr(row, \"ts\", \"\") or \"\")\n    return \"\"\n",
     "    return \"\"\n",
     TEST + "::test_a_run_after_a_delivered_run_is_handed_what_was_said_since_it_never_before"),

    ("an ending a person recorded is no trace of a run", ENDINGS,
     "    if isinstance(ended, dict) and ended.get(\"outcome\") in OUTCOMES:\n"
     "        return str(ended.get(\"at\") or getattr(row, \"ts\", \"\") or \"\")\n",
     "",
     TEST + "::test_a_job_a_person_stopped_is_an_ending_the_next_run_reads_from"),

    ("an ending nothing ran after is not read from: the last edit is", ENDINGS,
     "    left = next((when for when in map(_a_run_left, reversed(rows)) if when), \"\")\n",
     "    left = \"\"\n",
     TEST + "::test_an_ending_nothing_ran_after_is_still_where_the_next_run_reads_from"),

    ("the door hands the rehearsal what was said before its own writes", ENDINGS,
     "            and not platforms_own_hand(str(getattr(row, \"by\", \"\") or \"\")))",
     "            and True)",
     TEST + "::test_the_door_and_the_run_read_the_same_answer"),
]
