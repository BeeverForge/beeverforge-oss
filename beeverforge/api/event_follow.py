"""What the one event stream reads while somebody is reading it, and how it is cut to a product
(#529).

`GET /api/v1/events` must not depend on somebody else holding one of the four streams open, so the
first of its readers starts ONE follower and the last to leave stops it. However many readers there
are, each source is read once:

  · the floor, on the floor socket's clock (`app._STREAM_TICK`): the project list once and every
    registered project's messages, taking the socket's own reading where it already has one;
  · the durable jobs, as `/api/temporal/stream` builds its frame;
  · the logs of RUNNING jobs, at most `LOGS_FOLLOWED` of them, and of the cards readers name —
    never every card's file in the deployment;
  · the product conversations its readers may open, at most `CHATS_PER_PRODUCT` per project and
    reader: the room, the reader's own first conversation, then the most recently active.

While the follower reads the floor or the jobs it is the journal's ONLY source of them
(`EventFeed.reading`): a stream reading the same thing a moment apart would journal the older
answer after the newer one. Where each conversation and journal was read up to is kept in the feed,
so a client that reconnects after everybody left is told what was said in between.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import weakref
from dataclasses import dataclass

from beeverforge import actions
from beeverforge.api import event_feed, product_chat
from beeverforge.contracts.refs import canonical_ref

log = logging.getLogger("beeverforge.api.events_stream")

#: How many running jobs' logs are followed at once, newest first as the engine lists them.
LOGS_FOLLOWED = 32
#: How many lines of a running job's log are told the first time this process reads it: all of the
#: followed jobs together must not push each other out of the journal (`event_feed.HISTORY`).
FOLLOW_BACKFILL = event_feed.HISTORY // (2 * LOGS_FOLLOWED)
#: How many conversations one reader has followed per project.
CHATS_PER_PRODUCT = 8
#: How many ticks pass between two listings of a reader's conversations: it reads the transcript.
LIST_TICKS = 15
#: A remote box's journal is read on every other tick, as `job_stream` reads it no oftener.
REMOTE_TICKS = 2


def members_of(product: str) -> frozenset[str]:
    """The registered projects whose product is `product`. RAISES when the registry cannot be
    read: the caller sends nothing rather than guess what is the product's."""
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    return frozenset(p.name for p in ProjectRegistry().list() if product_key(p) == product)


def narrowed(record: dict, product: str, members: frozenset[str]) -> dict | None:
    """`record`'s envelope as a stream narrowed to `product` sends it, or None.

    An envelope naming the product goes as it is. A `log` goes when it is of one of the product's
    projects. An `update` and a `jobs` cover the deployment, so they are CUT to those projects, and
    one whose cut says what the cut before it said is not sent: a change in another product must
    not show, not even as a repeated frame."""
    envelope = record["envelope"]
    if envelope.get("product") == product:
        return envelope
    kind, project = envelope["kind"], envelope.get("project")
    if kind == "log":
        return envelope if project in members else None
    if kind not in ("update", "jobs") or not members:
        return None
    data = _cut(kind, envelope["data"], project, members)
    before = record.get("before")
    if not data or (before is not None and _cut(kind, before, project, members)
                    == {k: v for k, v in data.items() if k in before}):
        return None
    return {**envelope, "project": project if project in members else None, "data": data}


def _cut(kind: str, data: dict, project: str | None, members: frozenset[str]) -> dict:
    from beeverforge.api import app as panel

    if kind == "jobs":
        cut = panel._confined_temporal(data, members)
        cut.pop("confined_to", None)  # a filter the client asked for, not its credential's limit
        return cut
    cut = {}
    if "projects" in data:
        rows = data["projects"]
        cut["projects"] = None if rows is None else [r for r in rows if r.get("name") in members]
    if "chat" in data and project in members:
        cut["chat"] = data["chat"]
    return cut


# ── the sources ─────────────────────────────────────────────────────────────────────────────────

