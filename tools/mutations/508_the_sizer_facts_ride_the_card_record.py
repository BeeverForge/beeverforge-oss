"""Cut each place the sizer's judgment is put on the card's record, one at a time (#508).

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/508_the_sizer_facts_ride_the_card_record.py
"""

TEST = "tests/test_the_sizer_facts_ride_the_card_record.py"

_ACTS = "beeverforge/runtime/temporal/activities.py"
_CARD = "beeverforge/lifecycle/card.py"
_ENDINGS = "beeverforge/runtime/endings.py"
_METRICS = "docs/reference/metrics.md"
_OPERATIONS = "docs/operations.md"

MUTATIONS = [
    ("the record is never written after the sizer answers",
     _ACTS,
     "        _the_sizer_harness_worked(project)\n"
     "        _record_the_sizer(project, tracker, ticket, manifest, verdict)\n",
     "        _the_sizer_harness_worked(project)\n"),
    ("the verdict recorded is not the sizer's",
     _ACTS,
     '        "verdict": verdict.verdict,\n',
     '        "verdict": "",\n'),
    ("the number of paths is recorded as zero",
     _ACTS,
     '        "touches_count": len(verdict.touches),\n',
     '        "touches_count": 0,\n'),
    ("no component is recorded",
     _ACTS,
     '        "components": resolve_touched_components(list(verdict.touches), manifest),\n',
     '        "components": [],\n'),
    ("the paths are recorded instead of the components they fall in",
     _ACTS,
     '        "components": resolve_touched_components(list(verdict.touches), manifest),\n',
     '        "components": list(verdict.touches),\n'),
    ("the number of criteria is recorded as zero",
     _ACTS,
     '        "criteria_count": len(getattr(ticket, "acceptance_criteria", None) or []),\n',
     '        "criteria_count": 0,\n'),
    ("a split child's parent ref is not recorded",
     _ACTS,
     '        "from_parent": ref_label(parent) if parent else None,\n',
     '        "from_parent": None,\n'),
    ("the card's title, note and conversation reach the sized facts",
     _CARD,
     "        if event is not CardEvent.SIZED:\n",
     "        if True:\n"),
    ("the additive keys are no longer documented as additive",
     _METRICS,
     "additive: a reader ignores a key it does not know",
     "unknown: a reader ignores a key it does not know",
     TEST + "::test_the_new_fact_keys_are_documented_as_additive"),
    ("the sized row is written under a name the platform does not have",
     _ACTS,
     '        moved = transition(project, str(ticket.id), CardEvent.SIZED, by="the workflow",\n',
     '        moved = transition(project, str(ticket.id), CardEvent.SIZED, by="the sizer",\n',
     "tests/test_a_card_note_names_the_platform_in_the_project_s_language.py"
     "::test_every_platform_actor_the_code_passes_to_the_door_has_a_voice_entry"),
    ("a sized record lifts what stopped the card",
     _ENDINGS,
     '                      "sized", "skipped", "stopped", "discarded", "question_asked", '
     '"picked_up",\n',
     '                      "skipped", "stopped", "discarded", "question_asked", "picked_up",\n',
     "tests/test_a_card_that_stopped_unchanged_is_not_started_again.py::"
     "test_a_sized_record_after_an_ending_lifts_nothing"),
    ("the operations page names a split child as never sized",
     _OPERATIONS,
     "A card the sizer never judged — one born\nready with no rehearsal, one whose pre-flight "
     "is off, or one whose answer could not be read —\ncarries none of these facts.\n",
     "A card the sizer never judged carries none of\nthese facts, and a card that never runs — "
     "a split child or one born ready — carries none either.\n",
     TEST + "::test_the_operations_page_does_not_say_a_split_child_is_never_sized"),
]
