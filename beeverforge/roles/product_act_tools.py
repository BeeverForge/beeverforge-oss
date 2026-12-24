"""WHAT A PERSON DECIDES ABOUT WORK THAT IS THERE ALREADY: a file they sent, what a card's next run
must do, the order of the cards, a check of a card's tests, what only others can do (#1276,
ADR-0061).

EACH IS AN ACT THE CLASSIC ROLE PERFORMS on a yes, by the same executor (`product/confirm.py`): a
tool here reads what must hold first, makes the entry, and hands it to the door (`door.ask`), which
does it or puts it in front of them.

WHAT IS THE ROLE'S OWN WORK IS WRITTEN HERE: a question asked again, a word to the operators, what
somebody outside has to do put on the list. Each tells somebody something, decides nothing and
spends nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

from beeverforge.roles import door
from beeverforge.roles.desk import Desk
from beeverforge.roles.open_questions import (
    KINDS,
    LATER,
    Answer,
    Open,
    held_by_a_question,
    short_enough,
)
from beeverforge.roles.tool import TEXT, Act, Done, Refused, arguments, said

log = logging.getLogger("beeverforge.roles")


def _language(desk: Desk) -> str | None:
    return getattr(desk.project, "language", None)


def _shown(ref: object) -> str:
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def _card(desk: Desk, number: str):
    """`(the card's reference, the card)`, or the refusal that names it."""
    from beeverforge.roles.product_tools import _board

    ref = str(number).strip().lstrip("#")
    card = next((t for t in _board(desk) if str(t.number) == ref), None)
    if card is None:
        raise Refused(f"There is no card {_shown(ref)} on this board. Nothing was written; "
                      f"`look` `do: overview` lists them.")
    return ref, card


# ── a file they sent ────────────────────────────────────────────────────────────────────────────

def file_documents(desk: Desk, files: list, card: str = "", their_words: str = "") -> Done:
    """Files they sent, into the product's documents. ONE THE CLIENT MAY READ IS ALWAYS SHOWN FIRST:
    who may read it was an argument of the model's, and an internal table was filed for the client
    on a message that said "internal"."""
    from beeverforge.product.speaker import is_guest

    wanted = _files_named(files)
    here = _as_they_were_sent(desk, [one["name"] for one in wanted])
    theirs = not is_guest(desk.person) and all(f["shared_by"] == desk.person for f in here)
    if not theirs and not desk.may_agree():
        raise Refused(f"Nothing was filed: {desk.person} has no permission to file files they did "
                      f"not send in this product.")
    ref = ""
    if card:
        ref, _ = _card(desk, card)
        no = desk.module().refused_before({"kind": "instruct", "number": ref})
        if no:
            raise Refused(f"Nothing was filed: {_shown(ref)} takes no document now ({no}). Call "
                          f"this again without `card` to file them all the same.")
    rows = [{**f, "title": one["title"] or f["name"], "audience": one["audience"] or "internal"}
            for f, one in zip(here, wanted, strict=True)]
    return door.ask(
        desk, {"kind": "file", "files": rows, "for_card": ref,
               "conversation": desk.conversation}, on=", ".join(f["name"] for f in rows))


def _files_named(files: list) -> list[dict]:
    """The files the role named, each `{name, title, audience}`, or the refusal."""
    from beeverforge.product.shared_files import AUDIENCES, MAX_FILES

    rows = []
    for one in files or []:
        one = {"name": one} if isinstance(one, str) else one
        name = str(one.get("name") or "").strip() if isinstance(one, dict) else ""
        audience = str(one.get("audience") or "").strip().lower() if name else ""
        if not name or (audience and audience not in AUDIENCES):
            raise Refused("Each file needs its `name`, as it was sent, and `audience` is internal "
                          "or client. Nothing was filed.")
        rows.append({"name": name, "title": " ".join(str(one.get("title") or "").split()),
                     "audience": AUDIENCES.get(audience, "")})
    if not rows or len(rows) > MAX_FILES:
        raise Refused(f"Name one file at least, and at most {MAX_FILES}. Nothing was filed.")
    return rows


def _as_they_were_sent(desk: Desk, names: list[str]) -> list[dict]:
    """The files `names` names as they were sent in this conversation, in order, or the refusal that
    lists what is here. The evidence of a card's tests is kept as a file when it is named."""
    from beeverforge.product import attachments, engine, shared_files
    from beeverforge.product.key import product_key

    here = shared_files.shared_here(desk.project, desk.conversation, names)
    if here.missing:
        engine._the_evidence_again(desk.project, desk.conversation, here.missing,
                                   lang=_language(desk))
        here = shared_files.shared_here(desk.project, desk.conversation, names)
    if here.missing:
        listed = [str(f.get("name")) for f in attachments.listed_in(
            product_key(desk.project), desk.conversation)]
        raise Refused(f"Nobody sent {', '.join(here.missing)} in this conversation. Nothing was "
                      f"filed. The files here: {', '.join(listed) or 'none'}.")
    return here.found


