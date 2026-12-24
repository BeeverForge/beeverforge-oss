"""The tool `look` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_tools import order_of_work, overview, read_card, read_requirement
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("overview",
         "Who is talking to you and whether their word is enough, every requirement with its "
         "status, and the board: every open card with its column, and the last delivered ones. "
         "Read it before you say anything about what exists or what is happening.",
         arguments(), overview),
    Tool("read_card", "One card whole: its text, where it stands, and everything that happened "
                      "on it; with `tests`, the evidence that its tests pass.",
         arguments({"number": TEXT, "tests": YES_OR_NO}, ["number"]), read_card),
    Tool("read_requirement", "One requirement whole: its text, its status, and its cards with "
                             "the column each one is in.",
         arguments({"number": NUMBER}, ["number"]), read_requirement),
    Tool("order_of_work",
         "What starts next, in the order the factory takes it, and what each of the others waits "
         "for; with `card`, everything that stands in front of that one. The order of a column on "
         "the board is not it.", arguments({"card": TEXT}), order_of_work),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('look', 'Look at what there is.', {
    'overview': ('overview', 'who is talking to you, every requirement and the board'),
    'card': ('read_card', 'one card whole, with `tests` the evidence its tests pass'),
    'requirement': ('read_requirement', 'one requirement whole, with its cards'),
    'queue': ('order_of_work', 'what starts next and what each other waits for'),
})
