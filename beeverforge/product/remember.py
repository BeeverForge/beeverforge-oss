"""The role learns its people and its product from conversations that went quiet (lot 6, slice 3,
ADR-0060).

ONE CHEAP MODEL CALL PER CONVERSATION, OUTSIDE THE TURN. A turn only appends to the transcript; what
a person asked, decided and prefers, and what is still open with them, is read when their
conversation has been silent for `QUIET_MINUTES` - not `distil.QUIET_HOURS`, which is the
repository's distillate and waits for a working session to be over - by the same reader the
documents and the distillates use (`adapters/extract/model.py`), on the same scheduled tick
(`runtime/temporal/activities.py::_do_distil_conversations`). The turn never waits for it.

WHAT IT WRITES, AND WHERE. Events of the append-only log (`memory/people.py`), never a file of its
own: a person's CARD (what they asked, decided, prefer, what is open with them) from a conversation
of theirs, and the PRODUCT's memory - what was promised, decided, learned - from any conversation.
Each carries its marks: whether it came out of a private conversation or a room, whom it is about
(a sealed digest), and which conversation (a digest). What was read of a conversation is itself an
event (`span`), so a second pass reads only what is new, and a rebuild of the index loses nothing.

IT CATCHES UP (a conversation of 2.5 million characters in 18 days left 1.55 million of them unread,
ten days behind). One span per conversation per pass, and only when the conversation's NEWEST line
was quiet, could never keep up with a conversation growing by 150,000 characters a day. A pass now
reads span after span of the same conversation, oldest first, up to `QUIET_MINUTES` ago - a
conversation in use is read up to there, never skipped whole - within its bounds, and the knowledge
tick runs it again while it says something is left (`runtime/temporal/workflow.py`). What a span is
has not changed. `lag` says how far behind the memory stands, in numbers, for the health answer.

NAMELESS, BEFORE AND AFTER (ADR-0053 D4's rule, `distil.py`): the lines are handed to the model
without a name the product knows, the model is asked for paraphrases and for no name, and what it
answers is scrubbed again (`distil.scrub`) before it is written. What a private conversation taught
the role about the PRODUCT reaches another person's turn only as these paraphrases - a topic, a
label and one sentence - and that sentence is the only thing of it that ever does.

A CORRECTION IS RESPECTED: what a person removed from their card is a tombstone, and an entry whose
words match one is not written (`people.add`).
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from beeverforge.memory import people

log = logging.getLogger("beeverforge.product.remember")

#: How long a conversation must be silent before it is read for the role's memory.
QUIET_MINUTES = 30
#: How many spans one pass reads - each is a model call. A conversation may take all of them.
PER_PASS = 5
#: A reading that failed for one of these is a model that is paused or out of usage, not a
#: conversation that cannot be read: the pass ends quietly and the next tick goes on from the marks.
_PAUSED = re.compile(r"rate.?limit|usage limit|session limit|quota|limit reached|paused|"
                     r"(?:reached|hit) your .{0,24}limit|\b429\b", re.I)
#: The record of how far behind the memory stands, beside the product's index.
LAG_FILE = "memory-lag.json"
#: The phase the model is asked under.
PHASE = "product_remember"
#: How many entries a list of the reading keeps.
MAX_ITEMS = 8


class Seen(BaseModel):
    """One thing learned about the product: a topic, how it is held, and one nameless sentence."""

    label: str = "view"
    topic: str = ""
    text: str = ""


class Remembered(BaseModel):
    """What the model read a span as - or, with `error`, why it could not."""

    asked: list[str] = Field(default_factory=list)
    decided: list[str] = Field(default_factory=list)
    preference: list[str] = Field(default_factory=list)
    open: list[str] = Field(default_factory=list)
    promised: list[str] = Field(default_factory=list)
    product_decided: list[str] = Field(default_factory=list)
    learned: list[Seen] = Field(default_factory=list)
    nothing: bool = False
    by: str = ""
    error: str = ""


@runtime_checkable
class Rememberer(Protocol):
    def remember(self, span) -> Remembered:
        ...


def prompt(span) -> str:
    return (
        f"The file `conversation.txt` in this directory holds one conversation between a person "
        f"(or several) of a product and its product role, from {span.since[:16]} to "
        f"{span.until[:16]}: {len(span.lines)} lines, each saying when it was said and who said "
        f"it - by role, never by name.\n\n"
        "Read it and answer with ONE JSON object and nothing else. When nothing in it is worth "
        'remembering, answer EXACTLY {"nothing": true}. Otherwise:\n\n'
        '{"asked": [], "decided": [], "preference": [], "open": [], "promised": [], '
        '"product_decided": [], "learned": [{"label": "view", "topic": "", "text": ""}]}\n\n'
        "ABOUT THE PERSON (the first four):\n"
        "- `asked`: what they asked the product to do, have or change.\n"
        "- `decided`: what they decided.\n"
        "- `preference`: how they like to be answered or worked with (language, length, "
        "register) and what they prefer.\n"
        "- `open`: what is still open with them - a decision asked of them, something the role "
        "promised to tell them.\n\n"
        "ABOUT THE PRODUCT (the last three):\n"
        "- `promised`: what the role told people it would do.\n"
        "- `product_decided`: what was decided about the product in this conversation.\n"
        "- `learned`: what somebody said about the product that nobody has confirmed - each one "
        "with a `label` (view, concern, preference or constraint), a `topic` of two to four "
        "words, and ONE sentence about the product that says WHAT and never WHO.\n\n"
        "Each item is one self-contained sentence in the conversation's own language. NAME NOBODY: "
        "no name, handle, e-mail or id - say \"a client\", \"a product admin\", \"an engineer\" "
        "or \"someone\". Say it in your own words, never as a quotation, and never include the "
        "date or where it was said. Never add anything the conversation does not say. An empty "
        "list when there is nothing.")


def _list(value) -> list[str]:
    out = []
    for item in value if isinstance(value, list) else []:
        text = " ".join(str(item or "").split())
        if text:
            out.append(text[:people.TEXT_CHARS])
    return out[:MAX_ITEMS]


def _seen(value) -> list[Seen]:
    out = []
    for item in value if isinstance(value, list) else []:
        if not isinstance(item, dict):
            continue
        text = " ".join(str(item.get("text") or "").split())
        label = str(item.get("label") or "view").strip().lower()
        if text:
            out.append(Seen(label=label if label in people.VIEW_LABELS else "view",
                            topic=" ".join(str(item.get("topic") or "").split())[:60],
                            text=text[:people.TEXT_CHARS]))
    return out[:MAX_ITEMS]


class ModelRememberer:
    """The default: the documents' reader (a cheap model), read-only, one conversation per room."""

    def __init__(self, *, project=None, harness=None) -> None:
        self.project = project
        self._harness = harness
        self._built = harness is not None
        self._why = ""

    def _asker(self):
        if not self._built:
            from beeverforge.adapters.extract import model as seam

            self._harness, self._why = seam.asker(self.project)
            self._built = True
        return self._harness

    def remember(self, span) -> Remembered:
        from beeverforge.adapters.agent.base import json_envelope
        from beeverforge.adapters.extract import model as seam
        from beeverforge.product.semaphore import refuse_a_model_here

        refuse_a_model_here(PHASE)
        harness = self._asker()
        if harness is None:
            return Remembered(error=self._why or "no model can read conversations here")
        with tempfile.TemporaryDirectory(prefix="beeverforge-remember-") as scratch:
            room = Path(scratch)
            (room / "conversation.txt").write_text(
                "\n".join(f"[{line.ts[:16]}] {line.who}: {line.text}" for line in span.lines),
                encoding="utf-8")
            said, why = seam.ask(harness, self.project, room, prompt(span), phase=PHASE)
        by = seam.described(harness, self.project)
        if said is None:
            return Remembered(error=why, by=by)
        answer = json_envelope(said)
        if answer is None:
            return Remembered(error="the model's answer was not the JSON object it was asked "
                                    "for", by=by)
        return Remembered(
            **{name: _list(answer.get(name)) for name in
               ("asked", "decided", "preference", "open", "promised", "product_decided")},
            learned=_seen(answer.get("learned")), nothing=bool(answer.get("nothing")), by=by)


