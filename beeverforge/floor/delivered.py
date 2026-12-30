"""THE DONE COLUMN: the cards closed as delivered, read back onto a board that no longer places
them (#500) — ONE read, and one window, for the floor's board and the product area's (T5).

SEEN ON A DEPLOYMENT: the product area's board said "0 in all" over a Done column the floor's board
filled with more than fifty delivered cards. A delivered card is CLOSED and off the board's columns
on a real board; the product read counted its own Done column, which never held one. Both reads
now take Done from `done_of`: the same cards, the same `days` and `at_most`, the same pages with
`everything` and `offset` — and a list that could not be read gives NO window, never a zero.
"""

from __future__ import annotations

import logging
from concurrent.futures import Future

from beeverforge.util.beside import beside

log = logging.getLogger("beeverforge.floor.delivered")


#: HOW MUCH DELIVERED WORK THE BOARD SHOWS IN DONE (#500): the cards closed as delivered in the last
#: `DELIVERED_SHOWN_DAYS` days, and never more than `DELIVERED_SHOWN_AT_MOST` of them.
#:
#: BOUNDED, BECAUSE A BOARD'S CLOSED CARDS ARE ITS WHOLE HISTORY. Done is where a person sees what
#: the factory finished, and every row closes a delivered card there — GitHub since #180, the local
#: board since #500 — so the open cards alone leave Done empty but for the moment between a move and
#: a close. Reading the closed ones back is what puts them there, and that read is re-made on every
#: tick of a watched board and paid for, card by card, on a hosted one. Two weeks is a sprint and
#: the review after it; thirty is more than one column shows without scrolling.
DELIVERED_SHOWN_DAYS = 14
DELIVERED_SHOWN_AT_MOST = 30
#: The most closed cards one page reads while it looks for delivered ones: a board whose newest
#: closed cards were dropped or duplicated still pages every delivered card, and the read stays
#: bounded; a page that reaches it says so by name.
CLOSED_READ_AT_MOST = 2000



def _wanted(everything: bool, offset: int) -> int:
    """How many delivered cards one page needs, and so how many closed cards are listed first."""
    return max(0, offset) + DELIVERED_SHOWN_AT_MOST + 1 if everything else DELIVERED_SHOWN_AT_MOST


def closed_beside(tracker, *, everything: bool, offset: int) -> Future | None:
    """The closed cards `delivered_cards` lists first, asked now while the caller lists the open
    ones (#948): neither list depends on the other. None where a whole read is cheap."""
    from beeverforge.adapters.tracker.base import whole_read_is_cheap

    if whole_read_is_cheap(tracker):
        return None
    return beside(lambda: tracker.list_tickets(state="closed", limit=_wanted(everything, offset)))


