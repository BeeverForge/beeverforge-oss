"""The tool `keep` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_act_tools import _FILE, file_documents
from beeverforge.roles.product_tools import forget_kept, remember
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("remember", "Keep on the person's own card something they told about themselves or how "
                     "they want to be treated (a preference, something they decided, something "
                     "still open with them), only from their own conversation; `confidence` for "
                     "anything they ask you to tell no one (it is handed to no turn but their own "
                     "private conversation, never to a room or a colleague); or, as "
                     "`business`, a fact of the business in the product's own record, which every "
                     "conversation may read. A fact that "
                     "CHANGES is kept the same way, with the new value: it is in force at once for "
                     "everybody who may read it, and the old one stays as its history. Only what "
                     "they said.",
         arguments({"fact": said(TEXT, "one plain sentence, about them"),
                    "kind": said(TEXT, "preference (default), decided, open, asked or confidence; "
                                       "`business` for a fact of the business, with `term`"),
                    "term": said(TEXT, "business: the name it is known by")},
                   ["fact"]), remember, writes=True),
    Tool("forget_kept",
         "Take back what was kept: `entry` is the id of a line of their own card (without it, "
         "their card is listed), `term` a fact of the business they gave, taken out of the "
         "product's record. Say plainly what was taken out and what could not be.",
         arguments({"entry": said(TEXT, "the id of the line on their card"),
                    "term": said(TEXT, "the fact of the business, by its name")}, []),
         forget_kept, writes=True),
    Tool("file_documents",
         "File what a person sent here into the product's own documents, when they say it is "
         "one: every card and conversation can then read it. With `card`, whoever builds that "
         "card opens it.",
         arguments({"files": {"type": "array", "items": _FILE}, "card": TEXT}, ["files"]),
         file_documents, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('keep', 'Keep something.', {
    'about_them': ('remember', 'what they told about themselves, or a fact of the business'),
    'forget': ('forget_kept', 'take back what was kept: a line of their card, or a fact they gave'),
    'document': ('file_documents', "what they sent, into the product's documents"),
})