@dataclass
class Report:
    """What one pass did - the activity's line."""

    read: int = 0
    written: int = 0
    unread: list[str] = field(default_factory=list)
    left: int = 0
    #: the pass ended because the model is paused or out of usage - nothing is wrong with the
    #: conversations, and the next tick goes on
    paused: bool = False
    #: lines older than the quiet time that are still unread when the pass ended, and whether the
    #: pass made progress and a further pass would too (what the tick asks before it runs again)
    behind_lines: int = 0
    more: bool = False

    def sentence(self) -> str:
        said = [f"{self.read} conversation(s) read for memory", f"{self.written} entries written"]
        if self.unread:
            said.append(f"{len(self.unread)} the model could not read (the reason is in the "
                        f"platform's log)")
        if self.left:
            said.append(f"{self.left} left for the next pass")
        if self.paused:
            said.append("the model is paused or out of usage: the next tick goes on")
        if self.behind_lines:
            said.append(f"{self.behind_lines} line(s) still unread")
        return ", ".join(said)


def _written(project, span, reading: Remembered) -> int:
    """The reading as events: the card (a private conversation of one person's) and the product's
    memory, each scrubbed once more, sentence and topic, and carrying its marks."""
    from beeverforge.product.distil import scrub

    private = bool(span.private)
    origin = people.PRIVATE if private else people.ROOM
    person = people.person_digest(span.conversation) if private else ""
    by = _speaker_of(span.conversation)
    said = 0
    current = people.state(project)
    alone = private and span.digest in people.confided_in(project)

    def write(scope, kind, text, *, topic="", **marks):
        nonlocal said
        if alone and scope == people.PRODUCT_SCOPE:
            return          # TOLD IN CONFIDENCE THERE: it teaches the role nothing for others
        clean = scrub(text, span.people)
        if private and scope == people.PRODUCT_SCOPE and _copies(clean, span):
            return          # others are handed this, so never in the words somebody said it in
        # THE TOPIC IS THE MODEL'S WORDS TOO (review of #1097): it was stored as written, and
        # "Ana's estimate" went from her private conversation into the row that never expires,
        # the index beside it and the lines held in confidence that other people's turns are
        # given. Every free text the model writes goes through the same scrub, here, where every
        # entry is written; `label` is one of a closed list (`_seen`) and needs none.
        about = scrub(topic, span.people) if topic else ""
        if clean.strip() and people.add(
                project, scope=scope, kind=kind, text=clean, origin_kind=origin,
                conversation=span.digest, at=_stamp(), current=current, topic=about, **marks):
            said += 1

    if private and person:
        for kind, items in (("asked", reading.asked), ("decided", reading.decided),
                            ("preference", reading.preference), ("open", reading.open)):
            for text in items:
                write(people.PERSON, kind, text, person=person, by=by)
    # WHAT IT IS ABOUT, FOR THE PRODUCT: the speaker is the source of a private entry (the guard
    # reads `by` to know whose name must not appear) and never of a room's
    holder = person if private else ""
    for kind, items in (("promised", reading.promised), ("decided", reading.product_decided)):
        for text in items:
            write(people.PRODUCT_SCOPE, kind, text, person=holder, by=by if private else "")
    for seen in reading.learned:
        write(people.PRODUCT_SCOPE, "learned", seen.text, person=holder,
              by=by if private else "", label=seen.label, topic=seen.topic)
    return said


