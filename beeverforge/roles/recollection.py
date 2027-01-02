"""WHAT THE PRODUCT ROLE'S SESSION KNOWS OF THE PERSON, AND OF THE OTHERS (ADR-0061, ADR-0060).

THE CLASSIC PATH WAS GIVEN MEMORY AT EVERY TURN AND THE SESSION WAS GIVEN NONE. `keep` wrote the
person's card and nothing read it back; a session is one per conversation and knew nothing of the
person's other conversations. The owner's requirement is that the product role is the project's
memory, across people and across conversations, and that it stays coherent.

NO SECOND MEMORY. The three blocks are the ones `confidence.of_the_turn` builds (the person's own
card, the product's memory, what is held in confidence). This module only decides WHAT OF THEM A
SESSION IS TOLD AT THIS MESSAGE, because a session keeps what it was told. What is held in
confidence is protected here, by what is handed: no check reads a session's reply.

  opening          the blocks whole, then the person's recent conversations and what was said in
                   their others since they last spoke here
  a later turn     only what is new or changed since it was put in front of the session; what
                   the person corrected or erased is said too, as withdrawn, so that the session
                   does not go on with it. What was handed is kept in the conversation's home
                   (`handed.json`), as `composed.jsonl` is: `places.forget` erases it with the rest.
  every message    what people said that bears on it (`said_on_this.py`), less what is in front of
                   the session already

WHO IS IN FRONT DECIDES, NOT WHO SPOKE FIRST. A person's private conversation gets the card and the
person's other conversations. Anything else (the project's room, a shared one, a needs-action one)
is read by several people: no card, no line of any person's private conversation, no held block (a
session in a room is told what a turn's speaker held, then another's, and keeps all of it): the
private words of EVERYONE in it are kept out, the speaker's included (`of_a_room`).
"""

from __future__ import annotations

import functools
import json
import logging
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

from beeverforge.product import confidence
from beeverforge.roles import said_on_this
from beeverforge.util.room import newest_within, size

log = logging.getLogger("beeverforge.roles")

#: What was handed to the session, kept in the conversation's home beside `composed.jsonl`.
HANDED = "handed.json"

#: How many other conversations of the person are named, and how much of what was said in them is
#: handed at once, in characters (the newest is kept) WHERE NO BUDGET BOUNDS THE PASS: with one, it
#: is what the prompt's budget leaves (`told(room=)`).
RECENT = 5
ELSEWHERE = 4_000
#: The line that says what was left out of what they said in their other conversations.
LEFT_OUT = "(the earlier part is left out)"
#: One line of another conversation, cut at this many characters.
LINE = 240
#: When the person has never spoken in this conversation, what was said in their others is read back
#: this far.
WINDOW = timedelta(days=3)
#: How many transcript rows the person's conversations are read from (the page's own bound).
SCAN = 5000
#: How many of the lines a session was handed are remembered as handed, the newest: as many as can
#: be handed at once.
HANDED_LINES = SCAN

_BLOCKS = (("person", confidence.PERSON_HEADING), ("product", confidence.PRODUCT_HEADING),
           ("held", confidence.HELD_HEADING))

#: What the session is told when a part of what it knows could not be read: the block, not the turn.
UNREAD = ("What you remember of this person and of the product could not be read just now. Go on "
          "with what you were told before, do not say that you remember nothing, and say it "
          "plainly if an answer depends on it.")
UNREAD_ELSEWHERE = ("This person's other conversations could not be read just now: if the answer "
                    "depends on them, say so.")


# ── the memory of a turn, by who is in front ────────────────────────────────────────────────────

@dataclass(frozen=True)
class Remembered(confidence.Memory):
    """…and of a message somebody wrote, with what people said that bears on it."""

    bearing: said_on_this.Bearing | None = None


def of_a_message(project, *, thread: str, user: str, message: str, module=None) -> Remembered:
    """`of_the_turn` for a message somebody wrote: with it, what people said that bears on it. What
    is handed is shared material for the check on the reply, as the conversation is: this reader
    may read it, and a reply that quotes it back was withheld when somebody else's private note
    happened to say the same four words."""
    memory = of_the_turn(project, thread=thread, user=user, message=message, module=module)
    bearing = said_on_this.on(project, thread=thread, user=user, message=message)
    # NAMELESS WHEN IT IS WRITTEN DOWN FOR THE ROLE: what others told in private reaches it as
    # "someone", never with the name of who said it
    memory = _nameless(memory)
    bearing = said_on_this.nameless(bearing, memory.names)
    held = {f.name: getattr(memory, f.name) for f in fields(memory)}
    return Remembered(**{**held, "shared": (*memory.shared, *bearing.texts)},
                      bearing=bearing)


