"""Each project's work-item history, published through the metrics/event sink (#934).

A consumer that charts how a project is going — items opened and closed each week, their types,
labels and parents, how long each stayed open — would otherwise page through the tracker itself,
with the deployment's credentials or its own, on a rate budget the running jobs share; and a file
board has no history anybody outside the machine can ask for at all. The deployment already reads
every tracker it supports, so it reads the history and publishes it, by the rules of
`observability/publication.py`: only items that changed, each with a content hash; a marker when
the project could not be read; nothing for a sink that does not take it.

ONE ROUND, `publish_round`, IS:

  1. ask the sink whether it takes `work_history` — a sink that does not costs the tracker
     nothing, not one page;
  2. ask the tracker's budget how many pages it can spare (`pages_allowed`), and read at most that
     many, newest-updated first, from where the last round stopped;
  3. publish the items whose hash changed, with a header saying whether the history is complete
     and, while the first read (the backfill) is still under way, from which moment it is.

THE BACKFILL AND EVERY LATER READ ARE ONE KIND OF PASS. A pass reads every item updated since a
watermark (`""` for the backfill), newest first, a page per budget unit, across as many rounds as
the budget makes it take. Newest first is what lets a half-finished backfill say something true:
every item updated at or after the oldest one read so far has been published, so the history is
complete FROM that moment. When a pass reaches its last page, the newest stamp it saw becomes the
next pass's watermark, and an item that changed while the pass was running is read by the next.

ITS OWN READ, ON ITS OWN SCHEDULE. The poller's pickup read (`scan_todo`) is untouched; the
history runs from `WorkHistoryWorkflow` on a deployment-wide schedule of its own
(`runtime/temporal/schedule.py`), and a round that comes again inside `every_seconds` reads
nothing, so a second trigger cannot spend the budget twice.
"""

from __future__ import annotations

import copy
import fcntl
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from beeverforge.adapters.tracker.base import (
    NOT_REPORTED,
    Budget,
    WorkItem,
    WorkItemPage,
)
from beeverforge.observability import publication
from beeverforge.observability.publication import Publication, PublishedRow, PublishedState

log = logging.getLogger("beeverforge.work_history")

#: The model's name on the sink — what a sink says it `takes`.
MODEL = "work_history"

#: Items per page. Small enough that a page is one request on every shipped tracker (GitHub's
#: GraphQL takes 100, Jira's search 100, Azure's batch read 200), large enough that a quiet
#: project's incremental round is one page.
PAGE_SIZE = 50

#: Pages one round reads at most, whatever budget is left: a backfill of a large tracker is spread
#: over rounds rather than spent in one burst beside a running job.
MAX_PAGES = 10


@dataclass(frozen=True)
class RoundResult:
    """What one round did, for the activity's log line."""

    project: str
    pages: int = 0
    published: int = 0
    said: str = ""


def pages_allowed(tracker: object, most: int) -> int:
    """How many pages this round may read: `most`, bounded by what the tracker's budget can spare.

    THE BUDGET IS THE JOBS' FIRST. A vendor's `Budget.floor` is where the poller stops taking
    cards (`tracker/base.py::Budget`); this read spends only what is above TWICE that floor, so it
    leaves the jobs a cushion as large as the poller's own and can never be the read that pauses
    the factory. A page costs `history_page_cost` requests where the row declares it (Azure Boards:
    the WIQL and the batch read), else one.

    A VENDOR THAT REPORTS NO BUDGET (`NOT_REPORTED`) is bounded by `most` alone — there is nothing
    else to read. A budget that COULD NOT BE READ reads nothing: the poller fails open there
    because a stalled queue is a factory standing still, but nothing is waiting on this read, and
    spending blind a budget the jobs share is the one thing it must not do."""
    probe = getattr(tracker, "budget", None)
    if not callable(probe):
        return most
    try:
        answer = probe()
    except Exception as exc:  # noqa: BLE001 — BudgetUnreadable and anything a row lets out
        log.warning("BEEVERFORGE_WORK_HISTORY_BUDGET_UNREAD %s — reading no page this round, "
                    "rather than spending a budget the jobs share without knowing what is left",
                    str(exc)[:160])
        return 0
    if answer == NOT_REPORTED:
        return most
    if not isinstance(answer, Budget):
        return 0
    cost = getattr(tracker, "history_page_cost", 1)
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