def _copies(text: str, span) -> bool:
    """Whether `text` repeats `confidence.RUN` words in a row of what was said in `span`."""
    from beeverforge.product.confidence import RUN

    def words(x: str) -> list[str]:
        return re.findall(r"\w+", x.casefold())

    mine = words(text)
    runs = {tuple(mine[i:i + RUN]) for i in range(len(mine) - RUN + 1)}
    for line in span.lines:
        said = words(str(getattr(line, "text", "")))
        if any(tuple(said[i:i + RUN]) in runs for i in range(len(said) - RUN + 1)):
            return True
    return False


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


def _speaker_of(conversation: str) -> str:
    from beeverforge.product.conversation import person_of

    return person_of(conversation)


@dataclass(frozen=True)
class Behind:
    """How far the memory stands from the conversations: numbers, never a word that was said."""

    lines: int = 0
    chars: int = 0
    conversations: int = 0
    #: the `ts` of the oldest unread line past the quiet time, "" for none
    oldest: str = ""


def behind(project, said, *, distilled: dict[str, str], now: datetime | None = None) -> Behind:
    """The lines past the quiet time that no reading has covered, in the conversations a pass would
    read (an exchange, as `distil.spans` says): what the role's memory still lacks."""
    from beeverforge.memory.recall import CONVERSATION
    from beeverforge.product import distil
    from beeverforge.product.index.items import conversation_digest
    from beeverforge.product.shared import is_action_key

    cutoff = (now or datetime.now(UTC)) - timedelta(hours=QUIET_MINUTES / 60)
    by_where: dict[str, list] = {}
    for line in said or ():
        if getattr(line, "store", CONVERSATION) == CONVERSATION and str(line.text or "").strip():
            by_where.setdefault(str(line.where or ""), []).append(line)
    lines = chars = conversations = 0
    oldest = ""
    for where, held in by_where.items():
        if not where or is_action_key(where):
            continue
        after = distilled.get(conversation_digest(where), "")
        due = distil._older_than(sorted((s for s in held if str(s.ts) > after),
                                        key=lambda s: str(s.ts)), cutoff)
        addressed = [s for s in due if s.addressed]
        if len(addressed) < distil.MIN_LINES or not any(s.role != "agent" for s in addressed):
            continue
        conversations += 1
        lines += len(due)
        chars += sum(len(s.text) for s in due)
        oldest = min(oldest, str(due[0].ts)) if oldest else str(due[0].ts)
    return Behind(lines=lines, chars=chars, conversations=conversations, oldest=oldest)


