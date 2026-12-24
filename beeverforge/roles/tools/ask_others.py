"""The tool `ask_others` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_act_tools import ask_others
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("ask_others",
         "Write down what somebody outside the product must do before work goes on (an access, a "
         "server, a supplier's answer). It stays listed until it is done. Nobody who runs the "
         "factory reads it: what does not work there is said to the person as it is.",
         arguments({"what": TEXT, "card": TEXT, "where": said(TEXT, "where it is done"),
                    "text": said(TEXT, "the text to send them")}, ["what"]),
         ask_others, writes=True),
)


#: One tool by itself: given to the role as it is, with no `do`.
GROUP = None
