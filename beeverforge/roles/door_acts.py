"""THE ACTS ONLY A SESSION STAGES, performed by their own executors over the module's verbs (#1276,
ADR-0061).

ONE ROW OF THE CLASSIC TABLE, AND NOTHING BESIDE IT. Every kind the classic role stages is performed
by its classic executor, as it is. Seven acts have none that fits: the classic first yes opens an
"official card" and stages a second yes, the classic second yes starts the classic breakdown, and an
answer to a delivery, to a release, to a card that stopped or about somebody outside was never a
staged proposal there. They are entries of kind `session`, `act` saying which, in the same staging
record, under the same key, gated and performed by the same `confirm.confirm`
(`_EXECUTORS["session"]`); a person's yes takes one road whatever it is a yes to.

WHO MAY IS ASKED TWICE, AND NEVER AFTER A WRITE: before the act is shown (`door.ask`, through
`confirm._may_say_yes`) and again by `perform`, before its first write. An act inside several under
one yes is asked there only: a requirement was written on a second admin's yes and its agreement
refused a moment later, for a rule that was known before either.

EACH ACT SAYS WHAT IT DID FROM WHAT IT WROTE: its sentence and its rows are built as it goes, so a
part that fails after another landed is said as that, and nothing is raised after a write.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from beeverforge.contracts.refs import ref_label
from beeverforge.roles.door_says import say

log = logging.getLogger("beeverforge.roles")


@dataclass(frozen=True)
class SessionAct:
    """One act: `refused` why their yes may not do it ("" when it may), `perform` the write."""

    refused: Callable[..., str]
    perform: Callable[..., tuple[str, list[dict]]]


def refused(project, entry: dict, user: str, *, via: str, module=None) -> str:
    """Why `user`'s yes may not perform `entry`, or "": asked before it is shown, before a yes is
    taken and before the first write."""
    from beeverforge.product.module import ProductModule

    return str(ACTS[str(entry["act"])].refused(
        project, entry, user, via=via, module=module or ProductModule(project, via=via)) or "")


def perform(project, entry: dict, *, module, user: str, lang) -> str:
    """Do it: the classic executors' contract (`confirm._EXECUTORS`). The sentence a person reads,
    carrying what was performed, card by card."""
    from beeverforge.product import confirm

    no = refused(project, entry, user, via=getattr(module, "_via", "api"), module=module)
    if no:
        return confirm.Refused(no)
    said, rows = ACTS[str(entry["act"])].perform(project, entry, module=module, user=user,
                                                 lang=lang)
    stands = any(r["written"] or r["unchanged"] for r in rows)
    known = stands or isinstance(said, confirm.Unread)      # …or neither done nor refused
    return confirm._with_performed(said if known else confirm.Refused(said), rows)


def _row(act: str, on: str, said: str, *, written: bool = True, unchanged: bool = False) -> dict:
    return {"act": act, "card": on, "written": bool(written and not unchanged),
            "unchanged": bool(unchanged), "said": said}


def _req(number: object) -> str:
    return f"REQ-{int(number):04d}"


def _may_agree(project, entry, user, *, via, module) -> str:
    from beeverforge.product.module import may_act, unauthorized_message

    return "" if may_act(project, user, via=via) else unauthorized_message(project)


# ── a proposal: its terms, its cards, the queue ─────────────────────────────────────────────────

def _only_asks(project, entry, user, *, via) -> bool:
    """Whether this is the request of one who may not agree, given in their own name, with nothing
    to build in it: it is recorded as proposed and waits for one who may (record 0061)."""
    from beeverforge.product.module import may_act
    from beeverforge.product.speaker import is_guest

    return (bool(user) and not is_guest(user) and not may_act(project, user, via=via)
            and str(entry.get("by") or "") == user and not entry.get("cards")
            and not entry.get("queue"))

def _proposal_refused(project, entry, user, *, via, module) -> str:
    """May they agree at all, and is the agreement THEIRS (`module._not_the_requester`): asked of
    the proposal before it is written, where the module asks it of the requirement after. One who
    may not agree may still have their own request recorded (`_only_asks`): it builds nothing."""
    from beeverforge.product.module import _not_the_requester

    if _only_asks(project, entry, user, via=via):
        return ""

    asked = entry.get("by")
    if entry.get("revises"):
        # ITS NEW TEXT IS STILL THE REQUEST OF WHOEVER ASKED FOR IT
        asked = getattr(module.context().corpus.by_number(int(entry["replaces"])), "asked_by", "")
    return _may_agree(project, entry, user, via=via, module=module) or _not_the_requester(
        getattr(project, "product", None), actor=user, requester=str(asked or ""),
        language=getattr(project, "language", None), project=project)


def _do_the_proposal(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    """The requirement written, agreed, its cards on the board and in the queue: each by the verb
    the classic yes and the session's own tools write with, in that order, and each told whatever
    became of the next. THE SHELF KEEPS HOW FAR IT GOT, so a proposal shown again after an
    agreement that did not land is not written a second time."""
    from beeverforge.product import confirm
    from beeverforge.roles import places
    from beeverforge.roles.desk import Shelf

    shelf, number = Shelf(places.shelf(project), project), int(entry["proposal"])
    kept = shelf.proposals().get(number) or {}
    title, rows = str(entry["title"]), []
    written = int(kept.get("requirement") or 0)
    if kept.get("agreed_by"):
        on = _req(written)
        said = say("agreed", lang, n=written, title=title)
        return said, [_row("accept", on, said, unchanged=True)]
    asks = _only_asks(project, entry, user, via=getattr(module, "_via", "api"))
    if not written:
        made = module.propose(_drafted(entry), actor=user, asked_by=str(entry.get("by") or user),
                              date=datetime.now(UTC).strftime("%Y-%m-%d"),
                              source="a conversation with the product owner", compare=False,
                              agreed=not asks,
                              **confirm._on_own_behalf(module.propose, asks),
                              **confirm.as_read(module.propose, entry),
                              **confirm._checked(module.propose, entry))
        if not made.ok:
            why = confirm.not_written(made, lang)
            return why, [_row("draft", "", why, written=False)]
        written = int(made.number)
        shelf.settle(number, requirement=written, as_written=made.text)
        rows.append(_row("draft", _req(written), _req(written)))
        if asks:
            from beeverforge.product.module import approvers_of

            _the_intake_is_filed(project, entry, said=f"{_req(written)} written, not agreed")
            return say("requested", lang, n=written, title=title,
                       who=", ".join(approvers_of(project)) or "-"), rows
    else:
        # A SECOND YES AFTER A WRITE THAT DID NOT LAND ITS AGREEMENT: the requirement is there, and
        # agreeing to it is the one verb that reads it
        agreed = module.accept(written, actor=user, as_read=shelf.as_written(number))
        if not agreed.ok:
            said = say("written", lang, n=written, title=title, why=str(agreed.detail or ""))
            return said, [_row("accept", _req(written), str(agreed.detail or ""), written=False)]
    on = _req(written)
    # THE RECEIPT IS MADE FROM WHAT THE COMMIT THAT WENT HOLDS: a text revised on a requirement
    # that was not agreed stays as it was in force, and is not said agreed
    now = module.context(refresh=True).corpus.by_number(written)
    if now is not None and getattr(now, "status", "") not in ("accepted", "implemented"):
        shelf.settle(number, as_written=shelf.as_written(number))
        return say("revised", lang, n=written, title=title), rows
    shelf.settle(number, agreed_by=user)
    _agreed_bookkeeping(project, module, written, title, user)
    _the_intake_is_filed(project, entry, said=f"{on} written and agreed")
    said = [say("agreed", lang, n=written, title=title)]
    rows.append(_row("accept", on, said[0]))
    if entry.get("tech_lead"):
        more, started = _the_work_is_prepared(project, entry, written, user=user, lang=lang)
        return "\n\n".join([*said, more]), [*rows, *started]
    if not entry.get("cards"):
        return "\n\n".join([*said, say("cards.none", lang)]), rows
    module.context(refresh=True)        # the cards read the commit just made
    more, cards = _its_cards(project, entry, written, module=module, user=user, lang=lang)
    return "\n\n".join([*said, *more]), [*rows, *cards]


def _the_work_is_prepared(project, entry, number: int, *, user: str,
                          lang) -> tuple[str, list[dict]]:
    """THE WORK OF AN AGREED REQUIREMENT, started through the one door there is (the workflow of
    its breakdown, under its id), never inside the person's turn: their reply comes back at once.
    A start that cannot be made is said, and kept where the requirement is shown (`owed`), and
    asking for it again is one word (`hand_over` `do: prepare`)."""
    from beeverforge.product import breaking
    from beeverforge.roles import outbox, owed

    queue = bool(entry.get("queue", True))
    # OWED BEFORE IT IS STARTED: a worker lost between the agreement and the start leaves the work
    # on record (the part with no card) and a ROW IN THE OUTBOX, which the next pump starts
    owed.not_started(project, number, why=say("unanswered", lang))
    row = {
        "kind": outbox.BREAKDOWN, "id": outbox.breakdown_id(project, number), "number": number,
        "actor": user, "conversation": str(entry.get("asked_in") or entry.get("conversation")
                                           or ""),
        "room": str(entry.get("channel") or ""), "requester": str(entry.get("by") or user),
        "language": lang or "", "for_the_tech_lead": str(entry.get("for_the_tech_lead") or ""),
        "build": queue}
    got = outbox.start(project, row)
    if got in ("failed", outbox.LET_GO):
        # TOLD AS NOT MADE: one word asks again, and nothing goes on behind that word
        _half_done(project, f"preparing the work of REQ-{number:04d}", RuntimeError(got))
        why = say("unanswered", lang)
        owed.not_started(project, number, why=why)
        return say("prepared.not_started", lang, n=number, why=why), [
            _row("breakdown", "", why, written=False)]
    if got == "waits":
        owed.not_started(project, number, why=say("prepared.waits", lang, n=number))
        return say("prepared.waits", lang, n=number), [
            _row("breakdown", "", say("prepared.waits", lang, n=number), written=False)]
    how = breaking.RUNNING if (outbox.get(project, row["id"]) or {}).get("running") else (
        breaking.STARTED)
    said = (say("prepared.running", lang, n=number) if how == breaking.RUNNING else
            say("prepared.build" if queue else "prepared", lang))
    # ONE LINE, AND ONLY WHEN THE WORK WAS HANDED OVER: said as not to be built, nothing is told
    return said, ([_row("started", _req(number), said, unchanged=how == breaking.RUNNING)]
                  if queue else [])


def _drafted(entry):
    from beeverforge.product.role import ProductAnswer, RequirementDraft

    why = str(entry["why"])
    if entry.get("decided_by_you"):
        why += ("\n\nDefaults taken while writing this, told to the requester:\n"
                + "\n".join(f"- {d}" for d in entry["decided_by_you"]))
    return ProductAnswer(ok=True, draft=RequirementDraft(
        title=str(entry["title"]), why=why, must_be_true=[str(x) for x in entry["must_be_true"]],
        out_of_scope=[str(x) for x in entry.get("out_of_scope") or ()],
        supersedes=[int(entry["replaces"])] if entry.get("replaces") else []))


def _its_cards(project, entry, number: int, *, module, user, lang) -> tuple[list[str], list[dict]]:
    """The proposal's cards on the board and in the queue, the ones the person read. Checked again
    as they are now: a card one of them waits for may have closed since they were shown."""
    from types import SimpleNamespace

    from beeverforge.roles import owed, product_tools
    from beeverforge.roles.tool import Refused

    checked = False
    of_it = SimpleNamespace(number=number, title=str(entry["title"]), path="")
    try:
        found = module.context().corpus.by_number(number)
        drafts, _warnings = product_tools.checked_cards(project, module, list(entry["cards"]),
                                                        found)
        checked = True
        done = product_tools.file_cards(
            project, module, drafts, found, by=user, requester=str(entry.get("by") or user),
            conversation=str(entry.get("asked_in") or entry.get("conversation") or ""))
    except Refused as no:
        # THE REQUIREMENT STANDS, and what stopped its cards is said: they are written again by
        # the session, which is told all of it
        log.warning("BEEVERFORGE_ROLE_PROPOSAL_WITHOUT_CARDS project=%s req=%s: %s",
                    getattr(project, "name", "?"), number, str(no)[:300])
        if not checked:     # …what was refused later is kept by `file_cards`
            owed.none_written(module, of_it, list(entry["cards"]), refusal=str(no),
                              why=say("cards.refused", lang))
        why = say("cards.none", lang)
        return [say("cards.not", lang, why=why)], [_row("breakdown", "", why, written=False)]
    except Exception as exc:  # noqa: BLE001 — the agreement stands, whatever stopped answering
        # SEEN IN A REVIEW: the documents stopped answering just after the agreement, and the person
        # read "something broke, try again" over a requirement that was written and agreed
        _half_done(project, f"the cards of REQ-{number:04d}", exc)
        unseen = say("unseen", lang, what=say("unseen.cards", lang))
        why = say("unanswered", lang)
        owed.none_written(module, of_it, list(entry["cards"]), why=unseen if checked else why)
        if checked:
            return [unseen], []
        return [say("cards.not", lang, why=why)], [_row("breakdown", "", why, written=False)]
    said, rows, refs = [], [], []
    for one in done.cards:
        rows.append(_row("breakdown", one.on, one.title, written=one.ok, unchanged=one.existed))
        if one.ok:
            refs.append(one.on.lstrip("#"))
        else:
            said.append(say("card.not", lang, title=one.title,
                            why=f": {one.why}" if one.why else ""))
    if refs:
        said.insert(0, say("cards", lang, cards=", ".join(
            f"{o.on} “{o.title}”" for o in done.cards if o.ok)))
        if not entry.get("queue", True):
            return [*said, say("cards.wait", lang)], rows

        try:
            more, done_too = _into_the_queue(project, entry, refs, module=module, user=user,
                                             lang=lang)
        except Exception as exc:  # noqa: BLE001 — the cards are on the board: that is said
            _half_done(project, f"queueing {', '.join(refs)}", exc)
            more, done_too = [say("unseen", lang, what=say("unseen.queue", lang))], []
        return [*said, *more], [*rows, *done_too]
    return said, rows


def _into_the_queue(project, entry, refs: list[str], *, module, user,
                    lang) -> tuple[list[str], list[dict]]:
    """A proposal's cards in the queue, the ones nothing of theirs holds, and who is told."""
    from beeverforge.product import confirm, queueing

    said, rows = [], []

    def queue(cards: list[str]) -> dict:
        return queueing.staged([{"numbers": cards, "place": queueing.ADD, "anchor": ""}],
                               channel="", limit=len(cards))

    # A CARD A PERSON CHECKS BY HAND WOULD BE REFUSED ITS START UNTIL THEY SAY SO: it is not
    # queued now, and what is asked next accepts that AND queues it, with one yes
    held, theirs, waits = _checked_by_hand(module, refs, user, lang)
    ready = [ref for ref in refs if ref not in held]
    if ready:
        queued = confirm._confirm_named_queue(project, queue(ready), module=module, user=user,
                                              lang=lang)
        said.append(str(queued))
        rows += list(getattr(queued, "performed", None) or [])
        try:
            said += told_when_delivered(project, ready, user,
                                        str(entry.get("conversation") or ""), lang)
        except Exception as exc:  # noqa: BLE001 — they are queued: who is told is asked again
            _half_done(project, f"saying who is told of {', '.join(ready)}", exc)
    said += waits
    if theirs:
        after = queue([e["number"] for e, _text in theirs])
        entry["next"] = {"kind": "together", "parts": [*(e for e, _text in theirs), after],
                         "channel": str(entry.get("channel") or ""), "asked_by": user}
        said += [*(text for _e, text in theirs),
                 queueing.ask_to_queue_text(after, module, lang),
                 say("all", lang, n=len(theirs) + 1)]
    return said, rows


