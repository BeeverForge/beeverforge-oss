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

import fcntl
import hashlib
import json
import logging
import os
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, Field

from beeverforge.adapters.abilities import ask_either

log = logging.getLogger("beeverforge.metrics")


class PublishedRow(BaseModel):
    """One row of a read model: its key within the model, its body, and the hash of the body.

    A body is an object, or a list when the model is a report that answers one (#641): the panel's
    jobs list is published as the list the panel answers, not wrapped in a field of its own."""

    key: str
    hash: str
    body: dict | list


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


# ── one round of a PAGED model: read what the budget allows, publish what changed ───────────────
#
# Every model read from a vendor a page at a time (the work-item history, #934; the change requests
# and releases, #935) runs the same round, so the rules above hold for each by construction, not by
# a copy kept in step:
#
#   1. ask the sink whether it takes the model — one that does not costs the vendor nothing;
#   2. ask the vendor's budget how many pages it can spare (`pages_allowed`), and read at most
#      that many, newest first, from where the last round stopped (`read_pass`);
#   3. publish the rows whose hash changed, with a header saying whether the history is complete
#      and, while the first read (the backfill) is under way, from which moment it is.
#
# THE BACKFILL AND EVERY LATER READ ARE ONE KIND OF PASS. A pass reads every row stamped since a
# watermark (`""` for the backfill), newest first, a page per budget unit, across as many rounds as
# the budget makes it take. Newest first is what lets a half-finished backfill say something true:
# every row stamped at or after the oldest one read so far has been published, so the history is
# complete FROM that moment. When a pass reaches its last page, the newest stamp it saw becomes the
# next pass's watermark, and a row that changed while the pass was running is read by the next.


@dataclass(frozen=True)
class RoundResult:
    """What one round did, for the activity's log line."""

    project: str
    pages: int = 0
    published: int = 0
    said: str = ""


@dataclass(frozen=True)
class PagedRead:
    """How one model is read from its vendor, a page at a time.

    `fetch(updated_since=, cursor=, page_size=)` answers a `page_type` (`.items`, `.cursor`) or
    anything else for COULD NOT READ; `row` turns an item into its published row; `stamp` is the
    item's own stamp the pass pages by; `budgeted` is whose `budget()` the read spends, at
    `page_cost` requests a page."""

    fetch: Callable[..., object]
    page_type: type
    row: Callable[[object], PublishedRow]
    stamp: Callable[[object], str]
    budgeted: object
    page_cost: int = 1


