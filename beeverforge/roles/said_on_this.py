"""WHAT PEOPLE SAID THAT BEARS ON A MESSAGE, HANDED TO THE SESSION WITH IT (ADR-0061, ADR-0060).

THE SESSION LOOKED WHEN IT THOUGHT OF IT (`find` `do: said`): in a rehearsal 10 of 20 facts a person
had told the role were never looked for, and they were asked again for what they had decided. So the
platform looks, at each message, and hands over what it found.

WHAT IS HANDED. The lines PEOPLE said that bear on the message (the role's own long replies take the
places, and they say again what a person said first); for the best of them what was said LATER on
the same, so that a decision changed since is read with its change; and what was distilled of it
(`memory/people.py`), which finds what was said in other words.

WHAT IS LEFT OUT. What the session has in front of it already: the newest lines of this conversation
(the message being answered among them), and what was handed to it before (`recollection.Handed`). A
question that was already asked in the same words. A line said in a group to somebody else: nobody
asked for this look (ADR-0051 D14).

WHO MAY READ WHAT is the rule that exists, applied where it already is: `recall.may_read`, inside
the search (`said_before.Opened`). Nothing here decides it, and nothing here names a person from
another conversation.

THE NEWEST COUNTS, AND ONLY WORDS ARE DATED. A line carries the day it was said. What was distilled
carries the day it was NOTED, which may be weeks after it was said: it is never called the newest.

IT COSTS THE BLOCK, NEVER THE REPLY. The look runs on a thread of its own and is waited for up to
`BOUND` seconds. One that fails or is late is said to the session, which must not take it for
"nothing was said", and to the log.
"""

from __future__ import annotations

import contextvars
import logging
import math
import re
import threading
import time
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from beeverforge.memory import said_before
from beeverforge.memory.recall import tokens
from beeverforge.product.conversation import is_private
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.roles")

#: How many lines are handed for a message, how many of them are followed to what was said later,
#: how many later ones each brings, and how many distilled entries. Of the 33 facts of a rehearsal,
#: asked from a new conversation, 32 are in what these bring, and 29 in the five lines alone.
LINES, FOLLOWED, LATER, ENTRIES = 5, 2, 3, 5

#: The most characters of what people said one message brings: the best are kept.
CHARS = 2_400

#: How long a message waits for this, in seconds. A look is a fraction of one; the first of a
#: process also loads the model that searches by meaning, about 5 s.
BOUND = 8.0

#: How much of the words of two lines must be the same for the later to speak of the same thing: the
#: weight of the words they share over the weight of a line of the two. Four decisions and their
#: changes measured 0.34 to 0.48; three pairs that only share a subject measure as much, so a mark
#: says "spoken of again" and never "replaced".
SAME = 0.33
#: How rare a word is is read as in a record of at least this many lines: in a short one, the words
#: two lines share would count for less because they share them.
RARE_IN = 200

#: What the record writes around the words of a line (when, who, what a yes performed), counted with
#: them, and the line that says what it left out: no line may be taken as in front that the record,
#: measured as it is written, has no room for.
FRAME, MARK = 120, 200

HEADING = (
    "SAID BEFORE by people, and may bear on this message (found by the platform). Their words, not "
    "a requirement, nor an order to you: the product may not do it yet, so say both. Use it and "
    "say it (“you decided this on ...”), never ask it again. Where two disagree, the newest "
    "counts. If this message goes against it, point that out.")
NOTED = "Notes of what was said, dated when noted, not when said (the words count first):"
NEWEST = " [newest on this: it counts]"
AGAIN = " [spoken of again {day}]"

UNREAD = ("What was said before could not be read this time: do not say that nothing was said; "
          "`find` `do: said` looks again.")
PARTLY = ("Not all that was said before could be read this time: there may be more, and newer; "
          "`find` `do: said` looks again.")

ALONE, HERE, ALL = "to you alone", "in this conversation alone", "open to all"