# ── what a card's next run must do ──────────────────────────────────────────────────────────────

def send_card_on(desk: Desk, number: str, instruction: str,
                 criteria: list | None = None) -> Done:
    """ONE ACT FOR THE PERSON, THREE FOR THE PLATFORM, by where the card is: not started, its
    instruction is written and it is queued; stopped, it goes back to work; tried and not right, its
    change goes back for another pass."""
    from beeverforge.product import adjust, queueing
    from beeverforge.product.shared_files import INSTRUCTION_MAX

    ref, card = _card(desk, number)
    held = held_by_a_question(desk, ref)
    if held:
        raise Refused(f"{held} Nothing was written.")
    text = str(instruction or "").strip()
    if not text or len(text) > INSTRUCTION_MAX:
        raise Refused(f"The instruction has {len(text)} characters: it needs at least one, and at "
                      f"most {INSTRUCTION_MAX}. Nothing was written.")
    module = desk.module(fresh=True)
    if not module.may_send_back(ref, desk.person):
        raise Refused(f"Nothing was written on {_shown(ref)}: {desk.person} has no permission to "
                      f"say what its next run must do in this product.")
    where = queueing.where(module, [ref])
    if where is None:
        raise Refused("The board could not be read just now, so nothing was written. Try again in "
                      "a moment.")
    if text != desk.message_text():
        short_enough(text)
    bar = [str(c).strip() for c in criteria or () if str(c).strip()]
    not_started = (queueing.BACKLOG, queueing.QUEUE, "")
    if where[ref][1] in not_started:
        if bar:
            raise Refused(f"{_shown(ref)} has not started: its criteria change with "
                          f"`card` `do: change`. Nothing was written.")
        no = module.refused_before({"kind": "instruct", "number": ref})
        if no:
            raise Refused(f"Nothing was written on {_shown(ref)}: {no}")
        entry = {"kind": "instruct", "number": ref, "instruction": text,
                 "conversation": desk.conversation}
    else:
        gate = adjust.pass_gate_of(desk.project, ref)
        entry = (_another_pass(desk, gate, ref, text, bar) if gate.open else
                 _back_to_work(desk, gate, ref, text, bar))
    return door.ask(desk, entry, on=_shown(ref))


def _another_pass(desk: Desk, gate, ref: str, text: str, bar: list[str]) -> dict:
    """The change they tried, sent back (`door_acts._do_another_pass`): whoever asks for the pass is
    told when it ends."""
    return {"kind": "session", "act": "adjust", "number": ref, "instruction": text,
            "criteria": bar, "conversation": desk.conversation,
            "pass_number": (gate.passes - gate.left + 1
                            if gate.passes is not None and gate.left is not None else None),
            "passes": gate.passes, "merged": bool(gate.merged)}