def delivered_cards(project, board, tracker, *, placed: dict, names: list[str] | None,
                    shown: set[str], everything: bool = False, offset: int = 0,
                    asked: Future | None = None) -> list[dict] | None:
    """The board's recent cards CLOSED AS DELIVERED, for its Done column (#500, #195).

    DELIVERED IS `triage.Ticket.delivered`, ASKED, NOT RESTATED: closed, and not as `not_planned`.
    A card withdrawn, removed or closed as a duplicate stays off the board, as it always has — an
    operator closing a card means "this should not be on my board".

    WHERE: the column the board places the card in, when it places it — a GitHub project keeps its
    closed items, and a delivered issue whose close landed while its move did not is drawn where
    its board says, as everywhere else on this page — and otherwise the column THIS board calls
    `done` (`board.base.stage_column`, asked for a column that EXISTS): the local board places open
    cards only, and a renamed Done column is the board's own name, never the platform's literal. A
    board with no such column has nowhere to show delivered work, and shows none — and a name its
    map declares for `done` that is not one of its columns is no such column either.

    A READ THAT FAILED IS NOT AN UNREADABLE BOARD. The open cards were read, and they are the
    board's answer; this is what is added to it. So `None` here — or a row breaking the port's
    promise not to raise — is logged by name and answered with None, and the page still shows
    every open card where it is, and says no Done window: a count of nothing read is not zero.

    `asked` is the first of these lists, already on its way (`closed_beside`).

    `everything` READS PAST THE WINDOW (T5): every delivered card, newest first, `offset` of them
    skipped and `DELIVERED_SHOWN_AT_MOST` shown — the board's "show all", one page at a time."""
    from datetime import UTC, datetime, timedelta

    name = getattr(project, "name", "") or ""
    limit = wanted = _wanted(everything, offset)
    since = datetime.now(UTC) - timedelta(days=DELIVERED_SHOWN_DAYS)
    while True:
        try:
            closed = (tracker.list_tickets(state="closed", limit=limit) if asked is None
                      else asked.result())
        except Exception:  # noqa: BLE001 — the port promises not to raise; the open cards stand
            log.warning("the tracker of %s raised listing its closed cards", name, exc_info=True)
            closed = None
        if closed is None:
            log.warning("BEEVERFORGE_BOARD_DELIVERED_UNREAD project=%s — the closed cards could "
                        "not be read, so Done shows only the open cards in it, and says no "
                        "window", name)
            return None
        found = _delivered_of(closed, placed=placed, shown=shown, board=board, names=names,
                              everything=everything, since=since,
                              language=getattr(project, "language", None))
        # A PAGE SHORT OF DELIVERED CARDS IS NOT THE LAST PAGE when the newest closed cards were
        # dropped or duplicates: read further back, bounded, until the page is full or the tracker
        # has no more closed cards to give
        if (not everything or len(found) >= wanted or len(closed) < limit
                or limit >= CLOSED_READ_AT_MOST):
            break
        limit, asked = min(limit * 2, CLOSED_READ_AT_MOST), None
    if everything and len(found) < wanted and len(closed) >= limit:
        log.warning("BEEVERFORGE_BOARD_DELIVERED_CUT project=%s — %d closed cards were read and "
                    "the page is still short of delivered ones; the rest are not reachable here",
                    name, len(closed))
    out = found[max(0, offset):] if everything else found
    return out[:DELIVERED_SHOWN_AT_MOST + (1 if everything else 0)]



def _delivered_of(closed, *, placed: dict, shown: set[str], board, names, everything: bool,
                  since, language: str | None = None) -> list[dict]:
    """Every card of `closed` that is delivered, not already `shown`, and placed in a column Done
    can draw it in — newest first, before any page offset. Each is drawn like every other card:
    with the areas it is expected to touch (#1162), said in `language`."""
    from beeverforge.adapters.board.base import stage_column
    from beeverforge.adapters.tracker.parse import (
        depends_on_fields,
        requester_fields,
        requirement_field,
    )
    from beeverforge.areas import area_fields
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.product.triage import Ticket

    done: str | None = None
    out: list[dict] = []
    for s in closed:
        if s.ref in shown or (not everything and updated_before(s.updated_at, since)):
            continue
        if not Ticket(number=s.ref, title=s.title, state=s.state,
                      state_reason=s.state_reason).delivered:
            continue
        column = placed.get(s.ref, "")
        if not column:
            if done is None:
                done = stage_column(board, "done", existing=True, names=names)
            column = done
        if column:
            out.append({"ref": s.ref, "column": column, "title": s.title,
                        "labels": list(s.labels or []), "updated_at": s.updated_at or "",
                        **requester_fields(s.body), **requirement_field(s.body),
                        "parent": canonical_ref(getattr(s, "parent", "") or "") or None,
                        "children": [canonical_ref(c) for c in (getattr(s, "children", []) or [])
                                     if canonical_ref(c)],
                        "depends_on": ([canonical_ref(d) for d in
                                        (getattr(s, "depends_on", []) or []) if canonical_ref(d)]
                                       or list(depends_on_fields(s.body, s.ref)["depends_on"]))})
            out[-1].update(area_fields(s.body, language))
    return out


