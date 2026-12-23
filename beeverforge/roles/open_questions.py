"""WHAT THE PLATFORM ASKED A PERSON AND IS STILL OPEN, as a session is told it and answers it
(#1276, ADR-0061).

SEEN IN USE. The platform asks people things in their conversations: a yes to a proposal, whether a
delivery works, the word that releases it, the answer that lets a card go on. A session was handed
the message and none of those records: a person answered, was thanked, and the question stayed open
with a card stopped behind it.

ONE LIST, ONE DOOR. `KINDS` reads every record a question is kept in, the same rows the page draws
its buttons from, and gives each question an id; `questions` answers one by its id. What
their answer DOES is an act like any other, made here as the entry a yes performs and handed to the
door (`door.ask`): which of their words answer a question is read there, and never by the role. A
kind of question added to the platform with no way to be answered here fails a test
(`tests/test_a_session_can_do_everything_the_classic_role_does.py`).

THE ID NAMES WHAT WAS ASKED, not the row: a proposal replaced, a question asked again with other
words, is another id, so an answer never lands on a question the person did not read.

WHAT COULD NOT BE READ IS NAMED. A record nobody could read is said as that to the role, never as
"nothing is open".
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from beeverforge.roles import door
from beeverforge.roles.desk import Desk
from beeverforge.roles.tool import Done, Refused

log = logging.getLogger("beeverforge.roles")

#: How much of a question is told at every message: the whole of it is in the record it was put in.
SHOWN = 400

YES, NO = "yes", "no"

@dataclass(frozen=True)
class Answer:
    """What the person answered, as the role hands it over: `yes` for a yes, False for a no, None
    for words; `words` the answer of a question that takes words."""

    yes: bool | None
    words: str
    #: what the role understood of a question the Tech Lead asked: the card goes on (is built)
    goes_on: bool = False


@dataclass(frozen=True)
class Open:
    """One question that is open for this person."""

    kind: str
    #: what it was asked of and what it asked, which is what its id is made of
    about: tuple[str, ...]
    #: the question, as it was put
    asked: str
    #: what each answer does
    does: str
    settle: Callable[[Desk, Open, Answer], Done]
    #: it takes the person's words and not a yes or a no
    words: bool = False
    at: str = ""
    #: whether this conversation is the one it was asked in
    here: bool = True

    @property
    def id(self) -> str:
        told = "|".join((self.kind, *self.about))
        return f"Q-{hashlib.blake2b(told.encode(), digest_size=4).hexdigest()}"

    def line(self) -> str:
        asked = " ".join(self.asked.split())
        asked = asked if len(asked) <= SHOWN else asked[:SHOWN].rstrip() + "…"
        return f"- {self.id}: “{asked}” {self.does}"


@dataclass(frozen=True)
class Found:
    items: list[Open] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)
    #: something was asked of this person alone, and others read this conversation
    elsewhere: bool = False
    #: …each such question, by its id
    there: tuple[str, ...] = ()


def _bare(ref: object) -> str:
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref)


def _shown(ref: object) -> str:
    from beeverforge.contracts.refs import ref_label

    return ref_label(ref)


def _ledger(desk: Desk) -> list:
    """The ledger's open rows of the product role. RAISES when it cannot be read."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import waiting
    from beeverforge.product.followup import OWNER

    return waiting(store.read(desk.project.name, strict=True), owner=OWNER)


# ── a proposal staged for a yes ─────────────────────────────────────────────────────────────────



# ── did it work? may it go to everyone? ─────────────────────────────────────────────────────────

def _deliveries(desk: Desk) -> Iterable[Open]:
    """The deliveries whose person was asked whether they work, and the releases waiting for the
    word that puts them in front of everyone, where the question was asked."""
    from beeverforge.product import followup
    from beeverforge.product.module import _acceptances_here

    for loop in _acceptances_here(desk.project, _ledger(desk), desk.conversation):
        context, issue = loop.context or {}, followup.is_release(loop)
        if issue:
            yield Open(
                kind="release", about=(str(loop.subject), loop.ts, str(issue).lstrip("#")),
                asked=followup.release_question(
                    requirement=str(context.get("requirement") or ""),
                    where=str(context.get("where") or ""),
                    language=getattr(desk.project, "language", None)),
                does=(f"yes: {_shown(issue)} goes to production, in front of everyone, when this "
                      f"person may say so. no: it does not go, and `card` sends it back "
                      f"with what is wrong."), at=loop.ts, settle=_answer_release)
            continue
        named = _what_was_delivered(loop)
        yield Open(
            kind="delivery", about=(str(loop.subject), loop.ts),
            asked=f"{named}: did it work?",
            does=("yes: it is closed as working. no: it is closed as not working, and the fault "
                  "is filed with their words in the same act: write no card for it."),
            at=loop.ts, settle=_answer_delivery)


