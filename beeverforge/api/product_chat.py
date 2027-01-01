"""The product chat on the panel's socket: one reader per open conversation, and every frame to
whoever may read it (#266 slice 5, ADR-0051 D13 and D15).

WHAT IT REPLACES. The product page was a form that polled: a message went to `product_say`, which
held the request open while the door polled the conversation for the answer (`door.converse`),
the page then re-read the thread every five seconds for five minutes in case the answer came later,
and the room was re-read every thirty seconds in case somebody else had spoken. Three clocks, one
set per tab, for a conversation that already knew the moment anything happened in it.

HOW IT WORKS NOW. A page opens `/api/product/stream` and subscribes to one conversation — the
project's room, or its person's own. A message it sends goes through the door and returns at once
(`product_say` with `wait=false`). What the conversation hears and publishes is read HERE, once per
open conversation however many tabs show it, from the conversation's own workflow
(`ConversationWorkflow.watch`: every entry numbered, read after a cursor) — the one way out of
ADR-0051 D13 — and handed to each subscriber this module lets read it. On (re)subscribing a page
is handed the conversation's recent turns from the transcript, which is the record; a socket that
dropped reconnects and catches up the same way. After them come the messages the conversation has
taken and no turn has begun on, which the transcript does not hold yet (`_still_waiting`).

NOT AN EVENT BUS, for the reason `api/app.py::_Broadcast` gives: the producer is the worker, in
another process, and what the two share is the durable engine. So this reads the engine on a
short clock while a conversation is open, and nothing reads it for a conversation nobody shows —
where the page used to read the store on a long clock whether anybody was writing or not.

THE FILTER IS THE ROUTING (`may_receive`). Every frame is offered to every subscriber of this
process and each one is ASKED: a private conversation's frames reach only the person whose key it
is — not because a subscription happened to be made right, but by a check made on every frame —
and a room's reach the people who may read the product area. What a subscriber is told about the
queue is its own place in it and never anybody else's name (ADR-0051 D5).

WHAT STREAMS, AND WHAT DOES NOT. The role's answer is post-processed before anybody may see it —
markers stripped, a request turned into a staged draft, a claimed write flagged — so the FINAL
`reply` frame is still the whole of it, published once, exactly as it always was. Beside it, WHILE
THE MODEL WRITES (#1030), the turn tells its conversation the text so far (`product/streaming.py`),
and this reads it with the rest of the presence and hands every subscriber who may read the
conversation two frames a page may ignore: `reply_partial` — the text so far, whole, at most every
`STREAM_TICK` — and `status` — ONE plain line, in the person's words, of what the role is doing
("lendo os requisitos", "escrevendo a resposta", or that a message is queued), which the page
replaces in place. Neither names a path, a tool or a person. The presence this module publishes
(`thinking`, then `answering` as the reply goes out) is what a page that ignores them shows — and,
since #395, WHAT the role is doing while it thinks (`stage`), one line the page replaces in place.

A PERSON ENDS AN ANSWER with a `stop` message (#1016): the socket performs the `product_stop` row
as the person it speaks for, and says what came of it in an `ack`.
"""

from __future__ import annotations

import asyncio
import contextlib
import copy
import itertools
import logging
import time
import weakref
from dataclasses import dataclass, field

from beeverforge.api import event_feed
from beeverforge.product.addressing import HANDLES

log = logging.getLogger("beeverforge.api.product_chat")

#: How often an open conversation is read while something is happening in it (a message waiting,
#: a turn running), while nothing is, and after the engine did not answer.
BUSY_TICK = 0.4
IDLE_TICK = 1.5
AWAY_TICK = 5.0
#: How often what waits is read again while a page shows buttons for it: an answer given through
#: `product_answer` adds nothing to the conversation this reads.
STAGED_TICK = AWAY_TICK
#: …and while a turn is writing its answer: about every 150 ms, which is how often the page asked
#: to be told the text so far (#1030).
STREAM_TICK = 0.15
#: The one bound on asking a conversation what waits in it, its reads together, before a history
#: goes without: as long as one read of it is given (`door.watch`).
WAITING_WITHIN = 2.0

#: How many frames wait for one socket. A socket that falls this far behind is told to catch up
#: from the transcript (`resync`) rather than handed a conversation with a hole in it.
QUEUE = 128

#: For how long after a page was handed the recent turns a live frame saying the same words is
#: the same turn — recorded in the transcript just before the page read it, and published just
#: after. DUPLICATES RATHER THAN GAPS: the history is read after the subscription is live, so a turn
#: is in the history, in a live frame, or in both, and never in neither.
ECHO_SECONDS = 10.0
#: How many of the last turns of that history such a frame is compared with.
ECHO_TURNS = 6

#: The presence a page shows — ADR-0051 D15's words, and `offline` for an engine that did not
#: answer, which is not a role with nothing to do.
IDLE, THINKING, ANSWERING, OFFLINE = "idle", "thinking", "answering", "offline"

#: A subscriber nobody has told yet what waits for it — distinct from None, which is "nothing".
_UNTOLD = object()


def staged_for(project, conversation: str, person: str) -> dict | None:
    """What waits for `person`'s answer in `conversation` — `{token, approve, reject, proposal}`
    or None — AS THE STORE SAYS IT (#443, `staging.waiting_in`). `proposal` is the requirement a
    draft stages, whole (`engine.proposal_of`), `None` for a proposal that is not one: a page that
    reloads draws the card again from it.

    THE PAGE REPLACES ITS OWN WITH THIS, never keeps a token this did not name. It kept the token
    of the last reply that carried buttons until somebody clicked one, so a proposal answered any
    other way — a typed "sim", a click in another tab, an expiry — left its buttons on the page,
    and a history read after a restart drew them alone, under no question."""
    from beeverforge.product.staging import waiting_in

    waiting = waiting_in(project, conversation, person)
    if waiting is None:
        return None
    return _drawn(project, conversation, person, waiting)


def drawn_for(project, conversation: str, person: str, wait) -> dict:
    """`staged_for`'s fields for `wait`, one of the proposals waiting in `conversation`
    (`waiting.Wait`): a second one has buttons of its own."""
    from beeverforge.product.staging import buttons_of

    return _drawn(project, conversation, person, buttons_of(project, wait))


def _drawn(project, conversation: str, person: str, waiting: dict) -> dict:
    proposal, batch = _what_waits(project, conversation, person, waiting["token"])
    # THE BATCH ONLY WHEN THERE IS ONE: what a subscriber was last told is compared whole, and a
    # key that is always null would read as a change to every page told before it existed
    return {**waiting, "proposal": proposal, **({"batch": batch} if batch else {})}


def _what_waits(project, conversation: str, person: str,
                token: str) -> tuple[dict | None, dict | None]:
    """`(proposal, batch)` behind the proposal `token` names, as its staged entry holds it: the
    whole requirement a draft stages, and every decision a batch stages for one yes (the call of
    2026-12-12) — each None when it stages none, or when the entry cannot be read (the buttons
    still stand)."""
    try:
        from beeverforge.product.engine import batch_of, proposal_of
        from beeverforge.product.staging import key_for, pending_for, proposal_token

        for key in dict.fromkeys((key_for(conversation, person), conversation)):
            entry = pending_for(key, project=project)
            if entry is not None and proposal_token(key, entry) == token:
                found, batch = proposal_of(entry, project), batch_of(entry, project)
                return (found.framed() if found is not None else None,
                        batch.model_dump(mode="json") if batch is not None else None)
    except Exception:  # noqa: BLE001 — the buttons are right without the card, and the log says why
        log.warning("the proposal waiting in %s could not be read", conversation, exc_info=True)
    return None, None