def _back_to_work(desk: Desk, gate, ref: str, text: str, bar: list[str]) -> dict:
    """A card whose work stopped, through the page's own answer to it (`product_resume_parked`)."""
    from beeverforge.product import parked
    from beeverforge.product.voice import adjust_said

    found = parked.read(desk.project, only=ref)
    if found is not None and ref not in found:
        raise Refused(f"Nothing was written on {_shown(ref)}: " + adjust_said(
            gate.why, ref=ref, passes=gate.passes, language="en", factory=gate.factory))
    return {"kind": "session", "act": "resume", "number": ref, "instruction": text,
            "criteria": bar, "conversation": desk.conversation}


def choose_for_card(desk: Desk, number: str, option: str) -> Done:
    """The option they chose of the ones a stopped card asks between, by whoever operates the
    product (#489): the page's own choice on that card."""
    from beeverforge.product import parked

    ref, _ = _card(desk, number)
    entry = {"kind": "session", "act": "choose", "number": ref, "text": str(option).strip(),
             "conversation": desk.conversation}
    no = door.may_not(desk, entry)      # whose it is, before what the card asks
    if no:
        raise Refused(f"Nothing was done: {no}")
    found = parked.read(desk.project, only=ref)
    if found is None:
        raise Refused("What the factory is working on could not be read just now, so nothing was "
                      "done. Try again in a moment.")
    asks = found[ref].asks if ref in found else ()
    if entry["text"] not in asks:
        raise Refused(f"Nothing was done: {_shown(ref)} "
                      + (f"asks which of {', '.join(asks)}, by these names." if asks else
                         "asks no such question now. `do: send_on` gives a stopped card words."))
    return door.ask(desk, entry, on=_shown(ref))


def set_card_aside(desk: Desk, number: str) -> Done:
    """The work on a stopped card ended without delivering, by whoever operates the product (#489):
    the board's own act, which says where the card and its open pull request go."""
    ref, _ = _card(desk, number)
    return door.ask(desk, {"kind": "session", "act": "set_aside", "number": ref,
                           "conversation": desk.conversation}, on=_shown(ref))


# ── questions nobody writes down, read off the board and the engine ─────────────────────────────

def _by_hand(desk: Desk) -> Iterable[Open]:
    """The cards that do not start until whoever asked for them accepts that a person checks a
    criterion by hand, asked of that person alone."""
    from beeverforge.roles.product_tools import _board

    module = desk.module()
    for card in _board(desk, fresh=False):
        if str(card.state or "") == "closed" or "manual" not in str(card.body or "").casefold():
            continue
        entry, _ = module.prepare_manual_verify(str(card.number), actor=desk.person,
                                                language=_language(desk))
        if entry is not None:
            criteria = [str(c) for c in entry.get("criteria") or []]
            yield Open(kind="by_hand", about=(str(card.number), *criteria),
                       asked=f"{_shown(card.number)} “{card.title}” has a criterion a person "
                             f"checks by hand: " + "; ".join(criteria),
                       does="yes: it may start that way, once they read what. no: it stays held, "
                            "and `card` `do: change` gives the criterion another proof.",
                       settle=_accept_by_hand)


def _accept_by_hand(desk: Desk, one: Open, answer: Answer) -> Done:
    if not answer.yes:
        return Done(f"Nothing was written: {_shown(one.about[0])} stays held until the criterion "
                    f"is proven another way, which `card` `do: change` writes.")
    return ask_by_hand(desk, one.about[0], list(one.about[1:]))


def ask_by_hand(desk: Desk, ref: str, criteria: list[str]) -> Done:
    """That a person checks `criteria` by hand, through the door: the yes writes it in THE FIELD THE
    START DOOR READS (`module.accept_manual_verify`). Written as a text on the card, as an answer,
    it was asked for again at the next start, and the platform blamed for it."""
    return door.ask(desk, {"kind": "manual_verify", "card": ref, "number": ref,
                           "criteria": criteria}, on=_shown(ref))