def _what_was_delivered(loop) -> str:
    context = loop.context or {}
    number = str(loop.subject)
    title = str(context.get("title") or "")
    if number.isdigit():
        return f"REQ-{int(number):04d} was delivered" + (f" “{title}”" if title else "")
    cards = [_shown(n) for n in str(context.get("issues") or "").split(",") if n.strip()]
    return (f"{', '.join(cards) or number} was delivered" + (f" “{title}”" if title else ""))




def _verdict(desk: Desk, answer: Answer, on: str, about: tuple[str, ...]) -> dict:
    """What every answer to a delivery or a release carries: their message, as they wrote it."""
    desk.answering()            # …or the refusal: they wrote nothing here to read
    return {"on": on, "text": desk.message_text(), "asked_in": desk.conversation}


def _answer_delivery(desk: Desk, one: Open, answer: Answer) -> Done:
    entry, on = the_delivery(desk, one.about, worked=bool(answer.yes), text="")
    entry |= _verdict(desk, answer, on, one.about)
    if not answer.yes:
        from beeverforge.roles.door_acts import files_its_fault

        entry["files_fault"] = files_its_fault(desk, entry)
    return door.ask(desk, entry, on=on)




def the_delivery(desk: Desk, about: tuple[str, ...], *, worked: bool,
                 text: str) -> tuple[dict, str]:
    """`(the staged entry that records what they said of a delivery, the delivery as a person reads
    it)`: one entry, whoever read the answer, the session's tool or the platform itself
    (a tool of the session)."""
    subject = str(about[0])
    context = next((x.context or {} for x in _ledger(desk) if str(x.subject) == subject), {})
    on = f"REQ-{int(subject):04d}" if subject.isdigit() else next(
        (_shown(n) for n in str(context.get("issues") or "").split(",") if n.strip()), subject)
    return {"kind": "session", "act": "acceptance", "worked": worked, "number": subject,
            "title": "worked" if worked else "did-not-work", "loop": list(about), "on": on,
            "text": text, "asked_in": desk.conversation, "plain": True}, on


def _answer_release(desk: Desk, one: Open, answer: Answer) -> Done:
    """A yes puts it in front of everyone, so it is always shown first; a "not yet" is recorded in
    their words and sends nothing out."""
    card = one.about[2]
    entry = {"kind": "session", "act": "release" if answer.yes else "hold_release",
             "number": card, "loop": list(one.about[:2]),
             **_verdict(desk, answer, _shown(card), one.about)}
    done = door.ask(desk, entry, on=_shown(card))
    return done if answer.yes else Done(
        f"{done.text}\nTo have it changed, call `card` with what is wrong.", done.acts)


# ── the tech lead's question ────────────────────────────────────────────────────────────────────

def _is_told_here(desk: Desk, key: str) -> bool:
    """Whether what was put to this person in the needs-action conversation `key` may be told in
    this one: there, and where nobody else reads. SEEN IN A REVIEW: answered from the room, the
    platform printed to the room what one person had been asked alone."""
    from beeverforge.product.conversation import is_private

    return key == desk.conversation or is_private(desk.conversation)


def _techlead(desk: Desk) -> Iterable[Open]:
    """The questions the tech lead put to THIS person: each in a conversation of its own, and the
    answer is theirs whether they give it there or in their own with the role."""
    return (one for one in _asked_by_the_techlead(desk) if _is_told_here(desk, one.about[0]))