@dataclass(eq=False)
class Subscriber:
    """One socket, subscribed to one conversation.

    `person` is the actor's id — whose place in the queue this subscriber is told, and whose own
    messages are `mine`. `own` is the actor's private key (`person:`/`visitor:`, or "" for a
    caller the panel could not key); `may_read_room` whether the actor may read the product area.
    `generation` changes when the socket subscribes again, so a frame queued for the conversation
    it left is not delivered into the one it joined. `held` gathers what arrives while the
    subscriber's history is being read, so the history is always the first thing it is handed."""

    person: str
    own: str
    product: str
    project: str
    conversation: str
    may_read_room: bool
    frames: asyncio.Queue
    generation: int = 0
    held: list | None = field(default_factory=list)
    echoes: list[tuple[str, str]] = field(default_factory=list)
    echo_until: float = 0.0
    presence: dict | None = None
    #: A conversation only some of the product's readers may open (a needs-action one): what is
    #: said in it is journaled for this socket's own person alone
    restricted: bool = False
    #: The proposal this subscriber was last told is waiting (`staged_for`), so a `staged` frame
    #: is said when it changes and never on every read. `_UNTOLD` until its history is read.
    staged: object = field(default_factory=lambda: _UNTOLD)


def may_receive(sub: Subscriber, *, product: str, conversation: str) -> bool:
    """WHETHER ONE FRAME OF ONE CONVERSATION MAY REACH ONE SUBSCRIBER — asked for every frame.

    A frame reaches only a subscriber of THAT conversation of THAT product. A private one reaches
    only the person whose key it is: `own` is minted by the panel from who the credential names
    (`api/app.py::_conversation_of`), never taken from the page, so a subscription that somehow
    named another person's key would still be handed nothing of theirs. A room reaches whoever may
    read the product area — the rule every read of the room already has (`product_thread`)."""
    from beeverforge.product.conversation import is_private, owner_of

    if sub.product != product or sub.conversation != conversation:
        return False
    if is_private(conversation):
        # ITS OWNER, whichever of their sessions it is (#335)
        return bool(sub.own) and owner_of(conversation) == sub.own
    return sub.may_read_room


def presence_for(raw: dict | None, person: str) -> dict:
    """The role's presence in a conversation, as ONE person may see it.

    `raw` is the conversation's own account (`ConversationWorkflow.watch`), which names whose
    messages wait; what comes out names nobody. `ahead` is how many turns come before this
    person's — 0 when none of theirs is waiting, or when theirs is next and nothing runs.

    `stage` IS WHAT THE ROLE IS DOING NOW (#395), in the person's words — "lendo o quadro" — and
    present only while it is thinking and has said one. The frame is deduplicated per subscriber
    (`_put`), so a page is handed each stage once and REPLACES the last with it: one status line,
    never a bubble per stage. A turn past its bound is still at work (`working`), so the role is
    still thinking — the silence #395 measured began exactly where this used to say idle."""
    if raw is None:
        return {"kind": "presence", "state": OFFLINE, "ahead": 0}
    waiting = [str(w) for w in (raw.get("waiting") or [])]
    running = bool(raw.get("running"))
    busy = (running or int(raw.get("fast") or 0) > 0 or bool(waiting)
            or int(raw.get("working") or 0) > 0)
    ahead = waiting.index(person) + (1 if running else 0) if person in waiting else 0
    stage = str(raw.get("stage") or "").strip() if busy else ""
    return {"kind": "presence", "state": THINKING if busy else IDLE, "ahead": ahead,
            **({"stage": stage} if stage else {})}


def _seconds(value) -> float | None:
    """A duration a reply carries, or `None`: unknown is never zero."""
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) \
        else None


def _u16(text: str) -> int:
    """The length a page measures `text` by (UTF-16 code units), as its string offsets count."""
    return len(text.encode("utf-16-le")) // 2


def served_with_folds(text: str, folds, project, *, served_by=None) -> tuple[str, list[dict]]:
    """The answer as the panel is served it, with where its folded proposals lie in THAT text, in
    the units the page counts. Served piece by piece, so a link written into the words before a
    proposal moves its offsets and never the proposal's own words: the folds are read from the
    stored words, and the text is the same one `served` makes of it, whole."""
    from beeverforge.memory.transcript import fold_rows
    from beeverforge.product.links import served

    serve = served_by or served
    kept = fold_rows(folds, length=len(text))
    if not kept:
        return serve(text, project), []
    out, at, drawn = "", 0, []
    for fold in kept:
        out += serve(text[at:fold["start"]], project)
        start = _u16(out)
        out += serve(text[fold["start"]:fold["end"]], project)
        drawn.append({**fold, "start": start, "end": _u16(out)})
        at = fold["end"]
    return out + serve(text[at:], project), drawn


_LINE = "\x00see_all"


def served_with_see_all(text: str, folds, see_all, project, *, served_by=None
                        ) -> tuple[str, list[dict], dict | None]:
    """`served_with_folds`, and where the plain line the control stands for lies in THAT text,
    in the units the page counts: `(text, folds, see_all)`, the last as a page reads it, `None` for
    a row that has none. The line is served as a piece of its own beside the folds, so its offsets
    are the ones the page measures in the text it is handed."""
    from beeverforge.memory.transcript import fold_rows, see_all_row

    row = see_all_row(see_all, length=len(text))
    if row is None:
        return (*served_with_folds(text, folds, project, served_by=served_by), None)
    spans = [{"start": row["line_start"], "end": row["line_end"], "title": _LINE}] \
        if row["line_start"] >= 0 else []
    mixed = sorted([*fold_rows(folds, length=len(text)), *spans], key=lambda one: one["start"])
    served, drawn = served_with_folds(text, mixed, project, served_by=served_by)
    folds_out = [one for one in drawn if one["title"] != _LINE]
    line = next((one for one in drawn if one["title"] == _LINE), None)
    return served, folds_out, {**row, "line_start": line["start"] if line else -1,
                               "line_end": line["end"] if line else -1}


def frames_of(entry: dict, sub: Subscriber) -> list[dict]:
    """The frames one numbered entry of the conversation becomes, for one subscriber."""
    seq = int(entry.get("seq") or 0)
    if entry.get("type") == "said":
        speaker = str(entry.get("speaker") or "")
        # `overheard`: said to the room, not to the role (ADR-0051 D14) — nobody waits for an
        # answer to it
        return [{"kind": "said", "seq": seq, "id": str(entry.get("id") or ""),
                 "text": str(entry.get("text") or ""), "speaker": speaker,
                 "mine": bool(speaker) and speaker == sub.person,
                 "overheard": bool(entry.get("overheard")),
                 **({"attachments": list(entry["attachments"])}
                    if entry.get("attachments") else {})}]
    from beeverforge.memory.transcript import filed_rows, performed_rows
    from beeverforge.product.engine import proposal_frame

    out = []
    for n, reply in enumerate(entry.get("replies") or []):
        # WHAT THE ROLE NAMES CARRIES ITS LINK HERE, where the panel is served it — the answer
        # itself is stored and parsed as plain text (T4) — AND WHERE ITS PROPOSALS APPENDED WHOLE
        # LIE, when it has any: a reply without them is the frame it always was
        text, folds, see_all = served_with_see_all(
            str(reply.get("text") or ""), reply.get("folds"), reply.get("see_all"),
            getattr(sub, "project", ""))
        out.append({"kind": "reply", "seq": seq, "id": f"{seq}.{n}",
                    "text": text, **({"folds": folds} if folds else {}),
                    **({"see_all": see_all} if see_all else {}),
                    "type": str(reply.get("kind") or "answer"),
                    "in_reply_to": str(reply.get("in_reply_to") or ""),
                    "options": reply.get("options") or None,
                    "proposal": proposal_frame(reply.get("proposal")),
                    # EVERY DECISION OF A BATCH behind its one question — `null` for any other
                    "batch": reply.get("batch") or None,
                    "final": bool(entry.get("final", True)),
                    # HOW LONG THE ANSWER TOOK, in seconds (#1017) - `null` when not measured
                    "took_s": _seconds(reply.get("took_s")),
                    # WHAT IT FILED into the product's documents (K3), `[]` when nothing
                    "filed": filed_rows(reply.get("filed")),
                    # WHAT A YES PERFORMED, card by card (2026-12-12) - `[]` when nothing
                    "performed": performed_rows(reply.get("performed"))})
    return out


