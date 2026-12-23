"""WHAT A CHANGE DOES TO THE CARDS A REQUIREMENT ALREADY HAS (person.md V1, seventh run).

A change handed over on a requirement whose cards exist already (queued, open, not started) used to
reach only the cards the Tech Lead wrote NEW: the two queued ones kept saying "5" while the person
was told nothing would be built with it. Here the Tech Lead's step is given what it needs to act on
EACH existing card, and every card has a receipt:

  corrected     its text and criteria written through the card's own door (`correct_card`)
  taken out     a card that cannot be corrected goes OUT of the queue, with a note on the card
                saying why (`not_corrected`), so it is never left queued with the old rule
  building      a card the factory took up is never changed under the builder: a note on the card
                says the change follows as its own card

Nothing here reads what a person wrote: the cards come from the board, their standing from the
queue and the board's columns, and the receipts are the platform's own sentences (`RECEIPT`).
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging

log = logging.getLogger("beeverforge.roles")

#: What every receipt's sentence begins with: what the news reads back, never anything else.
RECEIPT = "Receipt: "

QUEUED, OPEN, BUILDING = "in the queue", "in the backlog, not started", "being built"


#: What each turn has read of a card, in the turn's own home: the text its change is written into.
READ = "cards_read.jsonl"


def has_read(desk, card) -> None:
    """This turn was given `card` whole, as it is written now (`only_over_what_it_read`)."""
    from beeverforge.roles.desk import _append

    if getattr(desk, "home", None):         # …a desk with no place of its own writes on no card
        _append(desk.home / READ, {"turn": desk.turn, "card": str(card.number),
                                   "text": _as_it_is(card)})


def _criteria(found) -> list[str]:
    from beeverforge.product.authoring import change_criteria

    return change_criteria(found.body or "", [])[1]


def has_read_the_criteria(desk, found, given=None) -> None:
    """This turn was given what REQ-`found` says must be true, or is writing it (`given`)."""
    from beeverforge.product.authoring import _one_line
    from beeverforge.roles.desk import _append

    if getattr(desk, "home", None):
        on = f"REQ-{int(found.number)}"
        says = (_criteria(found) if given is None else
                [_one_line(c) for c in given if str(c).strip()])
        _append(desk.home / READ, {"turn": desk.turn, "card": on, "text": says})
        if given is None:
            _append(desk.home / READ, {"turn": desk.turn, "card": on + DECIDED,
                                       "text": decided_on(found.body or "")})


#: The rows of what a turn has read of a requirement's decisions, beside those of its criteria.
DECIDED = " decided"
#: What stands in a row between a decision and the wording it replaced (`authoring`).
_AND_WAS = " — "


def decided_on(text: str) -> list[str]:
    """Every decision in a requirement's register, as it reads."""
    from beeverforge.product.corpus import decision_cells

    return [" ".join(said.split()) for _day, said, _who in decision_cells(text)]


def not_known(text: str, known) -> list[str]:
    """The decisions of the register that are not `known`. One that ends in `_AND_WAS` was written
    by the turn itself, and its row keeps after it the wording it replaced; any other is known
    whole, or somebody else's that only begins like it would pass for read."""
    return [d for d in decided_on(text) if not any(
        d == k or (k.endswith(_AND_WAS) and d.startswith(k)) for k in known)]


def the_decisions_it_read(desk, found, decision: str) -> list[str]:
    """The decisions of the requirement beside which `decision` is written, all of them read by this
    turn. A DECISION IS WRITTEN BESIDE THE ONES THAT ARE THERE: of two people who
    decided at the same moment, the second one's row said, in words that person never used, that
    the rule the first had just changed still held, as the role had read it before; and the first
    was asked three times for what they had decided. RAISES the refusal, with the ones not read."""
    from beeverforge.roles.desk import _append, _rows
    from beeverforge.roles.tool import Refused

    on = f"REQ-{int(found.number)}" + DECIDED
    read = [one for row in _rows(desk.home / READ)
            if row.get("turn") == desk.turn and row.get("card") == on for one in row["text"]]
    if unread := not_known(found.body or "", read):
        has_read_the_criteria(desk, found)
        raise Refused(
            "Nothing was written: it was decided on before, and you had not read this in this "
            "message. Say only what is decided now, and nothing that these changed, and call "
            "again. Decided:\n\n" + "\n".join(f"- {one}" for one in unread)
            + "\n\nWhat must be true, as it is now:\n\n"
            + ("\n".join(f"- {c}" for c in _criteria(found)) or "(nothing yet)"))
    own = " ".join(decision.split())
    own = [own, own + _AND_WAS]
    _append(desk.home / READ, {"turn": desk.turn, "card": on, "text": own})
    return [*read, *own]