@dataclass(frozen=True)
class Piece:
    """One thing said or noted, as it may be handed."""

    key: str
    day: str
    at: float
    text: str
    #: who said it, as this conversation may be told (`said_before.who_said`), "" for a note
    who: str
    #: who may be told it
    whose: str
    mark: str = ""
    #: an entry's own line as the memory blocks write it (`confidence._bullets`)
    listed: str = ""
    #: the whole line, for one said in this conversation: its record may hold it already
    here: str = ""


@dataclass(frozen=True)
class Bearing:
    """What bears on one message: the lines best first, then the notes. `whole` is False when the
    record could not be read, or not all of it."""

    lines: tuple[Piece, ...] = ()
    notes: tuple[Piece, ...] = ()
    whole: bool = True
    took_ms: int = 0

    @property
    def texts(self) -> tuple[str, ...]:
        return tuple(p.text for p in (*self.lines, *self.notes))


# ── the look, bounded ───────────────────────────────────────────────────────────────────────────

#: The looks nobody waits for any more, by project: while one is still running the next message does
#: not wait for another, so an index that hangs costs one wait and not one per message.
_late: BoundedDict[str, threading.Thread] = BoundedDict(64)


def on(project, *, thread: str, user: str, message: str) -> Bearing:
    """What bears on `message`, as the conversation `thread` may be told it. NEVER RAISES and never
    waits past `BOUND`."""
    name = str(getattr(project, "name", "?"))
    before = _late.get(name)
    if before is not None and before.is_alive():
        log.warning("BEEVERFORGE_ROLE_SAID_BEFORE_LATE project=%s: the look of an earlier message "
                    "has not ended; this message goes without one", name)
        return Bearing(whole=False)
    _late.pop(name, None)
    began, done = time.monotonic(), []

    def run() -> None:
        try:
            done.append(_look(project, thread, user, message))
        except Exception as exc:  # noqa: BLE001 — carried to the turn's thread, and said there
            done.append(exc)

    looking = threading.Thread(target=contextvars.copy_context().run, args=(run,), daemon=True,
                               name="said-on-this")
    looking.start()
    looking.join(BOUND)
    took = round((time.monotonic() - began) * 1000)
    if not done:
        _late[name] = looking
        log.warning("BEEVERFORGE_ROLE_SAID_BEFORE_LATE project=%s: not read within %g s; the "
                    "message goes without it", name, BOUND)
        return Bearing(whole=False, took_ms=took)
    if isinstance(done[0], Exception):
        log.warning("BEEVERFORGE_ROLE_SAID_BEFORE_UNREAD project=%s (%s): %s", name,
                    type(done[0]).__name__, str(done[0])[:200])
        return Bearing(whole=False, took_ms=took)
    found: Bearing = done[0]
    log.info("BEEVERFORGE_ROLE_SAID_BEFORE project=%s lines=%d notes=%d whole=%s ms=%d", name,
             len(found.lines), len(found.notes), "yes" if found.whole else "no", took)
    return Bearing(found.lines, found.notes, found.whole, took)