class _Watch:
    """The one reader of one open conversation."""

    def __init__(self, hub: ProductChat, product: str, conversation: str,
                 since: int | None = None) -> None:
        from beeverforge.product import door

        self.hub, self.product, self.conversation = hub, product, conversation
        self.wid = door.workflow_id(product, conversation)
        #: `since` resumes a reader that stopped: what came after it is told, not history
        self.since = since
        self.cursor = since or 0
        self.raw: dict | None = {"running": False, "fast": 0, "waiting": []}
        self.primed = asyncio.Event()
        self.poke = asyncio.Event()
        self.task: asyncio.Task | None = None
        #: what this reader last told about the turn's text and status, so each is told once
        self._partial: tuple[str, int] | None = None
        self._status: tuple[str, str] = ("", "")
        #: the last frames of each, for a subscriber who joins while the turn runs - `None` once
        #: the status is cleared or the text is gone (the turn ended)
        self.last_status: dict | None = None
        self.last_partial: dict | None = None
        self._staged_at = 0.0

    async def run(self) -> None:
        while True:
            try:
                tick = await self._once()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — one bad read must not end the watch
                log.warning("the product chat could not read %s (%s)", self.wid, str(exc)[:200])
                tick = AWAY_TICK
            finally:
                self.primed.set()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self.poke.wait(), timeout=tick)
            self.poke.clear()

    async def _once(self) -> float:
        from beeverforge.product import door, engine_words

        try:
            client = await self.hub.engine()
            got = await door.watch(client, self.wid, self.cursor)
            got = await asyncio.to_thread(engine_words.open_watched, got, self.product,
                                          self.conversation)
        except door.NotStarted:
            self._present({"running": False, "fast": 0, "waiting": []})
            return IDLE_TICK
        except Exception as exc:  # noqa: BLE001 — an engine that did not answer is a presence
            log.info("the product chat could not reach %s (%s)", self.wid, str(exc)[:160])
            self._present(None)
            return AWAY_TICK
        seq = int(got.get("seq") or 0)
        entries = list(got.get("entries") or [])
        # THE FIRST READ ONLY SETS THE CURSOR: what came before it is history, and a subscriber is
        # handed history from the transcript. A conversation started again from nothing (its
        # count below the cursor) is read from its beginning.
        said = []
        if self.primed.is_set() or self.since is not None or seq < self.cursor:
            self._deliver(entries)
            said = entries
        # SOMETHING WAS SAID OR ANSWERED: what waits may have changed — a proposal staged, or one
        # answered by a typed yes the reply after it only thanks for (#443)
        if said or (time.monotonic() >= self._staged_at
                    and self.hub.shows_buttons(self.product, self.conversation)):
            self._staged_at = time.monotonic() + STAGED_TICK
            await self.hub.restage(self.product, self.conversation)
        self.cursor = seq
        self._present(got.get("presence") or {})
        raw = self.raw or {}
        if raw.get("partial"):
            return STREAM_TICK
        return BUSY_TICK if (raw.get("running") or raw.get("fast") or raw.get("waiting")
                             or raw.get("working")) else IDLE_TICK

    def _deliver(self, entries: list[dict]) -> None:
        if any(e.get("type") == "replies" and e.get("replies") for e in entries):
            # THE REPLY GOES OUT, said as a presence first — the one moment `answering` is true
            # while nothing streams; the presence read next says what the role does after it
            self.hub.offer(self.product, self.conversation,
                           lambda _sub: {"kind": "presence", "state": ANSWERING, "ahead": 0},
                           presence=True)
        for entry in entries:
            self.hub.offer(self.product, self.conversation,
                           lambda sub, entry=entry: frames_of(entry, sub))

    def _present(self, raw: dict | None) -> None:
        self.raw = raw
        self.hub.offer(self.product, self.conversation,
                       lambda sub: presence_for(raw, sub.person), presence=True)
        self._stream(raw or {})

    def _stream(self, raw: dict) -> None:
        """THE TURN'S STATUS LINE AND THE TEXT IT HAS WRITTEN (#1030), each handed once per
        change, to whoever may read the conversation — offered to every subscriber and asked, like
        a reply. A status that goes ("") is handed as cleared, for the turn it was about."""
        turn, words = str(raw.get("turn") or ""), str(raw.get("stage") or "").strip()
        status = (turn, words) if turn and words else ("", "")
        if status != self._status:
            before, self._status = self._status, status
            about, said = status if status[0] else (before[0], "")
            frame = _Change({"kind": "status", "conversation": self.conversation,
                             "turn": about, "text": said}, next(_CHANGES))
            # KEPT FOR A SUBSCRIBER WHO JOINS MID-TURN (`ProductChat.subscribe`): frames go once
            # per change, so a second tab would see nothing until the next one. A cleared status
            # is kept as nothing - there is nothing to show.
            self.last_status = frame if status[0] else None
            self._offer(frame)
        partial = raw.get("partial") or {}
        key = (str(partial.get("turn") or ""), int(partial.get("n") or 0)) if partial else None
        if key != self._partial:
            self._partial = key
            if partial:
                frame = {"kind": "reply_partial", "conversation": self.conversation,
                         "turn": key[0], "text": str(partial.get("text") or ""), "n": key[1]}
                self.last_partial = dict(frame)
                self._offer(frame)
            else:
                self.last_partial = None

    def _offer(self, frame: dict) -> None:
        self.hub.offer(self.product, self.conversation, lambda _sub: copy.copy(frame))