def the_criteria_it_read(desk, found, given) -> list[str]:
    """What the whole list `given` is written INSTEAD OF: the criteria of the requirement as it is,
    which this turn has read. THE SAME RULE AS A CARD'S (`only_over_what_it_read`): two
    people decided on one requirement, the second list was written from what that conversation had
    read before, and the first one's criterion was back as it had been, with both told that theirs
    was recorded. RAISES the refusal, with the list as it stands."""
    from beeverforge.product.authoring import _MUST_SECTION
    from beeverforge.roles.desk import _rows
    from beeverforge.roles.tool import Refused

    now, on = _criteria(found), f"REQ-{int(found.number)}"
    if not _MUST_SECTION.search(found.body or ""):      # said, never written nowhere
        raise Refused(f"Nothing was written: {on} has no section that says what must be true. "
                      "Record the decision without `must_be_true`.")
    read = [row["text"] for row in _rows(desk.home / READ)
            if row.get("turn") == desk.turn and row.get("card") == on]
    if read[-1:] != [now]:
        has_read_the_criteria(desk, found)
        raise Refused(
            "Nothing was written: `must_be_true` is the WHOLE list, and you had not read it as it "
            "is now. This is what must be true. Keep what this decision does not change, and call "
            "again:\n\n" + ("\n".join(f"- {c}" for c in now) or "(nothing yet)"))
    has_read_the_criteria(desk, found, given)
    return now


def _as_it_is(card) -> str:
    said = [" ".join(str(x or "").split()) for x in (card.title, getattr(card, "body", ""))]
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()