def _nameless(memory: confidence.Memory) -> confidence.Memory:
    """The blocks, with the names of the people whose private words they hold made `someone`."""
    if not memory.names:
        return memory
    return replace(memory, held_block=said_on_this.without_names(memory.held_block, memory.names),
                   product_block=said_on_this.without_names(memory.product_block, memory.names))


def of_the_turn(project, *, thread: str, user: str, message: str, module=None
                ) -> confidence.Memory:
    """The memory this turn is handed (`confidence.of_the_turn`). A conversation others read
    (`of_a_room`) is built with nobody speaking."""
    from beeverforge.product.conversation import is_private

    alone = is_private(thread)
    memory = confidence.of_the_turn(project, thread=thread, user=user if alone else "",
                                    message=message, module=module)
    return memory if alone else of_a_room(memory)


def of_a_room(memory: confidence.Memory) -> confidence.Memory:
    """A memory for a conversation several people read: the product's memory and nothing held in
    confidence (a session keeps what it is told, and would carry one speaker's held lines into the
    next speaker's turn). `private` and `names` stay whole: the check is what keeps them out."""
    return replace(memory, held_block="", held=(), person_block="")


def lines_of(block: str) -> list[str]:
    """The entries of one block, as they are listed."""
    return [ln for ln in str(block or "").splitlines() if ln.startswith("- ")]


# ── what was handed ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Handed:
    """What the session was last told of the memory, by the session it was told to."""

    session: str = ""
    blocks: dict[str, list[str]] = field(default_factory=dict)
    unread: bool = False
    #: the person's other conversations as they were listed (`key -> line`), and how far what was
    #: said in them was handed
    recent: dict[str, str] = field(default_factory=dict)
    until: str = ""
    #: the lines of other conversations, and the entries, it was handed (`said_on_this.Piece.key`)
    said: list[str] = field(default_factory=list)

    def write(self, home: Path) -> None:
        """Whole or not at all; a failure costs a repetition at the next turn, never the turn."""
        try:
            coming = home / "handed.json.next"
            coming.write_text(json.dumps(self.__dict__), encoding="utf-8")
            os.replace(coming, home / HANDED)
        except OSError as exc:
            log.warning("BEEVERFORGE_ROLE_HANDED_NOT_KEPT %s (%s): what it was told is told again",
                        home.name, str(exc)[:160])


def read(home: Path) -> Handed:
    """What was handed to the session kept in `home`, or nothing (everything is told again)."""
    try:
        row = json.loads((home / HANDED).read_text(encoding="utf-8"))
        return Handed(session=str(row["session"]),
                      blocks={str(k): [str(x) for x in v] for k, v in row["blocks"].items()},
                      unread=bool(row.get("unread")),
                      recent={str(k): str(v) for k, v in (row.get("recent") or {}).items()},
                      until=str(row.get("until") or ""),
                      said=[str(x) for x in row.get("said") or ()])
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        log.warning("BEEVERFORGE_ROLE_HANDED_UNREAD %s (%s): what it knows is told again",
                    home.name, str(exc)[:160])
    return Handed()


@dataclass(frozen=True)
class Told:
    """What is said to the session about memory at this message, and what to keep once it heard."""

    text: str
    handed: Handed
    #: what bears on this message, which is put beside it (`session.said_to_it`)
    bearing: str = ""
    #: the same, less the lines a record of this conversation (its argument) already holds whole
    beside: Callable[[str], str] = lambda record: ""
    #: the bytes what they said in their other conversations takes here, and how many of them are
    #: past what it was held to before it shared the prompt's budget (`_at_the_old`)
    others: int = 0
    past: int = 0
    #: the same, told again with so many bytes for those conversations
    within: Callable[[int], Told] | None = None

    def keep(self, home: Path) -> None:
        self.handed.write(home)