async def read_floor() -> list[dict]:
    """The floor as `update` frames: the project list, then each project's messages."""
    from beeverforge.api import app as panel

    watched = dict(panel._broadcast._seen) if panel._broadcast._subs else {}
    snaps = {name: snap for name, snap in watched.items() if name and snap}
    listing = next(iter(snaps.values()), None) or await asyncio.to_thread(
        panel._stream_snapshot, "")
    rows = listing.get("projects")
    frames = [{"kind": "update", "projects": rows}]
    for row in rows or []:
        name = row["name"]
        chat = (snaps[name].get("chat") if name in snaps
                else await asyncio.to_thread(panel._stream_chat, name))
        frames.append({"kind": "update", "project": name, "chat": chat})
    return frames


async def read_jobs(engine) -> dict | None:
    """The durable jobs' frame, from `engine` (`app._EngineFrames`)."""
    return await engine.next()


@dataclass
class _Journal:
    """One followed card's journal: its remote tail, when the box is remote, and what it gave."""

    tail: object = None
    seen: list | None = None
    ticks: int = 0


async def read_lines(project: str, ref: str, journal: _Journal) -> list:
    """Every line of the card's run so far: the local file, else the remote box's tail."""
    from beeverforge.api import app as panel
    from beeverforge.paths import events_file
    from beeverforge.registry import ProjectRegistry

    path = events_file(ProjectRegistry().get(project), ref)
    if path.exists():
        return [line for line in path.read_text().splitlines() if line.strip()]
    if not panel._boxes_are_remote():
        return []
    journal.tail = journal.tail or panel._StreamTail(project, ref)
    journal.seen = journal.seen or []
    tick, journal.ticks = journal.ticks, journal.ticks + 1
    if tick % REMOTE_TICKS == 0 and (tail := journal.tail.get(tick)) is not None:
        journal.seen += await asyncio.to_thread(tail.fetch_new)
    return journal.seen


async def conversations_of(actor) -> list[tuple[str, str, str]]:
    """`(project, product, conversation)` for each conversation followed for `actor`, listed by
    the row that lists a person's conversations, under its own rules of who may read what."""
    from beeverforge.product.conversation import is_private, session_key
    from beeverforge.product.key import product_key
    from beeverforge.registry import ProjectRegistry

    own = str(actor.conversation or "")
    out = []
    for project in await asyncio.to_thread(ProjectRegistry().list):
        cfg = getattr(project, "product", None)
        if cfg is None or not getattr(cfg, "enabled", True) or not actor.may_touch(project.name):
            continue
        keys = [project.name, *([own] if is_private(own) else [])]
        outcome = await actions.read_unrecorded("product_sessions", by=actor,
                                                project=project.name)
        if outcome.ok:
            others = [(row["last_ts"], row["thread"]) for row in outcome.data.get("shared", [])]
            others += [(row["last_ts"], session_key(own, row["session"]))
                       for row in outcome.data.get("sessions", []) if row["session"]]
            keys += [key for _ts, key in sorted(others, key=lambda o: o[0], reverse=True)]
        key_of_product = product_key(project)
        out += [(project.name, key_of_product, key)
                for key in list(dict.fromkeys(filter(None, keys)))[:CHATS_PER_PRODUCT]]
    return out


# ── the follower ────────────────────────────────────────────────────────────────────────────────

