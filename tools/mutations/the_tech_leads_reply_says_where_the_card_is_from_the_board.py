"""The Tech Lead's reply never names a column the board does not show, and the platform says where
the card is and what its record says under it.

THE CHECK: a quoted column that is not the card's own is corrected; the board's line and the
record's lines are written under the reply; the prompt keeps the answer to its card.
"""

TEST = "tests/test_the_tech_leads_reply_says_where_the_card_is_from_the_board.py"
COMMENTS = "beeverforge/techlead/comments.py"
STORY = "beeverforge/lifecycle/story.py"

MUTATIONS = [
    ("a wrong column is left as the model wrote it", COMMENTS,
     "    if not column:\n        return text\n    for name in sorted(",
     "    if True:\n        return text\n    for name in sorted("),
    ("the straight quotes are not read as a column", COMMENTS,
     "_QUOTED = ((\"«\", \"»\"), (\"“\", \"”\"), ('\"', '\"'), (\"'\", \"'\"))",
     "_QUOTED = ((\"«\", \"»\"),)"),
    ("the board's line is not said", COMMENTS,
     "    under = [said[\"column\"].format(card=pending.card, column=f\"«{column}»\")] if column "
     "else []\n",
     "    under = []\n"),
    ("the record's lines are not said", COMMENTS,
     "    own = [x for x in lines if x.removeprefix(\"- \") not in text]\n",
     "    own = []\n"),
    ("a line the reply says is said again", COMMENTS,
     "    own = [x for x in lines if x.removeprefix(\"- \") not in text]\n",
     "    own = list(lines)\n"),
    ("the reply is not kept to its card", COMMENTS,
     "    prompt += _THIS_CARD_ONLY.format(card=shown)\n",
     "    pass\n"),
    ("a merge is never said by whom", STORY,
     "            line = said[\"merged.by\"].format(by=who) if who else said[\"merged\"]\n",
     "            line = said[\"merged\"]\n"),
]