def told(project, *, memory: confidence.Memory, thread: str, home: Path, session: str,
         opens: bool, last_here: datetime | None, now: datetime | None = None,
         room: int | None = None) -> Told:
    """What the session is told of what it remembers, at this message. NEVER RAISES.

    `room` is the bytes of the prompt's budget what the person said in their other conversations
    may take (`util/room.py`); None keeps the `ELSEWHERE` characters of before."""
    from beeverforge.product.conversation import is_private

    now = now or datetime.now(UTC)
    before = read(home)
    fresh = opens or before.session != session
    old = Handed(session=session) if fresh else before
    parts: list[str] = []
    others = ""
    mine = Handed(session=session, blocks=dict(old.blocks), recent=dict(old.recent),
                  until=old.until, unread=old.unread, said=list(old.said))
    if memory.unread:
        if fresh or not old.unread:
            parts.append(UNREAD)
        mine.unread = True
    else:
        mine.unread = False
        parts += _of_the_blocks(memory, old, mine, fresh=fresh)
    if is_private(thread):
        more, others = _of_the_others(project, thread, old, mine, fresh=fresh,
                                      last_here=last_here, now=now, room=room)
        parts += more
    listed = [line for name in ("person", "product") for line in mine.blocks.get(name, ())]
    beside = functools.partial(said_on_this.told, getattr(memory, "bearing", None),
                               handed=list(mine.said), listed=listed)
    bearing, handed = beside()
    mine.said = list(dict.fromkeys([*mine.said, *handed]))[-HANDED_LINES:]
    return Told(text="\n\n".join(p for p in parts if p), handed=mine, bearing=bearing,
                beside=lambda record: beside(record=record)[0],
                others=size(others), past=max(size(others) - size(_at_the_old(others)), 0),
                within=lambda most: told(
                    project, memory=memory, thread=thread, home=home, session=session,
                    opens=opens, last_here=last_here, now=now, room=most))


def _of_the_blocks(memory: confidence.Memory, old: Handed, mine: Handed, *, fresh: bool
                   ) -> list[str]:
    parts: list[str] = []
    if fresh:
        if memory.block:
            parts.append(memory.block)
        mine.blocks = {name: lines_of(getattr(memory, f"{name}_block")) for name, _ in _BLOCKS}
        return parts
    for name, heading in _BLOCKS:
        now = lines_of(getattr(memory, f"{name}_block"))
        was = old.blocks.get(name, [])
        added = [ln for ln in now if ln not in was]
        gone = [ln for ln in was if ln not in now]
        mine.blocks[name] = now
        if not added and not gone:
            continue
        out = [f"{heading} (what changed since you were last told)"]
        if name == "held" and added:
            out.append(confidence.HELD_MARKER)
        out += added
        if gone:
            out += ["No longer among what is remembered (the person corrected it, erased it or it "
                    "was replaced): do not rely on it any more.", *gone]
        if name == "held" and added:
            out.append(confidence.HELD_INSTRUCTION)
        parts.append("\n".join(out))
    return parts


# ── the person's other conversations ────────────────────────────────────────────────────────────

def _of_the_others(project, thread: str, old: Handed, mine: Handed, *, fresh: bool,
                   last_here: datetime | None, now: datetime, room: int | None = None
                   ) -> tuple[list[str], str]:
    """Which other conversations of this person are the recent ones, when that changed, and what was
    said in them since the person last spoke here (or since the session was last told), which is
    also given by itself. Only the
    person's OWN private conversations: the owner rule of `recall` and of the list of sessions."""
    try:
        rows = _their_rows(project, thread)
    except Exception as exc:  # noqa: BLE001 — said, and the turn goes on without the others
        log.warning("BEEVERFORGE_ROLE_ELSEWHERE_UNREAD project=%s: %s",
                    getattr(project, "name", "?"), str(exc)[:200])
        return [UNREAD_ELSEWHERE], ""
    parts: list[str] = []
    listed = _listed(project, thread, rows)
    recent = dict(list(listed.items())[:RECENT])
    mine.recent = recent
    if fresh or recent != old.recent:
        if recent:
            parts.append("Your recent conversations with this person, newest first (more is "
                         "reachable with your tools that search and read conversations):\n"
                         + "\n".join(f"- {line}" for line in recent.values()))
        gone = [line for key, line in old.recent.items() if key not in listed]
        if gone:
            parts.append("These conversations of theirs no longer exist (they erased them): do not "
                         "use anything said in them:\n" + "\n".join(f"- {line}" for line in gone))
    since = _since(old, fresh=fresh, last_here=last_here, now=now)
    mine.until = now.isoformat()
    said, whole = _said_since(rows, since, room)
    mine.said += whole
    if said:
        parts.append("Said by this person to you in their OTHER conversations since "
                     f"{since:%Y-%m-%d %H:%M} UTC (it is theirs alone; do not tell anybody else):\n"
                     + said)
    return parts, said


def _their_rows(project, thread: str) -> list[dict]:
    """The transcript's rows of the OTHER private conversations of the person this one is with."""
    from beeverforge.memory import transcript
    from beeverforge.product.conversation import is_private, owner_of

    found, _full = transcript.rows(project, limit=SCAN)
    owner = owner_of(thread)
    return [r for r in found if is_private(str(r.get("ticket", "") or ""))
            and owner_of(str(r["ticket"])) == owner and str(r["ticket"]) != thread]


