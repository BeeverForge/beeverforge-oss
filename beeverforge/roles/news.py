"""THE NEWS OF A DELIVERY, SAID BY THE SESSION THAT PROMISED IT (#1292, ADR-0061).

THREE CARDS WERE DELIVERED, and fixed sentences said it three times over, never what it was.
On a project whose product role is a session, the platform hands the FACTS of a delivery to the
conversation's own session as one short turn that comes from the factory, and the session writes
the message. What it writes is what is announced (`loops.announce`), under the same event id and
with the same `asks`, so a later "yes, it works" is still understood.

THE SESSION MAY NOT WRITE HERE. No person spoke, so nothing can be agreed, written or started: a
tool that writes is not on its server (`reading_tools`).

NEVER LATE, NEVER LOST. A person's own turn goes first (`a_turn_is_waiting`), and when the session
cannot answer in time a delivery is announced in the platform's own sentence and anything else is
told with their next message (`untold`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime

from beeverforge.adapters.agent.base import converses
from beeverforge.memory import sealed
from beeverforge.roles import at_rest, places, recollection, session
from beeverforge.roles.desk import Desk, _append, _rows
from beeverforge.roles.running import (
    Kept,
    Role,
    a_turn_is_waiting,
    ask,
    lay_the_ground,
    one_turn_at_a_time,
)
from beeverforge.roles.tool import Tool
from beeverforge.roles.tools.tell_nothing import silence

log = logging.getLogger("beeverforge.roles")

PHASE = "product_news"


#: How long the whole turn may take, in seconds: a news line is short, and one that is not ready by
#: now is one the platform says itself.
SECONDS = 120

#: How long it waits for a turn that holds the session: past this the platform's sentence is told.
WAIT_S = 30

#: How often it looks whether a person's turn has begun to wait.
_LOOK_S = 0.5


def reading_tools() -> tuple[Tool, ...]:
    """What the session is handed for a turn nobody spoke in: the tools that only read."""
    from beeverforge.roles.tools import grouped

    return grouped(tuple(tool for tool in session._tools() if not tool.writes))


@dataclass
class Facts:
    """What the platform knows of a delivery, in the words the session reads."""

    #: what was asked for: its title and number, or the fault or small change as it was filed
    asked: str
    cards: list[str] = field(default_factory=list)
    #: where it can be tried or read, as the platform knows it ("" when it does not)
    where: str = ""
    #: when it was delivered
    since: str = ""
    #: how far the change got after it went in ("" when nothing follows, or nobody recorded it)
    reached: str = ""
    #: what the delivery needs from them
    needs: str = ""
    language: str = ""
    #: `delivered` (the default) or `prepared`: the Tech Lead finished writing the work of what they
    #: agreed to (`prepared.py`), with the questions only they can decide
    kind: str = "delivered"
    questions: list[str] = field(default_factory=list)
    #: an `event` that somebody asked for and waits to hear of: the role may not leave it unsaid
    owed: bool = False


def _prepared_to_it(facts: Facts, *, now: str) -> str:
    """The turn when the work is READY, not delivered: the Tech Lead wrote it, the person agreed to
    what it is for. It speaks of the order of the work, never of a card."""
    lines = [f"[{now}, the factory writes. This is NOT a person: nobody spoke, so nothing can be "
             "agreed, written or started on it, and you have only your reading tools.]",
             ("The work for what this person agreed in this conversation is written, by the tech "
              "lead." if facts.cards else "The tech lead looked at what this person asked for in "
              "this conversation and wrote nothing yet: a decision of theirs comes first.")
             + " Write the one message that tells them. These are the facts; they are the "
             "platform's, so do not add to them:",
             f"- What was {'agreed' if facts.cards else 'asked'}: {facts.asked}",
             "- The work, in the order it is built (for you to summarise, never to quote): "
             + ("; ".join(facts.cards) or "none yet"),
             f"- Whether it starts: {facts.needs}"]
    lines += [f"- A decision only they can take: {q}" for q in facts.questions]
    if facts.language:
        lines.append(f"- Write in: {facts.language}")
    lines.append("Tell them what comes first and what comes next, in business words, and put the "
                 "decision that is theirs to them with the answer the tech lead would pick. "
                 "Promise nothing the facts do not say. Your reply is sent to them as you "
                 "write it.")
    return "\n".join(lines)


def _event_to_it(facts: Facts, *, now: str) -> str:
    """Something HAPPENED that the platform recorded: a fact for the role to tell, or not."""
    return "\n".join([
        f"[{now}, the factory writes. This is NOT a person: nobody spoke, and you have only your "
        "reading tools.] This happened, and the platform recorded it. It is a fact for you, not a "
        f"message to copy:\n- {facts.asked}"
        + (f"\n- Write in: {facts.language}" if facts.language else ""),
        "Somebody asked for this and waits to hear of it, and nobody told them yet. Tell it in "
        "your own words, saying no more than the fact says. Your reply is sent to them as you "
        "write it."
        if facts.owed else
        "Tell it in your own words if it changes something for this person, saying no more than "
        "the fact says. If it does not, or they know it already, call `tell_nothing`: then no "
        "message is sent."])


def said_to_it(facts: Facts, *, now: str) -> str:
    """The turn as the session reads it. It says first who speaks, because the page the session
    works from describes a person's message and this is not one."""
    if facts.kind == "prepared":
        return _prepared_to_it(facts, now=now)
    if facts.kind == "event":
        return _event_to_it(facts, now=now)
    lines = [f"[{now}, the factory writes. This is NOT a person: nobody spoke, so nothing can be "
             "agreed, written or started on it, and you have only your reading tools.]",
             "Something the person asked for in this conversation has been delivered. Write the "
             "message that tells them. These are the facts; they are the platform's, so do not "
             "add to them:",
             f"- What was asked for: {facts.asked}"]
    if facts.cards:
        lines.append("- The cards that delivered it: " + "; ".join(facts.cards))
    where = facts.where or "the platform does not know a place; do not invent one"
    lines.append(f"- Where it can be tried or read: {where}")
    if facts.since:
        lines.append(f"- Delivered: {facts.since}")
    if facts.reached:
        lines.append(f"- How far it got: {facts.reached}")
    lines.append(f"- What the delivery needs from them: {facts.needs}")
    if facts.language:
        lines.append(f"- Write in: {facts.language}")
    lines.append("Your reply is sent to them exactly as you write it. Say what changed for them "
                 "and where, in their words, and ask whether it works.")
    return "\n".join(lines)