@contextlib.contextmanager
def only_over_what_it_read(desk, ref: str, asked: dict | None = None):
    """ONE CHANGE OF A CARD AT A TIME, AND ONLY BY A TURN THAT READ IT AS IT IS NOW.

    SEEN IN USE: two people asked for a change of one card in the same minute. Each was
    written by a turn of its own, from the card as that turn had read it, and the criteria are
    written whole: the second took the first one off the card, seconds after its person had been
    told that it was there. A turn that read the card before somebody else's change writes nothing:
    it is given the card as it stands, and writes its own change into that. What it writes itself
    it has read. What changed is kept, for whoever `asked` (`card_changes`)."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product import action_sessions, card_changes
    from beeverforge.roles.desk import _rows
    from beeverforge.roles.product_tools import _board
    from beeverforge.roles.running import one_turn_at_a_time
    from beeverforge.roles.tool import Refused

    def now():
        return next((t for t in _board(desk) if str(t.number) == ref), None)

    with one_turn_at_a_time(desk.shelf / "cards" / ref):
        card = now()
        if card is None:
            raise Refused(f"There is no card {ref_label(ref)} on this board. Nothing was changed.")
        read = [row["text"] for row in _rows(desk.home / READ)
                if row.get("turn") == desk.turn and row.get("card") == ref]
        if read[-1:] != [_as_it_is(card)]:
            has_read(desk, card)
            raise Refused(
                f"Nothing was changed: you had not read {ref_label(ref)} as it is now"
                + (", and something was written on it since you did" if read else "") + "."
                + card_changes.last_asked(desk.project, ref, asked)
                + " This is what it says. Keep what is not yours to change, write your change "
                f"into it, and call again:\n\n{card.title}\n\n{card.body or ''}")
        yield card
        old, was = card, _as_it_is(card)
        try:
            card = now()
        except Exception as exc:  # noqa: BLE001 — IT IS WRITTEN: said as refused, it was denied
            log.warning("BEEVERFORGE_CARD_NOT_READ_AFTER_ITS_WRITE card=%s (%s)", ref,
                        str(exc)[:160])
            card = None
        if card is not None:
            has_read(desk, card)
            card_changes.keep(desk, ref, old, card, asked)
        if card is None or _as_it_is(card) != was:
            action_sessions.the_text_changed(desk.project, ref)


def of_the_requirement(module, number: int) -> list[tuple[object, str]]:
    """`(card, where it stands)` for each open card that executes REQ-`number`. RAISES when the
    board cannot be read: the caller says so, never "there are none"."""
    from beeverforge.product import queueing
    from beeverforge.product.module import _cited_requirement

    rows, error = module._read_board(whole=True)
    if error:
        raise RuntimeError(str(error))
    out = []
    for card in rows:
        if str(card.state or "") == "closed" or _cited_requirement(card.body or "") != int(number):
            continue
        ref = str(card.number)
        if module._taken_up(ref, (card.column or "").strip(), language="en") is not None:
            out.append((card, BUILDING))
            continue
        seen = queueing.where(module, [ref])      # UNREAD IS NEVER "not in the queue"
        if seen is None:
            raise RuntimeError(f"the queue could not be read for #{ref}")
        out.append((card, QUEUED if seen[ref][1] == queueing.QUEUE else OPEN))
    return out


def it_is_about(project, order: dict) -> list[str]:
    """The cards a hand-over is about, there before it: its own, or the open ones of its
    requirement. NEVER RAISES: unread, it answers none."""
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    if order.get("card"):
        return [str(order["card"])]
    if not order.get("requirement"):
        return []
    module = ProductModule(project, via="api")
    try:
        return [str(card.number) for card, _where in of_the_requirement(
            module, int(order["requirement"]))]
    except Exception as exc:  # noqa: BLE001 — the fact then says that it was not read
        log.warning("BEEVERFORGE_ROLE_EXISTING_CARDS_UNREAD req=%s: %s", order["requirement"],
                    str(exc)[:200])
        return []
    finally:
        engine.release(module)


def listing(module, number: int) -> str:
    """The existing cards of the requirement, each with where it stands, for the Tech Lead's turn
    and for the role's answer; "" when there are none, and said as unread when it could not be."""
    from beeverforge.contracts.refs import ref_label

    try:
        cards = of_the_requirement(module, number)
    except Exception as exc:  # noqa: BLE001 — said as unread, never as "none"
        log.warning("BEEVERFORGE_ROLE_EXISTING_CARDS_UNREAD req=%s: %s", number, str(exc)[:200])
        return "Its existing cards could not be read just now, which is not the same as none."
    return "\n".join(f"- {ref_label(c.number)} [{where}] {c.title}" for c, where in cards)


def said_by_the_hand_over(module, number: int) -> str:
    """What the hand-over tool answers about the cards the requirement has already: which, and what
    is done to each, which is the receipt each will have."""
    if not number:
        return ""
    cards = listing(module, number)
    return ("" if not cards else
            "\n\nIts cards that exist already (the Tech Lead acts on each one the change touches; "
            "each gets a receipt and a note on the card, and the receipts are what the person is "
            "told): a card in the queue or the backlog is corrected, or, when it "
            "cannot be, taken out of the queue; a card being built is not changed, and the change "
            "follows as its own card. Until then those cards still say what they said:\n" + cards)


def told_to_the_tech_lead(module, number: int) -> str:
    """The cards of the requirement, for the turn that writes the change."""
    cards = listing(module, number) if number else ""
    return ("" if not cards else
            "The cards of this requirement that exist already. EACH ONE THE CHANGE TOUCHES is yours"
            " to act on, or it stays saying the old rule: `correct_card` (with `card`) while "
            "nobody started it; `not_corrected` (with `card`) when it cannot be corrected, which "
            "takes it out of the queue, or, for one being built, says on it that the change "
            "follows as its own card, which you then write with `write_cards`:\n" + cards)


def receipts(results) -> list[str]:
    """The receipts of the existing cards, as the step kept them."""
    return [str(r.detail) for r in results or ()
            if str(getattr(r, "detail", "")).startswith(RECEIPT)]


