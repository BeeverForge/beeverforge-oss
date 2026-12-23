"""Each project's work-item history, published through the metrics/event sink (#934).

A consumer that charts how a project is going — items opened and closed each week, their types,
labels and parents, how long each stayed open — would otherwise page through the tracker itself,
with the deployment's credentials or its own, on a rate budget the running jobs share; and a file
board has no history anybody outside the machine can ask for at all. The deployment already reads
every tracker it supports, so it reads the history and publishes it, by the rules of
`observability/publication.py`: only items that changed, each with a content hash; a marker when
the project could not be read; nothing for a sink that does not take it.

ONE ROUND, `publish_round`, IS `publication.publish_round` over the tracker's `work_items`: the
sink is asked first (a sink that does not take `work_history` costs the tracker nothing, not one
page), the tracker's budget bounds the pages (`publication.pages_allowed`, at the row's
`history_page_cost`), the backfill spans rounds and says from which moment it is complete, and only
the items whose hash changed are published. A tracker that cannot read its items a page at a time
is published as COULD NOT BE READ: every tracker keeps work items, so one that cannot read them is
a failure to say, never an absence.

ITS OWN READ, ON ITS OWN SCHEDULE. The poller's pickup read (`scan_todo`) is untouched; the
history runs from `WorkHistoryWorkflow` on a deployment-wide schedule of its own
(`runtime/temporal/schedule.py`), and a round that comes again inside `every_seconds` reads
nothing, so a second trigger cannot spend the budget twice.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from beeverforge.adapters.abilities import TRACKER
from beeverforge.adapters.tracker.base import WorkItem, WorkItemPage
from beeverforge.observability import publication
from beeverforge.observability.publication import PagedRead, PublishedRow, RoundResult
from beeverforge.observability.publication import lock_path as lock_path  # the round's own lock

#: The model's name on the sink — what a sink says it `takes`.
MODEL = "work_history"

#: Items per page. Small enough that a page is one request on every shipped tracker (GitHub's
#: GraphQL takes 100, Jira's search 100, Azure's batch read 200), large enough that a quiet
#: project's incremental round is one page.
PAGE_SIZE = 50

#: Pages one round reads at most, whatever budget is left: a backfill of a large tracker is spread
#: over rounds rather than spent in one burst beside a running job.
MAX_PAGES = 10


def _row(item: WorkItem) -> PublishedRow:
    body = item.published()
    return PublishedRow(key=item.ref, hash=publication.content_hash(body), body=body)


def publish_round(project: str, *, tracker: object, sink: object, state_path: Path,
                  clock: Callable[[], datetime], page_size: int = PAGE_SIZE,
                  max_pages: int = MAX_PAGES, every_seconds: int = 0,
                  until: datetime | None = None) -> RoundResult:
    """One round of `project`'s history: read what the budget allows, publish what changed.

    NEVER RAISES for a tracker or a sink (`publication.publish_round`)."""
    fetch = TRACKER.ask(tracker, "work_items")
    read = None if not callable(fetch) else PagedRead(
        fetch=fetch, page_type=WorkItemPage, row=_row, stamp=lambda i: i.updated_at,
        budgeted=tracker, page_cost=TRACKER.ask(tracker, "history_page_cost", 1))
    return publication.publish_round(project, MODEL, read=read, sink=sink, state_path=state_path,
                                     clock=clock, page_size=page_size, max_pages=max_pages,
                                     every_seconds=every_seconds, missing="unreadable",
                                     until=until)