def _listed(project, thread: str, rows: list[dict]) -> dict[str, str]:
    """`key -> one line` for each other conversation, newest first: its title (the name the person
    gave it, else the first thing they asked: no model is called for one), and when it last
    moved."""
    from beeverforge.actions.catalog import _session_title
    from beeverforge.product.conversation import owner_of, session_of
    from beeverforge.product.key import product_key
    from beeverforge.product.sessions import titles

    found: dict[str, dict] = {}
    for row in sorted(rows, key=lambda r: str(r.get("ts", "") or "")):
        text = str((row.get("extra") or {}).get("text", "") or "").strip()
        if not text:
            continue        # an erased line
        one = found.setdefault(str(row["ticket"]), {"title": "", "last": ""})
        one["last"] = str(row.get("ts", "") or "")
        if not one["title"] and str(row.get("role", "")) != "agent":
            one["title"] = _session_title(text)
    try:
        named = titles(product_key(project), owner_of(thread))
    except Exception as exc:  # noqa: BLE001 — the first question stands in for the name
        log.warning("BEEVERFORGE_ROLE_TITLES_UNREAD project=%s: %s",
                    getattr(project, "name", "?"), str(exc)[:160])
        named = {}
    out = {}
    for key, one in sorted(found.items(), key=lambda kv: kv[1]["last"], reverse=True):
        title = named.get(session_of(key)) or one["title"] or "Untitled conversation"
        out[key] = f"{title} (last: {one['last'][:10]})"
    return out


def _since(old: Handed, *, fresh: bool, last_here: datetime | None, now: datetime) -> datetime:
    """From when what was said in the person's other conversations is handed: a session that goes
    on, from the last time it was told; one that opens, from when the person last spoke here, and
    from a few days back for a conversation they have never spoken in."""
    if not fresh:
        try:
            return datetime.fromisoformat(old.until)
        except ValueError:
            pass
    return last_here or now - WINDOW


def _said_since(rows: list[dict], since: datetime, room: int | None = None
                ) -> tuple[str, list[str]]:
    """The lines of the person's other conversations after `since`, oldest first and bounded (the
    newest are kept), and the ids of the ones that are there whole. The bound is `room` bytes of
    the prompt's budget, the line that says what was left out counted in it; with none, the
    `ELSEWHERE` characters."""
    lines: list[str] = []
    ids: list[str] = []
    for row in sorted(rows, key=lambda r: str(r.get("ts", "") or "")):
        extra = row.get("extra") or {}
        text = " ".join(str(extra.get("text", "") or "").split())
        at = _moment(str(row.get("ts", "")))
        if not text or at is None or at <= since or extra.get("addressed") is False:
            continue
        who = "you" if str(row.get("role", "")) == "agent" else "they"
        lines.append(f"[{at:%Y-%m-%d %H:%M}] {who}: "
                     + (text if len(text) <= LINE else text[:LINE].rstrip() + "…"))
        ids.append(f"t:{row.get('ticket', '')}:{row.get('ts', '')}" if len(text) <= LINE else "")
    out = "\n".join(lines)
    if room is not None:
        mark = size(LEFT_OUT) + 1
        if size(out) > room:
            kept = newest_within(lines, max(room - mark, 0))
            whole, old = "\n".join([LEFT_OUT, *lines[len(lines) - kept:]]), _at_the_old(out)
            # WHOLE LINES, BUT NEVER LESS THAN WAS HANDED BEFORE the budget bounded it, where the
            # room has that much: the line that does not fit whole is then cut, as it was
            out = old if size(whole) < size(old) <= room else whole
    else:
        out = _at_the_old(out)
    there = set(out.splitlines())
    return out, [key for key, line in zip(ids, lines, strict=True) if key and line in there]


def _at_the_old(said: str) -> str:
    """What was said in the person's other conversations at the `ELSEWHERE` characters it was held
    to before it shared the prompt's budget: the end of it, under the line that says so."""
    return said if len(said) <= ELSEWHERE else LEFT_OUT + "\n" + said[-ELSEWHERE:]


def _moment(text: str) -> datetime | None:
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return None
    return at if at.tzinfo else at.replace(tzinfo=UTC)


# ── the check on a reply ────────────────────────────────────────────────────────────────────────

_SENTENCE_END = re.compile(r"[.!?…](?:[\"'”’)\]]*)(?=\s)|\n")


def settled(text: str) -> str:
    """The part of an answer so far that is complete enough to be checked and shown: up to the last
    sentence that closed. With no sentence closed yet, everything but the last `confidence.RUN`
    words (a run of private words, or a name, may be half written at the end of the text)."""
    ends = [m.end() for m in _SENTENCE_END.finditer(text)]
    if ends:
        return text[:ends[-1]]
    spans = [m.start() for m in re.finditer(r"\S+", text)]
    if len(spans) <= confidence.RUN:
        return ""
    return text[:spans[-confidence.RUN]].rstrip()
