"""One typed, resumable event stream: the journal every pushed event is kept in (#529).

The four streams the API pushes today each frame their events their own way: the floor's socket
sends JSON with a `kind`, the product chat's socket sends JSON with a `kind`, and the two event
streams send unnamed (or `ended`) server-sent events. `beeverforge.api.events` describes them once
as one envelope (`kind`, `id`, `at`, `project`, `product`, `data`) and one data model per kind;
this module is the journal that makes one stream of them:

  · `EventFeed.publish` maps a frame of one of the four streams onto the envelope
    (`events.from_frame`), validates it against its kind (`events.validate`), gives it the next
    number of this process's journal and keeps it for resume;
  · `EventFeed.after(cursor)` answers every event after `cursor`, in order; an id older than the
    kept history is `expired`, and the stream sends the schema's `resync` event rather than
    pretending nothing was lost;
  · the history is bounded (`HISTORY` events): a process that never restarts must not grow with
    everything it ever pushed.

No event carries a credential: the audience of a private product conversation is kept beside the
envelope as `only_person`, and the stream's own generator decides who may receive it.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import UTC, datetime

from beeverforge.api import events
from beeverforge.util.bounded import BoundedDict

log = logging.getLogger("beeverforge.api.events_stream")

#: How many events one process keeps for a reconnecting client. Older cursors receive `resync`.
HISTORY = 4096

#: How many card logs this process remembers the read position of — one per card followed by a
#: unified-stream client, evicted oldest first.
LOG_POSITIONS = 1024


class EventFeed:
    """The process's event journal: numbered envelopes kept for resume, and their readers."""

    def __init__(self, history: int = HISTORY) -> None:
        self._lock = threading.Lock()
        self._seq = 0
        self._history: deque[dict] = deque(maxlen=max(1, int(history)))
        self._last_temporal = ""
        self._last_floor: BoundedDict[str, str] = BoundedDict(256)
        self._log_positions: BoundedDict[tuple[str, str], int] = BoundedDict(LOG_POSITIONS)

    def reset(self) -> None:
        """Forget everything this process kept — for a test's own bench, never a production call."""
        with self._lock:
            self._seq = 0
            self._history.clear()
            self._last_temporal = ""
            self._last_floor.clear()
            self._log_positions.clear()

    def latest(self) -> int:
        with self._lock:
            return self._seq

    def oldest(self) -> int:
        with self._lock:
            return self._history[0]["seq"] if self._history else self._seq + 1

    def publish(self, stream: str, frame: dict, *, event: str | None = None,
                project: str | None = None, product: str | None = None,
                only_person: str = "") -> dict | None:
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
                      "source": stream, "only_person": only_person,
                      "project": envelope.get("project") or project or ""}
            self._history.append(record)
            return record

    def publish_floor(self, frame: dict) -> dict | None:
        """One floor snapshot change, once: two subscribers told the same change are one event."""
        if not isinstance(frame, dict):
            return None
        kind = str(frame.get("kind") or "")
        project = str(frame.get("project") or "")
        if kind == "update":
            payload = json.dumps(frame, sort_keys=True, default=str)
            if self._last_floor.get(project) == payload:
                return None
            self._last_floor[project] = payload
        return self.publish("/api/stream", frame, project=project or None)

    def publish_temporal(self, frame: dict, *, force: bool = False) -> dict | None:
        """One durable-engine snapshot, when it changed; `force` sends the opening frame."""
        if not isinstance(frame, dict):
            return None
        payload = json.dumps(frame, sort_keys=True, default=str)
        if not force and payload == self._last_temporal:
            return None
        self._last_temporal = payload
        return self.publish("/api/temporal/stream", frame)

    def publish_log(self, project: str, ref: str, line: object) -> dict | None:
        """One run's journal line as a `log` event, with the fields the schema requires filled
        when a journal row predates them."""
        from beeverforge.contracts.refs import canonical_ref

        if isinstance(line, str):
            try:
                line = json.loads(line)
            except ValueError:
                return None
        if not isinstance(line, dict):
            return None
        bare = canonical_ref(ref)
        data = dict(line)
        data.setdefault("ts", datetime.now(UTC).isoformat())
        data.setdefault("job_id", f"beeverforge-{project}-{bare}")
        data.setdefault("ticket_id", bare)
        data.setdefault("kind", "note")
        if not isinstance(data.get("message"), str):
            data["message"] = str(data.get("message") or "")
        if not isinstance(data.get("data"), dict):
            data["data"] = {}
        return self.publish("/api/jobs/{project}/{issue}/stream", data, project=project)

    def publish_log_lines(self, project: str, ref: str, lines: list[object]) -> list[dict]:
        """The lines of a run's journal this process has not published yet, in order."""
        key = (project, ref)
        start = int(self._log_positions.get(key, 0))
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
        """`(events with a number above cursor, cursor was evicted)` in order."""
        with self._lock:
            if not self._history:
                return [], False
            oldest = self._history[0]["seq"]
            expired = cursor > 0 and cursor < oldest - 1
            return [r for r in self._history if r["seq"] > cursor], expired

    def resync_frame(self) -> dict:
        """A valid `resync` envelope for a cursor whose events this process no longer keeps."""
        latest = max(1, self.latest())
        return {"kind": "resync", "id": str(latest),
                "at": datetime.now(UTC).isoformat(), "project": None,
                "data": {}}


_FEED = EventFeed()


def feed() -> EventFeed:
    """This process's one journal."""
    return _FEED
