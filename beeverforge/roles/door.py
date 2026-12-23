"""ONE DOOR FOR EVERY ACT IN A PERSON'S NAME (#1276, ADR-0061, ADR-0066).

THE ROLE UNDERSTANDS, THE DOOR PERFORMS. Who understands that a person gave an order, or said yes,
is the role, however they wrote it: it calls the tool. No code here reads a person's message.

WHAT AN ACT WILL DO is an entry of the staging record (`product/staging.py`), as the classic role
stages it, performed by the executor a click runs (`product/confirm.py`), which re-checks who may,
compares what is performed with what was read, and writes through the module's own verb. A tool
holds no rule of consent and no write: it is one call of `ask`.

EACH KIND OF ACT SAYS ONE THING: `AT_ONCE` (it spends nothing and can be put back: the tool does it
when the role calls it, in a turn begun by a message of that person, and only if they may) or
`SHOWN` (it spends, agrees, withdraws or publishes: it is laid under the reply, with one line of
what its yes does, and staged ONCE when the reply goes out). A yes to what was shown is the
`confirm` tool, or the button: both perform exactly the entry that was shown, once.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from beeverforge.roles.desk import Desk
from beeverforge.roles.door_says import say
from beeverforge.roles.tool import Act, Done, Refused

log = logging.getLogger("beeverforge.roles")

SHOWN, AT_ONCE = "shown", "at once"

#: How often a write the product's semaphore refused is tried again before it is said not done,
#: and how long apart. The classic yes stages it again for a second yes; a session never asks one.
#: ONLY WHERE THE EXECUTOR SAYS SO (`confirm.put_back`). That the act is still staged was taken for
#: it: a yes whose record did not land was carried out three times, and told "it was not done".
TRIES, PAUSE = 3, 1.0


@dataclass(frozen=True)
class Kind:
    """One kind of act as the door treats it: `AT_ONCE` or `SHOWN` first, and why."""

    when: str
    because: str


#: EVERY KIND OF ACT A SESSION DOES IN A PERSON'S NAME, by the kind of its staged entry: the keys
#: of the classic executors (`confirm._EXECUTORS`), which a test holds this table against.
KINDS: dict[str, Kind] = {
    # THE ONE THING SHOWN: what the role wrote and the person has not heard, kept under a handle,
    # and performed exactly as it is by `confirm` (record 0066). Everything else is done when the
    # role calls its tool (record 0061), whatever it asks of the product.
    "proposal": Kind(SHOWN, "the terms are the role's own, and nobody has heard them yet"),
    "queue": Kind(AT_ONCE, "it puts cards in the queue"),
    "tests": Kind(AT_ONCE, "it runs the checks of a card"),
    "adjust": Kind(AT_ONCE, "it sends a change back for another pass"),
    "instruct": Kind(AT_ONCE, "it says what a card's next run must do"),
    "accept_change": Kind(AT_ONCE, "it lets a change in"),
    "drop": Kind(AT_ONCE, "it takes a requirement out of force"),
    "supersede": Kind(AT_ONCE, "it marks a requirement as replaced"),
    "align": Kind(AT_ONCE, "it writes a card's criteria again from its requirement"),
    "release": Kind(AT_ONCE, "it puts a delivery in front of everyone"),
    "resume": Kind(AT_ONCE, "it sends a card back to work"),
    "outside": Kind(AT_ONCE, "it closes what somebody outside had to do"),
    "tl_answer": Kind(AT_ONCE, "it gives the Tech Lead's question its answer"),
    "decision": Kind(AT_ONCE, "it writes what was decided into a requirement"),
    "reopen": Kind(AT_ONCE, "it takes back what was recorded of a delivery"),
    "handed": Kind(AT_ONCE, "it hands the work to the Tech Lead"),
    "agree": Kind(AT_ONCE, "it agrees a requirement"),
    "manual_verify": Kind(AT_ONCE, "it records that a card was checked by hand"),
    "hold_release": Kind(AT_ONCE, "it holds back a release"),
    "waits": Kind(AT_ONCE, "it changes what a card waits for"),
    "reorder": Kind(AT_ONCE, "it changes the order of the queue"),
    "close": Kind(AT_ONCE, "it closes a card"),
    "acceptance": Kind(AT_ONCE, "it records what they said of a delivery"),
    "fact": Kind(AT_ONCE, "it keeps a fact of the business"),
    "correct": Kind(AT_ONCE, "it corrects a card"),
    "file": Kind(AT_ONCE, "it files what they sent"),
}

def language_of(desk: Desk) -> str | None:
    """The language of the message being answered; outside a turn, the one this conversation is held
    in, as a click's answer reads it."""
    from beeverforge.product.language import held_where

    if desk.language:
        return desk.language

    project, _module = held_where(desk.project, desk.conversation, None)
    return getattr(project, "language", None)


