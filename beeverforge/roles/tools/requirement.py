"""The tool `requirement` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_tools import (
    CARD,
    REQUIREMENT,
    propose_requirement,
    record_decision,
    record_requirement,
    show_proposal,
    write_requirement,
)
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("propose_requirement",
         "Put in front of the person what will be true when this is done, with the cards that "
         "build it: one yes writes it down, agrees it, puts those cards on the board and in the "
         "queue, exactly as shown. Use it when you understood the need and have looked at what "
         "exists. Other terms are another proposal: call it again when they change their mind.",
         arguments({**REQUIREMENT,
                    "cards": {"type": "array", "items": CARD, "description":
                              "every card that builds it, in the order they must be built; every "
                              "one is checked now, and you get the list of what is wrong"},
                    "build": said(YES_OR_NO, "false when they said it is not to be built yet: the "
                                             "cards then wait in the backlog"),
                    "replaces": said(NUMBER, "the requirement this one takes the place of, if "
                                             "any; one nobody agreed to yet is written anew under "
                                             "its own number"),
                    "instead_of": said(TEXT, "the id of the proposal of theirs that waits and "
                                             "these terms replace; no other is touched")},
                   ["title", "why", "must_be_true"]), propose_requirement,
         writes=True),
    Tool("write_requirement",
         "Write down and agree at once what they ordered, in their name: the requirement, as it "
         "stands now. A yes WITH A CHANGE (\"yes, but take that out and add this\") is an order: "
         "write the whole text as it now stands, with `instead_of` the id of the proposal they "
         "answered, which is then done. For a dictation, no id. `build` false when they said it "
         "is not to be built yet.",
         arguments({**REQUIREMENT,
                    "cards": {"type": "array", "items": CARD, "description":
                              "every card that builds it, in the order they must be built; every "
                              "one is checked now, and you get the list of what is wrong"},
                    "build": said(YES_OR_NO, "false when they said it is not to be built yet: the "
                                             "cards then wait in the backlog"),
                    "replaces": said(NUMBER, "the requirement this one takes the place of, if "
                                             "any; one nobody agreed to yet is written anew under "
                                             "its own number"),
                    "instead_of": said(TEXT, "the id of the proposal of theirs that waits and "
                                             "this text, with their change, takes the place of: "
                                             "it is done by this write")},
                   ["title", "why", "must_be_true"]), write_requirement,
         writes=True),
    Tool("show_proposal", "What waits for their yes under an id, whole, as it is kept: to tell it "
                          "again.",
         arguments({"proposal": said(TEXT, "the id, S…")}, ["proposal"]), show_proposal),
    Tool("record_requirement",
         "Agree to a requirement that is written already and waits for this person's agreement.",
         arguments({"requirement_number": NUMBER}, ["requirement_number"]), record_requirement,
         writes=True),
    Tool("record_decision",
         "Write into an agreed requirement what a person decided afterwards (a limit changed, a "
         "rule added, a question answered). You get back its cards, so that you correct them in "
         "the same turn.",
         arguments({"requirement_number": NUMBER,
                    "decision": said(TEXT, "what is true from now on, complete: their own words, "
                                           "copied, when they say it"),
                    "must_be_true": said(TEXTS, "when the decision changes what must be true: "
                                                "the criteria as they now stand, all of them; "
                                                "the old wording is kept in the register")},
                   ["requirement_number", "decision"]),
         record_decision, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('requirement', 'Write down what is agreed, or change it.', {
    'write': (
        'write_requirement',
        'write at once, agreed, what they dictated'),
    'propose': (
        'propose_requirement',
        'put what will be true in front of the person: one yes writes and agrees it'),
    'show_again': ('show_proposal', 'put an earlier proposal in front of them again, as it was'),
    'agree': ('record_requirement', 'agree to a requirement written already, for them'),
    'decide': ('record_decision', 'write into an agreed requirement what they decided afterwards'),
})