class ProductChat:
    """The fan-out of one event loop: its subscribers, and a reader per open conversation."""

    def __init__(self, engine=None) -> None:
        self._subs: set[Subscriber] = set()
        self._watches: dict[tuple[str, str], _Watch] = {}
        self._engine = engine

    async def engine(self):
        if self._engine is not None:
            return await self._engine()
        from beeverforge.product import door

        return await door._engine()

    async def subscribe(self, sub: Subscriber, *, since: int | None = None) -> None:
        """Attach `sub`, starting its conversation's reader if nobody was reading it, and return
        once that reader has read the conversation once — so its live frames start after a cursor
        that was set before its history is read. What arrives meanwhile is HELD (`release`)."""
        self._subs.add(sub)
        key = (sub.product, sub.conversation)
        watch = self._watches.get(key)
        if watch is None or watch.task is None or watch.task.done():
            watch = _Watch(self, sub.product, sub.conversation, since)
            self._watches[key] = watch
            watch.task = asyncio.create_task(watch.run())
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(watch.primed.wait(), timeout=AWAY_TICK)
        self._put(sub, presence_for(watch.raw, sub.person), presence=True)
        # A TURN ALREADY UNDER WAY: the status and the text so far, as the others were handed
        # them - the transcript never holds a partial, so the history cannot say it
        if may_receive(sub, product=sub.product, conversation=sub.conversation):
            for frame in (watch.last_status, watch.last_partial):
                if frame:
                    self._put(sub, copy.copy(frame))

    def release(self, sub: Subscriber, first: dict) -> None:
        """Hand `sub` the frame that opens its subscription — its history — and then everything
        that was held while it was read, in the order it arrived."""
        held, sub.held = list(sub.held or []), None
        self._queue(sub, first)
        for frame in held:
            self._queue(sub, frame)

    def unsubscribe(self, sub: Subscriber) -> None:
        self._subs.discard(sub)
        key = (sub.product, sub.conversation)
        if any((s.product, s.conversation) == key for s in self._subs):
            return
        watch = self._watches.pop(key, None)
        if watch is not None and watch.task is not None:
            watch.task.cancel()

    def shows_buttons(self, product: str, conversation: str) -> bool:
        """Whether a page of this conversation was told that something waits for its answer."""
        return any(isinstance(s.staged, dict) for s in self._subs
                   if (s.product, s.conversation) == (product, conversation))

    async def restage(self, product: str, conversation: str) -> None:
        """Tell every subscriber of this conversation what waits for its answer now, when that is
        not what it was last told (#443). One store read per person, off the loop."""
        from beeverforge.registry import ProjectRegistry

        subs = [s for s in list(self._subs)
                if may_receive(s, product=product, conversation=conversation)
                and s.staged is not _UNTOLD]
        said: dict[tuple[str, str], dict | None] = {}
        for sub in subs:
            who = (sub.project, sub.person)
            if who not in said:
                def _read(name=sub.project, person=sub.person):
                    try:
                        project = ProjectRegistry().get(name)
                    except KeyError:
                        return None
                    return staged_for(project, conversation, person)
                said[who] = await asyncio.to_thread(_read)
            now = said[who]
            if now != sub.staged:
                sub.staged = now
                self._put(sub, {"kind": "staged", "staged": now})

    def followed(self, product: str, conversation: str) -> bool:
        """Whether a reader of this conversation is running, whether or not it has read yet."""
        watch = self._watches.get((product, conversation))
        return watch is not None and watch.task is not None and not watch.task.done()

    def cursor(self, product: str, conversation: str) -> int | None:
        """Where this conversation's reader is, once it has read it."""
        watch = self._watches.get((product, conversation))
        return watch.cursor if watch is not None and watch.primed.is_set() else None

    async def said_since(self, product: str, conversation: str, cursor: int, *,
                         open_only: bool = False) -> list[dict]:
        """What this conversation published after `cursor`; its reader's own place is not moved.
        `open_only` refuses to be told by a conversation that was closed."""
        from beeverforge.product import door, engine_words

        try:
            got = await door.watch(await self.engine(), door.workflow_id(product, conversation),
                                   cursor, open_only=open_only)
        except door.NotStarted:
            return []
        got = await asyncio.to_thread(engine_words.open_watched, got, product, conversation)
        return list(got["entries"])

    async def where(self, product: str, conversation: str, message_id: str) -> str:
        """Where one message stands, as its conversation says — "" when it did not say."""
        from beeverforge.product import door

        got = await door._where(await self.engine(), door.workflow_id(product, conversation),
                                message_id, open_only=True)
        return str((got or {}).get("state") or "")

    async def working(self, product: str, conversation: str) -> set[str]:
        """The ids of the turns still at work in this conversation."""
        from beeverforge.product import door

        return set(await door.working(await self.engine(),
                                      door.workflow_id(product, conversation)))

    def poke(self, product: str, conversation: str) -> None:
        """Something was just sent into this conversation: read it now, not at the next tick."""
        watch = self._watches.get((product, conversation))
        if watch is not None:
            watch.poke.set()

    def offer(self, product: str, conversation: str, frames, *, presence: bool = False) -> None:
        """Offer one conversation's frames to every subscriber, and hand them to whoever
        `may_receive` them. `frames` makes the frame (or the list of frames) for one subscriber."""
        for sub in list(self._subs):
            if not may_receive(sub, product=product, conversation=conversation):
                continue
            made = frames(sub)
            for frame in (made if isinstance(made, list) else [made]):
                self._put(sub, frame, presence=presence)

    def _put(self, sub: Subscriber, frame: dict, *, presence: bool = False) -> None:
        if presence:
            # A PRESENCE THAT DID NOT CHANGE IS NOT SAID AGAIN — the reader reads on a clock
            if frame == sub.presence:
                return
            sub.presence = frame
        if sub.held is not None:
            sub.held.append(frame)
            return
        self._queue(sub, frame)

    def _queue(self, sub: Subscriber, frame: dict) -> None:
        if self._an_echo(sub, frame):
            return
        try:
            sub.frames.put_nowait((sub.generation, frame))
        except asyncio.QueueFull:
            # A SOCKET THIS FAR BEHIND IS TOLD TO CATCH UP, never handed a conversation with a
            # hole in it: what it missed is in the transcript, which subscribing again reads
            while not sub.frames.empty():
                sub.frames.get_nowait()
            sub.frames.put_nowait((sub.generation, {"kind": "resync"}))

    @staticmethod
    def _an_echo(sub: Subscriber, frame: dict) -> bool:
        """Whether a live frame says what the history just handed to this subscriber already said
        (`ECHO_SECONDS`) — dropped once, the first time it is seen."""
        if not sub.echoes:
            return False
        if time.monotonic() > sub.echo_until:
            sub.echoes = []
            return False
        role = {"said": "person", "reply": "agent"}.get(frame.get("kind"))
        if not role:
            return False
        # BY IDENTITY FIRST (#402): a person's line is the same turn when it carries the same id,
        # an answer when it answers the same message. The words decide only for a history row
        # recorded with neither, so an answer that merely says what an earlier one said — the same
        # "Registrado." to a second proposal — is delivered, never taken for its echo.
        for said in (_echo_key(role, frame.get("id") if role == "person"
                               else frame.get("in_reply_to"), ""),
                     _echo_key(role, "", frame.get("text"))):
            if said[1] and said in sub.echoes:
                sub.echoes.remove(said)
                return True
        return False


#: One fan-out per event loop. A panel runs on one loop; a test client may run each socket on a
#: loop of its own, and a queue or a task must never be shared across two — each loop's fan-out
#: reads the engine for its own subscribers (the pool `runtime/temporal/view.connect` keys by
#: loop, for the same reason).
_hubs: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def hub() -> ProductChat:
    loop = asyncio.get_running_loop()
    found = _hubs.get(loop)
    if found is None:
        found = _hubs[loop] = ProductChat()
    return found


# ── the panel's own way of detecting a mention (#266 slice 6, ADR-0051 D14) ────────────────────

#: The handles the panel's room reads as naming the product role, besides the role's own name, are
#: the core's (`product/addressing.HANDLES`), which reads them out of a yes the same way (#667).


def _flat(text: str) -> str:
    """Lower case, accents off — `@Nína` and `@nina` name the same role."""
    import unicodedata

    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore") \
        .decode().lower()