def pages_allowed(budgeted: object, most: int, *, cost: int = 1) -> int:
    """How many pages this round may read: `most`, bounded by what `budgeted`'s budget can spare.

    THE BUDGET IS THE JOBS' FIRST. A vendor's `Budget.floor` is where the poller stops taking
    cards (`tracker/base.py::Budget`); a published read spends only what is above TWICE that floor,
    so it leaves the jobs a cushion as large as the poller's own and can never be the read that
    pauses the factory. A page costs `cost` requests.

    A VENDOR THAT REPORTS NO BUDGET (`NOT_REPORTED`) is bounded by `most` alone — there is nothing
    else to read. A budget that COULD NOT BE READ reads nothing: the poller fails open there
    because a stalled queue is a factory standing still, but nothing is waiting on this read, and
    spending blind a budget the jobs share is the one thing it must not do."""
    from beeverforge.adapters.tracker.base import NOT_REPORTED, Budget

    probe = ask_either(budgeted, "budget")
    if not callable(probe):
        return most
    try:
        answer = probe()
    except Exception as exc:  # noqa: BLE001 — BudgetUnreadable and anything a row lets out
        log.warning("BEEVERFORGE_PUBLICATION_BUDGET_UNREAD %s — reading no page this round, "
                    "rather than spending a budget the jobs share without knowing what is left",
                    str(exc)[:160])
        return 0
    if answer == NOT_REPORTED:
        return most
    if not isinstance(answer, Budget):
        return 0
    cost = cost if isinstance(cost, int) and cost >= 1 else 1
    spare = answer.remaining - 2 * max(0, answer.floor)
    return max(0, min(most, spare // cost))


def _now(clock: Callable[[], datetime]) -> datetime:
    now = clock()
    return now if now.tzinfo else now.replace(tzinfo=UTC)


def _too_soon(state: PublishedState, now: datetime, every_seconds: int) -> bool:
    if every_seconds <= 0:
        return False
    try:
        last = datetime.fromisoformat(str(state.data.get("last_round") or ""))
    except ValueError:
        return False
    return (now - last).total_seconds() < every_seconds


def read_pass(read: PagedRead, data: dict, pages: int, page_size: int, *,
              time_left: Callable[[], bool] = lambda: True) -> tuple[list, int, bool]:
    """Up to `pages` pages from where `data` (the state) says the pass stands, and none started
    once `time_left()` says the round's time is up. Returns `(items, pages read, whether a page
    could not be read)` and moves the pass on by what was read — the caller saves it only once
    the publication landed, and the next round picks the pass up where this one stopped."""
    items: list = []
    done = 0
    while done < pages and time_left():
        since, cursor = str(data.get("since") or ""), str(data.get("cursor") or "")
        try:
            page = read.fetch(updated_since=since, cursor=cursor, page_size=page_size)
        except Exception as exc:  # noqa: BLE001 — a row that raises has not read: say so
            log.warning("a paged read raised (%s) — the page is unread", str(exc)[:160])
            page = None
        done += 1
        if not isinstance(page, read.page_type):
            return items, done, True
        items += page.items
        # A ROW NOT YET PUBLISHABLE (a release still a draft) that keeps its stamp when it becomes
        # one: the page names the oldest such stamp, and the pass's watermark never moves past it,
        # so the next pass reads that far back again and finds the row once it is there.
        held = str(getattr(page, "hold", "") or "")
        if held:
            data["hold"] = min([held, *([data["hold"]] if data.get("hold") else [])])
        stamps = [s for s in map(read.stamp, page.items) if s]
        if stamps:
            data["newest"] = max([str(data.get("newest") or ""), *stamps])
            if not data.get("complete"):
                # the backfill: everything stamped at or after the oldest row read so far is in
                data["complete_from"] = min([*stamps, *([data["complete_from"]]
                                                       if data.get("complete_from") else [])])
        data["cursor"] = page.cursor
        if not page.cursor:
            # the pass reached its last page: the newest stamp it saw is the next one's watermark
            if data.get("newest"):
                data["since"] = data["newest"]
            if data.get("hold"):
                data["since"] = min(data["hold"], data.get("since") or data["hold"])
            data.pop("newest", None)
            data.pop("hold", None)
            if not data.get("complete"):
                data["complete"] = True
                data.pop("complete_from", None)
            break
    return items, done, False


def _rows(read: PagedRead, items: list) -> list[PublishedRow]:
    """One row per key, its LAST read in the round winning — the most recent thing this round
    learned of it. A round can meet a row twice when its vendor's cursor is positional and the row
    changed between two pages; the earlier read is the older state of it."""
    seen: dict[str, PublishedRow] = {}
    for item in items:
        row = read.row(item)
        seen[row.key] = row
    return list(seen.values())


#: What a pass keeps in the state between rounds — put back whole when a round could not read.
_PASS_KEYS = ("since", "cursor", "newest", "hold", "complete", "complete_from")


def pass_header(data: dict) -> dict:
    """Whether the history is complete, and from which moment while the backfill is under way."""
    if data.get("complete"):
        return {"complete": True}
    since = data.get("complete_from")
    return {"complete": False, **({"complete_from": since} if since else {})}


def publish_round(project: str, model: str, *, read: PagedRead | None, sink: object,
                  state_path: Path, clock: Callable[[], datetime], page_size: int,
                  max_pages: int, every_seconds: int = 0,
                  missing: Literal["unreadable", "not_available"] = "unreadable",
                  until: datetime | None = None) -> RoundResult:
    """One round of `project`'s `model`: read what the budget allows, publish what changed.

    `read` IS NONE when the vendor does not offer this read, and `missing` says what that is: a
    vendor that should and cannot (`unreadable`, the marker), or one that keeps no such thing
    (`not_available`). A model that can be not available says `available` in every header, so a
    consumer never has to infer it from an empty set of rows — an absence that is not zero.

    `until` IS WHEN THE ROUND STOPS READING, by `clock`: no page is started after it, so one slow
    vendor cannot hold a scheduled pass over every project past its timeout. What was read is
    published, and the rest of the pass waits for the next round.

    NEVER RAISES for a vendor or a sink: a row that raises is a page that was not read, a sink that
    raises is a publication that did not land, and both are offered again next round.

    ONE ROUND OF A PROJECT'S MODEL AT A TIME, held by a lock file beside its state. An activity the
    engine timed out leaves its read running in a thread nothing can cancel; the next round must
    not read the same pages and write the same state beside it, so it finds the lock held and
    reads nothing this time."""
    if not takes(sink, model):
        return RoundResult(project, said=f"the sink does not take {model}")
    lock = lock_path(state_path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return RoundResult(project, said="a previous read of this project is still running")
        try:
            return _round(project, model, read=read, sink=sink, state_path=state_path,
                          clock=clock, page_size=page_size, max_pages=max_pages,
                          every_seconds=every_seconds, missing=missing, until=until)
        finally:
            fcntl.flock(held, fcntl.LOCK_UN)


def lock_path(state_path: Path) -> Path:
    """The file a round holds while it reads and writes one project's state for one model."""
    return Path(state_path).with_name(Path(state_path).name + ".lock")


def _round(project: str, model: str, *, read: PagedRead | None, sink: object, state_path: Path,
           clock: Callable[[], datetime], page_size: int, max_pages: int, every_seconds: int,
           missing: str, until: datetime | None) -> RoundResult:
    state = PublishedState(state_path)
    now = _now(clock)
    if _too_soon(state, now, every_seconds):
        return RoundResult(project, said="read inside this cadence already")

    items: list = []
    pages, unreadable, meta = 0, False, {}
    if read is None and missing == "not_available":
        meta = {"available": False}
    elif read is None:
        unreadable = True
        log.warning("BEEVERFORGE_PUBLICATION_UNREADABLE project=%s model=%s — its vendor cannot "
                    "read it a page at a time; publishing that it could not be read",
                    project, model)
    else:
        def time_left() -> bool:
            return until is None or _now(clock) < until

        if not time_left():
            return RoundResult(project, said="no time left for a page this round")
        allowed = pages_allowed(read.budgeted, max_pages, cost=read.page_cost)
        if allowed <= 0:
            return RoundResult(project, said="no budget to spare for a page this round")
        stood = {k: state.data[k] for k in _PASS_KEYS if k in state.data}
        items, pages, unreadable = read_pass(read, state.data, allowed, page_size,
                                             time_left=time_left)
        if unreadable:
            # NOTHING THIS ROUND READ IS PUBLISHED beside the marker: rows next to `readable:
            # false` are a partial list a consumer cannot tell from the whole. The pass goes back
            # to where the last landed round left it, and is read again next round.
            items = []
            for k in _PASS_KEYS:
                state.data.pop(k, None)
            state.data.update(stood)
        # the header keeps saying how complete the history is, readable or not
        meta = {**({"available": True} if missing == "not_available" else {}),
                **pass_header(state.data)}

    pub = Publication(project=project, model=model, ts=now.isoformat(),
                      rows=state.changed(_rows(read, items)) if read else [],
                      unreadable=unreadable, meta=meta)
    something = bool(pub.rows) or state.header_changed(pub)
    if something and not publish(sink, pub, state):
        # NOT SAVED: the pages this round read are read again next round, and offered again
        return RoundResult(project, pages=pages, said="the sink did not take the publication")
    state.data["last_round"] = now.isoformat()
    state.save()
    if unreadable:
        said = "could not be read; published that it could not" if something else \
            "still could not be read"
    elif read is None:
        said = "not available; published that it is not" if something else "not available"
    else:
        said = f"{len(pub.rows)} changed row(s) published" if something else "nothing changed"
    return RoundResult(project, pages=pages, published=len(pub.rows) if something else 0,
                       said=said)