class Follower:
    """One event loop's reader of every source, alive while the event stream has a reader."""

    def __init__(self) -> None:
        #: each open stream: who reads it (None without the product area) and the card it names
        self._readers: dict[object, tuple[object, tuple[str, str] | None]] = {}
        self._task: asyncio.Task | None = None
        #: the streams that have joined since a tick began, each told when one has read for it
        self._joining: dict[object, asyncio.Event] = {}

    def join(self, token: object, actor, card: tuple[str, str] | None) -> None:
        self._readers[token] = (actor, card)
        self._joining[token] = asyncio.Event()
        if self._task is None or self._task.done():
            self._floor: list[dict] = []
            self._jobs: dict | None = None
            self._journals: dict[tuple[str, str], _Journal] = {}
            self._chats: dict[tuple[str, str, str, str], product_chat.Subscriber] = {}
            self._reading: set[str] = set()
            self._task = asyncio.create_task(self._run())

    def leave(self, token: object) -> None:
        self._readers.pop(token, None)
        self._joining.pop(token, None)
        if self._readers or self._task is None:
            return
        self._task.cancel()
        self._task = None
        for source in self._reading:
            event_feed.feed().reading(source, -1)
        for sub in self._chats.values():
            product_chat.hub().unsubscribe(sub)
        self._chats.clear()

    async def open(self, token: object, seen: int, *, fresh: bool) -> None:
        """Once a tick has read for the stream that has just opened (its card's journal and its
        conversations among the rest), tell it how things stand: the jobs, and the floor when it
        resumes nothing (`fresh`)."""
        if ready := self._joining.get(token):
            await ready.wait()
        feed = event_feed.feed()
        if fresh:
            for frame in self._floor:
                feed.publish_floor(frame, shared=True, opening_for=token, since=seen)
        if self._jobs is not None:
            feed.publish_temporal(self._jobs, shared=True, opening_for=token, since=seen)

    async def _run(self) -> None:
        from beeverforge.api import app as panel

        engine = panel._EngineFrames()
        running: set[tuple[str, str]] = set()
        tick = 0
        # not only until it is cancelled: a read that swallowed the cancel must not leave it running
        while self._task is asyncio.current_task():
            joined = list(self._joining.items())
            try:
                await self._floor_and_jobs(engine)
                running = await self._logs(running)
                if self._task is not asyncio.current_task():
                    return
                if joined or tick % LIST_TICKS == 0:
                    await self._follow_chats()
                self._tell_chats()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 — one bad tick must not end the follower
                log.warning("the event stream could not follow the conversations (%s)",
                            str(exc)[:200])
            finally:
                for token, ready in joined:
                    self._joining.pop(token, None)
                    ready.set()
            tick += 1
            await asyncio.sleep(panel._STREAM_TICK)

    async def _floor_and_jobs(self, engine) -> None:
        feed = event_feed.feed()
        claimed, answer = self._claim("floor"), None
        try:
            self._floor = answer = await read_floor()
            for frame in self._floor:
                feed.publish_floor(frame, shared=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 — the next tick reads again
            log.warning("the event stream could not read the floor (%s)", str(exc)[:200])
        finally:
            if claimed and not answer:
                self._give_back("floor")
        claimed, answer = self._claim("jobs"), None
        try:
            self._jobs = answer = await read_jobs(engine)
            if self._jobs is not None:
                feed.publish_temporal(self._jobs, shared=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("the event stream could not read the jobs (%s)", str(exc)[:200])
        finally:
            if claimed and not answer:
                self._give_back("jobs")

    def _claim(self, source: str) -> bool:
        """Be the journal's only source of `source` from BEFORE the read, so what another stream
        read later is not kept ahead of this older answer. Whether this call began it."""
        # never for a follower that was left: nobody would end it
        if source in self._reading or self._task is not asyncio.current_task():
            return False
        self._reading.add(source)
        event_feed.feed().reading(source, 1)
        return True

    def _give_back(self, source: str) -> None:
        """A first read that answered nothing leaves the other streams to tell `source`."""
        if source in self._reading and self._task is asyncio.current_task():
            self._reading.discard(source)
            event_feed.feed().reading(source, -1)

    async def _logs(self, before: set) -> set:
        """Read the running jobs' and the named cards' journals. A job that stopped running since
        the last tick is read once more, for the lines it ended on."""
        rows = (self._jobs or {}).get("jobs") or []
        running = [(str(r.get("project")), canonical_ref(str(r.get("issue"))))
                   for r in rows if r.get("status") == "running"][:LOGS_FOLLOWED]
        named = {card for _actor, card in self._readers.values() if card}
        for card in dict.fromkeys([*named, *running, *before]):
            await self._log(card, event_feed.BACKFILL if card in named else FOLLOW_BACKFILL)
        for card in set(self._journals) - named - set(running):
            del self._journals[card]
        return set(running)

    async def _log(self, card: tuple[str, str], backfill: int) -> None:
        journal = self._journals.setdefault(card, _Journal())
        try:
            lines = await read_lines(*card, journal)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            log.info("the event stream could not read %s#%s's journal (%s)", *card,
                     str(exc)[:200])
            return
        if lines:  # nothing read is not a journal that was replaced
            event_feed.feed().publish_log_lines(*card, lines, backfill=backfill)

    async def _follow_chats(self) -> None:
        """Subscribe to the conversations the readers may open, and leave the others."""
        wanted: dict[tuple[str, str, str, str], tuple] = {}
        # one listing per person, however many of their pages are open
        people = {(a.id, a.conversation, a.scopes): a for a, _card in self._readers.values() if a}
        for actor in people.values():
            own = actor.conversation or ""
            try:
                listed = await conversations_of(actor)
            except Exception as exc:  # noqa: BLE001 — one person's listing costs no other theirs
                log.warning("the event stream could not list %s's conversations (%s)", actor.id,
                            str(exc)[:200])
                # what is followed for them stays so until a listing answers
                wanted.update({key: actor for key, sub in self._chats.items()
                               if (sub.person, sub.own) == (actor.id, own)})
                continue
            for project, product, conversation in listed:
                wanted[(project, product, conversation, own)] = actor
        hub, feed = product_chat.hub(), event_feed.feed()
        for key in set(self._chats) - set(wanted):
            hub.unsubscribe(self._chats.pop(key))
        new = {}
        for key in set(wanted) - set(self._chats):
            (project, product, conversation, own), actor = key, wanted[key]
            sub = product_chat.Subscriber(
                person=actor.id, own=own, product=product, project=project,
                conversation=conversation, may_read_room=True, held=None,
                frames=asyncio.Queue(maxsize=product_chat.QUEUE))
            sub.restricted, sub.staged = await asyncio.to_thread(_standing, sub)
            if sub.staged is not None:
                sub.frames.put_nowait((0, {"kind": "staged", "staged": sub.staged}))
            new[key] = sub
        if not self._readers:
            return
        # no `await` between keeping them and subscribing: `leave` unsubscribes what is kept
        self._chats.update(new)
        await asyncio.gather(*(self._subscribe(hub, sub, feed.chat_cursor(
            sub.product, sub.conversation)) for sub in new.values()))

    async def _subscribe(self, hub, sub, since: int | None) -> None:
        """Follow one conversation from `since` on. A SOCKET THAT ALREADY FOLLOWS IT has its
        reader past what was said while nobody read this stream, or about to skip it when it has
        not read yet, so that is read here and told first; what the reader hands on meanwhile
        waits in the queue, and is told once."""
        followed = hub.followed(sub.product, sub.conversation)
        already = hub.cursor(sub.product, sub.conversation)
        await hub.subscribe(sub, since=since)
        if since is None or not followed or (already is not None and already <= since):
            return
        for entry in await hub.said_since(sub.product, sub.conversation, since):
            for frame in product_chat.frames_of(entry, sub):
                product_chat.publish(sub, product_chat.in_conversation(frame, sub.conversation))

    def _tell_chats(self) -> None:
        """Journal what the followed conversations said, and keep where each was read up to."""
        hub, feed = product_chat.hub(), event_feed.feed()
        for sub in self._chats.values():
            while not sub.frames.empty():
                frame = sub.frames.get_nowait()[1]
                product_chat.publish(sub, product_chat.in_conversation(frame, sub.conversation))
            cursor = hub.cursor(sub.product, sub.conversation)
            if cursor is not None:
                feed.chat_cursor(sub.product, sub.conversation, cursor)


def _standing(sub) -> tuple[bool, dict | None]:
    """Whether the conversation is one not every reader may open, and what waits there."""
    from beeverforge.registry import ProjectRegistry

    project = ProjectRegistry().get(sub.project)
    restricted = product_chat._is_restricted(project, sub.conversation)
    with contextlib.suppress(Exception):
        return restricted, product_chat.staged_for(project, sub.conversation, sub.person)
    log.warning("what waits in %s could not be read", sub.conversation)
    return restricted, None


#: One follower per event loop, as `product_chat.hub` keeps one fan-out per loop.
_followers: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()


def follower() -> Follower:
    loop = asyncio.get_running_loop()
    found = _followers.get(loop)
    if found is None:
        found = _followers[loop] = Follower()
    return found