def write(project, *, conversation: str, event_id: str, facts: Facts) -> str:
    """The message the session writes to tell `facts` (`_written`), or "". What a role that COULD
    NOT BE ASKED (busy, at its limit, failed) was to tell is kept for its next message (untold)."""
    text = _written(project, conversation=conversation, event_id=event_id, facts=facts)
    if text is None and facts.kind != "delivered":      # …a delivery has a teller of its own
        keep_untold(project, conversation, event_id, " ".join(filter(None, (
            facts.asked, "; ".join(facts.cards), facts.needs,
            *(f"A decision only they can take: {q}" for q in facts.questions)))))
    return text or ""


def keep_untold(project, conversation: str, event_id: str, fact: str) -> None:
    home = places.home(project, conversation)
    home.mkdir(parents=True, exist_ok=True)
    # BESIDE THE PACK, the fact sealed by itself: it is written and looked for outside any turn
    _append(home / UNTOLD, {"event": event_id, "at": datetime.now(UTC).isoformat(),
                            "fact": sealed.seal(project, conversation, fact, place="untold")})


#: What happened here and the role could not be asked to tell, in the conversation's home.
UNTOLD = "untold.jsonl"


def bare_untold(home) -> list[dict]:
    """The rows of what was not told whose fact rests readable."""
    return [r for r in _rows(home / UNTOLD)
            if r.get("fact") and not sealed.is_sealed(r["fact"])]


