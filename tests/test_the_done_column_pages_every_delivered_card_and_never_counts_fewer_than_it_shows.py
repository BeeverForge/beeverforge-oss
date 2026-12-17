"""The Done column pages every delivered card, and its header never says less than what it shows
(T5, review).

The floor board's real read (`api/app.board_view`) over the local tracker and the card record:
  * `done=all` pages through EVERY delivered card, though cards closed as not planned or as
    duplicates sit between them — a page short of cards because some were not delivered is not the
    last page;
  * the total the record holds can be lower than what the tracker shows (a record that began after
    the first deliveries): the header never says "30 delivered, 12 in all".
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

from tests.test_the_record_is_the_truth_and_the_board_says_what_it_shows import (  # noqa: F401
    ROOM,
    _delivered,
    deployment,
)


def _closed_as_not_planned(project, n: int) -> list[str]:
    from beeverforge.adapters.tracker.registry import build_tracker

    tracker = build_tracker(project)
    refs = []
    for i in range(n):
        ref = tracker.create_ticket(title=f"Dropped {i}", body="x").lstrip("#")
        tracker.close_ticket(ref, "not planned", delivered=False)
        refs.append(ref)
    return refs


def test_show_all_reaches_every_delivered_card_though_others_were_closed_between_them(deployment):
    from beeverforge.api.app import DELIVERED_SHOWN_AT_MOST, board_view

    refs: list[str] = []
    for _ in range(6):   # delivered, dropped, delivered, dropped…: the dropped ones are the newest
        refs += _delivered(deployment, 10)
        _closed_as_not_planned(deployment, 10)
    reached: set[str] = set()
    offset, pages = 0, 0
    while True:
        page = board_view(ROOM, done="all", done_offset=offset)
        reached |= {c["ref"] for c in page["cards"] if c["column"] == "Done"}
        pages += 1
        window = page["windows"]["done"]
        if not window["more"] or pages > 10:
            break
        offset += DELIVERED_SHOWN_AT_MOST
    assert reached == set(refs), f"{len(reached)} of {len(refs)} delivered cards reached by paging"


def test_the_header_never_counts_fewer_cards_than_it_shows(deployment):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.api.app import board_view

    _delivered(deployment, 12)
    tracker = build_tracker(deployment)
    for i in range(18):   # delivered before the record began: the tracker has them, the record not
        ref = tracker.create_ticket(title=f"Older {i}", body="x").lstrip("#")
        tracker.close_ticket(ref, "delivered", delivered=True)
    window = board_view(ROOM)["windows"]["done"]
    assert window["shown"] == 30
    assert window["total"] is None or window["total"] >= window["shown"], window
    assert "30 delivered in the last 14 days, 12 in all" not in window["said"], window["said"]


def test_a_record_younger_than_the_tracker_says_at_least_what_it_shows(deployment):
    from beeverforge.floor.delivered import done_window

    window = done_window(30, 12, everything=False, offset=0, more=False)
    assert window["total"] is None or window["total"] >= 30, window
    assert "12 in all" not in window["said"], window["said"]
