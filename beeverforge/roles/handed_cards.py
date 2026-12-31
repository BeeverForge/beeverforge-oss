"""WHAT THE PRODUCT ROLE HANDS TO THE TECH LEAD WHERE THE TECH LEAD WRITES THE CARDS (ADR-0061).

THE ROLE SPEAKS BUSINESS LANGUAGE, AND A CARD IS TECHNICAL. A fault, a small change, a card that is
wrong: the role hands what the person said, in their own words, and what it found, to the Tech Lead
(`hand_over` `do: hand`), who writes the work in the background (`techlead_orders.py`): durable,
told at its end, never twice (`handing.py`). EACH HAND-OVER IS STARTED IN THE TOOL, under an id of
its own, and is one row (`outbox.py`). WHAT A PERSON DECIDES ABOUT A CARD STAYS THE ROLE'S: its
place in the queue, stopping it, withdrawing it, what it waits for.
"""

from __future__ import annotations

from beeverforge.contracts.project import ADJUST_INSTRUCTION_CHARS
from beeverforge.contracts.refs import ref_label
from beeverforge.observability.limits import cut
from beeverforge.roles import handing, outbox
from beeverforge.roles.desk import Desk
from beeverforge.roles.tool import (
    Act,
    Done,
    Refused,
)

#: How much of what the person said, and of what the role found, is handed over.


def hand_to_the_tech_lead(desk: Desk, what_they_said: str, what_you_found: str = "",
                          fault: bool = False, requirement_number: int = 0, card: str = "",
                          build: bool = False) -> Done:
    """The Tech Lead writes the work, now when the role may do it alone, else shown first. NO
    CARD'S TEXT PASSES THROUGH HERE: the words, what was found, the requirement or card."""
    from beeverforge.product import breaking, existing_cards
    from beeverforge.roles import product_tools as pt
    from beeverforge.roles.product_memory_tools import on_record_or_nothing, with_the_record

    words = str(what_they_said or "").strip()
    if not words:
        raise Refused("Say what they asked for, in their own words. Nothing was handed over.")
    found = str(what_you_found or "")
    if max(len(words), len(found)) > ADJUST_INSTRUCTION_CHARS:
        raise Refused(f"Too long: their words are {len(words)} characters and what you found "
                      f"{len(found)}, each at most {ADJUST_INSTRUCTION_CHARS}. Keep what the Tech "
                      f"Lead cannot find itself. Nothing was handed over.")
    number = int(requirement_number or 0)
    # THE FAULT OF A DELIVERY THAT DID NOT WORK IS ITS REQUESTER'S TO REPORT, whoever may agree
    linked = pt._a_delivery_that_did_not_work(desk, number) if fault else None
    if linked is None or not linked[1]:
        pt._may(desk, "hand_over")
    if fault:
        pt._not_the_fault_already_filed(desk, number)
    requirement = pt._requirement(desk, number) if number else None
    if requirement is not None and requirement.status != "accepted":
        raise Refused(f"REQ-{number:04d} is {requirement.status}, not agreed: its cards are "
                      f"written after the person agrees to it. Nothing was handed over.")
    ref, started = _the_card(desk, card)
    if ref and not number:
        number = pt._cited(next(t for t in pt._board(desk, fresh=False)
                                if str(t.number) == ref)) or 0
    more = (on_record_or_nothing(desk, pt._join([words, what_you_found])) if (
        fault or not (number or ref)) else "") + (existing_cards.said_by_the_hand_over(
            desk.module(), number) if not ref else "")
    order = {"said": words, "found": str(what_you_found or "").strip(), "fault": bool(fault),
             "requirement": number, "card": ref, "started": started, "build": bool(build),
             "linked": linked[0] if linked else "", "by": desk.person,
             "asked_in": desk.conversation, "turn": desk.turn, "language": desk.language or "",
             "channel": desk.conversation, "asked_at": str(desk.answering().at or "")}
    order = {**order, "id": handing.order_id(), "actor": desk.person}
    # ONE REQUIREMENT, ONE PREPARATION AT A TIME (person.md P3): the ENGINE decides, not the role
    got = breaking.hand_over_now_or_wait(desk.project, number, order)
    if got == "waits":
        return with_the_record(Done(f"ACCEPTED, with the id {order['id']}. Applied once "
                                    f"REQ-{number:04d}'s work, being prepared now, ends."), more)
    if got != outbox.BEGUN:
        raise Refused("The Tech Lead could not be reached, so nothing was handed over. Say so: "
                      "asking again tries again.")
    done = Done(
        f"HANDED OVER, with the id {order['id']}. The Tech Lead writes the work in the "
        "background, and the person is told here when it is ready. Do not say anything is "
        "written yet.")
    return with_the_record(done, more)