def seal_untold(project, conversation: str, home) -> None:
    """What was kept untold with its fact readable, sealed. Only under the home's turn lock."""
    from beeverforge.util.filelock import replace_atomically

    opener = sealed.Opener(project, conversation)
    rows = _rows(home / UNTOLD)
    for row in rows:
        if row.get("fact") and not sealed.is_sealed(row["fact"]):
            plain = row["fact"].removeprefix(sealed.ESCAPE)
            row["fact"] = sealed.seal(project, conversation, plain, place="untold")
            if opener.text(row["fact"], place="untold") != plain:
                raise sealed.SealError("a sealed fact did not read back")
    replace_atomically(home / UNTOLD, "".join(
        json.dumps(row, ensure_ascii=False, default=str) + "\n" for row in rows))


def untold(project, conversation: str) -> str:
    """What happened here that nobody was told, for the role with the person's next message."""
    opener = sealed.Opener(project, conversation)
    rows = []
    for r in {r["event"]: r for r in _rows(places.home(project, conversation) / UNTOLD)}.values():
        with contextlib.suppress(sealed.Unopenable):     # its conversation's key is gone
            if fact := opener.text(r["fact"], place="untold"):
                rows.append({**r, "fact": fact})
    return "" if not rows else (
        "This happened since your last answer, and they were NOT told, because you could not be "
        "asked then:\n" + "\n".join(f"- [{r['at'][:16]} UTC] {r['fact']}" for r in rows))


def _written(project, *, conversation: str, event_id: str, facts: Facts) -> str | None:
    """What the session writes to tell `facts`: "" for nothing, None when it could not. No raise."""
    from beeverforge.product import engine, stop
    from beeverforge.product.module import ProductModule

    name = getattr(project, "name", "?")
    desk = module = None
    try:
        module = ProductModule(project)
        if not module.context().available:
            return None
        agent = session._agent_of(module)
        if not converses(agent):
            log.warning("BEEVERFORGE_NEWS_NOT_BY_THE_SESSION project=%s: the harness cannot hold a "
                        "session; the platform's sentence is told", name)
            return None
        home = places.home(project, conversation)
        if a_turn_is_waiting(home):
            return None
        desk = Desk(project, person="", conversation=conversation, turn=event_id, home=home,
                    shelf=places.shelf(project), via="factory")
        halt, silent = stop.TurnStop(), []
        with one_turn_at_a_time(home, wait=WAIT_S), stop.holding(halt), _gives_way(home, halt), \
                at_rest.answering(desk):
            # ASKED BEFORE: a restart can take it between the writing and the telling
            again = any(row.get("turn") == event_id
                        for row in _rows(desk.home / "composed.jsonl"))
            sandbox, ground, desk.ground = lay_the_ground(module, project, conversation)

            # WHAT IT REMEMBERS, as the person's own turns are given it (`recollection`)
            memory = recollection.of_the_turn(project, thread=conversation, user="",
                                              message=facts.asked, module=module)
            plan = session._Plan(memory)

            def words(opens: bool, kept: Kept) -> str:
                composed = datetime.now(UTC).isoformat()
                said = _words(project, module, conversation, event_id, facts, opens, kept,
                              desk.home, plan, again)
                _append(desk.home / "composed.jsonl", {"turn": event_id, "at": composed})
                return said

            role = Role(phase=PHASE, instructions=session.page_of(project), seconds=SECONDS,
                        tools=(*reading_tools(), *([silence(silent)] * (
                            facts.kind == "event" and not facts.owed))))
            watched = session._Watched(agent, desk)

            def ask_once() -> str:
                said = ask(watched, role, desk, sandbox=sandbox, ground=ground, words=words)
                if said and plan.told is not None:
                    plan.told.keep(desk.home)
                return said

            text = ask_once()
        if desk.deleted():
            return ""
        return None if not getattr(watched.ran, "ok", False) else "" if silent else text.strip()
    except TimeoutError:
        log.warning("BEEVERFORGE_NEWS_SESSION_BUSY project=%s conversation=%s: a turn held the "
                    "session; the platform's sentence is told", name, conversation)
    except (stop.TurnStopped, stop.TurnCancelled):
        log.info("BEEVERFORGE_NEWS_GAVE_WAY project=%s conversation=%s: a person's turn was "
                 "waiting; the platform's sentence is told", name, conversation)
    except Exception as exc:  # noqa: BLE001 — the delivery stands; only its wording falls back
        log.warning("BEEVERFORGE_NEWS_NOT_BY_THE_SESSION project=%s conversation=%s: %s", name,
                    conversation, str(exc)[:300])
    finally:
        # the sources it read are held until then, and a held source is read as it was (#92)
        engine.release(module)
    # nothing to keep for later of a conversation deleted while it was told
    return "" if desk is not None and desk.deleted() else None