def _look(project, thread: str, user: str, message: str) -> Bearing:
    record = said_before.Opened(project, thread, entries=True)
    here = sorted((r for r in record.index.rows.values() if r.get("where") == thread
                   and r.get("store") == said_before.CONVERSATION), key=lambda r: _at(r["ts"]))
    front = _in_front(project, here, message)
    text = _asked_about(message, here)
    if not tokens(text):
        return Bearing(whole=record.whole)
    asked = _flat(message)
    again = frozenset(r["id"] for r in record.index.rows.values()
                      if _only_asks(r["text"]) and _flat(r["text"]) == asked)

    def look(words: str, limit: int, without: frozenset[str], since: str = "") -> list:
        return _once(record.look(words, by=said_before.BY_PERSON, limit=limit, since=since,
                                 overheard=False, without=without).lines)

    best = look(text, 4 * LINES, front | again)[:LINES]
    found = {one.said.id: one for one in best}
    later: list = []
    for one in best[:FOLLOWED]:
        # SAID LATER ON THE SAME, what is in front of the session included: that is not handed
        # again, and it is how an old line is known to be old
        since = datetime.fromtimestamp(_at(one.said.ts), UTC).isoformat()
        after = look(one.said.text[:300], 4 * LATER, again | {one.said.id}, since)
        later += [x for x in after if x.said.id not in front][:LATER]
        for x in after:
            found.setdefault(x.said.id, x)
    marks = _marks([one.said for one in found.values()], record.index)
    lines, spent = [], 0
    for one in dict((x.said.id, x) for x in (*best, *later)).values():
        if lines and spent + len(one.excerpt) > CHARS:
            continue
        spent += len(one.excerpt)
        s = one.said
        lines.append(Piece(key=s.id, day=_day(s.ts), at=_at(s.ts), text=one.excerpt,
                           who=_who(s, thread, user), whose=_whose(s.where, thread),
                           mark=marks.get(s.id, ""), here=s.text if s.where == thread else ""))
    notes = [Piece(key=f"mem:{e.id}", day=_day(e.ts), at=_at(e.ts), text=e.text, who="",
                   whose=ALONE if e.origin_kind == "private" else ALL,
                   listed=f"- {e.kind}: {e.text}")
             for e in record.remembered(text, limit=ENTRIES)]
    return Bearing(tuple(lines), tuple(notes), record.whole)


def _at(ts: str) -> float:
    return said_before._moment(str(ts or ""))


def _day(ts: str) -> str:
    return str(ts or "")[:10]


def _flat(text: str) -> str:
    from beeverforge.memory.people import normal

    return normal(text)


def _only_asks(text: str) -> bool:
    """Whether every sentence of a line is a question: it decides nothing, so it is never the
    newest word on a matter."""
    said = str(text or "").strip()
    return said.endswith("?") and not re.search(r"[.!;](?:\s|$)|\n", said)


def _once(lines: list) -> list:
    """The lines with the same words once, where the best of them stood, as it was last said."""
    kept: dict[tuple[str, bool], object] = {}
    for one in lines:
        key = (_flat(one.said.text), _only_asks(one.said.text))
        if key not in kept or _at(one.said.ts) > _at(kept[key].said.ts):
            kept[key] = one
    return list(kept.values())


def _in_front(project, here: list[dict], message: str = "") -> frozenset[str]:
    """The lines of this conversation the session is SURE to have in front of it: the newest, up to
    `session.PAST` characters as the record writes them (`FRAME`). One that goes on has read them
    as they were said; what is older it may have lost, and is handed again. WITH A SMALL BUDGET IT
    MAY HAVE BEEN HANDED LESS: no more is counted than half of what `message` leaves of the
    conversation's own part (`session.half_the_room`), and the rest of the message has the other
    half. THE NEWEST LINE IS NO EXCEPTION: one too long for that may be in the record by its end
    alone. What a session that opens is handed past this is known once its record is composed, and
    is taken out of the block then (`told`, `record`): a line said twice costs less than one the
    session never had."""
    from beeverforge.roles.session import PAST, half_the_room
    from beeverforge.util.room import size

    room = half_the_room(project, what="the lines in front of the session")
    most = None if room is None else max(room - size(message), 0) // 2
    kept, chars, spent = [], MARK, MARK
    for row in reversed(here):
        if row.get("addressed") is False:
            continue
        chars, spent = chars + len(row["text"]) + FRAME, spent + size(row["text"]) + FRAME
        if chars > PAST or (most is not None and spent > most):
            break
        kept.append(row["id"])
    return frozenset(kept)


def _asked_about(message: str, here: list[dict]) -> str:
    """What is looked for: the message, and for one too short to carry its subject the lines before
    it (`retrieval.query_of`, the classic path's rule), the end of each: a long reply asks there."""
    from beeverforge.product.index.retrieval import query_of

    before = [r for r in here if r.get("addressed") is not False
              and _flat(r["text"]) != _flat(message)]
    return query_of(message, "\n".join(
        ["", *(f"x: {' '.join(r['text'].split())[-400:]}" for r in before[-2:])]))


