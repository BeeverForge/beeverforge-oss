# ruff: noqa: E501
"""Every door a write goes through counts it on the running turn, so a Stop heard after it never
says that nothing was recorded (#1016) — the doors this line has beside the ones #1066 counts.

Run:  .venv/bin/python tools/mutate.py tools/mutations/every_door_a_write_goes_through_counts_it.py

The rows, in the order of the file:

  1. THE BATCH OF DECISIONS runs the confirmation's executors itself: it counts each card it
     wrote, counts no card found already so, and puts back the cards the semaphore refused under
     the person's yes, where a Stop pressed meanwhile does not lose them.
  2. THE OPERATORS' NOTICE counts where it lands: the project's channel and the card.
  3. THE DOCUMENTS A CARD DELIVERS (its design records) and `records move` count what they commit
     into the context repository, and the card `records move` files — and nothing a re-run found.
  4. THE DOOR BEFORE THE LANE counts a verdict and a counter the store took, the operators told,
     and the cards its split creates — not one it refused, counted already, or found.
  5. AN IMPEDIMENT a turn opens counts its card; THE PROOFS WRITTEN ON A CARD count at the card door.
  6. THE GUARD (`tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py`) walks the
     tree's doors: cut, it misses a door that stopped counting, the semaphore under another name, a
     write beside the one handed to a door, and a name its lists keep for code that left.

The doors #1066 counts (the product's record, the ledger, the message store, the plans, the
cases, the card door, the knowledge inbox, the confirmation) are cut in
`a_stop_ends_every_model_call_and_only_a_person_says_stopped.py`.
"""

TEST = "tests/test_a_stop_after_a_batch_says_what_was_recorded_stays.py"
NOTICE_TEST = "tests/test_a_stop_after_a_notice_to_the_operators_says_what_was_recorded_stays.py"
DOORS_TEST = "tests/test_every_door_a_write_goes_through_counts_it_on_the_turn.py"

CONFIRM = "beeverforge/product/confirm.py"
NOTICE = "beeverforge/ops/notice.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
MOVE = "beeverforge/onboarding/move_records.py"
RECORDS_CARD = "beeverforge/onboarding/records_card.py"
READY = "beeverforge/runtime/ready.py"
IMPEDIMENT = "beeverforge/ops/impediment.py"
CARD = "beeverforge/lifecycle/card.py"

