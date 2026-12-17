"""A comment the order reader did not read as an order is answered, and nothing is carried out.

THE CHECK: a product admin's question on a card whose last run ended was answered, and the card
was queued on it — the free reply was offered the queue's order on every card a comment can lift,
after the order reader had read no order, and told "Nobody has started this card". It hands back an
order only on a card nothing has held, is told the truth there, and is told everywhere else that
its answer carries nothing out.
"""

TEST = "tests/test_a_question_on_a_card_is_answered_never_carried_out.py"
COMMENTS = "beeverforge/techlead/comments.py"

MUTATIONS = [
    ("THE CHECK: the free reply is offered the queue on every card a comment can lift", COMMENTS,
     "    can = () if held else _ORDER_IN_THE_REPLY.get(kind, ())\n",
     "    can = (_START,) if kind in _LIFTABLE else ()\n"),
    ("the free reply reads an order where the order reader read none", COMMENTS,
     "    can = () if held else _ORDER_IN_THE_REPLY.get(kind, ())\n",
     "    can = _ORDER_IN_THE_REPLY.get(kind, ())\n"),
    ("an order the reply was not offered is carried out", COMMENTS,
     "    if act != _START or act not in can:\n",
     "    if act != _START:\n"),
    ("the reply is told nobody started a card that ran", COMMENTS,
     "_ASKED_TO_START = (\" ONE EXCEPTION. No job is on this card now. If the comment itself plainly \"\n",
     "_ASKED_TO_START = (\" ONE EXCEPTION. Nobody has started this card. If the comment itself \"\n"
     "                   \"plainly \"\n"),
    ("the reply is never told it carries nothing out", COMMENTS,
     "        prompt += _CARRIES_NOTHING_OUT + (_HOW_TO_ASK if kind in _LIFTABLE else \"\")\n",
     "        prompt += \"\"\n"),
]
