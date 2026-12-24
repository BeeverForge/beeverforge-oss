"""The tool `hand_over` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.handed_cards import hand_to_the_tech_lead
from beeverforge.roles.product_tools import CARD, prepare_the_work, write_cards
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool(
    "hand_to_the_tech_lead",
    "Hand work to the Tech Lead, who writes its cards: a fault, a small change that promises "
    "nothing new, a card that is wrong or must change, or the cards a changed requirement needs. "
    "You do NOT write any card's text: give what they said in their own words (`what_they_said`), "
    "what you found while you looked (`what_you_found`: where it lives, what exists, the likely "
    "cause), and what it is about (`requirement_number` or `card`). It runs in the background and "
    "the person is told when it ends; it is handed over at once, and you are given its id. "
    "A card nobody started is corrected; one being built or delivered gets a new card.",
    arguments({
        "what_they_said": said(TEXT, "their words, copied, not worded again"),
        "what_you_found": said(TEXT, "what you found in the code and the documents, for the Tech "
                                     "Lead; they never read it"),
        "fault": said(YES_OR_NO, "true when the product does not do what it should"),
        "requirement_number": said(NUMBER, "the agreed requirement it is about; leave it out when "
                                           "there is none"),
        "card": said(TEXT, "the card it is about, e.g. #12"),
        "build": said(YES_OR_NO, "true only when they asked to have it built")},
        ["what_they_said"]), hand_to_the_tech_lead, writes=True),
    Tool("write_cards",
         "Write the cards of one piece of work, all in one call, in the order they must be "
         "built: the cards that build an agreed requirement, or a fault to repair, or a small "
         "change that promises nothing new. Every card is checked before any is written; when "
         "something is wrong you get the list and nothing is written: mend it and call again. "
         "They are written at once.",
         arguments({"cards": {"type": "array", "items": CARD},
                    "requirement_number": said(NUMBER, "the agreed requirement they build, or "
                                               "the one the fault breaks; leave it out when "
                                               "there is none"),
                    "fault": said(YES_OR_NO, "true when the product does not do what it should")},
                   ["cards"]), write_cards, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('hand_over', 'Hand the technical work to the Tech Lead, who writes the cards.', {
    'hand': ('hand_to_the_tech_lead', 'a fault, a small change or a card to correct'),
    'prepare': ('prepare_the_work', 'have the work of an agreed requirement prepared again'),
    'cards': ('write_cards', 'write the cards of a requirement or a fault'),
})


#: The hand-over of the work of an agreed requirement, again: given where the Tech Lead writes the
#: cards (`product_tools.for_the_tech_lead`).
PREPARE = Tool(
    "prepare_the_work",
    "Have the Tech Lead prepare the work of an agreed requirement again, when it could not be "
    "started or did not finish. It runs in the background; `build` says to queue it once ready.",
    arguments({"requirement_number": NUMBER, "build": said(YES_OR_NO, "true only when they"
              " asked to have it queued once ready")}, ["requirement_number"]), prepare_the_work,
    writes=True)