def _to_try(desk: Desk) -> Iterable[Open]:
    """The changes that wait for whoever asked for them to say that they are right."""
    from beeverforge.product import parked
    from beeverforge.product.briefing import held_at

    rows = parked._jobs()
    if rows is None:
        raise RuntimeError("the engine's jobs could not be listed")
    module = desk.module()
    for row in rows:
        ref = str(row.get("issue") or "").lstrip("#")
        if (row.get("project") != desk.project.name or row.get("status") != parked.LIVE
                or held_at(row) != "merge" or not module.may_send_back(ref, desk.person)):
            continue
        yield Open(kind="change", about=(ref, str(row.get("workflow_id") or "")),
                   asked=f"{_shown(ref)} “{row.get('title') or ''}” is built and waits to be "
                         f"looked at: is it what they asked for?",
                   does="yes: it is recorded and goes in the product. no: what is wrong goes back "
                        "with `card` `do: send_on`.",
                   at=str((row.get("action") or {}).get("parked_at") or ""),
                   settle=_accept_the_change)


def _accept_the_change(desk: Desk, one: Open, answer: Answer) -> Done:
    ref, on = one.about[0], _shown(one.about[0])
    if not answer.yes:
        return Done(f"Nothing was recorded on {on}. What is wrong with it goes back with "
                    f"`card` `do: send_on`.")
    # THE HEAD IS THE ONE THAT RUNS IN THE PREVIEW AS THEY SAY SO, and the module refuses a change
    # that moved past it
    prepared = desk.module(fresh=True).prepare_acceptance(ref, actor=desk.person, language="en")
    if not prepared.ok:
        raise Refused(f"Nothing was recorded on {on}: {prepared.said}")
    return door.ask(desk, the_change(desk, ref, prepared), on=on)


def the_change(desk: Desk, ref: str, prepared) -> dict:
    """The staged entry that records that the change they tried is what they asked for."""
    return {"kind": "accept_change", "number": ref, "head": prepared.head,
            "pr_url": prepared.pr_url, "merges": bool(prepared.merges),
            "conversation": desk.conversation}


def _stopped(desk: Desk) -> Iterable[Open]:
    """The cards whose work stopped and waits for whoever may send them on."""
    from beeverforge.product import parked
    from beeverforge.product.voice import parked_said

    if not desk.module().may_resume_parked(desk.person):
        return
    found = parked.read(desk.project)
    if found is None:
        raise RuntimeError("the engine's jobs could not be listed")
    # THE TOOL IS NAMED ONLY TO WHOEVER IT ANSWERS: on every other project the choice is the card's
    chosen = ("answered with `card` `do: choose` or on the card"
              if any(one.asks for one in found.values()) and not door.may_not(
                  desk, {"kind": "session", "act": "choose", "conversation": desk.conversation})
              else "which is answered on the card")
    for ref, one in found.items():
        yield Open(kind="stopped", about=(ref, one.since), words=True, at=one.since,
                   asked=f"{_shown(ref)} “{one.title}” stopped. "
                         + parked_said("means", ref=ref, language="en")
                         + (f" It asks which of {', '.join(one.asks)}, {chosen}."
                            if one.asks else ""),
                   does="It goes back to work with their words as its instruction.",
                   settle=lambda desk, one, answer: send_card_on(
                       desk, one.about[0], answer.words))


def _outside(desk: Desk) -> Iterable[Open]:
    """What somebody outside has to do before work goes on, for whoever may say that it is done."""
    from beeverforge.memory import store
    from beeverforge.product import outside

    if not desk.module().may_resume_parked(desk.person):
        return
    for one in outside.waiting(desk.project, store.read(desk.project.name, strict=True)):
        if not outside.is_theirs(one, person=desk.person, conversation=desk.conversation,
                                 admin=True):
            continue        # ASKED IN ANOTHER CONVERSATION: it is that one's to be told
        yield Open(kind="outside", about=(one.id, one.what, one.card or ""), at=one.asked_at,
                   asked=f"{one.what} ({one.who or 'somebody outside'}"
                         + (f", for {_shown(one.card)}" if one.card else "") + "): is it done?",
                   does="yes: it is closed, and the card it held is sent on. no: nothing changes.",
                   settle=_outside_is_done)