# ── what the role is told ───────────────────────────────────────────────────────────────────────







def _acts(rows) -> tuple[Act, ...]:
    """The platform's rows of what a yes performed (`confirm._performed_row`), as acts."""
    return tuple(Act(str(r.get("act") or ""), str(r.get("card") or ""), bool(r.get("written")),
                     str(r.get("said") or ""), unchanged=bool(r.get("unchanged")),
                     why="" if r.get("written") else str(r.get("said") or ""))
                 for r in rows or ())


def kind_of(entry: dict) -> str:
    """Which row of `KINDS` an entry is: its kind, and for an act of the session's own its name."""
    kind = str(entry.get("kind") or "")
    return str(entry.get("act") or "") if kind == "session" else kind


def acts_of(entry: dict) -> list[dict]:
    """The acts an entry holds: each of a reply's that were put together, else the entry itself.
    `parts` of any other kind is its own matter (a correction's are the sections it rewrites)."""
    return list(entry.get("parts") or ()) if entry.get("kind") == "together" else [entry]


def _key(desk: Desk) -> str:
    from beeverforge.product.staging import key_for

    return key_for(desk.conversation, desk.person)







# ── the door ────────────────────────────────────────────────────────────────────────────────────

def ask(desk: Desk, entry: dict, *, on: str) -> Done:
    """Do `entry` in this person's name, now: the one way an act is done. An order is carried out
    when the role calls its tool, in a turn begun by a message of theirs, if they may; it never
    touches what waits for a yes. RAISES `Refused` only before anything is written."""
    entry = {"channel": desk.conversation, "asked_by": desk.person, **entry}
    no = may_not(desk, entry)
    if no:
        raise Refused(f"Nothing was done: {no}")
    desk.answering()        # …or the refusal: a turn that no message of theirs began does none
    return _now(desk, _the_roles_reason(desk, entry), on)


def _the_roles_reason(desk: Desk, entry: dict) -> dict:
    """THE ROLE'S WORDS ARE NEVER PUT IN THE PERSON'S MOUTH: a reason the role worded is recorded as
    the role's, in the language of the product's records."""
    from beeverforge.product.language import recorded
    from beeverforge.product.voice import the_roles_reason

    why = str(entry.get("reason") or "").strip()
    if not why:
        return entry
    return {**entry, "why": why,
            "reason": the_roles_reason(why, proposed=False, language=recorded(desk.project))}









def may_not(desk: Desk, entry: dict) -> str:
    """Why this person's yes could not perform `entry`: asked BEFORE it is staged, of the gates the
    yes itself goes through (`confirm._may_say_yes`), so nothing is shown that nobody here can
    answer, and nothing is refused after a write."""
    from beeverforge.product import confirm

    staged = {**entry, "requester": desk.person}
    return str(confirm._may_say_yes(desk.project, staged, desk.person, via=desk.via,
                                    module=desk.module()) or "")




