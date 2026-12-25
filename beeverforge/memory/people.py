"""What the product role remembers of its people and of its product - an append-only event log in
the deployment's metrics store (lot 6, slices 3 and 4, ADR-0060).

WHY A LOG, AND WHY IN THE SINK. The index is derived: delete it and the next sync builds it again
from its sources. What a model wrote (a person's card, the nameless paraphrases of what somebody
said in private) and what a person corrected cannot be recomputed from the lines, so it is a
source of truth of its own. It lives where the conversation rows live - rows of kind `memory` in
the same sink, with NO expiry - and the index only indexes it (`product/index/sync.py::_memory`).

FOUR EVENTS, APPEND-ONLY:

    add         one entry: its text, its kind, and its marks - where it came from (`origin_kind`),
                whose it is (`person`, a sealed digest, never a name) and which conversation it was
                distilled from (`conversation`, a digest)
    supersede   a person's correction: a new entry that replaces one, and a TOMBSTONE of the old
                text so the distiller cannot learn it again from the lines that are kept for good
    forget      an entry withdrawn, with no text at all
    span        what a distiller has read of one conversation (its cursor) - no text

An entry is folded from its events (`state`): the newest word wins and nothing is edited in place,
except to ERASE (`forget_conversation`, `forget_person`): a deleted conversation drops its rows
outright, and where the store cannot delete by a key the rows are written again with no text.

THE MARKS ARE THE PRIVACY MODEL. `origin_kind` says how an entry reached the role:

    private     said in one person's own conversation: KNOWN to the role, never SAID by it
                (ADR-0060). It reaches another person's turn only as a nameless paraphrase in the
                separate block `Held in confidence` (`product/confidence.py`)
    room        said in the project's room, where everybody reads
    shared      said in a conversation people share
    product     what the product records itself (a requirement, a decision, a card)

`person` is `speaker.sealed` of who it is about; the raw id of who said it is kept in the row
(`by`) and in no index item and no prompt: it is how the guard knows whose name must not appear, and
it goes with the row when the conversation or the person is forgotten.
"""

from __future__ import annotations

import hashlib
import logging
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime

log = logging.getLogger("beeverforge.memory.people")

#: The telemetry `kind` these rows carry - listed in `MetricKind`.
KIND = "memory"

ADD, SUPERSEDE, FORGET, SPAN, TOMBSTONE = "add", "supersede", "forget", "span", "tombstone"
EVENTS = (ADD, SUPERSEDE, FORGET, SPAN, TOMBSTONE)
#: A row a correction wrote and took back, because its tombstone did not land: no fold reads it.
TAKEN_BACK = "taken-back"

#: What an entry is about: a person (their card) or the product (what it promised, decided,
#: learned).
PERSON, PRODUCT_SCOPE = "person", "product"
#: How an entry reached the role - see the module's docstring.
PRIVATE, ROOM, SHARED, PRODUCT = "private", "room", "shared", "product"
ORIGINS = (PRIVATE, ROOM, SHARED, PRODUCT)

#: The kinds of a person's card, and of the product's memory.
CARD_KINDS = ("asked", "decided", "preference", "open", "confidence")
PRODUCT_KINDS = ("promised", "decided", "learned")
#: The label of a nameless paraphrase of what somebody said in private (`Held in confidence`).
VIEW_LABELS = ("view", "concern", "preference", "constraint")

#: The ticket of an event that belongs to no conversation.
NO_CONVERSATION = "product"
#: How long one entry's text may be.
TEXT_CHARS = 300
#: why a correction did not happen when the store did not take its row
NOT_WRITTEN = "not written"
#: How many rows one page of a scan holds.
PAGE_ROWS = 1000


@dataclass(frozen=True)
class Entry:
    """One thing remembered, as the log folds it."""

    id: str
    scope: str
    kind: str
    text: str
    origin_kind: str
    person: str = ""
    conversation: str = ""
    label: str = ""
    topic: str = ""
    ts: str = ""
    #: the raw id of who said it - in the sink's row alone, never in an index item or a prompt
    by: str = field(default="", compare=False, repr=False)


@dataclass
class State:
    """The log folded: what is live, what must not be learned again, what a distiller has read."""

    entries: dict[str, Entry] = field(default_factory=dict)
    tombstones: set[str] = field(default_factory=set)
    spans: dict[str, str] = field(default_factory=dict)


