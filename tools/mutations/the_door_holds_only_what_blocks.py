"""The door before the lane holds a card only for what truly blocks it — proven by breaking it.

THE CLAIMS, each held by the test a row names (`tests/test_the_door_holds_only_what_blocks.py`):

  1. **A card already delivered is never a wait**: the contract's resolver asks the board, the
     door hands it the board, the rehearsal's dependency on a delivered card is a note, and a
     verdict held for a delivery since made is judged again.
  2. **Input material the card says it was supplied is looked for**: named and nowhere, it is
     missing at the door; not named, the card is not born ready.
  3. **Three things hold, a detail is a note**: what the rehearsal does not show to be material,
     a dependency or unprovable never holds the card, and the note is kept with the verdict.
  4. **A run that ended with no reason is counted apart** from the door's escapes and catches.
"""

TEST = "tests/test_the_door_holds_only_what_blocks.py"

CONTRACT = "beeverforge/product/contract.py"
REHEARSAL = "beeverforge/runtime/rehearsal.py"
READY = "beeverforge/runtime/ready.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"

STALE = TEST + "::test_a_criterion_that_needs_a_card_already_delivered_has_what_it_needs"
RETAKEN = (TEST + "::test_a_wait_delivered_after_the_card_was_written_holds_nothing_and_the_"
                  "verdict_is_retaken")
NOTED_WAIT = TEST + "::test_a_wait_the_rehearsal_names_on_a_card_already_delivered_is_a_note"
SUPPLIED = (TEST + "::test_supplied_material_the_card_names_and_no_tree_holds_is_missing_and_the_"
                   "requesters")
UNNAMED = TEST + "::test_supplied_material_the_card_does_not_name_is_rehearsed_never_held"
CATEGORIES = (TEST + "::test_what_the_rehearsal_says_is_missing_holds_only_in_one_of_three_"
                     "categories")
NOTED = (TEST + "::test_on_the_bed_a_detail_is_recorded_with_the_verdict_and_handed_to_the_"
                "builder_at_a_gate")
UNSAID = (TEST + "::test_a_run_that_changed_nothing_and_gave_no_reason_is_neither_an_escape_nor_"
                 "a_catch")

MUTATIONS = [
    # ── 1. a card already delivered is never a wait ──────────────────────────────────────────
    ("the resolver never asks whether the card a criterion needs is delivered", CONTRACT,
     "        if delivered(reach, named):",
     "        if False:",
     STALE),
    ("the door hands the contract no board", ACTIVITIES,
     "        delivered=_delivered_on_the_board(project, ticket),",
     "        delivered=None,",
     RETAKEN),
    ("a verdict held for a delivery since made is reused", ACTIVITIES,
     "    if had is not None and not had.ready and _a_wait_it_was_held_for_is_delivered(had, "
     "reach):",
     "    if False:",
     RETAKEN),
    ("the rehearsal's dependency on a delivered card holds it", REHEARSAL,
     "        if item.cause == refinement.WAIT and item.card and contract.delivered(reach, "
     "item.card):",
     "        if False:",
     NOTED_WAIT),

    # ── 2. supplied material is looked for ───────────────────────────────────────────────────
    ("material the card names and nobody supplied is not missing", CONTRACT,
     "        missing.extend(given.missing)",
     "        pass",
     SUPPLIED),
    ("material the card speaks of and does not name is born ready", CONTRACT,
     "        if given.suspected:\n            complete = False",
     "        if False:\n            complete = False",
     UNNAMED),

    # ── 3. three things hold, a detail is a note ─────────────────────────────────────────────
    ("a detail the builder settles holds the card", REHEARSAL,
     "    if category not in HOLDS:\n        return Note(",
     "    if False:\n        return Note(",
     CATEGORIES),
    ("an entry that says no category holds the card", REHEARSAL,
     "    said = _SAID_AS.get(kind, DECISION)",
     "    said = _SAID_AS.get(kind, MATERIAL)",
     CATEGORIES),
    ("the details left to the builder are not kept with the verdict", ACTIVITIES,
     "    rendered = rehearsal.render(checked.steps, ticket, notes=checked.notes)",
     "    rendered = rehearsal.render(checked.steps, ticket)",
     NOTED),

    # ── 4. an end with no reason is counted apart ────────────────────────────────────────────
    ("a run that gave no reason is counted as the door's escape", READY,
     "    counter = (ENDED_UNSAID if cause == refinement.NO_REASON",
     "    counter = (ENDED_UNSAID if False",
     UNSAID),
]
