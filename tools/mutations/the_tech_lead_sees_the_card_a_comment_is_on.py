"""The Tech Lead answering a comment sees the card it is on: title, text, column and state."""

TEST = "tests/test_the_tech_lead_sees_the_card_a_comment_is_on.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("the reply is asked about the comment alone", COMMENTS,
     "    prompt += _the_card(world.card_of(pending.card), state)\n",
     "    pass\n"),
    ("the live world reads no card", COMMENTS,
     "                 card_of=card_of, record_lines=record_lines, set_waits=set_waits,\n",
     "                 card_of=lambda card: None, record_lines=record_lines, set_waits=set_waits,\n"),
    ("the card's text is left out of what the reply is asked with", COMMENTS,
     "                            now=now, text=_what_it_says(card))\n",
     "                            now=now, text=\"\")\n"),
    ("the card's column is not the one the board has it in", COMMENTS,
     "    column = getattr(state, \"column\", \"\") or getattr(ticket, \"column\", \"\") or "
     "\"(no column)\"\n",
     "    column = \"(no column)\"\n"),
    ("a card that could not be read is asked about as if it had no text", COMMENTS,
     "    if ticket is None:\n        return _NO_CARD\n",
     "    if ticket is None:\n        return \"\"\n"),
]