MUTATIONS = [
    # ── 1. the batch of decisions ───────────────────────────────────────────────────────────────
    ("a batch counts none of the cards it wrote, and a Stop part-way says nothing was recorded", CONFIRM,
     "                # it says knows that the cards already written stay\n                wrote(module)\n",
     "                # it says knows that the cards already written stay\n                pass\n"),

    ("a batch counts a card it found already so as a write", CONFIRM,
     "            if _written(said):\n                # EACH CARD THE BATCH WROTE",
     "            if True:\n                # EACH CARD THE BATCH WROTE"),

    ("a yes counts as a write whatever it performed", CONFIRM,
     "    return not isinstance(said, Refused | NotDone | Already | Unwritten)\n",
     "    return True\n"),

    ("a batch's cards the semaphore refused are staged as a new question, where a Stop loses them", CONFIRM,
     "            with stop.holding(None):\n                remember(key, follow, lang=lang, project=project)\n",
     "            if True:\n                remember(key, follow, lang=lang, project=project)\n"),

    ("a batch's cards the semaphore refused are not marked as put back", CONFIRM,
     # RE-PINNED 2026-12-14: several proposals under one yes put their own back
     "                         \"items\": busy, \"more\": []}\n        entry[_PUT_BACK] = True\n",
     "                         \"items\": busy, \"more\": []}\n"),

    # ── 2. the operators' notice ────────────────────────────────────────────────────────────────
    ("a notice the project's channel took is not known to the turn", NOTICE,
     "            return\n        _wrote()\n", "            return\n", NOTICE_TEST),

    ("a notice the card took is not known to the turn", NOTICE,
     "        return\n    _wrote()\n\n\ndef _wrote() -> None:", "        return\n\n\ndef _wrote() -> None:",
     NOTICE_TEST),

    ("a notice the channel refused is counted as landed", NOTICE,
     "                \"it; the inbox and the log hold it\", getattr(project, \"name\", \"?\"))\n            return\n",
     "                \"it; the inbox and the log hold it\", getattr(project, \"name\", \"?\"))\n",
     NOTICE_TEST),

    # ── 3. the documents a card delivers, and records move ──────────────────────────────────────
    ("the documents a card delivers, filed into the context repository, are not known to the turn", ACTIVITIES,
     "        # the context repository. A filing that found them there already wrote nothing\n"
     "        from beeverforge.product import stop\n\n        stop.wrote()\n",
     "        # the context repository. A filing that found them there already wrote nothing\n",
     DOORS_TEST),

    ("a filing that found the documents there already is counted as a write", ACTIVITIES,
     "    if not written.existed:\n        # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the documents",
     "    if True:\n        # A WRITE OF THE RUNNING TURN'S, when there is one (#1016): the documents",
     DOORS_TEST),

    ("the records records move commits into the context repository are not known to the turn", MOVE,
     "        # the context repository. A re-run that found them there wrote nothing\n"
     "        from beeverforge.product import stop\n\n        stop.wrote()\n",
     "        # the context repository. A re-run that found them there wrote nothing\n",
     DOORS_TEST),

    ("a re-run of records move that wrote nothing is counted as a write", MOVE,
     "    if wrote:\n        # A WRITE OF THE RUNNING TURN'S", "    if True:\n        # A WRITE OF THE RUNNING TURN'S",
     DOORS_TEST),

    ("the card records move files for the code repository is not known to the turn", RECORDS_CARD,
     "    # goes through the card door, which counts what it moves\n"
     "    from beeverforge.product import stop\n\n    stop.wrote()\n",
     "    # goes through the card door, which counts what it moves\n",
     DOORS_TEST),

    # ── 4. the door before the lane ─────────────────────────────────────────────────────────────
    ("a verdict the door before the lane recorded is not known to the turn", READY,
     "    if took:\n        # A WRITE OF THE RUNNING TURN'S", "    if False:\n        # A WRITE OF THE RUNNING TURN'S",
     DOORS_TEST),

    ("a verdict the store refused is counted as a write", READY,
     "    if took:\n        # A WRITE OF THE RUNNING TURN'S", "    if True:\n        # A WRITE OF THE RUNNING TURN'S",
     DOORS_TEST),

    ("a counter the door before the lane counted is not known to the turn", READY,
     "    if counted:\n        _wrote()\n    return counted\n", "    return counted\n", DOORS_TEST),

    ("a counter counted already is counted again on the turn", READY,
     "    if counted:\n        _wrote()\n    return counted\n", "    _wrote()\n    return counted\n",
     DOORS_TEST),

    ("the operators the door before the lane told are not known to the turn", READY,
     "        notifier_for_project(project).notify(message=sentence, level=\"warning\")\n        _wrote()\n",
     "        notifier_for_project(project).notify(message=sentence, level=\"warning\")\n",
     DOORS_TEST),

    ("the door before the lane's writes count on nobody's turn", READY,
     "    from beeverforge.product import stop\n\n    stop.wrote()\n", "    pass\n", DOORS_TEST),

    ("the cards a split at the door creates are not known to the turn", ACTIVITIES,
     "            # one (#1016): a card created. One found by its title was written by an earlier pass\n"
     "            from beeverforge.product import stop\n\n            stop.wrote()\n",
     "            # one (#1016): a card created. One found by its title was written by an earlier pass\n",
     DOORS_TEST),

    ("a child the split found by its title is counted as a card it created", ACTIVITIES,
     "        ref = tracker.find_ticket(title=title)\n        if not ref:\n",
     "        ref = tracker.find_ticket(title=title)\n"
     "        from beeverforge.product import stop as _stop\n        _stop.wrote()\n        if not ref:\n",
     DOORS_TEST),

    # ── 5. an impediment, and the proofs on a card ──────────────────────────────────────────────
    ("an impediment a turn opens is not known to the turn", IMPEDIMENT,
     "        # and the card that says so is on the board. One open already was found, not written\n"
     "        from beeverforge.product import stop\n\n        stop.wrote()\n",
     "        # and the card that says so is on the board. One open already was found, not written\n",
     DOORS_TEST),

    ("the proofs written on a card through its door are not known to the turn", CARD,
     "        if recorded or done:\n            # A WRITE OF THE RUNNING TURN'S",
     "        if False:\n            # A WRITE OF THE RUNNING TURN'S", DOORS_TEST),

    # ── 6. the guard ────────────────────────────────────────────────────────────────────────────
    ("the guard takes any door as counting, whatever its body", DOORS_TEST,
     '    """Whether `fn` counts a write: `<x>.wrote()`, or a function of its module that does."""\n',
     '    """Whether `fn` counts a write: `<x>.wrote()`, or a function of its module that does."""\n'
     '    return True\n', DOORS_TEST),

    ("the guard does not see the semaphore imported under another name", DOORS_TEST,
     '        if isinstance(node, ast.ImportFrom) and node.module == "beeverforge.product":\n',
     '        if False:\n', DOORS_TEST),

    ("the guard takes every write of a function as handed to the door it calls", DOORS_TEST,
     "                handed |= {id(n) for n in ast.walk(body)}\n",
     "                handed |= {id(n) for n in ast.walk(fn)}\n", DOORS_TEST),

    ("the guard lets a new write that no door counts pass", DOORS_TEST,
     "            if (rel, name) not in not_a_turns:\n", "            if False:\n", DOORS_TEST),

    ("the guard keeps a door that left the tree", DOORS_TEST,
     '    found += [f"{rel}::{name} is named a door and is not in the tree"\n'
     "              for rel, name in sorted(set(doors) - seen_doors)]\n", "", DOORS_TEST),

    ("the guard keeps a reason for code that no longer writes", DOORS_TEST,
     '    found += [f"{rel}::{name} is named in NOT_A_TURNS and writes nothing now"\n'
     "              for rel, name in sorted(set(not_a_turns) - writers)]\n", "", DOORS_TEST),
]