def _checked_by_hand(module, refs: list[str], user: str,
                     lang) -> tuple[set[str], list[tuple[dict, str]], list[str]]:
    """Of `refs`: the cards that do not start until whoever asked for them accepts that a person
    checks them by hand; the question for each that is this person's to answer; and what is said of
    the ones that are somebody else's."""
    from beeverforge.product import readiness
    from beeverforge.product.voice import manual_verify_question

    held, theirs, waits, tracker = set(), [], [], module._tracker()
    for ref in refs:
        if not readiness.awaits_acceptance(tracker.get_ticket(ref)):
            continue
        held.add(ref)
        entry, why = module.prepare_manual_verify(ref, actor=user, language=lang)
        if entry is None:
            waits.append(why)
            continue
        entry = {**entry, "number": ref}
        theirs.append((entry, manual_verify_question(ref=ref, criteria=entry["criteria"],
                                                     language=lang)))
    return held, theirs, waits


def ways_here(desk, refs) -> dict[str, list[str]]:
    """`ways_told` for this turn's person here, with the pass they are shown: a card that is
    nobody's to be told of is theirs once their yes sends it back (`_do_another_pass`)."""
    return ways_told(desk.project, refs, desk.person, desk.conversation)


def said_of(ways: dict[str, list[str]], lang) -> str:
    """Who is told, as a sentence for each way."""
    return " ".join(say(way, lang, cards=", ".join(ref_label(r) for r in cards))
                    for way, cards in ways.items())


