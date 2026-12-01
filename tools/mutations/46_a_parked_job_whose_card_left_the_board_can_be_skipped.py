"""#46: `skip` ends a parked job whose card is no longer on the board, and only that one.

RE-PINNED 2026-12-01 (#766): the card that left the board is now one case of a card the door would
not move (`catalog._the_door_does_not_take`, the table's own refusal of `skipped`), so the rows cut
that one test and the sentence `_left_where_it_is` says.
"""

TEST = "tests/test_a_parked_job_whose_card_left_the_board_can_be_skipped.py"
SRC = "beeverforge/actions/catalog.py"

ASKED = "    if _the_door_does_not_take(seen, CardEvent.SKIPPED):"

MUTATIONS = [
    ("a card that left the board is sent through the door again, which refuses it", SRC,
     ASKED,
     "    if False:"),

    ("a card the door could not read is taken for one that left the board", SRC,
     ASKED,
     "    if _the_door_does_not_take(seen, CardEvent.SKIPPED) or seen.cannot_tell:"),

    # RETIRED 2026-12-01: "a removed card is the only one that leaves; a closed one is refused
    # again" and "a card closed as completed is refused again" cut `gone_from_the_board`, which
    # #766 folded into the table's refusal of `skipped`; that refusal is `lifecycle/table.py`'s,
    # whose own plans hold it, and the first row above cuts the test that reads it here.

    ("the answer no longer says nothing was moved on the card", SRC,
     '        return f"#{issue} is not on the board, so nothing was moved on it."',
     '        return ""'),

    ("a card still on the board skips without the door, so it is not moved back", SRC,
     ASKED,
     "    if True:"),
]