def mentions_the_role(text: str, project) -> bool:
    """WHETHER A MESSAGE IN THE PANEL'S ROOM NAMES THE PRODUCT ROLE — the panel's detection, the
    one part of D14 that is the transport's (`product/addressing.py` is the core's).

    `@` and the role's name (`product.agent_name`, whole or its first word) or one of `HANDLES`,
    as a whole word, anywhere in the message, ignoring case and accents: `@Nina, can you…`,
    `… right @po?`. Nothing else is a mention: a message that merely contains the name is people
    talking ABOUT the role, which is exactly what a room is for."""
    import re

    name = str(getattr(getattr(project, "product", None), "agent_name", "") or "").strip()
    names = {*HANDLES}
    if name:
        names |= {_flat(name), _flat(name.split()[0])}
    said = _flat(text)
    return any(re.search(rf"(?<![\w@])@{re.escape(n)}(?![\w])", said) for n in names if n)


# ── one socket ──────────────────────────────────────────────────────────────────────────────────

def conversation_for(actor, project, asked: dict) -> tuple[str, str]:
    """`(key, "")` — the conversation a subscription is for — or `("", why)`.

    THE PAGE NEVER NAMES A PRIVATE CONVERSATION. It says `room` (the project's room) or not (its
    person's own), and may name a room thread; the key is resolved by the rule every product row
    uses (`product/conversation.py::key_for`) against the key the panel minted for this person —
    so a private key that is not the person's own is refused here, before anything is read.

    A SESSION IS NAMED BY ITS ID ALONE (#335): `session` beside `room: false` is one of the
    person's own conversations, built on the key the panel minted — the page still never spells
    a private key, and cannot name somebody else's session because it cannot name their key."""
    from beeverforge.product.conversation import key_for, session_key

    room = str(getattr(project, "name", "") or "")
    named = str(asked.get("thread") or "").strip()
    if not named and asked.get("room", True):
        named = room
    session = str(asked.get("session") or "").strip()
    if not named and session:
        named = session_key(getattr(actor, "conversation", "") or "", session) or ""
        if not named:
            return "", "that is not a conversation of yours this page can open."
    key = key_for(named=named, own=getattr(actor, "conversation", "") or "")
    if key is None:
        return "", ("that conversation is one person's alone — name the project's room, or "
                    "nothing for your own.")
    # A SHARED CONVERSATION IS ONE THIS PRODUCT REGISTERED (#1029): `room:<id>` is a room in every
    # rule, and a room is any thread a caller names — so the name alone opens nothing. An id the
    # product never minted, or another product's, is "not there", whoever asks.
    from beeverforge.product import shared

    if key.startswith(shared.PREFIX):
        from beeverforge.product.key import product_key

        try:
            known = shared.get(product_key(project), key) if shared.is_shared_key(key) else None
        except Exception:  # noqa: BLE001 — the page is told, and the log says why
            log.warning("BEEVERFORGE_SHARED_CONVERSATIONS_UNREADABLE product=%s",
                        product_key(project), exc_info=True)
            return "", "the shared conversations could not be read just now — try again."
        if known is None:
            return "", "there is no such conversation in this project."
        if known.kind == shared.KIND_ACTION and not _reads_the_action(project, actor, known):
            return "", "there is no such conversation in this project."
    return key or room, ""


def _reads_the_action(project, actor, item) -> bool:
    """Whether `actor` reads the needs-action conversation `item`: the person asked, and the
    product's admins (`action_sessions.may_answer`, the rule the door reads who a message there is
    for by) — for anybody else it does not exist."""
    from beeverforge.product.action_sessions import may_answer

    return may_answer(project, item, str(getattr(actor, "id", "") or ""),
                      via=getattr(actor, "via", "") or "api")


def _is_restricted(project, key: str) -> bool:
    """Whether `key` is a needs-action conversation, which not every reader of the product may
    open (`_reads_the_action`). One that cannot be looked up counts as one."""
    from beeverforge.product import shared
    from beeverforge.product.key import product_key

    if not key.startswith(shared.PREFIX):
        return False
    try:
        known = shared.get(product_key(project), key) if shared.is_shared_key(key) else None
    except Exception:  # noqa: BLE001 — an unread register narrows the audience, never widens it
        log.warning("BEEVERFORGE_SHARED_CONVERSATIONS_UNREADABLE product=%s",
                    product_key(project), exc_info=True)
        return True
    return known is not None and known.kind == shared.KIND_ACTION


def _echo_key(role: str, ident, text) -> tuple[str, str]:
    """What a turn of the history is recognised by when it comes back as a live frame (#402): the
    identity that names it — a person's line by its own id, an answer by the message it answers —
    and the words only when it was recorded with neither (a proactive post, a row written before
    #266 slice 4). Never both: a key made of the words is what matched two different answers that
    happened to say the same thing."""
    ident = str(ident or "").strip()
    return (f"{role}#", ident) if ident else (role, str(text or "").strip())


def _history(project, key: str, person: str, *, before: str = "") -> tuple[list[dict], str]:
    """One page of the conversation from the transcript, and the cursor of the page before it
    (`""` at its start) — the catch-up a page is handed on subscribing, and each earlier page it
    asks for: EVERY LINE, the ones the room said to each other included (ADR-0051 D14) — this shows
    the room to the people in it, and builds no prompt.

    PAGED, NEVER BUDGETED (#566). It read `transcript.recent`, the prompt's read: the newest turns
    within 6,000 characters, so a person who reopened their own conversation saw its end — the
    first four of fourteen turns, where the requirement was worked out, were unreachable."""
    from beeverforge.memory import transcript

    agent = getattr(getattr(project, "product", None), "agent_name", "") or "product"
    turns, cursor = transcript.page(project, thread=key, before=before)
    held = _held(project, key) if any(t.attachments for t in turns) else set()
    # WITH WHICH MESSAGE EACH TURN IS, AND WHICH ONE IT ANSWERS (#402). The transcript has kept
    # both since #266 slice 4 and this read dropped them, so the page could reconcile what it
    # already showed with what the store repaints by nothing but the words: a clicked yes's answer
    # it had drawn itself came back beside the same row, and was shown twice.
    # THE ROLE'S ANSWERS CARRY THEIR LINKS, as the live frame does (`frames_of`); what people
    # said is drawn as they said it
    shown = {id(t): served_with_see_all(t.text, getattr(t, "folds", ()),
                                        getattr(t, "see_all", None), project)
             for t in turns if t.role == "agent"}
    asking, token = _asked_what_waits(project, key, person, turns)
    return [{"role": t.role, "actor": agent if t.role == "agent" else (t.actor or ""),
             "text": shown[id(t)][0] if t.role == "agent" else t.text, "ts": t.ts,
             "id": t.id, "in_reply_to": t.in_reply_to,
             "mine": t.role != "agent" and bool(t.actor) and t.actor == person,
             "overheard": not t.addressed, "took_s": t.took_s,
             **({"attachments": [_marked(f, held) for f in t.attachments]}
                if t.attachments else {}),
             # WHAT THE TURN FILED (K3), READ WITH A DEFAULT: a turn of an older store, or a reader
             # that predates the field, carries none — and none is what it filed
             **({"filed": [dict(f) for f in getattr(t, "filed", ())]}
                if getattr(t, "filed", ()) else {}),
             # …AND WHAT A YES PERFORMED, card by card, read with a default the same way
             **({"performed": [dict(p) for p in getattr(t, "performed", ())]}
                if getattr(t, "performed", ()) else {}),
             # …AND WHERE ITS PROPOSALS APPENDED WHOLE LIE (a row without the mark has none)
             **({"folds": shown[id(t)][1]} if t.role == "agent" and shown[id(t)][1] else {}),
             # …AND THE WHOLE BEHIND ITS SHORT TEXT, for a page that opens it in one click: served
             # to whoever may read the turn, as every other field of it
             **({"see_all": shown[id(t)][2]} if t.role == "agent" and shown[id(t)][2] else {}),
             # …AND, ON THE ONE ROW THAT ASKED ABOUT WHAT WAITS, ITS TOKEN, so a page opened again
             # draws the buttons on the question
             **({"asked": token} if t is asking else {})}
            for t in turns], cursor