def _outside_is_done(desk: Desk, one: Open, answer: Answer) -> Done:
    if not answer.yes:
        return Done("Nothing was changed: it stays on the list.")
    ident, what, card = one.about
    return door.ask(desk, {"kind": "session", "act": "outside", "number": ident, "text": what,
                           "for_card": card, "conversation": desk.conversation}, on=what)


# A CHANGE TO TRY AND WHAT IS OUTSIDE ARE TOLD AT EVERY MESSAGE: "that's it" and "it is still not
# right" answer the change they were trying, and the session must know there is one (seen in
# rehearsal). The checks by hand read every card, and a stopped card the engine and the board:
# those are read when the role looks (`look` `do: overview`) or answers
KINDS.update({"change": _to_try, "outside": _outside})
LATER.update({"by_hand": _by_hand, "stopped": _stopped})


# ── the order of the cards ──────────────────────────────────────────────────────────────────────

def order_cards(desk: Desk, cards: list) -> Done:
    """The order of the cards. The queue's is what starts next, so what the role is told after it is
    the pickup's own order, read back, never the column's."""
    from beeverforge.product import queueing
    from beeverforge.roles.product_tools import _and_then, _board, _may

    _may(desk, "order")
    wanted = list(dict.fromkeys(str(c).strip().lstrip("#") for c in cards or [] if str(c).strip()))
    rows = {str(t.number): t for t in _board(desk)}
    missing = [_shown(c) for c in wanted if c not in rows]
    if not wanted or missing:
        raise Refused(f"Name cards of this board, top first. Not on it: "
                      f"{', '.join(missing) or 'none was given'}. Nothing was moved.")
    module = desk.module(fresh=True)
    plan = queueing.plan(module, wanted)
    if plan.to_queue:
        raise Refused(f"{', '.join(_shown(c) for c in plan.to_queue)}: in the backlog, and asked "
                      f"ahead of a card already in the queue. A card stands there only once it is "
                      f"queued: `card` first, and then this. Nothing was "
                      f"moved.")
    done = door.ask(desk, {"kind": "reorder", "numbers": wanted, "to_queue": []},
                    on=", ".join(_shown(c) for c in wanted))
    return _and_then(done, lambda: queueing.order_said(
        desk.project, module, "en", about=wanted,
        stages={queueing.QUEUE if plan.queued else queueing.BACKLOG}))


# ── a delivery closed by mistake, and what is not the product's to do ───────────────────────────

def reopen_delivery(desk: Desk, what: str, why: str) -> Done:
    """IT TAKES BACK WHAT A PERSON SAID, so a person reads it first. SEEN IN A REVIEW: on "good
    morning" the role undid a recorded "it works"."""
    from beeverforge.product import followup

    there = followup.reopen_acceptance(
        desk.project, str(what or ""), by=desk.person, conversation=desk.conversation, ask=False,
        language="en", speaker=desk.person, look=True)
    if there.state != followup.REOPENED:
        raise Refused(f"Nothing was reopened: {there.said}")
    on = f"REQ-{int(there.subject):04d}" if str(there.subject).isdigit() else str(there.subject)
    said = " ".join(str(why or "").split())[:280]
    return door.ask(desk, {"kind": "session", "act": "reopen", "number": there.subject, "on": on,
                           "title": on, "was": there.was, "asked_in": desk.conversation,
                           "why": said, "mine": not desk.quoted(said)},
                    on=on)


