"""A question on a held card is answered and the card stays held, at the start door and in the one
reading of its state alike; an instruction from somebody who may lifts it.

THE CHECK: a comment lifts a hold only on the Tech Lead's reading of it as an instruction, written
on the card's record before anything is asked of a door (`endings.read_as_an_instruction`), and
only for that comment; the reading lifts nothing by itself, its author's permission is asked at the
door; a reading that could not be written is answered again, never said to have lifted anything.
"""

TEST = "tests/test_a_question_on_a_held_card_lifts_nothing.py"
ENDINGS = "beeverforge/runtime/endings.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("a comment lifts the hold whether or not it was read as an instruction", ENDINGS,
     "        if (author, str(entry.get(\"created_at\") or \"\")) not in instructions:\n",
     "        if False:\n"),
    ("the card's state reads a question as lifting the hold", ENDINGS,
     "        if (author, str(entry.get(\"created_at\") or \"\")) not in instructions:\n",
     "        if not quiet and (author, str(entry.get(\"created_at\") or \"\")) not in "
     "instructions:\n"),
    ("a reading of one comment lifts every comment", ENDINGS,
     "                    for c in thread or () if read and comment_id(c) in read}\n",
     "                    for c in thread or () if read}\n"),
    ("the reading lifts the hold by itself", ENDINGS,
     "\"picked_up\",\n                      \"instructed\", \"amended\"})",
     "\"picked_up\"})"),
    ("a reading is written again each time it is asked", ENDINGS,
     "                           event_id=f\"instructed-{once}\", tracker=tracker, board=None,\n",
     "                           event_id=\"\", tracker=tracker, board=None,\n"),
    ("the queue is asked before the reading is written", COMMENTS,
     "            if not world.instructed(pending):\n                raise CouldNotTell(",
     "            if False:\n                raise CouldNotTell("),
    ("a reading that could not be written is said as lifted", COMMENTS,
     "            if not world.instructed(pending):\n",
     "            if not (world.instructed(pending) or True):\n"),
    ("the live Tech Lead writes no reading", COMMENTS,
     "                 instructed=instructed, merge=lambda pending: on_the_floor(\"merge\", "
     "pending),\n",
     "                 merge=lambda pending: on_the_floor(\"merge\", pending),\n"),
]