def _read(tracker: object, state: PublishedState, pages: int,
          page_size: int) -> tuple[list[WorkItem], int, bool]:
    """Up to `pages` pages from where the state says the pass stands. Returns `(items, pages read,
    whether a page could not be read)` and moves the state's pass on by what was read — the caller
    saves it only once the publication landed."""
    data = state.data
    # A ROUND IS ALL OR NOTHING: the pass as it stood before this round, put back if a page
    # fails, so a round that could not finish publishes none of what it read and the next round
    # reads it again from the same place, rather than publishing the head of a read beside a
    # header that says the project could not be read.
    before = copy.deepcopy(data)
    items: list[WorkItem] = []
    read = 0
    while read < pages:
        since, cursor = str(data.get("since") or ""), str(data.get("cursor") or "")
        try:
            page = tracker.work_items(updated_since=since, cursor=cursor,  # type: ignore[attr-defined]
                                      page_size=page_size)
        except Exception as exc:  # noqa: BLE001 — a row that raises has not read: say so
            log.warning("work_items raised (%s) — the page is unread", str(exc)[:160])
            page = None
        read += 1
        if not isinstance(page, WorkItemPage):
            data.clear()
            data.update(before)
            return [], read, True
        items += page.items
        stamps = [i.updated_at for i in page.items if i.updated_at]
        if stamps:
            data["newest"] = max([str(data.get("newest") or ""), *stamps])
            if not data.get("complete"):
                # the backfill: everything updated at or after the oldest item read so far is in
                data["complete_from"] = min([*stamps, *([data["complete_from"]]
                                                       if data.get("complete_from") else [])])
        data["cursor"] = page.cursor
        if not page.cursor:
            # the pass reached its last page: the newest stamp it saw is the next one's watermark
            if data.get("newest"):
                data["since"] = data["newest"]
            data.pop("newest", None)
            if not data.get("complete"):
                data["complete"] = True
                data.pop("complete_from", None)
            break
    return items, read, False


def _rows(items: list[WorkItem]) -> list[PublishedRow]:
    """One row per item, its LAST read in the round winning — the most recent thing this round
    learned of it. A round can meet an item twice when its tracker's cursor is positional and the
    item changed between two pages; the earlier read is the older state of it."""
    seen: dict[str, PublishedRow] = {}
    for item in items:
        body = item.published()
        seen[item.ref] = PublishedRow(key=item.ref, hash=publication.content_hash(body), body=body)
    return list(seen.values())


def _header(state: PublishedState) -> dict:
    if state.data.get("complete"):
        return {"complete": True}
    since = state.data.get("complete_from")
    return {"complete": False, **({"complete_from": since} if since else {})}


def lock_path(state_path: Path) -> Path:
    """The file a round holds while it reads and writes one project's state."""
    return Path(state_path).with_name(Path(state_path).name + ".lock")


def publish_round(project: str, *, tracker: object, sink: object, state_path: Path,
                  clock: Callable[[], datetime], page_size: int = PAGE_SIZE,
                  max_pages: int = MAX_PAGES, every_seconds: int = 0) -> RoundResult:
    """One round of `project`'s history: read what the budget allows, publish what changed.

    NEVER RAISES for a tracker or a sink: a row that raises is a page that was not read, a sink
    that raises is a publication that did not land, and both are offered again next round.

    ONE ROUND OF A PROJECT AT A TIME, held by a lock file beside its state. An activity the engine
    timed out leaves its read running in a thread nothing can cancel; the next round must not read
    the same pages and write the same state beside it, so it finds the lock held and reads nothing
    this time."""
    if not publication.takes(sink, MODEL):
        return RoundResult(project, said="the sink does not take work history")
    lock = lock_path(state_path)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a") as held:
        try:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return RoundResult(project, said="a previous read of this project is still running")
        try:
            return _round(project, tracker=tracker, sink=sink, state_path=state_path,
                          clock=clock, page_size=page_size, max_pages=max_pages,
                          every_seconds=every_seconds)
        finally:
            fcntl.flock(held, fcntl.LOCK_UN)


def _round(project: str, *, tracker: object, sink: object, state_path: Path,
           clock: Callable[[], datetime], page_size: int, max_pages: int,
           every_seconds: int) -> RoundResult:
    state = PublishedState(state_path)
    now = _now(clock)
    if _too_soon(state, now, every_seconds):
        return RoundResult(project, said="read inside this cadence already")

    if not callable(getattr(tracker, "work_items", None)):
        pages, items, unreadable = 0, [], True
        log.warning("BEEVERFORGE_WORK_HISTORY_UNREADABLE project=%s — its tracker (%s) cannot read "
                    "work items a page at a time; publishing that it could not be read",
                    project, type(tracker).__name__)
    else:
        allowed = pages_allowed(tracker, max_pages)
        if allowed <= 0:
            return RoundResult(project, said="no budget to spare for a page this round")
        items, pages, unreadable = _read(tracker, state, allowed, page_size)

    pub = Publication(project=project, model=MODEL, ts=now.isoformat(),
                      rows=state.changed(_rows(items)), unreadable=unreadable,
                      # what the history knew of its backfill stands while it cannot be read
                      meta=_header(state))
    something = bool(pub.rows) or state.header_changed(pub)
    if something and not publication.publish(sink, pub, state):
        # NOT SAVED: the pages this round read are read again next round, and offered again
        return RoundResult(project, pages=pages, said="the sink did not take the publication")
    state.data["last_round"] = now.isoformat()
    state.save()
    if unreadable:
        said = "could not be read; published that it could not" if something else \
            "still could not be read"
    else:
        said = f"{len(pub.rows)} changed item(s) published" if something else "nothing changed"
    return RoundResult(project, pages=pages, published=len(pub.rows) if something else 0,
                       said=said)