def lag_path(project) -> Path:
    from beeverforge.product.index.store import index_path
    from beeverforge.product.key import product_key

    return index_path(product_key(project)).with_name(LAG_FILE)


def note_lag(project, found: Behind, *, now: datetime | None = None) -> None:
    """Keep how far behind the memory stands, for the health answer (`project.product_memory`):
    counts and two times, never a line. Never raises: a record that could not be written is said
    in the log, and the pass is what it was."""
    from beeverforge.util import filelock

    at = (now or datetime.now(UTC)).astimezone(UTC).isoformat()
    try:
        path = lag_path(project)
        path.parent.mkdir(parents=True, exist_ok=True)
        # THE OPERATORS WERE TOLD (`mark_told`) stays on the record while lines are still unread,
        # and goes with the backlog: the next one is told again
        told = ""
        if found.lines:
            try:
                told = str((read_lag(project) or {}).get("told") or "")
            except Exception:  # noqa: BLE001 - an unreadable old record is told again, never lost
                log.warning("BEEVERFORGE_PRODUCT_REMEMBER_LAG_UNREAD project=%s - the operators "
                            "may be told about this backlog once more",
                            getattr(project, "name", "?"), exc_info=True)
                told = ""
        filelock.replace_atomically(path, json.dumps({
            "shape": 1, "at": at, "lines": found.lines, "chars": found.chars,
            "conversations": found.conversations, "oldest": found.oldest, "told": told},
            sort_keys=True))
    except Exception as exc:  # noqa: BLE001 - the pass is not its record
        log.warning("BEEVERFORGE_PRODUCT_REMEMBER_LAG_UNRECORDED project=%s (%s: %s) - the health "
                    "answer does not see how far behind the memory is until a write succeeds",
                    getattr(project, "name", "?"), type(exc).__name__, str(exc)[:160])


def late(project, *, warn_hours: float) -> dict | None:
    """The record `note_lag` keeps when it says the memory is `warn_hours` or more behind (the
    oldest unread line is that old) and the operators were not told yet for this backlog - else
    None. Numbers and times only."""
    if not warn_hours:
        return None
    held = read_lag(project)
    if not held or not held.get("lines") or not held.get("oldest") or held.get("told"):
        return None
    from beeverforge.product import distil

    oldest = distil._when(held["oldest"])
    if oldest is None or (datetime.now(UTC) - oldest).total_seconds() < 3600 * warn_hours:
        return None
    return held


