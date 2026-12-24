"""The tool `take_out` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.handed_cards import take_back
from beeverforge.roles.product_act_tools import reopen_delivery
from beeverforge.roles.product_tools import close_card, mark_replaced, withdraw_requirement
from beeverforge.roles.tool import (  # noqa: F401
    NUMBER,
    TEXT,
    TEXTS,
    YES_OR_NO,
    Done,
    Refused,
    Tool,
    arguments,
    said,
)


def drop_proposal(desk, ids) -> Done:
    """A proposal they refused ("no, forget it"): dropped by its id; no later yes does it."""
    from beeverforge.roles import waiting

    mine = {r["id"] for r in waiting.waiting(desk.project, desk.person, desk.conversation)}
    wanted = [str(i).strip() for i in (ids if isinstance(ids, list) else [ids] if ids else [])
              if str(i).strip()]
    if not wanted:
        raise Refused("Give the id of each proposal they refused. Nothing was changed.")
    unknown = [i for i in wanted if i not in mine]
    if unknown:
        raise Refused(f"Nothing of theirs waits under {', '.join(unknown)}. Nothing was changed.")
    for one in wanted:
        waiting.settle(desk.project, one, waiting.DROPPED, "they refused it")
    return Done(f"DROPPED: {', '.join(wanted)} waits no more, and no yes will do it.")


PARTS = (
    Tool("close_card", "Close a card the person no longer wants, or that another card replaces.",
         arguments({"number": TEXT, "why": TEXT,
                    "instead": said(TEXT, "the card that stays in its place, if one does")},
                   ["number", "why"]), close_card, writes=True),
    Tool("withdraw_requirement",
         "Record that a requirement will not be done, with nothing in its place. One that another "
         "replaces is `take_out` `do: replaced` when that other is written already, and "
         "`requirement` `do: propose` with `replaces` when it is not.",
         arguments({"number": NUMBER, "why": TEXT,
                    "replaced": said(TEXT, "only when it had replaced another: `restore` or "
                                           "`none`, as they decided")},
                   ["number", "why"]), withdraw_requirement,
         writes=True),
    Tool("mark_replaced",
         "Mark a requirement as replaced by another that is written already. It writes no text: "
         "the old one keeps its own and stops being in force.",
         arguments({"number": said(NUMBER, "the one that stops being in force"),
                    "by": said(NUMBER, "the one that takes its place")},
                   ["number", "by"]), mark_replaced, writes=True),
    Tool(
    "take_back",
    "Take back what this person handed over, when they say to leave it, that it is no longer "
    "needed or to forget it. Give the id of each hand-over (`look` lists them); without an id "
    "nothing is taken back and the list comes back. What has begun is stopped where it can be, "
    "and the answer says which it was: say it plainly and never say it is taken back without "
    "calling this.",
    arguments({
        "ids": said(TEXTS, "the id of each hand-over to take back, as `look` lists it")}),
    take_back, writes=True),
    Tool("drop_proposal",
         "Drop what you kept for their yes, when they refuse it (\"no\", \"forget it\"): the id of "
         "each. A later yes never does it.",
         arguments({"ids": said(TEXTS, "the ids they refused, S…")}, ["ids"]), drop_proposal,
         writes=True),
    Tool("reopen_delivery",
         "Ask again whether a delivery works, when it was closed by mistake.",
         arguments({"what": said(TEXT, "the requirement's number, or the delivery as it was "
                                       "told"), "why": TEXT}, ["what", "why"]),
         reopen_delivery, writes=True),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('take_out', 'Take something out of force.', {
    'card': ('close_card', 'a card nobody wants any more'),
    'requirement': ('withdraw_requirement', 'a requirement that will not be done'),
    'replaced': ('mark_replaced', 'a requirement another one replaces'),
    'handed_over': ('take_back', 'what was handed over or agreed, when they say to leave it'),
    'proposal': ('drop_proposal', 'what you kept for their yes and they refused'),
    'delivery': ('reopen_delivery', 'ask again whether a delivery works, closed by mistake'),
})