def _the_card(desk: Desk, card: str) -> tuple[str, bool]:
    """`(the card, whether the factory took it up already)`: refused when it cannot be corrected or
    followed by one; one being built is never changed under the builder."""
    from beeverforge.roles import product_tools as pt
    from beeverforge.roles.open_questions import held_by_a_question

    ref = str(card or "").strip().lstrip("#")
    if not ref:
        return "", False
    found = next((t for t in pt._board(desk, fresh=False) if str(t.number) == ref), None)
    if found is None:
        raise Refused(f"There is no card {pt._ref(ref)} on this board. Nothing was handed over.")
    if str(found.state or "") == "closed":
        raise Refused(f"{pt._ref(ref)} is closed, and what a closed card says is what was decided "
                      f"then. What is wanted now is a card of its own: hand over what they want "
                      f"without `card`. Nothing was handed over.")
    if held := held_by_a_question(desk, ref):
        raise Refused(f"{held} Nothing was handed over.")
    taken = desk.module(fresh=True)._taken_up(
        ref, (found.column or "").strip(), language=getattr(desk.project, "language", None) or "en")
    return ref, taken is not None


def _on(order: dict) -> str:
    """What a hand-over is on, as a person reads it."""
    if order.get("card"):
        return ref_label(order["card"])
    if order.get("requirement"):
        return f"REQ-{int(order['requirement']):04d}"
    return cut(" ".join(str(order["said"]).split()), 60)


def take_back(desk: Desk, ids: list | None = None) -> Done:
    """WHAT THIS PERSON HANDED OVER, taken back: by the id of each; without one it lists what can
    be. A row not begun ends there; one that has begun is stopped where it can be (what it wrote
    that nobody took up comes out of the board and the queue), and the answer says which."""
    from beeverforge.roles import prepared

    mine = [r for r in outbox.rows(desk.project) if r.get("actor") == desk.person
            and r.get("conversation") == desk.conversation
            and r.get("state") in (outbox.BEGUN)]
    if not mine:
        raise Refused("There is nothing of theirs to take back: nothing was handed over that "
                      "waits, is kept or has begun. Nothing was changed.")
    wanted = [str(i).strip() for i in (ids if isinstance(ids, list) else [ids] if ids else [])
              if str(i).strip()]
    if not wanted:
        return Done("NOTHING WAS TAKEN BACK: give the id of each one to take back. What can be "
                    "taken back:\n" + "\n".join(listing(r) for r in mine))
    unknown = [i for i in wanted if i not in {r["id"] for r in mine}]
    if unknown:
        raise Refused(f"No hand-over of theirs has the id {', '.join(unknown)}. Nothing was "
                      "changed. What can be taken back:\n" + "\n".join(listing(r) for r in mine))
    mine = [r for r in mine if r["id"] in wanted]
    stopped, begun, acts = [], [], []
    for row in mine:
        on = _on(row["order"]) if row.get("order") else ""
        if row["state"] == outbox.BEGUN and not row.get("held_by"):
            about = str((row.get("order") or {}).get("card") or "")     # …there before it: it stays
            taken = prepared.take_back(
                desk.project, [ref for ref in (
                    *prepared.written_of(desk.project, f"handed-{row['id']}"),
                    *prepared.written_of_requirement(desk.project, row)) if ref != about],
                by=desk.person, why="they took it back")
            outbox.let_go(desk.project, row["id"], "taken back after it had begun")
            begun.append(taken)
            acts.append(Act("take_back_begun", on, True, "It had begun: stopped where it could "
                            f"be ({len(taken)} card(s) it wrote were taken out)."))
        else:       # due, or kept behind its breakdown (`breaking.wait_behind`): it never began
            outbox.let_go(desk.project, row["id"], "taken back before it began")
            stopped.append(row["id"])
            acts.append(Act("take_back", on, True, "It had not begun: it ended there."))
    said = []
    if stopped:
        said.append(f"{len(stopped)} of it had not begun, and ended there.")
    if begun:
        said.append(f"{len(begun)} had begun: what it wrote that nobody took up was taken out "
                    "of the board and the queue, and what the Tech Lead was already doing cannot "
                    "be stopped. Say that plainly.")
    return Done(" ".join(said), tuple(acts))


def listing(row: dict) -> str:
    """One hand-over as the role is told it: its id, its state, and what it is about."""
    order = row.get("order") or {}
    said = cut(" ".join(str(order.get("said") or "").split()), 80)
    return f"- {row['id']} [{row.get('state')}] {_on(order) if order else ''}: {said}"


# ── shown, and done on their yes ────────────────────────────────────────────────────────────────