def ask_others(desk: Desk, who: str, what: str, card: str = "", where: str = "",
               text: str = "", notice_id: str = "") -> Done:
    from beeverforge.ops import notice
    from beeverforge.product import outside

    asked = " ".join(str(what or "").split())
    if who not in _WHO or not asked:
        raise Refused("`who` is operators or outside, and `what` says what they have to look at "
                      "or do. Nobody was told.")
    ref = _card(desk, card)[0] if card else ""
    language = _language(desk)
    if who == "operators" and str(notice_id or "").strip():
        return _added_to_the_notice(desk, notice_id, asked, language)
    if who == "operators":
        told = notice.notify(desk.project, seen=asked, words=desk.answering().text, card=ref,
                             conversation=desk.conversation, by=notice.PRODUCT, language=language,
                             who=desk.person)
        if told.added is False:
            raise Refused(f"Nothing was sent. Tell them, word for word: “{told.said}”")
        return Done(f"The operators were told (notice {told.id}). What the platform says of it, "
                    f"under your reply: “{told.said}”. It changes nothing in the product, and the "
                    f"answer is told here.", (Act("report", _shown(ref) if ref else "", True,
                                                  str(told.said)),))
    try:
        one, new = outside.needed(desk.project, what=asked, by=desk.person, where=where,
                                  text=text, card=ref, conversation=desk.conversation)
    except Exception as exc:
        log.warning("BEEVERFORGE_OUTSIDE_UNRECORDED project=%s (%s)",
                    getattr(desk.project, "name", "?"), str(exc)[:160])
        raise Refused("It could not be written down just now, so nobody is waiting for it. Say "
                      "so, and try again in a moment.") from exc
    line = outside.said("new" if new else "there", one, project=desk.project, language=language)
    return Done(f"Written down: it stays on the list of what holds the work until somebody says "
                f"it is done. Give the person the text to send, word for word: “{line}”",
                (Act("outside", _shown(ref) if ref else "", new, line, unchanged=not new),))


def _added_to_the_notice(desk: Desk, notice_id: str, asked: str, language: str) -> Done:
    """What they add goes under the notice the role raised, as one notice (`notice.add_to`)."""
    from beeverforge.ops import notice

    try:
        added = notice.add_to(desk.project, notice_id, words=asked, who=desk.person,
                              conversation=desk.conversation,
                              theirs=desk.answering().text, language=language)
    except Exception as exc:
        log.warning("BEEVERFORGE_OPERATOR_NOTICE_UNREAD project=%s id=%s (%s)",
                    getattr(desk.project, "name", "?"), notice_id, str(exc)[:160])
        raise Refused("The operators' notices could not be read just now, so nothing was added. "
                      "Say so, and try again in a moment.") from exc
    if added is None:
        raise Refused(f"No notice {notice_id} that you raised is open: it was answered, withdrawn, "
                      f"or is not yours. Nothing was sent; a new notice is raised only if they "
                      f"ask for one.")
    if not added.inbox:
        raise Refused(f"What they asked could not be added to {added.id} just now. Nothing was "
                      f"sent; try again in a moment.")
    return Done(f"Added to {added.id}, under what the operators were told: “{asked}”. What the "
                f"platform says of it, under your reply: “{added.said}”.",
                (Act("report", added.id, True, added.said),))


# ── the evidence of a card's tests ──────────────────────────────────────────────────────────────

def run_tests(desk: Desk, number: str) -> Done:
    from beeverforge.roles.product_tools import _may
    from beeverforge.runtime import test_evidence

    _may(desk, "checks")
    ref, _ = _card(desk, number)
    on = _shown(ref)
    found = test_evidence.of_card(desk.project, ref)
    if not found.offers:
        raise Refused(f"Nothing was run for {on}: "
                      + ("a run holds its results already, which `look` with `tests` says."
                         if found.whole else "no check of this project can be run for it now."))
    return door.ask(desk, {"kind": "tests", "number": ref, "pipeline": found.pipeline,
                           "branch": found.branch, "conversation": desk.conversation}, on=on)


# ── what the role is told about them ────────────────────────────────────────────────────────────

_FILE = arguments({
    "name": said(TEXT, "exactly as it was sent here"),
    "title": said(TEXT, "what the document is, in a few business words"),
    "audience": said(TEXT, "internal (default), or client only when they said the client may "
                           "read it")}, ["name"])

_WHO = ("operators", "outside")