def told_when_delivered(project, refs, user: str, conversation: str, lang) -> list[str]:
    """WHO THE PLATFORM WILL TELL when each of these cards is delivered, READ FROM THE RECORD that
    makes it happen (`events.requester_of`): here, where somebody else asked, or nobody. A role
    promised "I will tell you when it is done" for cards nobody's conversation was recorded on."""
    ways = ways_told(project, refs, user, conversation)
    return [said_of({way: cards}, lang) for way, cards in ways.items()]


def ways_told(project, refs, user: str, conversation: str) -> dict[str, list[str]]:
    """`{the sentence that says it: the cards}`: `told` (this person, here), `told.others`,
    `told.nobody`."""
    from beeverforge.product import events
    from beeverforge.product.speaker import sealed

    ways: dict[str, list[str]] = {}
    for ref in refs:
        where, who = events.requester_of(project, str(ref))
        way = ("told" if where and where == conversation and who in ("", sealed(user)) else
               "told.others" if where else "told.nobody")
        ways.setdefault(way, []).append(str(ref))
    return ways


def _half_done(project, doing: str, exc: Exception) -> None:
    """NOTHING RAISED AFTER A WRITE UNSAYS IT. What an act writes first stands whatever fails after
    it, and is said. What raised is said as NOT KNOWN where it may have written before it failed."""
    log.error("BEEVERFORGE_ROLE_HALF_DONE project=%s: what came before stands, and %s failed (%s: "
              "%s)", getattr(project, "name", "?"), doing, type(exc).__name__, str(exc)[:200],
              exc_info=True)


