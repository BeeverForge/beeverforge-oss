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
from typing import NamedTuple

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



class DeliveredRead(NamedTuple):
    """One page of delivered cards, and what the read behind it saw of the tracker."""

    #: the page: at most `DELIVERED_SHOWN_AT_MOST` cards, newest first
    cards: list[dict]
    #: how many delivered cards were found, on every page the read reached
    found: int
    #: every closed card the tracker returned, delivered or not (`_same`)
    closed: set[str]
    #: whether that is every closed card it holds, and the board has a column to draw them in
    whole: bool


def _same(ref: object) -> str:
    """The spelling two refs are compared in: `#12` is `12`, and a key's case says nothing."""
    from beeverforge.contracts.refs import canonical_ref

    return canonical_ref(ref).upper()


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
                    asked: Future | None = None) -> DeliveredRead | None:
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

    from beeverforge.adapters.board.base import stage_column
    from beeverforge.contracts.in_part import why_in_part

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
    # READ TO ITS END ONLY WHEN THE TRACKER RAN OUT BEFORE THE LIMIT, not at a ceiling of its own
    ended = len(closed) < limit and not why_in_part(closed)
    if everything and len(found) < wanted and not ended:
        log.warning("BEEVERFORGE_BOARD_DELIVERED_CUT project=%s — %d closed cards were read and "
                    "the page is still short of delivered ones; the rest are not reachable here",
                    name, len(closed))
    page = found[max(0, offset):] if everything else found
    return DeliveredRead(cards=page[:DELIVERED_SHOWN_AT_MOST], found=len(found),
                         closed={_same(s.ref) for s in closed},
                         whole=ended and bool(stage_column(board, "done", existing=True,
                                                           names=names)))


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


def delivered_in_record(project) -> set[str] | None:
    """The cards of `project` its record holds as DELIVERED, for all time (T5,
    `lifecycle.story.delivered`) — None on a deployment that keeps no record, or when the record
    could not be read, said in the log: the board then says what it shows and not a total."""
    from beeverforge.lifecycle import record, story

    try:
        sink = record.keyed_sink()
    except record.Unrecordable:
        return None
    try:
        held = record.cards(sink, str(getattr(project, "name", "") or ""))
        return {_same(card) for card, _when in story.delivered(held)}
    except Exception as exc:  # noqa: BLE001 — the board says what it shows, and no total
        log.warning("BEEVERFORGE_BOARD_TOTAL_UNREAD project=%s — how many cards were delivered "
                    "could not be read (%s)", getattr(project, "name", "?"), str(exc)[:160])
        return None


def done_window(shown: int, total: int | None, *, everything: bool, offset: int,
                more: bool, unlisted: int | None = None) -> dict:
    """What the Done column shows and how much there is (T5): `{shown, total, unlisted, days,
    at_most, offset, more, said}` — `days` None when the read is every delivered card ("show all"),
    `total` None when nobody could count them. The board's header says `said`, never a count of
    what it shows as if it were all.

    `unlisted` is how many delivered cards the current tracker does not hold, counted on the last
    page of "show all" (0 on every other read), and None where it could not be told. Counted, the
    cards listed and these are all there are: `offset` + `shown` + `unlisted` is `total`."""
    days = None if everything else DELIVERED_SHOWN_DAYS
    window = (f"{shown} delivered in the last {days} days" if days is not None
              else f"{shown} delivered shown, from number {offset + 1}, newest first" if offset
              else f"{shown} delivered shown, newest first")
    # A TOTAL BELOW WHAT IS SHOWN IS A RECORD YOUNGER THAN THE BOARD (cards delivered before the
    # card record began): never "30 delivered, 12 in all" — what is known is at least what is seen
    seen = shown + (offset if everything else 0) + (unlisted or 0)
    floor = total is not None and total < seen
    # AND ON A LAST PAGE THAT COUNTED THEM ALL, THE TOTAL IS WHAT WAS COUNTED: a card the record
    # calls delivered and the tracker holds as open, or withdrawn, is not a delivered card
    counted = everything and not more and unlisted is not None
    if floor or (counted and total is not None):
        total = seen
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
    read = delivered_cards(project, board, tracker, placed=placed, names=names, shown=shown,
                           everything=everything, offset=offset, asked=asked)
    if read is None:
        return [], None
    recorded = delivered_in_record(project)
    more = everything and read.found > max(0, offset) + DELIVERED_SHOWN_AT_MOST
    unlisted: int | None = 0
    if everything:
        # A PAGE PAST THE END STARTS AFTER THE LAST CARD THERE IS, not at the number asked for
        offset = min(max(0, offset), read.found)
        if not more:
            unlisted = _unlisted(recorded, read, shown=shown, placed=placed)
    return read.cards, done_window(len(read.cards), None if recorded is None else len(recorded),
                                   everything=everything, offset=offset, more=more,
                                   unlisted=unlisted)


def _unlisted(recorded: set[str] | None, read: DeliveredRead, *, shown: set[str],
              placed: dict) -> int | None:
    """How many cards the record holds as delivered and the current tracker does not hold: WHICH
    CARDS, never one count less another, so a card reopened or withdrawn since is not one of them.
    None when that is not known: no record, a closed read that was cut, or a card the board places
    that the tracker's lists left out."""
    if recorded is None or not read.whole:
        return None
    gone = recorded - read.closed - {_same(ref) for ref in shown}
    return None if gone & {_same(ref) for ref in placed} else len(gone)