async def _accepted(fan: ProductChat, product: str, key: str) -> tuple[list[dict], float]:
    """What the conversation itself still holds of what was said in it and published — where a
    message is from the moment it is taken until the transcript records it — and what is left of
    `WAITING_WITHIN` for asking where each one stands. The engine keeps it, so it is the same for
    every API process and after a restart of any.

    NEVER COSTS THE HISTORY: an engine that does not answer leaves the recorded turns alone, and
    the presence beside them says it is offline. A CLOSED conversation says nothing: it was
    forgotten, and nothing in it will ever begin."""
    started = time.monotonic()
    try:
        accepted = await asyncio.wait_for(
            fan.said_since(product, key, 0, open_only=True), timeout=WAITING_WITHIN)
    except Exception as exc:  # noqa: BLE001 — the recorded turns are still the history
        log.info("what waits in %s could not be read (%s)", key, str(exc)[:160])
        return [], 0.0
    return accepted, max(0.0, WAITING_WITHIN - (time.monotonic() - started))


def _begun(accepted: list[dict], turns: list[dict]) -> set[str]:
    """The ids this read knows were begun: those the page of the transcript holds, and those a
    published reply covers."""
    begun = {t["in_reply_to"] if t["role"] == "agent" else t["id"] for t in turns} - {""}
    for entry in accepted:
        begun.update(entry.get("covers") or ())
    return begun


def _candidates(accepted: list[dict], turns: list[dict]) -> list[tuple[dict, bool]]:
    """The messages taken for a turn that MAY not have begun, oldest first, each with whether a
    later one of the same speaker is known to have. A line the room said to somebody else waits
    for no turn. These are asked about (`_still_waiting`): what this read holds is a page, the
    last replies and the last messages, and none of it says that a message still waits."""
    begun = _begun(accepted, turns)
    found, later = [], set()
    for entry in reversed(accepted):
        if entry.get("type") != "said" or entry.get("overheard"):
            continue
        speaker = str(entry.get("speaker") or "")
        if entry.get("id") in begun:
            later.add(speaker)
        else:
            found.append((entry, speaker in later))
    return found[::-1]


async def _still_waiting(fan: ProductChat, product: str, key: str,
                         candidates: list[tuple[dict, bool]],
                         within: float) -> tuple[list[dict], bool]:
    """Which candidates wait, as the conversation says of each (`ConversationWorkflow.where`), and
    whether one of them turned out to be answered, which the page of turns may have been read too
    early to hold.

    `queued` IS ALWAYS LISTED: no inference hides what the conversation says is in line. `running`
    is, unless a later message of the same speaker is begun: one turn takes everything its
    speaker has waiting and records it as one line under the last one's id. A turn past its bound
    that is still at work (`working_for`) is listed too, whatever began after it: it is a turn of
    its own, and turns past their bound take a free slot in no order. Anything else is not, and
    neither is one whose place could not be read."""
    if not candidates:
        return [], False
    deadline = time.monotonic() + within

    async def _bounded(asked):
        try:
            return await asyncio.wait_for(asked, timeout=max(0.0, deadline - time.monotonic()))
        except Exception as exc:  # noqa: BLE001 — what could not be read is not listed
            log.info("where a message of %s stands could not be read (%s)", key, str(exc)[:160])
            return None

    stands = await asyncio.gather(*(
        _bounded(fan.where(product, key, str(entry.get("id") or "")))
        for entry, _later in candidates))
    working = set()
    if "answered" in stands:
        # "answered" is also what `where` says of a turn handed off at its bound and not yet
        # answered, which may still be waiting for a free slot
        working = set(await _bounded(fan.working(product, key)) or ())
    waiting, settled = [], False
    for (entry, later), state in zip(candidates, stands, strict=True):
        past_its_bound = state == "answered" and entry.get("id") in working
        if state == "queued" or past_its_bound or (state == "running" and not later):
            waiting.append(entry)
        elif state in ("answered", "handed_off"):
            settled = True
    return waiting, settled


def _as_waiting(project, key: str, person: str, entries: list[dict]) -> list[dict]:
    """Messages that wait, as turns marked `waiting`."""
    held = _held(project, key) if any(e.get("attachments") for e in entries) else set()
    return [{"role": "person", "actor": str(e.get("speaker") or ""),
             "text": str(e.get("text") or "").strip(), "ts": "", "id": str(e.get("id") or ""),
             "in_reply_to": "", "mine": bool(e.get("speaker")) and e.get("speaker") == person,
             "overheard": False, "took_s": None, "waiting": True,
             **({"attachments": [_marked({k: f.get(k) for k in ("id", "name", "type", "size")},
                                         held) for f in e["attachments"]]}
                if e.get("attachments") else {})}
            for e in entries]


def _echoes(turns: list[dict]) -> list[tuple[str, str]]:
    """What a live frame is compared with after a history (`ECHO_SECONDS`): the last recorded
    turns, and every waiting message, which never takes a recorded one's place."""
    recorded = [t for t in turns if not t.get("waiting")][-ECHO_TURNS:]
    return [_echo_key(t["role"], t["id"] if t["role"] != "agent" else t["in_reply_to"], t["text"])
            for t in recorded + [t for t in turns if t.get("waiting")]]


def _asked_what_waits(project, key: str, person: str, turns) -> tuple[object, str]:
    """`(the turn of `turns` that asked about the proposal waiting for `person` here, its token)` —
    `(None, "")` when nothing waits or no turn of these recorded asking it.

    BY THE ROW'S OWN RECORD (`transcript.ASKS_MARK`), never by its words. AND ONLY A ROW WRITTEN
    SINCE THE PROPOSAL WAS PUT: the same act asked again has the same token, and the row of the
    ask that was answered is not the one that waits."""
    from beeverforge.memory import transcript
    from beeverforge.product import last_asked, staging
    from beeverforge.product.waiting import seconds

    marked = [t for t in turns if str(getattr(t, "asks", "")).startswith(last_asked.STAGED)]
    wait = staging.first_waiting(project, key, person) if marked else None
    if wait is None:
        return None, ""
    mark, put = last_asked.staged(wait.token), seconds(wait.ts)
    for turn in reversed(marked):
        said = transcript._said_at(turn.ts)
        if turn.asks == mark and said and put is not None and said.timestamp() >= put:
            return turn, wait.token
    return None, ""


def _held(project, key: str) -> set[str]:
    """The ids of the files `key` still holds — a line names a file it carried, and one discarded
    since (#336) is shown as gone rather than as a link that fails."""
    from beeverforge.product import attachments as files
    from beeverforge.product.key import product_key

    return {f["id"] for f in files.listed_in(product_key(project), key)}


def _marked(file: dict, held: set[str]) -> dict:
    return {**file, "gone": True} if str(file.get("id") or "") not in held else dict(file)


#: The audience of a frame that is one socket's own and whose socket names no person: nobody
#: reading the journal.
_NOBODY = "(one socket)"