def delivered_in_all(project) -> int | None:
    """How many cards of `project` its record holds as DELIVERED, for all time (T5,
    `lifecycle.story.delivered`) — None on a deployment that keeps no record, or when the record
    could not be read, said in the log: the board then says what it shows and not a total."""
    from beeverforge.lifecycle import record, story

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return None
    try:
        return len(story.delivered(record.cards(sink, str(getattr(project, "name", "") or ""))))
    except Exception as exc:  # noqa: BLE001 — the board says what it shows, and no total
        log.warning("BEEVERFORGE_BOARD_TOTAL_UNREAD project=%s — how many cards were delivered "
                    "could not be read (%s)", getattr(project, "name", "?"), str(exc)[:160])
        return None



def done_window(shown: int, total: int | None, *, everything: bool, offset: int,
                more: bool) -> dict:
    """What the Done column shows and how much there is (T5): `{shown, total, unlisted, days,
    at_most, offset, more, said}` — `days` None when the read is every delivered card ("show all"),
    `total` None when nobody could count them. The board's header says `said`, never a count of
    what it shows as if it were all."""
    days = None if everything else DELIVERED_SHOWN_DAYS
    window = (f"{shown} delivered in the last {days} days" if days is not None
              else f"{shown} delivered shown, from number {offset + 1}, newest first" if offset
              else f"{shown} delivered shown, newest first")
    # A TOTAL BELOW WHAT IS SHOWN IS A RECORD YOUNGER THAN THE BOARD (cards delivered before the
    # card record began): never "30 delivered, 12 in all" — what is known is at least what is seen
    seen = shown + (offset if everything else 0)
    floor = total is not None and total < seen
    if floor:
        total = seen
    # THE RECORD HOLDS MORE THAN THE TRACKER LISTS: on the last page, what the record counts beyond
    # what was listed was delivered under an earlier tracker, which this one cannot return. Said
    # only where every card the tracker holds has been listed (`more` is false), never on a page
    unlisted = total - seen if everything and not more and total is not None and not floor \
        and total > seen else 0
    said = window + (f", at least {total} in all (the record is younger than the board)" if floor
                     else f", {total} in all" if total is not None
                     else ", the total could not be counted")
    if unlisted:
        said += (f"; {unlisted} more not listed: they were delivered before the project's "
                 "tracker changed")
    return {"shown": shown, "total": total, "unlisted": unlisted, "total_is_a_floor": floor,
            "days": days, "at_most": DELIVERED_SHOWN_AT_MOST, "offset": offset, "more": more,
            "said": said}



def updated_before(stamp: str, since) -> bool:
    """Whether a provider's `updated_at` is older than `since`. A stamp nobody can read is NOT old:
    the card is kept, and `DELIVERED_SHOWN_AT_MOST` still bounds what is shown."""
    from datetime import UTC, datetime

    try:
        then = datetime.fromisoformat(str(stamp or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    return (then if then.tzinfo else then.replace(tzinfo=UTC)) < since


def done_of(project, board, tracker, *, placed: dict, names: list[str] | None, shown: set[str],
            everything: bool = False, offset: int = 0,
            asked: Future | None = None) -> tuple[list[dict], dict | None]:
    """`(the delivered cards Done shows, its window)` — THE ONE ANSWER both boards draw Done from
    (see the module). The cards are `delivered_cards`' page, at most `DELIVERED_SHOWN_AT_MOST`;
    the window is `done_window` over them with the record's total. `([], None)` when the closed
    cards could not be read: the page says no window for Done rather than a zero."""
    delivered = delivered_cards(project, board, tracker, placed=placed, names=names, shown=shown,
                                everything=everything, offset=offset, asked=asked)
    if delivered is None:
        return [], None
    more = everything and len(delivered) > DELIVERED_SHOWN_AT_MOST
    delivered = delivered[:DELIVERED_SHOWN_AT_MOST]
    return delivered, done_window(len(delivered), delivered_in_all(project),
                                  everything=everything, offset=offset, more=more)