# ── who, and how an entry is named ──────────────────────────────────────────────────────────────

def person_digest(conversation: str = "", user: str = "") -> str:
    """The sealed digest of the person a turn is with: the owner of a private conversation's key,
    otherwise the speaker. The same spelling on the way in (the distiller) and on the way out (the
    turn that asks), so an item is the asker's own exactly when the two agree."""
    from beeverforge.product.conversation import is_private, owner_of, person_of
    from beeverforge.product.speaker import sealed

    key = str(conversation or "")
    if is_private(key):
        return sealed(person_of(key) or owner_of(key))
    return sealed(user)


def normal(text: str) -> str:
    """A text as two spellings of it compare: lower case, no accents, words only."""
    flat = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(re.findall(r"[a-z0-9]+", flat.lower()))


def tomb_hash(person: str, text: str) -> str:
    """What a withdrawn entry leaves behind in place of its words: a digest of who and what."""
    return hashlib.sha256(f"{person}\x1f{normal(text)}".encode()).hexdigest()[:16]


def entry_id(scope: str, person: str, kind: str, text: str) -> str:
    return hashlib.sha256(f"{scope}\x1f{person}\x1f{kind}\x1f{normal(text)}".encode()
                          ).hexdigest()[:12]


def _key(project) -> str:
    if isinstance(project, str):
        return project
    from beeverforge.memory import transcript

    return transcript.partition(project).key


# ── writing ─────────────────────────────────────────────────────────────────────────────────────

def _write(project, *, event: str, ident: str, ticket: str, extra: dict, at: str = "") -> bool:
    """One row. Best-effort in the sink's own way, and LOUD: a memory that quietly stops being
    written looks exactly like a quiet product."""
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    ts = at or datetime.now(UTC).isoformat()
    try:
        landed = deployment_metrics_sink().record(MetricRecord(
            project=_key(project), ticket=ticket or NO_CONVERSATION, ts=ts, kind=KIND,
            role=f"{event}-{ident}", expires_at=None, extra={"op": event, "id": ident, **extra}))
    except Exception as exc:  # noqa: BLE001 - said below, never raised into a turn or a pass
        log.warning("BEEVERFORGE_MEMORY_NOT_WRITTEN event=%s (%s)", event, str(exc)[:160])
        return False
    if not landed:
        log.warning("BEEVERFORGE_MEMORY_NOT_WRITTEN event=%s - the store did not take the row",
                    event)
    return bool(landed)


def add(project, *, scope: str, kind: str, text: str, origin_kind: str, person: str = "",
        conversation: str = "", label: str = "", topic: str = "", by: str = "",
        at: str = "", current: State | None = None) -> Entry | None:
    """Remember one thing. `conversation` is the conversation's DIGEST. None when it was withdrawn
    before (a tombstone), already stands, or could not be written. A pass that writes many hands
    over the `current` state it read once, and it is kept up to date here."""
    said = " ".join(str(text or "").split())[:TEXT_CHARS]
    if not said or scope not in (PERSON, PRODUCT_SCOPE) or origin_kind not in ORIGINS:
        return None
    current = current if current is not None else state(project)
    ident = entry_id(scope, person, kind, said)
    if tomb_hash(person, said) in current.tombstones or ident in current.entries:
        return None
    ts = at or datetime.now(UTC).isoformat()
    entry = Entry(id=ident, scope=scope, kind=kind, text=said, origin_kind=origin_kind,
                  person=person, conversation=conversation, label=label, topic=topic, ts=ts,
                  by=by)
    landed = _write(project, event=ADD, ident=ident, ticket=conversation, at=ts, extra={
        "scope": scope, "kind": kind, "text": said, "origin_kind": origin_kind, "person": person,
        "conversation": conversation, "label": label, "topic": topic, "by": by})
    if landed:
        current.entries[ident] = entry
    return entry if landed else None


def span(project, *, conversation: str, until: str, at: str = "") -> bool:
    """A distiller has read `conversation` (a digest) up to `until`: no text."""
    return _write(project, event=SPAN, ident=hashlib.sha256(
        f"{conversation}|{until}".encode()).hexdigest()[:12], ticket=conversation, at=at,
        extra={"conversation": conversation, "until": until})


