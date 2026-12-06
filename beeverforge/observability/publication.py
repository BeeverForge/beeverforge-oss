"""Read models PUBLISHED through the metrics/event sink — once, when they change (#934).

A consumer outside the deployment (a dashboard, a report, anything that reads the sink) should not
have to ask the deployment, or its tracker, for what the deployment already reads. So a read model
goes through the sink as a PUBLICATION: one per project and model, carrying only the rows that
changed since the last one, each with a content hash. This module is the mechanism and holds no
model of its own; `observability/work_history.py` is the first publisher, and a board or floor read
model is published by the same rules.

THE RULES, for every model published this way:

  · a sink is given a publication only when it SAYS it takes that model (`PublishingSink.takes`).
    A sink from before this existed — the null one, the in-memory one, a third party's — is given
    nothing: no new row kind lands in its table, no error, and the deployment behaves as before;
  · each row carries `content_hash(body)`, and a row whose hash equals the last one published for
    that project and model is not published again; a round in which nothing changed publishes
    nothing at all;
  · "could not be read" is the publication's own MARKER (`unreadable`), never an empty set of rows:
    a consumer that drew an unreadable project as one with no history would chart a collapse that
    never happened;
  · the memory of what was published is a file the publisher keeps (`PublishedState`), saved only
    after the sink said the publication LANDED, so a publication it did not take is offered again.

WHY A SECOND PROTOCOL BESIDE `MetricsSink`, and not a new `MetricKind`. A kind on `MetricRecord`
would land in the same table every reader scans — the cost dashboard, the agents' memory — and a
sink that writes any record it is given would take it whether or not anybody reads it there. A
capability a sink declares is one it can decline, which is the house rule `ForgettingSink` and
`KeyedSink` already follow.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

log = logging.getLogger("beeverforge.metrics")


class PublishedRow(BaseModel):
    """One row of a read model: its key within the model, its body, and the hash of the body."""

    key: str
    hash: str
    body: dict


class Publication(BaseModel):
    """What changed in one project's read model since the last publication that landed.

    `meta` is the model's own header — for work history, whether the history is complete and from
    which moment — and is published whenever it changes, with or without rows. `unreadable` is the
    marker: the read failed, `rows` is empty BECAUSE nothing could be read, and what was published
    before still stands."""

    project: str
    model: str
    #: When it was published, ISO-8601 UTC, from the publisher's clock.
    ts: str
    rows: list[PublishedRow] = Field(default_factory=list)
    unreadable: bool = False
    meta: dict = Field(default_factory=dict)

    def header(self) -> dict:
        """The marker and the model's header, as one body — what a store keeps beside the rows."""
        return {"readable": not self.unreadable, **self.meta}


@runtime_checkable
class PublishingSink(Protocol):
    """A sink that takes published read models.

    `takes` is asked before anything is read: a sink that answers False for a model costs that
    model's read nothing at all, not merely its write. `publish` answers whether the publication
    LANDED, like `MetricsSink.record`, and never raises — a publication is telemetry, and a job is
    never failed for it."""

    def takes(self, model: str) -> bool: ...

    def publish(self, publication: Publication) -> bool: ...


def takes(sink: object, model: str) -> bool:
    """Whether `sink` declares it takes `model` — the ONE place a publisher asks.

    A sink without the methods does not, and neither does one whose answer is not a real `True`
    (a `MagicMock` answers every call with a truthy mock) or whose check raises: the cost of a
    wrong "no" is a consumer without a copy; the cost of a wrong "yes" is a row kind written
    into a store that never agreed to hold it."""
    if not callable(getattr(sink, "takes", None)) or not callable(getattr(sink, "publish", None)):
        return False
    try:
        return sink.takes(model) is True  # type: ignore[union-attr]
    except Exception as exc:  # noqa: BLE001 — a sink that cannot say is a sink that does not take
        log.warning("the %s sink could not say whether it takes %s (%s) — it is given none",
                    type(sink).__name__, model, str(exc)[:160])
        return False


def content_hash(body: object) -> str:
    """`sha256:<hex>` over the body's canonical JSON — sorted keys, no whitespace — so two reads
    of the same content hash alike whatever order a tracker answered its fields in."""
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


class PublishedState:
    """What a publisher remembers between rounds for one project and model: the hash of each row
    and of the header last published, plus whatever the publisher needs to resume a read (a
    cursor, a watermark). One JSON file, written whole and atomically.

    A FILE, NOT THE SINK. The sink is the consumer's copy and may be anything — a store that cannot
    be read back, or one somebody else's process prunes. What was published is the publisher's own
    record, and losing it costs one full re-publication, never a wrong one: every row is offered
    again and the consumer's copy converges by key."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.data: dict = {}
        try:
            loaded = json.loads(self.path.read_text())
            if isinstance(loaded, dict):
                self.data = loaded
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("could not read %s (%s) — publishing from the beginning again", self.path,
                        str(exc)[:160])

    @property
    def hashes(self) -> dict[str, str]:
        return self.data.setdefault("hashes", {})

    def changed(self, rows: list[PublishedRow]) -> list[PublishedRow]:
        """The rows whose hash differs from the last one published under their key."""
        return [row for row in rows if self.hashes.get(row.key) != row.hash]

    def landed(self, publication: Publication) -> None:
        """Remember a publication the sink took: its rows' hashes and its header's."""
        for row in publication.rows:
            self.hashes[row.key] = row.hash
        self.data["header"] = content_hash(publication.header())

    def header_changed(self, publication: Publication) -> bool:
        return self.data.get("header") != content_hash(publication.header())

    def save(self) -> None:
        """Write the whole state through a temporary file and a rename, so a process killed mid-
        write leaves the previous state rather than half of one."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=f".{self.path.name}.", dir=self.path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(self.data, f, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise


def publish(sink: object, publication: Publication, state: PublishedState) -> bool:
    """Offer `publication` to `sink` when it says anything new; remember it only once it landed.

    Returns whether something was published. Nothing new (no row changed, the header is the one
    last published) publishes nothing. A sink that raises is treated as one that did not take it —
    the contract says it never raises, and a third party's might."""
    if not publication.rows and not state.header_changed(publication):
        return False
    try:
        landed = sink.publish(publication) is True  # type: ignore[attr-defined]
    except Exception as exc:  # noqa: BLE001 — telemetry never fails the work it describes
        log.warning("the %s sink refused the %s publication of %s (%s) — it is offered again "
                    "next round", type(sink).__name__, publication.model, publication.project,
                    str(exc)[:160])
        landed = False
    if landed:
        state.landed(publication)
    return landed
