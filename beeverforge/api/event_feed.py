"""One typed, resumable event stream: the journal every pushed event is kept in (#529).

The four streams the API pushes today each frame their events their own way: the floor's socket
sends JSON with a `kind`, the product chat's socket sends JSON with a `kind`, and the two event
streams send unnamed (or `ended`) server-sent events. `beeverforge.api.events` describes them once
as one envelope (`kind`, `id`, `at`, `project`, `product`, `data`) and one data model per kind;
this module is the journal that makes one stream of them:

  · `EventFeed.publish` maps a frame of one of the four streams onto the envelope
    (`events.from_frame`), validates it against its kind (`events.validate`), gives it the next
    number of this process's journal and keeps it for resume;
  · `EventFeed.after(cursor)` answers every event after `cursor`, in order; an id the kept
    history does not cover — older than it, or from before this process restarted — is `expired`,
    and the stream sends the schema's `resync` event rather than pretending nothing was lost.
    A process numbers from the microsecond it started, so an id of an earlier process is below
    every id of this one;
  · the history is bounded (`HISTORY` events): a process that never restarts must not grow with
    everything it ever pushed;
  · while the event stream's own follower reads the floor or the jobs, the frames the other
    streams relay of them are not kept (`reading`);
  · a journal line published by the log stream and read again by a card filter is one event,
    not two (`_log_seen`), and a row an older worker left without the fields `LogData` requires
    is filled rather than dropped.

No event carries a credential: the audience of a private product conversation is kept beside the
envelope as `only_person`, and the stream's own generator decides who may receive it.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from collections import deque
from datetime import UTC, datetime
from typing import get_args

from beeverforge.api import events
from beeverforge.observability.events import EventKind
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.api.events_stream")

#: How many events one process keeps for a reconnecting client. Older cursors receive `resync`.
HISTORY = 4096

#: How many card logs this process remembers the read position of — one per card followed by a
#: unified-stream client, evicted oldest first.
LOG_POSITIONS = 1024

#: How many journal lines this process remembers as already published, so the log stream and a
#: card filter reading the same journal line publish it once.
LOG_SEEN = 8192

#: How many sections of the floor this process remembers the last telling of: the project list,
#: and each project's messages. Past it the oldest is forgotten and told again as new, on every
#: tick, so it stands well above the projects of one deployment; a project's messages are kept as
#: a digest, which is what lets it.
FLOOR_SECTIONS = 16384

#: The `product` an unfiltered stream-wide `resync` names. `resync` belongs to a product in the
#: schema, so a stream not narrowed to one names every product with this key.
ALL_PRODUCTS = "*"

#: How many of a run's journal lines a `?card=` filter brings into the shared journal the first
#: time this process reads that card: a long run must not push every other event out of it.
BACKFILL = HISTORY // 4

#: The frames of a conversation that say the same thing to everybody who reads it. Every socket
#: open on the conversation is handed its own copy; the journal keeps one. Every other frame of
#: the chat answers or describes one socket's person.
CONVERSATION_KINDS = frozenset({"said", "reply", "status", "reply_partial"})

#: The kinds one journal row may carry as its own `kind`, the schema's `LogData.kind`.
EVENT_KINDS = frozenset(get_args(EventKind))


class EventFeed:
    """The process's event journal: numbered envelopes kept for resume, and their readers."""

    def __init__(self, history: int = HISTORY) -> None:
        self._lock = threading.Lock()
        self._seq = self._origin = time.time_ns() // 1000
        self._history: deque[dict] = deque(maxlen=max(1, int(history)))
        #: what was last told of the jobs, and of each section of the floor: `(json, number)`
        self._last_temporal: tuple[str, int] = ("", 0)
        self._last_floor: BoundedDict[tuple[str, str], tuple[str, int]] = BoundedDict(
            FLOOR_SECTIONS)
        self._sources: dict[str, int] = {}
        self._chat_cursors: BoundedDict[tuple[str, str], int] = BoundedDict(LOG_POSITIONS)
        self._states: BoundedDict[tuple, str] = BoundedDict(LOG_POSITIONS)
        self._log_positions: BoundedDict[tuple[str, str], int] = BoundedDict(LOG_POSITIONS)
        self._log_seen: BoundedDict[tuple, bool] = BoundedDict(LOG_SEEN)
        self._told: BoundedDict[str, bool] = BoundedDict(LOG_SEEN)

    def reset(self, origin: int = 0) -> None:
        """Forget everything this process kept and number from `origin` — for a test's own bench,
        never a production call."""
        with self._lock:
            self._seq = self._origin = int(origin)
            self._history.clear()
            self._last_temporal = ("", 0)
            self._last_floor.clear()
            self._sources.clear()
            self._chat_cursors.clear()
            self._states.clear()
            self._log_positions.clear()
            self._log_seen.clear()
            self._told.clear()

    def said_once(self, frame: dict, *, conversation: str, product: str) -> bool:
        """Whether this is the first time the journal is handed `frame` of `conversation`."""
        said = {k: frame.get(k) for k in ("kind", "seq", "id", "turn", "n", "text")}
        # WHICH CHANGE IT IS, when the words alone cannot say: a status line may come back
        key = json.dumps([product, conversation, said, getattr(frame, "change", None)],
                         sort_keys=True, default=str)
        with self._lock:
            if key in self._told:
                return False
            self._told[key] = True
            return True

    def said_already(self, frame: dict, *, about: tuple) -> bool:
        """Whether `frame`, a state rather than a thing said, is what was last told `about`."""
        told = json.dumps(frame, sort_keys=True, default=str)
        with self._lock:
            if self._states.get(about) == told:
                return True
            self._states[about] = told
            return False

    def reading(self, source: str, change: int) -> None:
        """A follower began (`1`) or ended (`-1`) being the source of `source`."""
        with self._lock:
            self._sources[source] = max(0, self._sources.get(source, 0) + change)

    def chat_cursor(self, product: str, conversation: str, read: int | None = None) -> int | None:
        """Where a conversation was read up to by a follower; `read` records it."""
        if read is not None:
            self._chat_cursors[(product, conversation)] = read
        return self._chat_cursors.get((product, conversation))

    def latest(self) -> int:
        with self._lock:
            return self._seq

    def oldest(self) -> int:
        with self._lock:
            return self._history[0]["seq"] if self._history else self._seq + 1

    def publish(self, stream: str, frame: dict, *, event: str | None = None,
                project: str | None = None, product: str | None = None,
                only_person: str = "", only_reader: object = None,
                before: dict | None = None) -> dict | None:
        """Map one frame of `stream` onto the envelope, validate it, number it and keep it."""
        if not isinstance(frame, dict):
            return None
        kind = frame.get("kind") if stream not in events._EVENT_STREAMS else (
            events.ENDED if event == events.ENDED else
            (events.STREAMS.get(stream) or ("",))[0])
        if kind not in events.PRODUCT_KINDS:
            product = None
        with self._lock:
            seq = self._seq + 1
            at = datetime.now(UTC).isoformat()
            try:
                envelope = events.from_frame(stream, frame, id=str(seq), at=at, event=event,
                                             project=project, product=product)
                events.validate(envelope)
            except Exception as exc:  # noqa: BLE001 — one bad frame never ends the stream
                log.warning("an event from %s was not published (%s)", stream,
                            type(exc).__name__)
                return None
            self._seq = seq
            record = {"seq": seq, "id": str(seq), "at": at, "envelope": envelope,
                      "source": stream, "only_person": only_person, "only_reader": only_reader,
                      "project": envelope.get("project") or project or "",
                      # what the same thing said before, which a narrowed stream compares with
                      "before": before}
            self._history.append(record)
            return record

    def publish_floor(self, frame: dict, *, shared: bool = False, opening_for: object = None,
                      since: int = 0) -> dict | None:
        """The sections of an `update` that were not told yet, once: two sources telling the same
        change are one event. A stream that has just opened (`opening_for`) is also told, alone,
        the sections last told no later than `since`, which it would not otherwise receive.
        `shared` is the follower's own reading (`reading`)."""
        if not isinstance(frame, dict):
            return None
        kind = str(frame.get("kind") or "")
        project = str(frame.get("project") or "")
        if kind != "update":
            return self.publish("/api/stream", frame, project=project or None)
        if self._sources.get("floor") and not shared:
            return None
        fresh, told, before, standing = {}, {}, {}, {}
        for name in ("projects", "chat"):
            if name not in frame:
                continue
            key = (name, "" if name == "projects" else project)
            said = json.dumps(frame[name], sort_keys=True, default=str)
            if name == "chat":  # only compared: see `FLOOR_SECTIONS`
                said = hashlib.sha256(said.encode("utf-8", "replace")).hexdigest()
            last = self._last_floor.get(key)
            if last is not None and last[0] == said:
                if last[1] <= since:
                    standing[name] = frame[name]
                continue
            fresh[name], told[key] = frame[name], said
            if last is not None:
                # a digest differs from the messages it stands for, which are new here anyway
                before[name] = json.loads(last[0]) if name == "projects" else last[0]
        head = {k: v for k, v in frame.items() if k not in ("projects", "chat")}
        made = None
        if fresh:
            made = self.publish("/api/stream", {**head, **fresh}, project=project or None,
                                before=before if len(before) == len(fresh) else None)
            if made is not None:
                for key, said in told.items():
                    self._last_floor[key] = (said, made["seq"])
        if standing and opening_for is not None:
            made = self.publish("/api/stream", {**head, **standing}, project=project or None,
                                only_reader=opening_for)
        return made

    def publish_temporal(self, frame: dict, *, shared: bool = False, opening_for: object = None,
                         since: int | None = None) -> dict | None:
        """One durable-engine snapshot, when it changed. A stream that has just opened is told the
        snapshot as it stands (`opening_for`), unless it was told after `since` and so reaches it
        anyway, and nobody else is told it again. `shared` as in `publish_floor`."""
        if not isinstance(frame, dict) or (self._sources.get("jobs") and not shared):
            return None
        payload = json.dumps(frame, sort_keys=True, default=str)
        last, seq = self._last_temporal
        if payload == last:
            if opening_for is None or (since is not None and seq > since):
                return None
            return self.publish("/api/temporal/stream", frame, only_reader=opening_for)
        made = self.publish("/api/temporal/stream", frame,
                            before=json.loads(last) if last else None)
        if made is not None:
            self._last_temporal = (payload, made["seq"])
        return made

    def publish_log(self, project: str, ref: str, line: object) -> dict | None:
        """One run's journal line as a `log` event, with the fields the schema requires filled
        when a journal row predates them. A line the log stream and a card filter both read is
        published once, and a plain line an older worker left is carried as the message."""
        from beeverforge.contracts.refs import canonical_ref

        if isinstance(line, str):
            try:
                parsed = json.loads(line)
            except ValueError:
                parsed = None
            line = parsed if isinstance(parsed, dict) else {"message": line}
        if not isinstance(line, dict):
            return None
        bare = canonical_ref(ref)
        data = dict(line)
        # THE ROW AS IT WAS WRITTEN, BEFORE THE MISSING FIELDS ARE FILLED: a timestamp minted now
        # would differ on every read of the same old row and publish it twice.
        identity = (
            project, bare,
            data["ts"] if isinstance(data.get("ts"), str) and data["ts"] else "",
            data["job_id"] if isinstance(data.get("job_id"), str) and data["job_id"] else "",
            data["ticket_id"] if isinstance(data.get("ticket_id"), str)
            and data["ticket_id"] else "",
            data["kind"] if data.get("kind") in EVENT_KINDS else "",
            hashlib.sha256((data["message"] if isinstance(data.get("message"), str)
                            else str(data.get("message") or ""))
                           .encode("utf-8", "replace")).hexdigest(),
        )
        if not isinstance(data.get("ts"), str) or not data["ts"]:
            data["ts"] = datetime.now(UTC).isoformat()
        if not isinstance(data.get("job_id"), str) or not data["job_id"]:
            data["job_id"] = f"beeverforge-{project}-{bare}"
        if not isinstance(data.get("ticket_id"), str) or not data["ticket_id"]:
            data["ticket_id"] = bare
        if data.get("kind") not in EVENT_KINDS:
            data["kind"] = "note"
        if not isinstance(data.get("message"), str):
            data["message"] = str(data.get("message") or "")
        if not isinstance(data.get("data"), dict):
            data["data"] = {}
        if identity in self._log_seen:
            return None
        self._log_seen[identity] = True
        return self.publish("/api/jobs/{project}/{issue}/stream", data, project=project)

    def publish_log_lines(self, project: str, ref: str, lines: list[object], *,
                          backfill: int = BACKFILL) -> list[dict]:
        """The lines of a run's journal this process has not published yet, in order."""
        key = (project, ref)
        start = int(self._log_positions.get(key, max(0, len(lines) - backfill)))
        if len(lines) <= start:
            if len(lines) < start:  # the journal was rotated or replaced: read it from its start
                self._log_positions[key] = 0
                start = 0
            else:
                return []
        out = []
        for line in lines[start:]:
            made = self.publish_log(project, ref, line)
            if made is not None:
                out.append(made)
        self._log_positions[key] = len(lines)
        return out

    def after(self, cursor: int) -> tuple[list[dict], bool]:
        """`(events with a number above cursor, cursor was evicted)` in order. A cursor older
        than the kept history, or one numbered beyond this process's events after a restart, has
        missed events and is expired."""
        with self._lock:
            if not self._history:
                return [], cursor != self._seq
            oldest = self._history[0]["seq"]
            expired = cursor < max(oldest - 1, self._origin) or cursor > self._seq
            return [r for r in self._history if r["seq"] > cursor], expired

    def resync_frame(self, product: str = "") -> dict:
        """A valid `resync` envelope for a cursor whose events this process no longer keeps.
        `product` is the stream's product filter, or `ALL_PRODUCTS` for an unfiltered stream."""
        return {"kind": "resync", "id": str(self.latest()),
                "at": datetime.now(UTC).isoformat(), "project": None,
                "product": product or ALL_PRODUCTS,
                # it is of no one conversation, so it names them all, as `product` may
                "data": {"conversation": ALL_PRODUCTS}}


_FEED = EventFeed()


def feed() -> EventFeed:
    """This process's one journal."""
    return _FEED
