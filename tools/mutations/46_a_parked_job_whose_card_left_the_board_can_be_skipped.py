"""#46: `skip` ends a parked job whose card is no longer on the board, and only that one."""

TEST = "tests/test_a_parked_job_whose_card_left_the_board_can_be_skipped.py"
SRC = "beeverforge/actions/catalog.py"

GONE = ("    gone_from_the_board = seen.state is State.REMOVED or (\n"
        "        not seen.open and seen.state in (State.CLOSED, State.DELIVERED))\n")
ASKED = "    if not seen.cannot_tell and gone_from_the_board:"

MUTATIONS = [
    ("a card that left the board is sent through the door again, which refuses it", SRC,
     ASKED,
     "    if False:"),

    ("a card the door could not read is taken for one that left the board", SRC,
     ASKED,
     "    if gone_from_the_board or seen.cannot_tell:"),

    ("a removed card is the only one that leaves; a closed one is refused again", SRC,
     GONE,
     "    gone_from_the_board = seen.state is State.REMOVED\n"),

    ("a card closed as completed is refused again, as GitHub's default close was", SRC,
     GONE,
     "    gone_from_the_board = seen.state is State.REMOVED or (\n"
     "        not seen.open and seen.state in (State.CLOSED,))\n"),

    ("the answer no longer says nothing was moved on the card", SRC,
     'message=f"{gone.message} #{issue} is not on the board, so nothing was moved on it.")',
     'message=gone.message)'),

    ("a card still on the board skips without the door, so it is not moved back", SRC,
     ASKED,
     "    if not seen.cannot_tell:"),
]