def _asked_by_the_techlead(desk: Desk) -> Iterable[Open]:
    from beeverforge.product import action_sessions, card_changes, shared
    from beeverforge.product.key import product_key

    for item in shared.listed(product_key(desk.project)):
        about = item.about
        if (item.kind != shared.KIND_ACTION or about.get("settled_at")
                or not action_sessions.is_the_person_asked(desk.project, item, desk.person)):
            continue
        card, number = str(about.get("card") or ""), str(about.get("requirement") or "")
        on = _shown(card) if card else f"REQ-{int(number):04d}" if number.isdigit() else item.name
        proposed, asked_at = (str(about.get("proposed") or ""),
                              str(about.get("asked_at") or item.created_at or ""))
        since = card_changes.since(desk.project, card, asked_at) if card else ""
        yield Open(
            kind="question", about=(item.key, str(about.get("question") or "")), words=True,
            asked=f"{on}: {action_sessions.as_asked(about)}"
                  + (f" (proposed to them: “{proposed}”)" if proposed else ""),
            does=(f"Their words go to the tech lead, onto {on}"
                  + (", and it goes back to work." if card and about.get("group") != "gate"
                     else ".") + (f" {since}" if since else "")), at=asked_at,
            here=item.key == desk.conversation, settle=_answer_the_techlead)




def _answer_the_techlead(desk: Desk, one: Open, answer: Answer) -> Done:
    """The answer, given to the card the Tech Lead holds on a question, at once."""
    from beeverforge.product import action_sessions

    item = action_sessions.session_of(desk.project, one.about[0])
    if item is None or item.about.get("settled_at"):
        raise Refused("That question is not open any more. Nothing was passed on.")
    card, number = str(item.about.get("card") or ""), str(item.about.get("requirement") or "")
    on = _shown(card) if card else f"REQ-{int(number):04d}" if number.isdigit() else item.name
    proposed = " ".join(str(item.about.get("proposed") or "").split())
    here = item.key == desk.conversation
    text = " ".join(answer.words.split()) or proposed
    if not text:
        raise Refused("Give `answer` complete, as the builder must read it. Nothing was passed on.")
    files = [{"id": str(f.get("id") or ""), "name": str(f.get("name") or "")}
             for f in desk.sent if here]
    return door.ask(desk, {"kind": "tl_answer", "thread": item.key, "card": card, "number": card,
                           "on": on, "text": text, "shown": text, "attachments": files,
                           "goes_on": answer.goes_on},
                    on=on)


def held_by_a_question(desk: Desk, ref: str) -> str:
    """Why `ref` may not be changed, queued or sent on round the question it waits on — the tech
    lead's question about it, still open — or "" when none holds it."""
    from beeverforge.memory import store
    from beeverforge.memory.ledger import CARD_QUESTION, waiting
    from beeverforge.product import action_sessions, shared
    from beeverforge.product.key import product_key

    me = _bare(ref)
    try:
        for item in shared.listed(product_key(desk.project)):
            about = item.about
            if (item.kind != shared.KIND_ACTION or about.get("settled_at")
                    or me not in {_bare(c) for c in [about.get("card"), *(about.get("cards") or [])]
                                  if c}):
                continue
            question = action_sessions.as_asked(about)
            asked = next((x for x in _asked_by_the_techlead(desk) if x.about[0] == item.key), None)
            if not _is_told_here(desk, item.key) or (asked is None and
                                                     item.key != desk.conversation):
                return (f"{_shown(me)} waits for the answer to a question the tech lead put to "
                        + ("this person in a conversation of its own, where they answer it. "
                           if asked is not None else "somebody else, which is theirs to give. ")
                        + "Say only that: not what was asked.")
            if asked is not None:
                return (f"{_shown(me)} waits for the answer to the tech lead's question "
                        f"“{question}”. Give it with `questions` (id {asked.id}): that "
                        f"writes it on the card, closes the question as answered and sends the "
                        f"card on. A change that is not the answer goes after it.")
            return (f"{_shown(me)} waits for the answer to the tech lead's question “{question}”, "
                    f"which was put to somebody else and is theirs to give.")
        rows = waiting(store.read(desk.project.name, strict=True), kind=CARD_QUESTION)
    except Exception as exc:  # noqa: BLE001 — said to the role; the card is not moved on a guess
        log.warning("BEEVERFORGE_ROLE_QUESTION_UNREAD card=%s (%s) — the card is not moved",
                    me, str(exc)[:160])
        return (f"Whether a question holds {_shown(me)} could not be read just now. Try again in a "
                f"moment.")
    if any(_bare(x.subject) == me for x in rows):
        return (f"{_shown(me)} waits for the answer to the question asked on the card itself, "
                f"which its requester gives on the card.")
    return ""


