"""A question about the queue, a card's place or state, or what awaits approval is answered with the
board's own facts, whatever the reply said around them.

THE GUARANTEE: the person's question is read, narrowly, and the board's facts go under the reply in
the platform's sentences — the reply is never trusted to have said them.
"""

TEST = "tests/test_a_question_about_the_board_is_answered_with_the_boards_own_facts.py"
CLAIMS = "beeverforge/product/board_claims.py"
ENGINE = "beeverforge/product/engine.py"

MUTATIONS = [
    ("the reply goes out without the board's facts", ENGINE,
     "        said = \"\\n\\n\".join(x for x in (said, board_said,\n",
     "        said = \"\\n\\n\".join(x for x in (said,\n"),
    ("a fact the reply already says is said again", ENGINE,
     "_who_merged(ex)) if x not in said]\n", "_who_merged(ex))]\n"),
    ("a question about what awaits approval is not read", CLAIMS,
     "            out.approval = True\n", "            out.approval = False\n"),
    ("a request to put a card in the queue is read as a question about it", CLAIMS,
     "                or asked_to_queue(sentence):\n", "                or False:\n"),
    ("the queue is not said for a question about it", CLAIMS,
     "        if whole and read_:\n", "        if False:\n"),
    ("a card no board read holds is said not to be in the queue", CLAIMS,
     "            elif read_ and card in known:\n", "            elif read_:\n"),
    ("nothing awaiting is not said", CLAIMS,
     "                else _say(\"awaiting.none\", language))\n",
     "                else \"\")\n"),
]