def mark_told(project) -> None:
    """Keep that the operators were told about this backlog, so the next tick does not say it
    again; `note_lag` drops it when the memory has caught up."""
    from beeverforge.util import filelock

    held = read_lag(project)
    if not held:
        return
    held["told"] = datetime.now(UTC).isoformat()
    filelock.replace_atomically(lag_path(project), json.dumps(held, sort_keys=True))


def read_lag(project) -> dict | None:
    """The record `note_lag` keeps - None when no pass has measured yet. RAISES when it exists and
    cannot be read: unknown and never measured are two answers."""
    try:
        text = lag_path(project).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    held = json.loads(text)
    if not isinstance(held, dict):
        raise ValueError("the record of the role's memory lag is not an object")
    return held


def run(project, *, said, rememberer: Rememberer | None = None, now: datetime | None = None,
        limit: int = PER_PASS, budget_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic) -> Report:
    """Read the product's conversations for the role's memory: the spans after the last one each
    conversation had read, up to `QUIET_MINUTES` ago, oldest first, as many as `limit` and the time
    allow - OUTSIDE the semaphore, never under it - and write what they say as events. `said` is
    `index/retrieval.py::said_of`. Never raises for a conversation: one that could not be read is
    counted, the conversation's later spans wait (a mark covers everything before it, so reading
    one past a failed one would lose it), and the next pass reads it again. A model that is paused
    or out of usage ends the pass quietly."""
    from beeverforge.product import distil, semaphore

    if semaphore.held_here(project):
        raise semaphore.ModelUnderSemaphore("a conversation is read for memory by a model, and a "
                                            "model is never asked under the product's semaphore")
    report = Report()
    marks = dict(people.state(project).spans)
    spans = distil.spans(project, said, distilled=marks, now=now,
                         quiet_hours=QUIET_MINUTES / 60, catch_up=max(1, limit))
    rememberer = rememberer or ModelRememberer(project=project)
    deadline = None if budget_seconds is None else clock() + budget_seconds
    waiting: set[str] = set()
    taken = 0
    for n, span in enumerate(spans):
        if span.digest in waiting:
            continue  # an earlier span of this conversation failed: this one waits for it
        if taken >= limit or (deadline is not None and clock() > deadline):
            report.left = sum(1 for rest in spans[n:] if rest.digest not in waiting)
            break
        taken += 1
        reading: Remembered | None = None
        if span.lines:
            try:
                reading = rememberer.remember(span)
            except Exception as exc:  # noqa: BLE001 - a reading that raised is one that failed
                reading = Remembered(error=f"{type(exc).__name__}: {str(exc)[:200]}")
            if reading.error:
                log.warning("BEEVERFORGE_PRODUCT_REMEMBER_UNREAD project=%s conversation=%s (%s)",
                            getattr(project, "name", "?"), span.digest, reading.error)
                report.unread.append(span.digest)
                waiting.add(span.digest)
                if _PAUSED.search(reading.error):
                    report.paused = True
                    break
                continue
        if reading is not None and not reading.nothing:
            report.written += _written(project, span, reading)
        if not people.span(project, conversation=span.digest, until=span.until):
            report.unread.append(span.digest)
            waiting.add(span.digest)
            continue
        report.read += 1
    try:
        found = behind(project, said, distilled=dict(people.state(project).spans), now=now)
    except Exception:  # noqa: BLE001 - a measure is not the pass
        log.warning("BEEVERFORGE_PRODUCT_REMEMBER_LAG_UNMEASURED project=%s",
                    getattr(project, "name", "?"), exc_info=True)
    else:
        report.behind_lines = found.lines
        # A FURTHER PASS ONLY WHEN IT WOULD READ: this one read something, nothing paused it, and
        # lines are still due. A conversation that cannot be read, alone, never keeps the tick busy.
        report.more = bool(found.lines) and report.read > 0 and not report.paused
        note_lag(project, found, now=now)
    log.info("BEEVERFORGE_PRODUCT_REMEMBER project=%s %s", getattr(project, "name", "?"),
             report.sentence())
    return report


__all__ = ["LAG_FILE", "MAX_ITEMS", "PER_PASS", "QUIET_MINUTES", "Behind", "ModelRememberer",
           "Remembered", "Report", "Rememberer", "Seen", "behind", "lag_path", "late", "mark_told",
           "note_lag", "prompt", "read_lag", "run"]
