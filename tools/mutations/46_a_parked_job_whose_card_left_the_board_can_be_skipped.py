"""#3: `skip` ends a parked job whose card is no longer on the board, and only that one."""

TEST = "tests/test_a_parked_job_whose_card_left_the_board_can_be_skipped.py"
SRC = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("a card that left the board is sent through the door again, which refuses it", SRC,
     "    if not seen.cannot_tell and seen.state in (State.REMOVED, State.CLOSED):",
     "    if False:"),

    ("a card the door could not read is taken for one that left the board", SRC,
     "    if not seen.cannot_tell and seen.state in (State.REMOVED, State.CLOSED):",
     "    if seen.state in (State.REMOVED, State.CLOSED) or seen.cannot_tell:"),

    ("a removed card is the only one that leaves; a closed one is refused again", SRC,
     "    if not seen.cannot_tell and seen.state in (State.REMOVED, State.CLOSED):",
     "    if not seen.cannot_tell and seen.state in (State.REMOVED,):"),

    ("the answer no longer says nothing was moved on the card", SRC,
     'message=f"{gone.message} #{issue} is not on the board, so nothing was moved on it.")',
     'message=gone.message)'),

    ("a card still on the board skips without the door, so it is not moved back", SRC,
     "    if not seen.cannot_tell and seen.state in (State.REMOVED, State.CLOSED):",
     "    if not seen.cannot_tell:"),
]