# ── a question the role asked ───────────────────────────────────────────────────────────────────

def _decisions(desk: Desk) -> Iterable[Open]:
    """What the role itself asked this person and waits for, here: kept like the platform's own
    (`questions` `do: keep`), reminded by the same clock."""
    from beeverforge.memory.ledger import DECISION
    from beeverforge.product.module import _answered_by

    for loop in _ledger(desk):
        if loop.kind == DECISION and _answered_by(loop, person=desk.person,
                                                  where=(desk.conversation,), room=""):
            yield Open(kind="decision", about=(str(loop.subject), loop.ts), words=True,
                       asked=str((loop.context or {}).get("asked") or loop.subject),
                       does="It is closed and they are not reminded of it; what they decided you "
                            "write where it belongs.", at=loop.ts, settle=_answer_decision)




def _answer_decision(desk: Desk, one: Open, answer: Answer) -> Done:
    """A question the role itself asked, closed when they answered it: it ends a reminder of the
    role's own and records nothing as their decision."""
    _they_answered(desk, answer)
    closed = desk.module(fresh=True).close_decisions_answered(
        conversation=desk.conversation, person=desk.person, only=one.about[0])
    if not closed:
        raise Refused("It could not be closed just now, so it stays open. Nothing was recorded.")
    return Done("Closed: they answered it. Write what they decided where it belongs, if it is not "
                "written yet.")


def _they_answered(desk: Desk, answer: Answer) -> None:
    """They wrote here, or there is nothing to answer."""
    desk.answering()


def keep_question(desk: Desk, question: str) -> Done:
    asked = " ".join(str(question or "").split())
    if not asked:
        raise Refused("Give the question, as you put it to them. Nothing was kept.")
    before = {x.about[0] for x in _decisions(desk)}
    desk.module(fresh=True).record_decisions([asked], conversation=desk.conversation,
                                             person=desk.person)
    for one in _decisions(desk):
        if one.asked == asked[:SHOWN] or one.about[0] not in before:
            return Done(f"Kept, with its id ({one.id}): ask it in your own words. It is told to "
                        f"you until they answer it, and they are reminded of it."
                        if one.about[0] not in before else
                        f"It was asked before and is still open ({one.id}): ask it in your own "
                        f"words if they have not heard it.")
    raise Refused("It could not be kept just now: nobody will be reminded of it. Ask it all the "
                  "same.")


# ── the question a card was held on ─────────────────────────────────────────────────────────────

def _held(desk: Desk) -> Iterable[Open]:
    """The one question a card asked for before this conversation was a session waits on."""
    from beeverforge.product import waiting

    for wait in waiting.in_conversation(desk.project, desk.conversation, desk.person):
        if wait.kind == waiting.QUESTION:
            yield Open(kind="card", about=(wait.key, wait.text), words=True, asked=wait.text,
                       does="It is closed, and you are given the draft it was held on, to write "
                            "the card.", at=wait.ts, settle=_answer_held)


def _answer_held(desk: Desk, one: Open, answer: Answer) -> Done:
    from beeverforge.product import cards

    _they_answered(desk, answer)
    held = cards.held_question(one.about[0], project=desk.project)
    if held is None:
        raise Refused("That question is not open any more. Nothing was recorded.")
    cards.close_question(one.about[0], project=desk.project)
    return Done(f"Closed. They had asked: “{held.request}”. The draft it was held on:\n\n"
                f"{held.draft.model_dump_json(indent=1)}\n\nWrite the card now with `hand_over`, "
                f"with their answer in it.")


# ── the list ────────────────────────────────────────────────────────────────────────────────────

#: EVERY KIND OF QUESTION THE PLATFORM KEEPS OPEN, and the reader of its record. The ones in
#: `LATER` ask the engine or every card, so they are read when the role looks (`look`) or
#: answers, and not at every message.
KINDS: dict[str, Callable[[Desk], Iterable[Open]]] = {
    "delivery": _deliveries,        # …and the releases, which are the same row of the ledger
    "question": _techlead,
    "decision": _decisions,
    "card": _held,
}
LATER: dict[str, Callable[[Desk], Iterable[Open]]] = {}