# ── reading ─────────────────────────────────────────────────────────────────────────────────────

def _rows(project) -> Iterator[dict]:
    """Every row of kind `memory` of the product, oldest first, in pages - complete at any size."""
    from beeverforge.observability.metrics import KindScanningSink
    from beeverforge.observability.query import records_of_kind
    from beeverforge.observability.registry import deployment_metrics_sink

    key = _key(project)
    sink = deployment_metrics_sink()
    if isinstance(sink, KindScanningSink):
        cursor = ("", "")
        while True:
            got = sink.records_of_kind_after(key, KIND, after=cursor, limit=PAGE_ROWS)
            if not got:
                return
            yield from got
            cursor = (str(got[-1].get("ts", "")), str(got[-1].get("sk", "")))
            if len(got) < PAGE_ROWS:
                return
    limit = PAGE_ROWS
    while True:
        got = records_of_kind(key, KIND, limit=limit)
        if len(got) < limit:
            yield from got
            return
        limit *= 4


def events(project) -> list[dict]:
    """The log, oldest first: each row's `extra`, with its `ts`, `ticket` and `sk`."""
    out = []
    for row in _rows(project):
        extra = dict(row.get("extra") or {})
        if extra.get("op") in EVENTS:
            out.append({**extra, "_ts": str(row.get("ts", "")), "_sk": str(row.get("sk", "")),
                        "_ticket": str(row.get("ticket", ""))})
    out.sort(key=lambda e: (e["_ts"], e["_sk"]))
    return out


def confided_in(project) -> set[str]:
    """The conversations (digests) in which a person told something in confidence, taken back since
    or not: what is read out of them is their person's alone."""
    return {str(e.get("conversation") or "") for e in events(project)
            if e.get("kind") == "confidence"} - {""}


def fold(rows: list[dict]) -> State:
    """The log as it stands: the newest event of an entry wins, a withdrawn one is gone."""
    done = State()
    for row in rows:
        op, ident = row.get("op"), str(row.get("id") or "")
        if op == ADD or op == SUPERSEDE:
            text = " ".join(str(row.get("text") or "").split())
            if not text:
                continue  # blanked: erased with its conversation or its person
            entry = Entry(id=ident, scope=str(row.get("scope") or PRODUCT_SCOPE),
                          kind=str(row.get("kind") or ""), text=text,
                          origin_kind=str(row.get("origin_kind") or PRIVATE),
                          person=str(row.get("person") or ""),
                          conversation=str(row.get("conversation") or ""),
                          label=str(row.get("label") or ""), topic=str(row.get("topic") or ""),
                          ts=row["_ts"], by=str(row.get("by") or ""))
            if tomb_hash(entry.person, entry.text) in done.tombstones:
                continue
            done.entries[ident] = entry
            if op == SUPERSEDE and row.get("replaces"):
                done.entries.pop(str(row["replaces"]), None)
        elif op == FORGET:
            done.entries.pop(ident, None)
        elif op == TOMBSTONE:
            done.tombstones.add(str(row.get("hash") or ""))
        elif op == SPAN:
            conversation = str(row.get("conversation") or "")
            done.spans[conversation] = max(done.spans.get(conversation, ""),
                                           str(row.get("until") or ""))
    # a tombstone written AFTER an add withdraws what that add holds, whatever the order of rows
    for ident in [i for i, e in done.entries.items()
                  if tomb_hash(e.person, e.text) in done.tombstones]:
        done.entries.pop(ident)
    return done


def state(project) -> State:
    return fold(events(project))


def live(project, *, scope: str = "", person: str | None = None) -> list[Entry]:
    """What stands, newest first - `scope` and `person` narrow it."""
    out = [e for e in state(project).entries.values()
           if (not scope or e.scope == scope) and (person is None or e.person == person)]
    return sorted(out, key=lambda e: e.ts, reverse=True)


def card_of(project, person: str) -> list[Entry]:
    """A person's own card, whole: what they asked, decided and prefer, and what is open with
    them. It is what they are shown when they ask what is kept about them, so nothing is cut."""
    if not person:
        return []
    return live(project, scope=PERSON, person=person)


# ── a person's correction ───────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Corrected:
    """What a correction came to. `ok` is False for an entry that is not this person's."""

    ok: bool
    entry: Entry | None = None
    removed: bool = False
    reason: str = ""