class _Change(dict):
    """A frame that knows which change of its conversation it is, so the journal keeps every one
    once however many sockets are handed it. The number is no part of what is sent."""

    def __init__(self, frame: dict, change: int) -> None:
        super().__init__(frame)
        self.change = change


_CHANGES = itertools.count(1)


def in_conversation(frame: dict, conversation: str) -> dict:
    """`frame` naming its conversation (#239), still knowing which change it is."""
    named = copy.copy(frame)
    named["conversation"] = conversation
    return named


def publish(sub: Subscriber | None, frame: dict, *, alone: bool = False) -> None:
    """Publish one frame this socket sends to the process journal, once, for who may read it: a
    room's words for whoever reads the product area; a private conversation's for its owner; and a
    frame that answers this socket, or belongs to a conversation not everybody may open, for this
    socket's person alone. `alone` is a frame sent to this socket only, whatever its kind.
    `mine` is each reader's own, so the journal keeps none."""
    from beeverforge.product.conversation import is_private, owner_of

    kind = str(frame.get("kind") or "")
    feed = event_feed.feed()
    product = (sub.product if sub is not None
               and kind in event_feed.events.PRODUCT_KINDS else "")
    shared_words = kind in event_feed.CONVERSATION_KINDS and not alone
    if sub is not None and is_private(sub.conversation):
        only = owner_of(sub.conversation)
    elif sub is not None and shared_words and not sub.restricted:
        only = ""
    else:
        only = (owner_of(sub.own) if sub is not None and sub.own else "") or _NOBODY
    # ONCE PER AUDIENCE: a room's words are one for everybody, the words of a conversation not
    # everybody opens one per person, however many sockets and followers are handed them
    if (sub is not None and shared_words
            and not feed.said_once(frame, conversation=f"{sub.conversation} {only}",
                                   product=sub.product)):
        return
    if (sub is not None and kind in ("presence", "staged") and feed.said_already(
            dict(frame), about=(sub.product, sub.conversation, only, kind))):
        return
    if kind == "said":
        frame = {**frame, "mine": False}
    feed.publish("/api/product/stream", frame,
                 project=sub.project if sub is not None else None,
                 product=product or None, only_person=only)