def open_now(desk: Desk, *, later: bool = False) -> Found:
    """What is open for this person, and the kinds whose record could not be read. NEVER RAISES:
    one record that fails does not hide the others, and is named."""
    items: list[Open] = []
    unread: list[str] = []
    for kind, read in {**KINDS, **(LATER if later else {})}.items():
        try:
            items += list(read(desk))
        except Exception as exc:  # noqa: BLE001 — named, never "nothing is open"
            log.warning("BEEVERFORGE_ROLE_OPEN_QUESTIONS_UNREAD project=%s kind=%s (%s: %s)",
                        getattr(desk.project, "name", "?"), kind, type(exc).__name__,
                        str(exc)[:160])
            unread.append(kind)
    try:
        there = tuple(x.id for x in _asked_by_the_techlead(desk)
                      if not _is_told_here(desk, x.about[0]))
    except Exception as exc:  # noqa: BLE001 — named in `unread`, never "nothing waits elsewhere"
        log.warning("BEEVERFORGE_ROLE_OPEN_QUESTIONS_UNREAD project=%s kind=question-elsewhere "
                    "(%s: %s)", getattr(desk.project, "name", "?"), type(exc).__name__,
                    str(exc)[:160])
        there = ()
        if "question" not in unread:
            unread.append("question")
    # WHAT WAS ASKED HERE FIRST, and the newest first among them
    items = list({one.id: one for one in items}.values())
    return Found(sorted(sorted(items, key=lambda x: x.at, reverse=True),
                        key=lambda x: not x.here), unread, bool(there), there)


def told(found: Found) -> str:
    """What is open, as the session is told it at every message."""
    lines = []
    if found.items:
        lines = ["Open questions for them, which you answer with `questions` when their "
                 "message answers one (nothing else closes it, and a thank you does not):",
                 *(x.line() + ("" if x.here else " (asked in another conversation)")
                   for x in found.items)]
    if found.elsewhere:
        lines.append("The tech lead asked this person something in a conversation of its own, and "
                     "others read this one. Do not speak of it, unless they ask what is "
                     "waiting for them. Then say only that a question waits for them there, "
                     "where they answer it: not what it is, nor which card it is about.")
    if found.unread:
        lines.append(f"Whether any {' or '.join(found.unread)} question is open is not known this "
                     f"turn, its record did not answer: do not say that nothing is.")
    return "\n".join(lines) or "No open question for them."


def answer_open_question(desk: Desk, id: str, answer: str,  # noqa: A002
                         their_words: str = "", goes_on: bool = False) -> Done:
    wanted = str(id or "").strip()
    one = next((x for x in open_now(desk).items if x.id == wanted), None) or next(
        (x for x in open_now(desk, later=True).items if x.id == wanted), None)
    if one is None:
        now = open_now(desk)
        raise Refused(f"No question {wanted} is open for {desk.person}: it was answered, replaced "
                      f"by another, or is not theirs. Nothing was done. {told(now)}")
    said_so = " ".join(str(answer or "").split())
    if one.words:
        if not said_so:
            raise Refused("This question takes the person's words: give them in `answer`. Nothing "
                          "was done.")
        return one.settle(desk, one, Answer(yes=None, words=said_so, goes_on=bool(goes_on)))
    if said_so.casefold() not in (YES, NO):
        raise Refused(f"This question is answered with `{YES}` or `{NO}`, in English. Nothing was "
                      f"done.")
    return one.settle(desk, one, Answer(yes=said_so.casefold() == YES, words=""))


# ── what the role words and the person reads first ──────────────────────────────────────────────

#: How long a wording of the role's may be for the platform to show it whole: the platform's
#: sentences quote this many characters, and a yes is never to words that were cut.
SHOWN_WHOLE = 600

def short_enough(text: str) -> None:
    flat = " ".join(text.split())
    if len(flat) > SHOWN_WHOLE:
        raise Refused(f"These are not the person's own words, so they must read them whole before "
                      f"they agree, and they are {len(flat)} characters long: at most "
                      f"{SHOWN_WHOLE}. Say it shorter. Nothing was written.")