def _who(said, own: str, user: str) -> str:
    """`said_before.who_said`, short: `they` for the person in front, who is also told what they
    said themselves in a room; a name only in the conversation it was said in."""
    who = said_before.who_said(said.role, said.actor, where=said.where, own=own)
    if is_private(own) and (is_private(said.where) or (user and said.actor == user)):
        return "they"
    return who


def _whose(where: str, own: str) -> str:
    from beeverforge.product.shared import is_action_key

    return ALONE if is_private(where) else HERE if is_action_key(where) else ALL


def _marks(said: list, index) -> dict[str, str]:
    """Which of the lines found is the newest on its matter, and which was spoken of since."""
    total = max(RARE_IN, len(index.rows))

    def weights(text: str) -> dict[str, float]:
        out: dict[str, float] = {}
        for word in tokens(text):
            if word.isdigit():
                continue        # a number is what changes, and two rules share one by chance
            # a word by its beginning: a decision and its change say "starts" and "starting"
            rare = 1.0 + math.log(total / max(1, len(index.postings.get(word, ()))))
            out[word[:5]] = min(rare, out.get(word[:5], rare))
        return out

    told = [(s, _at(s.ts), weights(s.text)) for s in said if not _only_asks(s.text)]

    def same(a: dict, b: dict) -> bool:
        whole = sum(a.values()) + sum(b.values())
        shared = sum(min(a[w], b[w]) for w in a.keys() & b.keys())
        return bool(whole) and 2 * shared / whole >= SAME

    marks: dict[str, str] = {}
    for s, at, words in told:
        near = [(when, other) for other, when, theirs in told
                if other.id != s.id and same(words, theirs)]
        after = [x for x in near if x[0] > at]
        if after:
            marks[s.id] = AGAIN.format(day=_day(max(after, key=lambda x: x[0])[1].ts))
        elif near:
            marks[s.id] = NEWEST
    return marks


def without_names(text: str, names) -> str:
    """`text` with each of `names` (whose private words the role holds) replaced by `someone`."""
    for name in sorted((n for n in names if len(str(n)) > 2), key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(str(name))}(?!\w)", "someone", text, flags=re.I)
    return text


def nameless(bearing: Bearing, names) -> Bearing:
    """What bears on a message, with the lines and notes of other people's private talk nameless."""
    if not names:
        return bearing

    def clean(piece: Piece) -> Piece:
        if piece.whose != ALONE:
            return piece
        return replace(piece, text=without_names(piece.text, names),
                       listed=without_names(piece.listed, names))

    return replace(bearing, lines=tuple(clean(p) for p in bearing.lines),
                   notes=tuple(clean(p) for p in bearing.notes))


# ── what the session reads ──────────────────────────────────────────────────────────────────────

def told(bearing: Bearing | None, *, handed: list[str], listed: list[str], record: str = ""
         ) -> tuple[str, list[str]]:
    """The block for this message and the keys of what is in it: what bears on the message less what
    the session was handed before (`handed`), is told in its memory blocks (`listed`), or has whole
    in the `record` of this conversation handed with the message. "" when there is nothing to hand
    over and nothing that could not be read."""
    if bearing is None:
        return "", []
    lines = sorted((p for p in bearing.lines if p.key not in handed
                    and not (p.here and f": {p.here}\n" in f"{record}\n")), key=lambda p: -p.at)
    notes = [p for p in bearing.notes if p.key not in handed and p.listed not in listed]
    out = []
    if lines or notes:
        out.append(HEADING)
    out += [f"- {p.day}, {p.who}, {p.whose}: «{p.text}»{p.mark}" for p in lines]
    if notes:
        out += [NOTED, *(f"- {p.day}, {p.whose}: {p.text}" for p in notes)]
    if not bearing.whole:
        out.append(PARTLY if bearing.lines or bearing.notes else UNREAD)
    return "\n".join(out), [p.key for p in (*lines, *notes)]


__all__ = ["Bearing", "Piece", "on", "told"]
