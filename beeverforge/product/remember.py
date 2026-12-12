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

NAMELESS, BEFORE AND AFTER (ADR-0053 D4's rule, `distil.py`): the lines are handed to the model
without a name the product knows, the model is asked for paraphrases and for no name, and what it
answers is scrubbed again (`distil.scrub`) before it is written. What a private conversation taught
the role about the PRODUCT reaches another person's turn only as these paraphrases - a topic, a
label and one sentence - and that sentence is the only thing of it that ever does.

A CORRECTION IS RESPECTED: what a person removed from their card is a tombstone, and an entry whose
words match one is not written (`people.add`).
"""

from __future__ import annotations

import logging
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from beeverforge.memory import people

log = logging.getLogger("beeverforge.product.remember")

#: How long a conversation must be silent before it is read for the role's memory.
QUIET_MINUTES = 30
#: How many conversations one pass reads - each is a model call.
PER_PASS = 5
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

    def sentence(self) -> str:
        said = [f"{self.read} conversation(s) read for memory", f"{self.written} entries written"]
        if self.unread:
            said.append(f"{len(self.unread)} the model could not read (the reason is in the "
                        f"platform's log)")
        if self.left:
            said.append(f"{self.left} left for the next pass")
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

    def write(scope, kind, text, *, topic="", **marks):
        nonlocal said
        clean = scrub(text, span.people)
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


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


def _speaker_of(conversation: str) -> str:
    from beeverforge.product.conversation import person_of

    return person_of(conversation)


def run(project, *, said, rememberer: Rememberer | None = None, now: datetime | None = None,
        limit: int = PER_PASS, budget_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic) -> Report:
    """Read the product's quiet conversations for the role's memory: the spans after the last one
    each conversation had read, `QUIET_MINUTES` after their newest line - OUTSIDE the semaphore,
    never under it - and write what they say as events. `said` is `index/retrieval.py::said_of`.
    Never raises for a conversation: one that could not be read is counted, and the next pass reads
    it again."""
    from beeverforge.product import distil, semaphore

    if semaphore.held_here(project):
        raise semaphore.ModelUnderSemaphore("a conversation is read for memory by a model, and a "
                                            "model is never asked under the product's semaphore")
    report = Report()
    spans = distil.spans(project, said, distilled=dict(people.state(project).spans), now=now,
                         quiet_hours=QUIET_MINUTES / 60)
    rememberer = rememberer or ModelRememberer(project=project)
    deadline = None if budget_seconds is None else clock() + budget_seconds
    for n, span in enumerate(spans):
        if n >= limit or (deadline is not None and clock() > deadline):
            report.left = len(spans) - n
            break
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
                continue
        if reading is not None and not reading.nothing:
            report.written += _written(project, span, reading)
        if not people.span(project, conversation=span.digest, until=span.until):
            report.unread.append(span.digest)
            continue
        report.read += 1
    log.info("BEEVERFORGE_PRODUCT_REMEMBER project=%s %s", getattr(project, "name", "?"),
             report.sentence())
    return report


__all__ = ["MAX_ITEMS", "PER_PASS", "QUIET_MINUTES", "ModelRememberer", "Remembered", "Report",
           "Rememberer", "Seen", "prompt", "run"]