def correct(project, *, person: str, entry: str, text: str = "") -> Corrected:
    """A person edits (`text`) or removes (no text) one entry of THEIR card: a superseding event
    plus a tombstone of what they took out, so the distiller does not learn it again from the
    lines it reads. The old words are erased from the log. Another person's entry is refused."""
    current = state(project)
    old = current.entries.get(str(entry or ""))
    if old is None or not person or old.person != person:
        return Corrected(False, reason="no such entry on this card")
    said = " ".join(str(text or "").split())[:TEXT_CHARS]
    if said == old.text:
        return Corrected(True, entry=old)
    new = None
    at = datetime.now(UTC).isoformat()
    # THE NEW WORDS ARE WRITTEN FIRST, and a row the store did not take is a correction that did
    # not happen - said, never "ok": the entry stands as it was when the first write fails
    if said:
        new = replace(old, id=entry_id(old.scope, old.person, old.kind, said), text=said, ts=at)
        # THE SAME NORMAL FORM (accents, case, punctuation only): same id and same tombstone
        # hash, so the old words are respelled in place - a tombstone here would withdraw the
        # entry just written, and a `replaces` of its own id would drop it when folded
        respelled = new.id == old.id
        landed = _write(project, event=SUPERSEDE, ident=new.id, ticket=old.conversation,
                        at=new.ts,
                        extra={"replaces": "" if respelled else old.id, "scope": new.scope,
                               "kind": new.kind, "text": said, "origin_kind": new.origin_kind,
                               "person": new.person, "conversation": new.conversation,
                               "label": new.label, "topic": new.topic, "by": new.by})
    else:
        respelled = False
        landed = _write(project, event=FORGET, ident=old.id, ticket=NO_CONVERSATION, at=at,
                        extra={})
    if not landed:
        return Corrected(False, reason=NOT_WRITTEN)
    if not respelled and not _write(project, event=TOMBSTONE, ident=old.id,
                                    ticket=NO_CONVERSATION,
                                    extra={"hash": tomb_hash(old.person, old.text)}):
        # NOT DONE, SO NOTHING CHANGES: the first row is taken back under its own key - the card
        # stands as it was, the new words leave the log, and the same correction can be asked again
        if said:
            _take_back(project, event=SUPERSEDE, ident=new.id, ticket=old.conversation, at=at)
        else:
            _take_back(project, event=FORGET, ident=old.id, ticket=NO_CONVERSATION, at=at)
        return Corrected(False, reason=NOT_WRITTEN)
    # the old words go; a respelling keeps its own new row, which has the same id
    _blank(project, lambda row: row.get("id") == old.id and row.get("op") in (ADD, SUPERSEDE)
           and bool(str(row.get("text") or ""))
           and (not respelled or " ".join(str(row.get("text")).split()) == old.text))
    # THE ENTRY TAKEN OUT IS HANDED BACK TOO on a removal (`new` is None then): a caller that
    # names what it removed, not merely that it did, needs the words that are now gone from here
    return Corrected(True, entry=new or old, removed=not said)


def _take_back(project, *, event: str, ident: str, ticket: str, at: str) -> bool:
    """The row `_write` wrote for `event` and `ident` at `at`, written again under the same key as
    an event no fold reads (a write with the same key replaces the row): it no longer counts, and
    its words are gone. Said by name either way - a correction taken back is not a quiet one."""
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    try:
        landed = deployment_metrics_sink().record(MetricRecord(
            project=_key(project), ticket=ticket or NO_CONVERSATION, ts=at, kind=KIND,
            role=f"{event}-{ident}", expires_at=None, extra={"op": TAKEN_BACK, "id": ident}))
    except Exception as exc:  # noqa: BLE001 - said below; the caller already answers "not done"
        log.warning("BEEVERFORGE_MEMORY_CORRECTION_HALF_DONE event=%s - the row could not be "
                    "taken back (%s)", event, str(exc)[:160])
        return False
    if not landed:
        log.warning("BEEVERFORGE_MEMORY_CORRECTION_HALF_DONE event=%s - the store did not take "
                    "the row back", event)
        return False
    log.warning("BEEVERFORGE_MEMORY_CORRECTION_TAKEN_BACK event=%s - its tombstone was not "
                "written, so the correction changed nothing", event)
    return True