@contextlib.contextmanager
def _gives_way(home, halt):
    """Ends the turn the moment a person's turn waits for the session."""
    done = threading.Event()

    def look() -> None:
        while not done.wait(_LOOK_S):
            if a_turn_is_waiting(home):
                halt.cancel("a person's turn is waiting")
                return

    watcher = threading.Thread(target=look, daemon=True, name="news-gives-way")
    watcher.start()
    try:
        yield
    finally:
        done.set()
        watcher.join(timeout=2)


_BEFORE = ("What was said in this conversation before, from the platform's record, oldest first. "
           "You have not read it yet:")
_MEANWHILE = ("Said in this conversation since your last answer, not by you. The steps of the "
              "work are among it:")


def _words(project, module, conversation: str, event_id: str, facts: Facts, opens: bool,
           kept: Kept, home, plan, again: bool = False) -> str:
    """What the session is told for this turn: what was said here it has not read, and the facts."""
    from types import SimpleNamespace

    ex = SimpleNamespace(project=project, module=module, thread=conversation, channel="",
                         message=SimpleNamespace(id=event_id), user="")
    # THE PROMPT BUDGET BOUNDS WHAT IS SAID HERE AS IT DOES A PERSON'S TURN: the record takes what
    # the rest of the turn leaves, the person's other conversations half of what the budget leaves
    known = recollection.told(
        project, memory=plan.memory, thread=conversation, home=home, session=kept.session,
        opens=opens, last_here=session._last_spoke_here(ex, "") if opens else None,
        room=session._room_of_the_others(ex))
    head = [session._who_you_are(ex)] if opens else []
    tail = []
    if again:
        tail.append("You were asked to tell this before, and nothing records that what you wrote "
                    "was sent. Take it as not read and write it again, whole: they never get it "
                    "twice. If you had chosen to send nothing, choose it again.")
    tail.append(said_to_it(facts, now=session._now(project)))
    heading = _BEFORE if opens else _MEANWHILE
    page = session.page_of(project).stat().st_size

    def left(told: recollection.Told, besides: int = 0) -> int | None:
        fixed = session.size("\n\n".join([*head, *([told.text] if told.text else []), *tail,
                                          heading, ""]))
        return session.room_left(fixed + page + besides, what="what was said in the conversation")

    def record(room: int | None) -> str:
        return (session._said_before(ex, "", room) if opens
                else session._said_meanwhile(ex, kept, "", home, room))

    # THIS CONVERSATION HAS ITS OLD CEILING BEFORE THE OTHERS GO PAST THEIRS, as in `said_to_it`
    # of `session.py`, and then all that is left
    said = record(left(known, -known.past))
    least = session.size(said[-(session.PAST if opens else session.MEANWHILE):])
    known = session.giving_way(known, lambda most: known.within(most),
                               lambda told: left(told, least - told.past))
    plan.told = known
    room = left(known)
    if room is not None and session.size(said) > room:
        said = record(room)
    lead = f"{heading}\n\n{said}"
    parts = [*head, *([lead] if said else []), *([known.text] if known.text else []), *tail]
    return "\n\n".join(parts)