def _agreed_bookkeeping(project, module, number: int, title: str, user: str) -> None:
    """What the classic agreement closes behind it: the decisions it answers.
    NEVER RAISES: the agreement stands, and both are read again by their own clocks."""
    from beeverforge.product import confirm

    try:
        confirm._answer_written(project, module, user=user, channel="", where=lambda: (
            f"the accepted requirement {_req(number)}", title))
    except Exception as exc:  # noqa: BLE001
        _half_done(project, f"what follows the agreement of {_req(number)}", exc)


def _the_intake_is_filed(project, entry, *, said: str) -> None:
    """THE REQUESTER'S INTAKE IS FILED, where they asked: not the conversation of whoever agreed,
    whose list never held it. `case.hook` never raises."""
    from beeverforge.product import case

    where, who = str(entry.get("asked_in") or ""), str(entry.get("by") or "")
    if where and who:
        case.hook("filed", project, where, {"kind": "request", "title": str(entry["title"]),
                                            "conversation": where, "requester": who}, said=said)


# ── a requirement written before, agreed by its number ──────────────────────────────────────────

def _agree_refused(project, entry, user, *, via, module) -> str:
    from beeverforge.product.action_sessions import why_not_agreed_yet

    return _may_agree(project, entry, user, via=via, module=module) or why_not_agreed_yet(
        module, int(entry["number"]), actor=user, language=getattr(project, "language", None))