def receipts_fact(results, project=None, number: int = 0) -> str:
    """For the news: what happened to each existing card, as its receipt says — and, read from the
    board, each open card of REQ-`number` that has NO receipt: it still says what it said."""
    got = receipts(results)
    said = "" if not got else " Receipts, card by card: " + " ".join(got)
    if not number or project is None:
        return said
    from beeverforge.product import engine
    from beeverforge.product.module import ProductModule

    module = ProductModule(project, via="api")
    try:
        left = [f"#{c.number} [{where}] {c.title}"
                for c, where in of_the_requirement(module, number)
                # ITS OWN RECEIPT: one that names it among the lines of another card is not its
                if not any(one.startswith(f"{RECEIPT}#{c.number} ") for one in got)]
    except Exception as exc:  # noqa: BLE001 — unread is said as unread
        log.warning("BEEVERFORGE_ROLE_EXISTING_CARDS_UNREAD req=%s: %s", number, str(exc)[:200])
        return said + " The requirement's other cards could not be read just now."
    finally:
        engine.release(module)
    return said + ("" if not left else " Not acted on, so still saying what they said before "
                   "the change: " + "; ".join(left) + ".")


def _belongs(work, ref: str, correcting: bool = False):
    """`(card, where)` when `ref` is an open card of the requirement this work is about. Its text is
    corrected only for someone who may change the product (`correcting`)."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.module import may_act
    from beeverforge.roles.tool import Refused

    if correcting and not may_act(work.project, work.actor):
        raise Refused("Only someone who may change the product has the other cards of a "
                      "requirement corrected; this person may not. Nothing was changed.")
    number = int(work.order.get("requirement") or 0)
    want = canonical_ref(ref).lstrip("#")
    try:
        cards = of_the_requirement(work.module, number)
    except Exception as exc:  # noqa: BLE001 — never acted on from a read that failed
        raise Refused(f"The board or the queue could not be read just now ({str(exc)[:120]}). "
                      f"Nothing was changed.") from exc
    for card, where in cards:
        if str(card.number) == want:
            return card, where
    return None


def after_a_correction(work, desk, ref: str) -> None:
    """The note on a card whose text was just written for a change a person asked."""
    from beeverforge.product import card_changes
    from beeverforge.roles import outbox, techlead_tools

    # …and the change is on this card now, whatever is still to be told (`breaking.on_its_way`)
    row = outbox.get(work.project, str(work.order["id"])) or {}
    if row.get("state") == outbox.BEGUN:
        outbox.move(work.project, row["id"], outbox.BEGUN,
                    written=[*(row.get("written") or ()), ref])
    techlead_tools._noted(desk, ref, card_changes.note(work.project, ref, work.order))


def not_corrected(work, desk, card: str, because: str):
    """A card the change touches that cannot be corrected: out of the queue (never left queued with
    the old rule), or, one being built, only noted. A note on the card, and a receipt."""
    from beeverforge.contracts.refs import ref_label
    from beeverforge.product.authoring import WriteResult
    from beeverforge.roles import techlead_tools
    from beeverforge.roles.tool import Act, Done, Refused

    found = _belongs(work, card)
    if found is None:
        raise Refused(f"{ref_label(card)} is not an open card of this requirement. Nothing was "
                      f"changed.")
    one, where = found
    on, why = ref_label(one.number), " ".join(str(because).split())[:300]
    if not why:
        raise Refused("Say why it cannot be corrected: it goes on the card. Nothing was changed.")
    said = " ".join(str(work.order.get("said") or "").split())[:300]
    if where == BUILDING:
        sentence = (f"{on} is being built, so it is not changed: the change follows as its own "
                    f"card.")
    else:
        got = (work.module.unqueue([str(one.number)], actor=work.actor)[0]
               if where == QUEUED else None)
        if got is not None and not got.ok:
            sentence = (f"{on} could NOT be taken out of the queue ({got.detail or 'refused'}): it "
                        f"is still in it and still says what it said before the change.")
        else:
            sentence = (f"{on} could not be corrected, so it was taken out of the queue"
                        if where == QUEUED else f"{on} could not be corrected and is not in the "
                        "queue") + ": it says what it said before the change."
    asked = techlead_tools._noted(desk, str(one.number), f"A change was asked on REQ-"
                                  f"{int(work.order.get('requirement') or 0):04d}: “{said}”. "
                                  f"{sentence} Why: {why}")
    work.keep([WriteResult(ok=True, front=f"{on} {one.title}", detail=RECEIPT + sentence + asked)])
    return Done(sentence + asked, (Act("not_corrected", on, True, sentence),))
