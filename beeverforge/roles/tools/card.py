"""The tool `card` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_act_tools import (
    choose_for_card,
    order_cards,
    run_tests,
    send_card_on,
    set_card_aside,
)
from beeverforge.roles.product_tools import CARD, change_card, start_work, unqueue
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("change_card", "Correct a card in place: only the parts you give change. `repository` is "
                        "which of the product's repositories its change is made in. Not for a card "
                        "already taken up by the factory. `look` says what each wait is, as "
                        "the factory reads it.",
         arguments({"number": TEXT, "title": TEXT, "objective": TEXT, "out_of_scope": TEXTS,
                    **{k: CARD["properties"][k] for k in ("context", "criteria")},
                    "repository": TEXT,
                    "waits_for": said(TEXTS, "every card it waits for from now on, e.g. #12; an "
                                             "empty list is nothing"),
                    "why": said(TEXT, "with `waits_for`: one sentence, written on the card"),
                    "requirement": said(NUMBER, "the agreed requirement it should follow instead "
                                                "of the one it names: its criteria are written "
                                                "again from that one")},
                   ["number"]), change_card, writes=True),
    Tool("start_work",
         "Put cards in the queue, in this order: the factory builds, checks, merges and delivers "
         "them.", arguments({
             "cards": TEXTS,
             "place": said(TEXT, "last (default), first, before or after; they go there together"),
             "beside": said(TEXT, "with before or after: the card of the queue"),
             "they_check_it_by_hand": said(YES_OR_NO, "only when they said they check a card by "
                                                      "hand, which that card needs to start")},
             ["cards"]), start_work, writes=True),
    Tool("unqueue",
         "Take cards out of the queue, back to the backlog, with their waits and text as they "
         "are (\"sai da fila\", \"fica para depois\"). A card the factory is working on is not "
         "taken out. Never use `order_cards` for this.",
         arguments({"cards": TEXTS}, ["cards"]), unqueue, writes=True),
    Tool("order_cards",
         "Put cards in an order, top first: every card from the top down to the last one that "
         "moves; the others keep their places below. It starts nothing.",
         arguments({"cards": TEXTS}, ["cards"]), order_cards, writes=True),
    Tool("send_card_on",
         "Say what a card's next run must do, as the person's instruction, and have it go again: "
         "a card that stopped or came back, or a change they tried that is not right.",
         arguments({"number": TEXT, "instruction": TEXT,
                    "criteria": said(TEXTS, "only for a change they tried, when what it must do "
                                            "changes too: every criterion, as it is to be")},
                   ["number", "instruction"]), send_card_on, writes=True),
    Tool("choose_for_card",
         "Give a stopped card the option they chose, when it asks between options. Only where the "
         "project lets its product admins operate it; elsewhere the operators choose.",
         arguments({"number": TEXT, "option": said(TEXT, "one of the options it asks between, by "
                                                         "its name")},
                   ["number", "option"]), choose_for_card, writes=True),
    Tool("set_card_aside",
         "End the work on a stopped card without delivering it. Only where the project lets its "
         "product admins operate it. Never to change what it must do: that is `send_card_on`.",
         arguments({"number": TEXT}, ["number"]), set_card_aside, writes=True),
    Tool("run_tests",
         "Run the project's checks for a card whose results nobody holds yet. `look` with "
         "`tests` says what is held.",
         arguments({"number": TEXT}, ["number"]), run_tests, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('card', 'Change where a card stands.', {
    'change': ('change_card', 'what a card waits for, or the requirement it follows'),
    'queue': ('start_work', 'put cards in the queue'),
    'unqueue': ('unqueue', 'take cards out of the queue, back to the backlog'),
    'order': ('order_cards', 'put cards in an order, starting nothing'),
    'send_on': ('send_card_on', "say what a card's next run must do, and have it go again"),
    'choose': ('choose_for_card', 'give a stopped card the option they chose'),
    'set_aside': ('set_card_aside', 'end the work on a stopped card without delivering it'),
    'tests': ('run_tests', 'run the checks of a card nobody holds results for'),
})
