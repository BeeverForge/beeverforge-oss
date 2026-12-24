"""The tool `ask_others` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_act_tools import ask_others
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("ask_others",
         "What neither you nor the person can do: tell the people who run the factory what only "
         "they can mend (`operators`), or write down what somebody outside must do before work "
         "goes on (`outside`), which stays listed until it is done.",
         arguments({"who": said(TEXT, "operators or outside"), "what": TEXT, "card": TEXT,
                    "where": said(TEXT, "outside: where it is done"),
                    "text": said(TEXT, "outside: the text to send them"),
                    "notice_id": said(TEXT, "operators: the notice you raised (N-…) that this "
                                            "goes under, instead of a new one")},
                   ["who", "what"]),
         ask_others, writes=True),
)


#: One tool by itself: given to the role as it is, with no `do`.
GROUP = None
