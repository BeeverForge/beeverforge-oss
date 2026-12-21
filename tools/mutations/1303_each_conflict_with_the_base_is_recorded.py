"""Each conflict with the base is a record (#1303) — proven by breaking it.

THE CLAIMS. The record says what was tried, what ended it, the gates, whose change it met, and what
the conflict alone cost. It travels on the result and is said in the card's journal.
"""

TEST = "tests/test_each_conflict_with_the_base_is_recorded.py"


def only(name: str) -> str:
    return f"{TEST}::{name}"


MACHINE = "beeverforge/orchestrator/machine.py"
RECORD = "beeverforge/orchestrator/conflict_record.py"

TRIED = only("test_the_record_says_what_was_tried_and_what_ended_it")
NAMES = only("test_the_record_names_the_files_the_other_card_and_its_own_cost")

MUTATIONS = [
    ("the record does not travel on the result", MACHINE,
     "        result.conflicts = list(getattr(self, \"_conflicts\", []))",
     "        result.conflicts = []", TRIED),

    ("a card built again reads as a person asked", RECORD,
     "    return \"again\" if held.starts_over else \"person\"", "    return \"person\"", TRIED),

    ("a usage limit reads as a person asked", RECORD,
     "    if held.state == JobState.PAUSED:\n", "    if False:\n", TRIED),

    ("the pass is not on the record", MACHINE,
     "            met.steps.append(\"pass\")\n", "", TRIED),

    ("the files' command is not on the record", MACHINE,
     "            met.steps.append(\"derived\")\n", "", TRIED),

    ("a repair of red gates is not on the record", MACHINE,
     "            met.steps.append(\"repair\")\n", "", TRIED),

    ("the gates after a pass are not on the record", MACHINE,
     "        met.gates = \"green\" if _all_passed(result.validations) else \"red\"\n", "", TRIED),

    ("the whole job's cost is put on the conflict", RECORD,
     "round(cost - (spent or 0.0), 4)", "round(cost, 4)", NAMES),

    ("the other card is not named", MACHINE,
     "met.files, met.cards = list(started.files), integration.cards(theirs, but=ticket.id)",
     "met.files = list(started.files)", NAMES),

    ("a conflict whose step raised is left without its ending", RECORD,
     "                met.ended = \"failed\" if raised else _ended(met, held)\n",
     "                met.ended = _ended(met, held)\n",
     only("test_a_record_whose_step_raised_is_closed_with_its_ending_time_and_journal_line")),

    ("the card's journal does not say it", RECORD,
     "            job._emit(ticket, \"note\", _in_words(met), conflict=met.model_dump())\n", "",
     NAMES),
]