# ── erasing ─────────────────────────────────────────────────────────────────────────────────────

def _blank(project, which) -> int:
    """The rows `which` picks, written again under their own key with no text and no source - a
    write with the same key replaces the row, as `transcript.erase` does where it cannot delete."""
    from beeverforge.observability.metrics import MetricRecord
    from beeverforge.observability.registry import deployment_metrics_sink

    sink, key, blanked = deployment_metrics_sink(), _key(project), 0
    for row in _rows(project):
        extra = dict(row.get("extra") or {})
        if extra.get("op") not in (ADD, SUPERSEDE) or not which(extra):
            continue
        ticket, ts = str(row.get("ticket", "")), str(row.get("ts", ""))
        role = str(row.get("role", "")) or f"{extra['op']}-{extra.get('id', '')}"
        extra.update(text="", by="", topic="")
        sink.record(MetricRecord(project=key, ticket=ticket, ts=ts, kind=KIND, role=role,
                                 expires_at=None, extra=extra))
        blanked += 1
    return blanked


def forget_conversation(project, conversation: str) -> int:
    """A person deleted a conversation: everything the role remembered from it goes (`conversation`
    is its KEY). A `forget` event for each entry that stood - with no text and no conversation
    mark, so a copy of the log from before still folds to nothing - then the conversation's rows
    deleted outright by their key, or, where the store cannot, written again with no text. How
    many entries went."""
    from beeverforge.observability.metrics import TicketDeletingSink
    from beeverforge.observability.registry import deployment_metrics_sink
    from beeverforge.product.index.items import conversation_digest
    from beeverforge.product.speaker import sealed

    digest = conversation_digest(conversation)
    if not digest:
        return 0
    # …and under the short digest: a session's `remember` wrote its entries with it at first
    marks = (digest, sealed(conversation))
    gone = [e for e in state(project).entries.values() if e.conversation in marks]
    for entry in gone:
        _write(project, event=FORGET, ident=entry.id, ticket=NO_CONVERSATION, extra={})
    sink = deployment_metrics_sink()
    if isinstance(sink, TicketDeletingSink):
        key = _key(project)
        for mark in marks:
            sink.delete_ticket(key, KIND, mark)
    else:
        _blank(project, lambda row: row.get("conversation") in marks)
    return len(gone)


def forget_person(project, person: str) -> int:
    """'Forget me': every entry about this person withdrawn and its words erased, with a tombstone
    of each so the lines still kept do not teach it again. How many entries. RAISES when a row of
    the withdrawal was not written: the words are erased, but the entry could be learned again."""
    if not person:
        return 0
    gone = [e for e in state(project).entries.values() if e.person == person]
    lost = 0
    for entry in gone:
        landed = _write(project, event=TOMBSTONE, ident=entry.id, ticket=NO_CONVERSATION,
                        extra={"hash": tomb_hash(entry.person, entry.text)})
        landed = _write(project, event=FORGET, ident=entry.id, ticket=NO_CONVERSATION,
                        extra={}) and landed
        lost += 0 if landed else 1
    _blank(project, lambda row: row.get("person") == person)
    if lost:
        raise RuntimeError(f"{NOT_WRITTEN}: {lost} of {len(gone)} entries could not be withdrawn "
                           "- what is left may be learned again")
    return len(gone)


def forget_product(project) -> int:
    """Everything remembered of a product, for `project forget`: the store's own delete by kind."""
    from beeverforge.observability.metrics import ForgettingSink
    from beeverforge.observability.registry import deployment_metrics_sink

    sink = deployment_metrics_sink()
    if not isinstance(sink, ForgettingSink):
        raise NotImplementedError("this deployment's metrics store does not delete by kind")
    return int(sink.forget(_key(project), kind=KIND))


__all__ = [
    "ADD", "CARD_KINDS", "FORGET", "KIND", "ORIGINS", "PERSON", "PRIVATE", "PRODUCT",
    "PRODUCT_KINDS", "PRODUCT_SCOPE", "ROOM", "SHARED", "SPAN", "SUPERSEDE", "TOMBSTONE",
    "VIEW_LABELS", "Corrected", "Entry", "State", "add", "card_of", "correct", "entry_id",
    "events", "fold", "forget_conversation", "forget_person", "forget_product", "live", "normal",
    "person_digest", "span", "state", "tomb_hash",
]
