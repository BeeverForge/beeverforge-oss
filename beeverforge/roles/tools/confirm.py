"""The tool `confirm` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles import waiting
from beeverforge.roles.tool import (  # noqa: F401
    NUMBER,
    TEXT,
    TEXTS,
    YES_OR_NO,
    Act,
    Done,
    Refused,
    Tool,
    arguments,
    said,
)


def _why_not(desk, row) -> str:
    """Why `row` cannot be done by this turn's yes, or "" when it can."""
    if (row is None or row.get("person") != desk.person
            or row.get("conversation") != desk.conversation):
        return "nothing of theirs waits under that id here"
    if row.get("state") != waiting.WAITS:
        return f"it was {row.get('state')} already"
    if not row.get("shown"):
        return "they have not heard it: the words of this turn that proposed it did not reach them"
    at = desk.answering().at
    if at is not None and at.timestamp() <= float(row.get("shown_at") or 0):
        return "their message was written before they heard it: ask them"
    if row.get("message") == desk.turn:
        return "it was proposed in this very turn: only a later message of theirs can agree to it"
    return ""


def confirm(desk, which) -> Done:
    """Their yes to what the role kept, id by id: each written by the very function `write` calls,
    each answering for itself, one that fails kept as it was and tried again by the next call."""
    from beeverforge.roles.product_tools import write_requirement

    desk.answering()        # …or the refusal: no message of theirs began this turn
    ids = list(dict.fromkeys(str(i).strip() for i in (which if isinstance(which, list) else [which])
                             if str(i).strip()))
    if not ids:
        raise Refused("Give the id of each thing they agreed to. Nothing was done.")
    out, acts = [], []
    for one in ids:
        row = waiting.get(desk.project, one)
        if why := _why_not(desk, row):
            out.append(f"{one}: NOT DONE, {why}.")
            continue
        try:
            done = write_requirement(desk, **row["draft"])
        except Refused as no:
            out.append(f"{one}: FAILED, and it stays kept as it was: {no}")
            continue
        acts += done.acts
        if any(a.written or a.unchanged for a in done.acts):
            waiting.settle(desk.project, one, waiting.DONE, "written")
            out.append(f"{one}: DONE. {done.text.removeprefix('DONE, ')}")
        else:
            out.append(f"{one}: FAILED, and it stays kept as it was; calling this again tries "
                       f"again. {done.text}")
    return Done("\n\n".join(out), tuple(acts))


PARTS = (
    Tool("confirm",
         "Their yes to what you kept for them: the id of each thing they agreed to, one or several "
         "(\"yes to both\", \"the first and the third\"). Each is written exactly as it is kept, "
         "in their name, and answers for itself; one that fails stays kept and is tried again by "
         "calling this again. A question, a doubt, a condition or a \"later\" is no yes.",
         arguments({"which": {"type": "array", "items": TEXT, "description":
                              "the ids they agreed to, S…"}}, ["which"]), confirm,
         writes=True),
)

#: What the role reads of it: its name, what it is for.
GROUP = None