def _now(desk: Desk, entry: dict, on: str) -> Done:
    """Do it at once, through the executors a click runs (`product/acting.py`), and say what
    happened in their own sentences."""
    from beeverforge.product import acting

    entry = {"conversation": desk.conversation, **entry}
    language = language_of(desk)
    outcome, sentence = acting.perform(
        desk.project, entry, key=_key(desk) + "~order", user=desk.person, via=desk.via,
        module=desk.module(fresh=True), language=language, busy=say("busy", language))
    rows = list(getattr(sentence, "performed", None) or [])
    _after_the_act(desk, desk.files, list(getattr(sentence, "filed", None) or []))
    acts = _acts(rows) or (Act(kind_of(entry), on, outcome == "done", str(sentence),
                               why="" if outcome == "done" else str(sentence)),)
    if outcome in ("unauthorized", "gone", "replaced", "expired"):
        # NOTHING WAS WRITTEN: the gates of the yes said no before the executor ran
        raise Refused(f"Nothing was done ({outcome}): {sentence}")
    if outcome == "done":
        return Done(f"DONE, by the platform, in their name. What it says, in their "
                    f"language, and shows beside your reply: “{sentence}”"
                    f"{_and_who_is_told(desk, kind_of(entry), entry)}", acts)
    if outcome == "failed" and not any(a.written for a in acts):
        # IT BROKE, OR WAS SENT AND COULD NOT BE READ BACK (`confirm.Unread`): neither done nor
        # known not to be
        return Done(f"WHETHER IT WAS DONE IS NOT KNOWN. What the platform says, in their language, "
                    f"and shows beside your reply: “{sentence}”. Say that and no more: do not say "
                    f"it was done, look before you ask for it again.", acts)
    return Done(f"IT WAS NOT DONE. What the platform says, in their language, and shows beside "
                f"your reply: “{sentence}”. Say so; do not say it was done.", acts)


# ── who the platform will tell ──────────────────────────────────────────────────────────────────

#: The acts after which a card goes on towards its delivery: with each, the role is told whether the
#: platform will tell this person when it is delivered.
_GOES_ON = frozenset({"queue", "instruct", "adjust", "resume", "accept_change", "reorder"})


def _cards_of(entry: dict) -> list[str]:
    return [str(n).lstrip("#") for n in entry.get("numbers") or [entry.get("number") or ""] if n]



def who_is_told(desk: Desk, cards) -> tuple[list[str], list[str]]:
    """`(the cards whose delivery this person is told of here, the others)`, from the record."""
    from beeverforge.roles.door_acts import ways_here

    ways = ways_here(desk, cards)
    return ways.get("told", []), [c for way, some in ways.items() if way != "told" for c in some]


def said_of_who_is_told(desk: Desk, cards, language) -> str:
    from beeverforge.roles.door_acts import said_of, ways_here

    return said_of(ways_here(desk, cards), language)



def _and_who_is_told(desk: Desk, kind: str, entry: dict) -> str:
    """What the role may say of the delivery, with each act that sends a card on."""
    if kind == "agree":
        return (" Nothing is built by it, and nobody will be told of anything: promise nothing "
                "until its cards are written.")
    cards = _cards_of(entry) if kind in _GOES_ON else []
    if not cards:
        return ""
    _here, others = who_is_told(desk, cards)
    return (f" WHO IS TOLD WHEN IT IS DELIVERED, from the record: "
            f"{said_of_who_is_told(desk, cards, 'en')} "
            + ("You may say so." if not others else "Never promise to tell them."))


# ── the reply goes out ──────────────────────────────────────────────────────────────────────────





# ── a yes, a no ─────────────────────────────────────────────────────────────────────────────────




def _after_the_act(desk: Desk, record, what) -> None:
    """Put down what a yes did, AFTER IT IS DONE. A record that fails is said in the log and costs
    the record: raised, the person was told that it broke and to try again, over an act done."""
    try:
        record(what)
    except Exception as exc:  # noqa: BLE001 — the act stands, and is told
        log.error("BEEVERFORGE_ROLE_DONE_UNRECORDED project=%s: an act was done and its record "
                  "failed (%s: %s)", getattr(desk.project, "name", "?"), type(exc).__name__,
                  str(exc)[:200], exc_info=True)
