async def serve(ws, *, actor, watch, close_code) -> None:
    """One accepted socket, for as long as it lasts and its credential holds.

    `actor` is who the credential names, resolved by the panel the way every row's actor is;
    `watch` is the credential's watch (`api/app.py::_CredentialWatch`), asked again on its own
    clock — the socket ends, with a `bye`, when the answer is no. EVERY FRAME LEAVES THROUGH ONE
    QUEUE AND ONE LOOP, so what a page is told arrives in the order it happened: its subscription,
    its history, then the conversation live."""
    fan = hub()
    frames: asyncio.Queue = asyncio.Queue(maxsize=QUEUE)
    state: dict = {"sub": None, "generation": 0}

    async def _tell(frame: dict) -> None:
        # a frame for this socket whatever it is subscribed to: an ack, a refusal. AN ANSWER NAMES
        # THE PRODUCT IT WAS ABOUT, when it was about one this credential may read (#1088), so a
        # page can tell which product an answer is about: this socket follows one conversation at
        # a time, and the stream that is to carry several products at once routes by the same
        # key. Never before a project is resolved, nor to a credential that may not read the
        # product area — that one is not told its key.
        await frames.put((None, frame))

    async def _subscribe(asked: dict) -> None:
        from beeverforge.actions.base import PRODUCT
        from beeverforge.product.conversation import is_private
        from beeverforge.product.key import product_key
        from beeverforge.registry import ProjectRegistry

        name = str(asked.get("project") or "").strip()
        try:
            project = await asyncio.to_thread(ProjectRegistry().get, name)
        except KeyError:
            project = None
        except Exception as exc:  # noqa: BLE001 — an unreadable registry refuses, never subscribes
            from beeverforge.api.app import _UNREADABLE

            log.warning("the registry could not be read while judging a product subscription (%s)",
                        type(exc).__name__)
            await _tell({"kind": "refused", "why": _UNREADABLE})
            return
        confined = getattr(watch, "projects", None)
        if confined is None:
            confined = getattr(actor, "projects", None)
        outside = confined is not None and name not in confined
        cfg = getattr(project, "product", None)
        if project is None or outside or cfg is None or not getattr(cfg, "enabled", True):
            await _tell({"kind": "refused", "why": f"there is no product role to talk to on "
                                                   f"{name!r}."})
            return
        if not actor.may_enter(PRODUCT):
            await _tell({"kind": "refused", "why": "this credential may not read the product "
                                                   "area."})
            return
        key, why = conversation_for(actor, project, asked)
        if why:
            log.warning("DENIED_CONVERSATION %s by %s", name, actor)
            await _tell({"kind": "refused", "why": why, "product": product_key(project)})
            return
        if state["sub"] is not None:
            fan.unsubscribe(state["sub"])
        state["generation"] += 1
        generation = state["generation"]
        sub = Subscriber(person=actor.id, own=getattr(actor, "conversation", "") or "",
                         product=product_key(project), project=project.name, conversation=key,
                         may_read_room=actor.may_enter(PRODUCT), frames=frames,
                         generation=generation,
                         restricted=await asyncio.to_thread(_is_restricted, project, key))
        state["sub"] = sub
        state["project"] = project
        follow = getattr(watch, "follow", None)
        if callable(follow):
            follow(project.name)
        from beeverforge.product import shared
        from beeverforge.product.conversation import session_of

        # WHO WILL READ IT, SAID BEFORE A PERSON WRITES (#1023)
        who = await asyncio.to_thread(shared.audience, project, key)
        await frames.put((generation, {"kind": "subscribed", "project": project.name,
                                       "private": is_private(key),
                                       "room": key == project.name,
                                       "session": session_of(key), "audience": who}))
        await fan.subscribe(sub)
        try:
            # THE CATCH-UP IS THE TRANSCRIPT, read once the subscription is live — and what was
            # taken and not begun: what the conversation holds, read before the transcript
            # (`_accepted`), and where each of those that may wait stands (`_still_waiting`).
            # Nothing is asked of an engine this socket was just told is offline
            offline = (sub.presence or {}).get("state") == OFFLINE
            accepted, left = ([], 0.0) if offline else await _accepted(fan, sub.product, key)
            turns, earlier = await asyncio.to_thread(_history, project, key, actor.id)
            waiting, settled = await _still_waiting(fan, sub.product, key,
                                                    _candidates(accepted, turns), left)
            if settled:
                # answered since the page was read, or long ago: read it again, so that a message
                # is in the turns or waiting and never in neither
                turns, earlier = await asyncio.to_thread(_history, project, key, actor.id)
            recorded = _begun([], turns)
            waiting = [e for e in waiting if e.get("id") not in recorded]
            turns += await asyncio.to_thread(_as_waiting, project, key, actor.id, waiting)
            sub.echoes = _echoes(turns)
            sub.echo_until = time.monotonic() + ECHO_SECONDS
            # …AND WHAT WAITS FOR THEIR ANSWER, from the store — the page replaces its own with it
            sub.staged = await asyncio.to_thread(staged_for, project, key, actor.id)
        except Exception:
            # A CATCH-UP THAT COULD NOT BE READ IS A SUBSCRIPTION THAT IS NOT THERE. Left live, it
            # held every frame that came after for a release that never happened: the person wrote,
            # was told it was received, and saw no answer until the page was opened again. The
            # page is refused by the caller's own sentence and subscribes again.
            fan.unsubscribe(sub)
            if state["sub"] is sub:
                state["sub"] = None
            raise
        # `earlier`: the cursor of the page before this one, `""` when this is the whole of it
        fan.release(sub, {"kind": "history", "turns": turns, "staged": sub.staged,
                          "earlier": earlier})

    async def _earlier(asked: dict) -> None:
        """THE PAGE BEFORE THE ONE SHOWN (#566), of the conversation this socket is subscribed
        to — never one the frame names, so a page asks only for more of what it may already read.
        """
        sub, project = state["sub"], state.get("project")
        if sub is None or project is None:
            return
        turns, earlier = await asyncio.to_thread(_history, project, sub.conversation, actor.id,
                                                 before=str(asked.get("before") or "")[:256])
        # UNDER THE SUBSCRIPTION'S GENERATION, like the catch-up: a page that changed conversation
        # while this was read drops it, rather than drawing one conversation's turns on another
        await frames.put((sub.generation, {"kind": "earlier", "turns": turns,
                                           "earlier": earlier}))

    async def _say(asked: dict) -> None:
        from beeverforge import actions

        sub = state["sub"]
        said_id = str(asked.get("id") or "")
        if sub is None:
            await _tell({"kind": "ack", "id": said_id, "ok": False,
                         "text": "open a conversation before writing in it."})
            return
        text = str(asked.get("text") or "")
        # THE PANEL DETECTS THE MENTION ITS OWN WAY, here, from the words — never from a flag the
        # page could set (ADR-0051 D14). In a person's own conversation, and in one the platform
        # opened to ask this person (a needs-action one), every message is for the role; the core
        # reads that from what the conversation is, whatever this says.
        mentioned = mentions_the_role(text, state.get("project"))
        files = asked.get("attachments") or []
        outcome = await actions.perform(
            "product_say", by=actor, project=sub.project, message=text,
            thread=sub.conversation, context=asked.get("context") or None,
            message_id=said_id, wait="false", mentioned="true" if mentioned else "false",
            **({"attachments": [str(f) for f in files][:20]} if isinstance(files, list)
               and files else {}))
        data = dict(outcome.data or {})
        await _tell({"kind": "ack", "id": said_id, "ok": outcome.ok, "text": outcome.message,
                     "state": data.get("state", ""), "ahead": data.get("ahead", 0),
                     "product": sub.product, "conversation": sub.conversation})
        if outcome.ok and data.get("state") == "queued" and int(data.get("ahead") or 0) >= 1:
            # A MESSAGE SENT WHILE THE ROLE ANSWERS IS KEPT, IN ITS PLACE — and says so on the
            # status line (#1030), for the sender's socket alone
            from beeverforge.product import voice

            # IN THE MESSAGE'S LANGUAGE, as the door read it (K6)
            await _tell({"kind": "status", "conversation": sub.conversation, "turn": said_id,
                         "text": voice.queued_status(
                             language=data.get("language")
                             or getattr(state.get("project"), "language", None))})
        if outcome.ok:
            fan.poke(sub.product, sub.conversation)

    async def _stop(asked: dict) -> None:
        """THE PERSON ENDS THE ANSWER IN PROGRESS (#1016): the `product_stop` row, as the person
        this socket speaks for — which decides whether the turn is theirs — and what came of it, in
        an ack under the id the page gave."""
        from beeverforge import actions

        sub = state["sub"]
        stop_id = str(asked.get("id") or "")
        if sub is None:
            await _tell({"kind": "ack", "id": stop_id, "ok": False,
                         "text": "open a conversation before stopping an answer in it."})
            return
        outcome = await actions.perform("product_stop", by=actor, project=sub.project,
                                        thread=sub.conversation)
        await _tell({"kind": "ack", "id": stop_id, "ok": outcome.ok, "text": outcome.message,
                     "state": "stopping" if outcome.ok else "", "ahead": 0,
                     "product": sub.product, "conversation": sub.conversation})
        if outcome.ok:
            fan.poke(sub.product, sub.conversation)

    async def _read() -> None:
        while True:
            try:
                asked = await ws.receive_json()
            except ValueError:
                continue
            if not isinstance(asked, dict):
                continue
            try:
                if asked.get("kind") == "subscribe":
                    await _subscribe(asked)
                elif asked.get("kind") == "say":
                    await _say(asked)
                elif asked.get("kind") == "earlier":
                    await _earlier(asked)
                elif asked.get("kind") == "stop":
                    await _stop(asked)
            except Exception:  # noqa: BLE001 — one frame that broke must not end the socket mute
                log.exception("the product chat could not handle a %r frame",
                              str(asked.get("kind"))[:20])
                sub = state["sub"]
                # a message or a page asked of the subscribed conversation is about its product;
                # a subscription that broke may have broken before its product was resolved
                await _tell({"kind": "refused", "id": str(asked.get("id") or "")[:128],
                             "why": "something broke on our side — nothing was sent; try again "
                                    "in a moment.",
                             **({"product": sub.product, "conversation": sub.conversation}
                                if sub is not None and asked.get("kind") in ("say", "earlier",
                                                                             "stop")
                                else {})})

    async def _until_the_credential_ends() -> None:
        # THE SOCKET'S HANDSHAKE WAS ITS ONLY GATE until #208; this is the same re-check the floor's
        # socket makes, on the same watch, speaking through the same queue
        while True:
            await asyncio.sleep(watch.seconds_left())
            said = await watch.ended() if watch.due() else None
            if said is None:
                continue
            while frames.full():
                frames.get_nowait()
            frames.put_nowait((None, {"kind": "bye", "reason": said.get("detail", ""),
                                      "ended": said}))
            return

    reader = asyncio.create_task(_read())
    watcher = asyncio.create_task(_until_the_credential_ends())
    def _published(frame: dict, *, alone: bool = False) -> None:
        publish(state.get("sub"), frame, alone=alone)

    try:
        hello = {"kind": "hello"}
        confined = getattr(watch, "projects", None)
        if confined is None:
            confined = getattr(actor, "projects", None)
        sent = hello if confined is None else {**hello, "confined_to": sorted(confined)}
        await ws.send_json(sent)
        _published(hello)
        while True:
            getting = asyncio.create_task(frames.get())
            done, _ = await asyncio.wait({getting, reader}, return_when=asyncio.FIRST_COMPLETED)
            if getting not in done:
                getting.cancel()
                reader.result()  # the page went away, or its reader broke: this socket ends
                return
            generation, frame = getting.result()
            if frame.get("kind") == "bye":
                await ws.send_json(frame)
                _published(frame)
                why = frame["ended"]["why"]
                await ws.close(code=close_code(why), reason=why)
                return
            if generation is None:
                await ws.send_json(frame)
                _published(frame, alone=True)
            elif generation == state["generation"] and state["sub"] is not None:
                # (a subscription whose catch-up failed is gone before its first frame is sent:
                # the refusal behind it says so, and the socket goes on)
                # OF THE SUBSCRIBED CONVERSATION, SAID ON THE FRAME (#239): a client that follows
                # several routes by it
                frame = in_conversation(frame, state["sub"].conversation)
                await ws.send_json(frame)
                _published(frame)
    except Exception as exc:  # noqa: BLE001 — a page that left ends the loop; anything else is said
        if type(exc).__name__ != "WebSocketDisconnect":
            log.warning("the product chat socket ended (%s)", str(exc)[:200])
    finally:
        reader.cancel()
        watcher.cancel()
        if state["sub"] is not None:
            fan.unsubscribe(state["sub"])