def _do_agree(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    from beeverforge.product import confirm

    number, on = int(entry["number"]), _req(entry["number"])
    result = confirm.asked_again(entry, module.accept(
        number, actor=user, **confirm.as_read(module.accept, entry)))
    if not result.ok:
        return str(result.detail), [_row("accept", on, str(result.detail), written=False)]
    from beeverforge.product.voice import accepted

    said = accepted(number=number, language=lang)
    if not result.existed:
        _agreed_bookkeeping(project, module, number, str(entry["title"]), user)
    rows = [_row("accept", on, said, unchanged=bool(result.existed))]
    if entry.get("tech_lead") and not result.existed:
        # THE WORK OF AN AGREED REQUIREMENT, started by the same road as a proposal's yes, and
        # built only when they ask: this yes said nothing of building
        more, started = _the_work_is_prepared(project, {**entry, "queue": False}, number,
                                              user=user, lang=lang)
        return "\n\n".join([said, more]), [*rows, *started]
    return said, rows


# ── did it work? may it go to everyone? ─────────────────────────────────────────────────────────

def the_loop(project, entry):
    """The question `entry` answers, still open in the ledger, or None."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import ACCEPTANCE, waiting

    for loop in waiting(store.read(project.name, strict=True), kind=ACCEPTANCE):
        if [str(loop.subject), loop.ts] == list(entry["loop"]):
            return loop
    return None


def _nothing_refuses(project, entry, user, *, via, module) -> str:
    return ""


def files_its_fault(desk, entry) -> bool:
    """Whether the "no" of `entry` files the fault it reports: asked before it is shown, so that
    the showing promises no card nobody will write."""
    loop = the_loop(desk.project, entry)
    return loop is not None and _the_fault_of(
        desk.project, desk.module(), loop, entry, desk.person)[1] == ""


def _do_acceptance(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    """A delivery closed with what the person said of it, and a "no" filed as the fault it reports
    in the same act (`_its_fault`)."""
    loop, on, worked = the_loop(project, entry), str(entry["on"]), bool(entry["worked"])
    if loop is None or not module.settle_acceptance(loop, "worked" if worked else "did-not-work"):
        gone = say("gone", lang)
        return gone, [_row("acceptance", on, gone, written=False)]
    said = say("works" if worked else "does_not_work", lang, on=on)
    rows = [_row("acceptance", on, said)]
    if not worked:
        try:
            more, filed = _its_fault(project, module, loop, entry, user, lang)
        except Exception as exc:  # noqa: BLE001 — the answer is recorded: that is said
            _half_done(project, f"the fault of {on}", exc)
            more, filed = say("unseen", lang, what=say("unseen.fault", lang)), []
        said, rows = "\n\n".join(x for x in (said, more) if x), [*rows, *filed]
    return said, rows


def _the_fault_of(project, module, loop, entry, user: str) -> tuple[list[str], str]:
    """`(the cards the fault of this "no" is linked to, why none is filed)`: "" when it is,
    "nothing" when the delivery names no card (the session writes it), "what" when they only said
    no, "theirs" when it is not this person's to file."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.module import may_act
    from beeverforge.product.speaker import sealed
    context, words = loop.context or {}, str(entry["text"])
    cards = [canonical_ref(n) for n in str(context.get("issues") or "").split(",") if n.strip()]
    if not cards or not words.strip():
        return cards, "nothing"
    theirs = bool(context.get("requester")) and sealed(user) == str(context["requester"])
    if not theirs and not may_act(project, user, via=getattr(module, "_via", "api")):
        return cards, "theirs"
    return cards, ""


def _its_fault(project, module, loop, entry, user: str, lang) -> tuple[str, list[dict]]:
    """THEIR "NO" IS THE REPORT: the fault is filed with their words, linked to the cards the
    delivery was about and citing the requirement it breaks, by whoever the delivery was for or who
    may agree. Nothing when the delivery names no card: the session writes it (`hand_over`)."""
    from beeverforge.product.engine import _violated_promise
    from beeverforge.product.module import approvers_of
    from beeverforge.product.voice import defect_after_delivery_title

    cards, why = _the_fault_of(project, module, loop, entry, user)
    if why:
        return {"nothing": "", "what": say("fault.what", lang), "theirs": say(
            "fault.theirs", lang, who=", ".join(approvers_of(project)) or "-")}[why], []
    context, words = loop.context or {}, " ".join(str(entry["text"]).split())
    from beeverforge.roles import who_writes_cards

    if who_writes_cards.the_tech_lead(project):
        return _handed_for_the_fault(project, entry, user, lang, words, cards, context)
    title = str(context.get("title") or "") if context.get("ticket") else ""
    done = module.file_defect(
        restated=words[:400], reported_by=user, violates=_violated_promise(loop, module),
        linked=",".join(cards), title=defect_after_delivery_title(ref=cards[0], title=title,
                                                                  language=lang),
        conversation=str(entry["asked_in"]), requester=user)
    if not done.ok:
        said = say("fault.not", lang, why=str(done.detail or ""))
        return said, [_row("defect", "", said, written=False)]
    ref = ref_label(done.ref)
    said = say("fault.there" if done.existed else "fault", lang, card=ref)
    return said, [_row("defect", ref, said, unchanged=bool(done.existed))]


def _handed_for_the_fault(project, entry, user, lang, words, cards, context):
    """THE TECH LEAD WRITES EVERY CARD: a "no" to a delivery is handed over as a fault, with the
    person's words and the delivery it is about, and never written here."""
    from beeverforge.roles import handing, outbox

    order = {"said": words[:400], "found": "", "fault": True,
             "requirement": str(context.get("requirement") or "").lstrip("0") or "",
             "card": cards[0], "started": False, "build": False, "linked": ",".join(cards),
             "by": user, "asked_in": str(entry["asked_in"]), "turn": "",
             "language": lang or "", "channel": str(entry["asked_in"]), "actor": user,
             "id": handing.order_id()}
    got = outbox.start(project, {
        "kind": outbox.HANDED, "id": order["id"], "order": order, "turn": "", "build": False,
        "conversation": order["asked_in"], "room": order["asked_in"], "actor": user,
        "language": lang or ""})
    if got != outbox.BEGUN:
        said = say("fault.not", lang, why="the Tech Lead could not be reached")
        return said, [_row("defect", "", said, written=False)]
    said = say("handed.done", lang)
    return said, [_row("handed", ref_label(cards[0]), said)]


def _release_refused(project, entry, user, *, via, module) -> str:
    """Who may say that it goes out: a product admin, and the card's own requester, whose yes is
    recorded and puts it out only where the project says so (`engine._maybe_release`)."""
    if module.asked_for(str(entry["number"]), user):
        return ""
    return _may_agree(project, entry, user, via=via, module=module)


def _do_release(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    """Through the one gate a release has (`engine._maybe_release`): who may, the act observed
    before it is claimed, a requester's yes that is recorded and does not release."""
    from beeverforge.product import confirm, engine

    act, on, loop = str(entry["act"]), ref_label(entry["number"]), the_loop(project, entry)
    if loop is None:
        gone = say("gone", lang)
        return gone, [_row(act, on, gone, written=False)]
    said = str(engine._maybe_release(
        project, module, loop, "worked" if act == "release" else "did-not-work", user, "", lang,
        via=getattr(module, "_via", "api"), said=str(entry["text"])) or "")
    try:
        closed = the_loop(project, entry) is None
    except Exception as exc:  # noqa: BLE001 — it was answered: raised, they read "try again"
        _half_done(project, f"reading whether the question of {on} closed", exc)
        said = confirm.Unread(f"{said}\n\n" + say("unseen", lang, what=say(
            "unseen.release", lang, on=on)))
        closed = False
    return said, [_row(act, on, said, written=closed)]


def _do_reopen(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    """The question is open again, and is asked in the same line: their next message answers it."""
    from beeverforge.product import followup
    from beeverforge.product.language import recorded
    from beeverforge.product.voice import the_roles_reason

    on, why = str(entry["on"]), str(entry.get("why") or "")
    if why and entry.get("mine"):
        why = the_roles_reason(why, proposed=False, language=recorded(project))
    done = followup.reopen_acceptance(
        project, str(entry["number"]), by=user, why=why,
        conversation=str(entry["asked_in"]), ask=False, language=lang, speaker=user)
    if done.state != followup.REOPENED:
        return done.said, [_row("reopen", on, done.said, written=False)]
    said = say("reopened", lang, on=on)
    return said, [_row("reopen", on, said)]


# ── another pass on a change they tried ─────────────────────────────────────────────────────────

def _adjust_refused(project, entry, user, *, via, module) -> str:
    from beeverforge.product.module import approvers_of
    from beeverforge.product.voice import adjust_said

    if module.may_send_back(str(entry["number"]), user):
        return ""
    return adjust_said("not_yours", ref=str(entry["number"]), approvers=approvers_of(project),
                       language=getattr(project, "language", None))


def _do_another_pass(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    """The pass, by the module's verb, AND WHO IS TOLD WHEN IT ENDS. The platform tells a card's
    requester where they asked (`lifecycle.table`, `PASS_READY`): a pass of a card nobody asked for
    in a conversation ended in silence for whoever had asked for the pass. It is theirs to be told
    of from here on."""
    from beeverforge.product import adjust, confirm

    ref, where = str(entry["number"]).lstrip("#"), str(entry.get("conversation") or "")
    on, instruction = ref_label(ref), str(entry["instruction"])
    sent = module.send_back(ref, actor=user, instruction=instruction,
                            criteria=list(entry.get("criteria") or ()))
    if not sent.ok:
        no = str(confirm._refused(sent, lang, project=project))
        return no, [_row("adjust", on, no, written=False)]
    said = str(confirm._still_to_say(
        adjust.headline(sent, instruction=instruction, language=lang), sent, lang, project=project))
    rows = [_row("adjust", on, said)]
    try:
        if where and "told.nobody" in ways_told(project, [ref], user, where):
            _is_told_of(project, module, ref, user, where)
        ways = ways_told(project, [ref], user, where)
    except Exception as exc:  # noqa: BLE001 — the pass is on its way: that is said
        _half_done(project, f"saying who is told of {on}", exc)
        return said, rows
    told = say("told.pass", lang) if "told" in ways else said_of(ways, lang)
    return f"{said}\n\n{told}", rows


def _is_told_of(project, module, ref: str, user: str, where: str) -> None:
    """The card's delivery owed to `user` in `where`, through the card's own door, as a card asked
    for in a conversation is owed it when it is filed."""
    from beeverforge.lifecycle import CardEvent, transition
    from beeverforge.product.module import _promised_id

    tracker = module._tracker()
    owed = module._track_ticket(ref, title=str(tracker.get_ticket(ref).title or ""),
                                conversation=where, requester=user)
    transition(project, ref, CardEvent.PROMISED, by=user, facts={"owed": owed},
               event_id=_promised_id(str(project.name), ref, owed), tracker=tracker)


# ── a card that stopped, and what somebody outside had to do ────────────────────────────────────

def _as(user: str, conversation: str = ""):
    """This person, as the catalogue is asked for them from a conversation."""
    from beeverforge.actions.base import PRODUCT, Actor
    from beeverforge.policy.vocabulary import REQUESTER

    return Actor(id=user, via="product", conversation=conversation,
                 roles=frozenset({REQUESTER}), scopes=frozenset({PRODUCT}))


def _catalogue(project, row: str, user: str, conversation: str, **given):
    """A row of the catalogue, as this person: the page's own answer to the same question."""
    from beeverforge import actions
    from beeverforge.product.door import _run

    return _run(actions.perform(row, by=_as(user, conversation), project=project.name, **given))


def _resume_refused(project, entry, user, *, via, module) -> str:
    from beeverforge.product.module import approvers_of
    from beeverforge.product.voice import adjust_said

    if module.may_resume_parked(user):
        return ""
    return adjust_said("not_yours", ref=str(entry["number"]), approvers=approvers_of(project),
                       language=getattr(project, "language", None))


def _do_resume(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    got = _catalogue(project, "product_resume_parked", user, str(entry.get("conversation") or ""),
                     number=str(entry["number"]), instruction=str(entry["instruction"]),
                     criteria="\n".join(str(c) for c in entry.get("criteria") or ()))
    return str(got.message), [_row("resume", ref_label(entry["number"]), str(got.message),
                                   written=got.ok)]


#: The rows of the floor a product admin runs from the conversation where the project lets them
#: operate it (#489), by the session's act.
_OPERATED = {"choose": "resume", "set_aside": "skip"}


def _operated_refused(project, entry, user, *, via, module) -> str:
    """THE ADMISSION EVERY ACT PASSES (`actions.admit`), asked before anything is said or done."""
    from beeverforge import actions
    from beeverforge.actions.base import UNAVAILABLE

    row = actions.CATALOG[_OPERATED[str(entry["act"])]]
    got = actions.admit(row, by=_as(user), project=project.name, project_grants=project)
    if got.allowed:
        return ""
    if got.code == UNAVAILABLE:
        return got.refusal or got.why
    return say("operators_only", getattr(project, "language", None))


def _do_operated(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    act = str(entry["act"])
    got = _catalogue(project, _OPERATED[act], user, str(entry.get("conversation") or ""),
                     issue=str(entry["number"]),
                     **({"choice": str(entry["text"])} if act == "choose" else {}))
    return str(got.message), [_row(act, ref_label(entry["number"]), str(got.message),
                                   written=got.ok)]


def _outside_refused(project, entry, user, *, via, module) -> str:
    from beeverforge.product.module import unauthorized_message

    return "" if module.may_resume_parked(user) else unauthorized_message(project)


def _do_outside(project, entry, *, module, user, lang) -> tuple[str, list[dict]]:
    got = _catalogue(project, "product_outside_done", user, str(entry.get("conversation") or ""),
                     id=str(entry["number"]))
    return str(got.message), [_row("outside_done", "", str(got.message), written=got.ok)]


#: EVERY ACT OF KIND `session`, by its name: what an entry's `act` may say.
ACTS: dict[str, SessionAct] = {
    "proposal": SessionAct(_proposal_refused, _do_the_proposal),
    "agree": SessionAct(_agree_refused, _do_agree),
    "acceptance": SessionAct(_nothing_refuses, _do_acceptance),
    "release": SessionAct(_release_refused, _do_release),
    "hold_release": SessionAct(_nothing_refuses, _do_release),
    "reopen": SessionAct(_nothing_refuses, _do_reopen),
    "adjust": SessionAct(_adjust_refused, _do_another_pass),
    "resume": SessionAct(_resume_refused, _do_resume),
    "choose": SessionAct(_operated_refused, _do_operated),
    "set_aside": SessionAct(_operated_refused, _do_operated),
    "outside": SessionAct(_outside_refused, _do_outside),
}
