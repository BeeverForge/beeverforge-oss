"""Each project's merged change requests and releases, published through the metrics/event sink
(#935).

A consumer that relates a project's delivery to its work — which change requests merged and when,
which work item each closed, which releases were cut with which version — would otherwise page
through the forge itself, on the rate budget the running jobs share, and could not tell a quiet
project from one it could not read. The deployment already reads its forge, so it reads both and
publishes them as two models, by the rules and with the round of `observability/publication.py`
(the work-item history's, #934): only rows that changed, each with a content hash; a marker when a
part could not be read; nothing for a sink that does not take it; a budgeted, paged read whose
backfill spans rounds and says from which moment it is complete.

TWO MODELS, NOT ONE, because each part has its own answer to "is there any": a forge that keeps
change requests and no release (Azure Repos) has releases NOT AVAILABLE and change requests that
are; a file board's local forge has neither. NOT AVAILABLE is published as `available: false` in
the part's header, once, and is never an empty set of rows a consumer would chart as zero; "could
not be read" is the marker (`readable: false`), and an available part with none says
`available: true` beside its empty rows. The work item a change request closed is read off its own
text in the tracker's own spelling (`forge/base.py::closed_work_item`), so the publication is the
same on GitHub Issues, Jira, Azure Boards and a file board over a hosted forge.

ONE BUDGET FOR BOTH, AT WHAT A PAGE COSTS. A forge row declares `delivery_page_cost`, the
requests (or GraphQL points) one page spends, 1 when absent. The change requests are read first
and the releases from what is left: each part asks the forge's budget afresh
(`publication.pages_allowed`), so a round never spends more than the forge can spare however its
pages fall between the parts.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from beeverforge.adapters.forge.base import ChangeRequestPage, ReleasePage
from beeverforge.contracts.forge_capabilities import asked
from beeverforge.observability import publication
from beeverforge.observability.publication import PagedRead, PublishedRow, RoundResult

#: The models' names on the sink — what a sink says it `takes`.
CHANGE_REQUESTS = "change_requests"
RELEASES = "releases"
MODELS = (CHANGE_REQUESTS, RELEASES)

#: Rows per page and pages per round at most, as the work-item history reads (`work_history`).
PAGE_SIZE = 50
MAX_PAGES = 10

#: Each part: the forge's read, the page it answers, and the file its published state is kept in.
_PARTS = {CHANGE_REQUESTS: ("merged_change_requests", ChangeRequestPage, "change-requests.json"),
          RELEASES: ("cut_releases", ReleasePage, "releases.json")}


def _row(item) -> PublishedRow:
    body = item.published()
    return PublishedRow(key=item.ref, hash=publication.content_hash(body), body=body)


def publish_round(project: str, *, forge: object | None, sink: object, state_dir: Path,
                  clock: Callable[[], datetime], page_size: int = PAGE_SIZE,
                  max_pages: int = MAX_PAGES, every_seconds: int = 0,
                  until: datetime | None = None) -> list[RoundResult]:
    """One round of `project`'s change requests and releases, one `RoundResult` per part.

    `forge` IS NONE when the project's forge could not be built (a refused credential, a kind
    misconfigured): both parts are published as COULD NOT BE READ. A forge that was built and does
    not offer a read is the other answer, NOT AVAILABLE.

    NEVER RAISES for a forge or a sink (`publication.publish_round`)."""
    done = []
    for model, (method, page_type, file) in _PARTS.items():
        fetch = None if forge is None else asked(forge, method)
        read = None if fetch is None else PagedRead(
            fetch=fetch, page_type=page_type, row=_row, stamp=lambda i: i.updated_at,
            budgeted=forge, page_cost=getattr(forge, "delivery_page_cost", 1))
        done.append(publication.publish_round(
            project, model, read=read, sink=sink, state_path=Path(state_dir) / file, clock=clock,
            page_size=page_size, max_pages=max_pages, every_seconds=every_seconds,
            missing="unreadable" if forge is None else "not_available", until=until))
    return done
