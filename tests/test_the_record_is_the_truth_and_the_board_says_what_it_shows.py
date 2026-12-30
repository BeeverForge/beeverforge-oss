"""The card's record is the truth of what happened; the board is a view, and says what it shows (T5).

SEEN ON A DEPLOYMENT: the board's Done column said "19/19" while far more cards had been delivered.
Verified: the board shows only the cards delivered in the last `DELIVERED_SHOWN_DAYS` days, capped,
and the header counted what was shown as if it were all. The product owner role could not say for
sure what had happened to a card.

THE RULE, held here:
  * every board read says, per column, what window it shows and how many there are in all —
    "19 delivered in the last 14 days, 53 in all" — and can page the rest (`done=all`,
    `done_offset`); the product area's board read says the same of its columns;
  * what the roles know about a card — started, stopped (why), merged (which pull request),
    deployed or not (which run, why it failed), delivered (when, by whom), closed (by whom, why) —
    comes from the card's lifecycle record, complete and for all time (`lifecycle/story.py`),
    never from a windowed board read; a fact the record does not hold is said as NOT RECORDED.
"""

from __future__ import annotations

import asyncio

import pytest

from beeverforge.lifecycle import story
from beeverforge.lifecycle.record import History, Row

ROOM = "acme"


def _row(card, seq, event, *, after="", ts="2026-12-01T10:00:00+00:00", by="the workflow",
         why="", facts=None):
    return Row(card=str(card), seq=seq, event_id=f"{card}-{seq}", event=event, by=by, why=why,
               after=after, ts=ts, facts=dict(facts or {}))


# ── the board says its window and the total ────────────────────────────────────────────────────

@pytest.fixture
def deployment(tmp_path, monkeypatch):
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.contracts.product import ProductConfig
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.product.board import forget_board
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    registry = ProjectRegistry()
    registry.add(Project(name=ROOM, repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo=ROOM, options={}),
                         product=ProductConfig(docs_repo="acme/docs", admins=["po-admin-12"])))
    project = registry.get(ROOM)
    LocalBoardSetup().create(project=project, owner="", title=ROOM, token=None)
    forget_board()
    yield project
    forget_board()


def _delivered(project, n: int, *, old: int = 0) -> list[str]:
    """`n` cards delivered and closed, `old` of them updated long ago, each with its record."""
    from beeverforge.adapters.board_db import connect
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.lifecycle import record

    tracker = build_tracker(project)
    sink = record.keyed_sink()
    refs = []
    for i in range(n):
        ref = tracker.create_ticket(title=f"Card {i}", body="x").lstrip("#")
        tracker.close_ticket(ref, "delivered", delivered=True)
        record.write(sink, ROOM, _row(ref, 1, "delivered", after="delivered",
                                      ts=f"2026-11-{1 + i % 28:02d}T10:00:00+00:00"))
        refs.append(ref)
    with connect() as conn:
        for ref in refs[:old]:
            conn.execute("UPDATE cards SET updated_at = ? WHERE project = ? AND ref = ?",
                         ("2026-01-01T00:00:00+00:00", ROOM, int(ref)))
    return refs


def test_done_says_its_window_and_how_many_there_are_in_all(deployment):
    from beeverforge.api.app import DELIVERED_SHOWN_DAYS, board_view

    _delivered(deployment, 25, old=6)

    read = board_view(ROOM)
    window = read["windows"]["done"]
    assert window["shown"] == 19 and window["total"] == 25 and window["days"] == DELIVERED_SHOWN_DAYS
    assert window["said"] == f"19 delivered in the last {DELIVERED_SHOWN_DAYS} days, 25 in all"
    assert sum(1 for c in read["cards"] if c["column"] == "Done") == 19


def test_show_all_pages_through_every_delivered_card(deployment):
    from beeverforge.api.app import DELIVERED_SHOWN_AT_MOST, board_view

    refs = _delivered(deployment, DELIVERED_SHOWN_AT_MOST + 5, old=10)

    first = board_view(ROOM, done="all")
    window = first["windows"]["done"]
    assert window["days"] is None and window["shown"] == DELIVERED_SHOWN_AT_MOST
    assert window["more"] is True and window["total"] == len(refs)
    rest = board_view(ROOM, done="all", done_offset=DELIVERED_SHOWN_AT_MOST)
    assert rest["windows"]["done"]["shown"] == 5 and rest["windows"]["done"]["more"] is False
    seen = {c["ref"] for c in first["cards"] + rest["cards"] if c["column"] == "Done"}
    assert seen == set(refs)


def _delivered_before_the_tracker_changed(n: int) -> None:
    """`n` cards the record holds as delivered that the current tracker has never held."""
    from beeverforge.lifecycle import record

    sink = record.keyed_sink()
    for i in range(n):
        record.write(sink, ROOM, _row(str(9000 + i), 1, "delivered", after="delivered"))


def test_show_all_counts_the_cards_the_tracker_cannot_list_and_says_why(deployment):
    from beeverforge.api.app import board_view

    _delivered(deployment, 7)
    _delivered_before_the_tracker_changed(31)

    window = board_view(ROOM, done="all")["windows"]["done"]
    assert window["shown"] == 7 and window["total"] == 38 and window["more"] is False
    assert window["unlisted"] == 31
    assert "31" in window["said"] and "before the project's tracker changed" in window["said"]


@pytest.mark.parametrize("offset", [0, 3, 7, 30, 5000])
def test_every_last_page_accounts_for_every_card_in_all(deployment, offset):
    """An offset past the end is a page after the last card listed, not a page of cards that were
    never there: 7 listed and 38 in all leave 31, whatever offset was asked for."""
    from beeverforge.api.app import board_view

    _delivered(deployment, 7)
    _delivered_before_the_tracker_changed(31)

    window = board_view(ROOM, done="all", done_offset=offset)["windows"]["done"]
    assert window["more"] is False and window["unlisted"] == 31 and window["total"] == 38
    assert window["offset"] == min(offset, 7) and window["shown"] == 7 - min(offset, 7)
    assert "; 31 more not listed" in window["said"]


def test_pages_of_cards_both_hold_say_nothing_of_unlisted_ones(deployment):
    from beeverforge.api.app import board_view

    _delivered(deployment, 75)
    pages = [board_view(ROOM, done="all", done_offset=o)["windows"]["done"] for o in (0, 30, 60)]
    assert [w["shown"] for w in pages] == [30, 30, 15]
    assert [w["more"] for w in pages] == [True, True, False]
    assert all(w["unlisted"] == 0 and "tracker changed" not in w["said"] for w in pages)


def test_a_card_the_tracker_holds_is_never_counted_as_unlisted(deployment):
    """WHICH CARDS, NOT HOW MANY: one card reopened and one withdrawn on the tracker's own screen
    are still delivered in the record, and one delivered card was never recorded. The tracker
    holds all three, so none is a card it cannot list."""
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.api.app import board_view

    refs = _delivered(deployment, 5)
    tracker = build_tracker(deployment)
    tracker.reopen_ticket(refs[0])
    tracker.close_ticket(refs[1], "withdrawn", delivered=False)
    window = board_view(ROOM, done="all")["windows"]["done"]
    assert window["shown"] == 3 and window["unlisted"] == 0 and window["total"] == 3
    assert "not listed" not in window["said"]

    unrecorded = tracker.create_ticket(title="Never recorded", body="x").lstrip("#")
    tracker.close_ticket(unrecorded, "delivered", delivered=True)
    _delivered_before_the_tracker_changed(4)
    window = board_view(ROOM, done="all")["windows"]["done"]
    assert window["shown"] == 4 and window["unlisted"] == 4 and window["total"] == 8


@pytest.mark.parametrize("cut", ["at the bound", "in part"])
def test_a_closed_read_that_was_cut_claims_nothing_of_unlisted_cards(deployment, monkeypatch, cut):
    """The tracker still holds closed cards nobody read, so what the page does not list may well
    be there: no count, and no word of a tracker that changed."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.api.app import board_view
    from beeverforge.contracts.in_part import ListInPart
    from beeverforge.floor import delivered

    _delivered(deployment, 5, old=5)
    tracker = build_tracker(deployment)
    for i in range(31):
        ref = tracker.create_ticket(title=f"Withdrawn {i}", body="x").lstrip("#")
        tracker.close_ticket(ref, "withdrawn", delivered=False)
    if cut == "at the bound":
        monkeypatch.setattr(delivered, "CLOSED_READ_AT_MOST", 31)
    else:
        real = LocalTracker.list_tickets
        monkeypatch.setattr(LocalTracker, "list_tickets", lambda self, **kw: (
            ListInPart(real(self, **kw)[:20], why="the first 20 cards were read and there are more")
            if kw.get("state") == "closed" else real(self, **kw)))

    window = board_view(ROOM, done="all")["windows"]["done"]
    assert window["shown"] == 0 and window["more"] is False and window["total"] == 5
    assert window["unlisted"] is None, window
    assert "not listed" not in window["said"] and "tracker changed" not in window["said"]


def _the_board_places(monkeypatch, refs) -> None:
    """The board keeps `refs` in Done though they are closed, as a hosted project does."""
    from beeverforge.adapters.board.local import LocalBoard

    real = LocalBoard.columns
    monkeypatch.setattr(LocalBoard, "columns",
                        lambda self: {**(real(self) or {}), **dict.fromkeys(refs, "Done")})


def test_a_delivered_card_on_the_board_that_the_closed_read_leaves_out_is_not_unlisted(
        deployment, monkeypatch):
    """A board can hold cards of a repository its tracker's list does not read: they are on the
    current board, so nothing is said of a tracker that changed."""
    from beeverforge.api.app import board_view
    from beeverforge.lifecycle import record

    _delivered(deployment, 3)
    record.write(record.keyed_sink(), ROOM, _row("acme/web#3", 1, "delivered", after="delivered"))
    _the_board_places(monkeypatch, ["acme/web#3"])

    window = board_view(ROOM, done="all")["windows"]["done"]
    assert window["shown"] == 3 and window["total"] == 4 and window["unlisted"] is None
    assert "tracker changed" not in window["said"]


def test_an_unreadable_tracker_gives_no_count_of_unlisted_cards(deployment, monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.api.app import board_view

    _delivered(deployment, 3)
    _delivered_before_the_tracker_changed(4)
    real = LocalTracker.list_tickets
    monkeypatch.setattr(LocalTracker, "list_tickets",
                        lambda self, **kw: None if kw.get("state") == "closed" else real(self, **kw))
    read = board_view(ROOM, done="all")
    assert read["cards"] == [] and read["windows"] == {}


def test_a_deployment_that_keeps_no_record_says_it_could_not_count(deployment, monkeypatch):
    from beeverforge.api.app import board_view

    _delivered(deployment, 3)
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    window = board_view(ROOM)["windows"]["done"]
    assert window["total"] is None and window["said"].endswith("the total could not be counted")


def _product_read(project, **asked):
    from beeverforge.product import board_view

    return board_view.product_board(project, jobs=[], language="en", **asked)


def test_the_product_reads_done_window_is_the_floors_over_cards_closed_off_the_board(deployment):
    """SEEN ON A DEPLOYMENT: the product read said "0 in all" over a Done column the floor read
    filled with more than fifty delivered cards. A delivered card is CLOSED and off the board's
    columns; the product read counted its own Done column, which never held one. Both reads take
    their Done from one function, so they say the same window over the same cards."""
    from beeverforge.api.app import DELIVERED_SHOWN_DAYS, board_view

    _delivered(deployment, 25, old=6)

    floor, product = board_view(ROOM), _product_read(deployment)

    assert product["windows"]["done"] == floor["windows"]["done"], (product["windows"], floor)
    window = product["windows"]["done"]
    assert window["total"] == 25 and window["shown"] == 19 and window["days"] == DELIVERED_SHOWN_DAYS
    assert {c["ref"] for c in product["columns"]["done"]} == {
        c["ref"] for c in floor["cards"] if c["column"] == "Done"}


def test_show_all_on_the_product_read_pages_the_floors_list(deployment):
    from beeverforge.api.app import DELIVERED_SHOWN_AT_MOST, board_view

    refs = _delivered(deployment, DELIVERED_SHOWN_AT_MOST + 5, old=10)

    first = _product_read(deployment, show_all=True)
    rest = _product_read(deployment, show_all=True, done_offset=DELIVERED_SHOWN_AT_MOST)

    assert first["windows"]["done"] == board_view(ROOM, done="all")["windows"]["done"]
    assert first["windows"]["done"]["more"] is True and rest["windows"]["done"]["more"] is False
    seen = {c["ref"] for c in first["columns"]["done"] + rest["columns"]["done"]}
    assert seen == set(refs)


def test_the_product_read_counts_the_delivered_cards_its_board_still_places_in_done(
        deployment, monkeypatch):
    """A hosted board keeps its closed cards in Done. The product read left them out of the window
    and then counted all twenty as cards the tracker could not list."""
    from beeverforge.api.app import board_view

    refs = _delivered(deployment, 20)
    _the_board_places(monkeypatch, refs)

    read = _product_read(deployment, show_all=True)
    window = read["windows"]["done"]
    assert window["shown"] == 20 and window["total"] == 20 and window["unlisted"] == 0, window
    assert "not listed" not in window["said"] and "tracker changed" not in window["said"]
    assert window == board_view(ROOM, done="all")["windows"]["done"]
    assert sorted(c["ref"] for c in read["columns"]["done"]) == sorted(refs), "each card once"
    assert read["counts"]["done"] == 20


def test_the_product_read_counts_each_placed_card_once_past_what_its_column_draws(
        deployment, monkeypatch):
    refs = _delivered(deployment, 35)
    _the_board_places(monkeypatch, refs)

    for offset in (0, 30):
        read = _product_read(deployment, show_all=True, done_offset=offset)
        drawn = [c["ref"] for c in read["columns"]["done"]]
        assert len(drawn) == len(set(drawn)) and read["counts"]["done"] == 35


def test_a_done_list_that_could_not_be_read_sends_no_window_never_a_zero(deployment,
                                                                        monkeypatch):
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.api.app import board_view

    _delivered(deployment, 3)
    listed = LocalTracker.list_tickets

    def no_closed(self, *a, state="all", **k):
        return None if state == "closed" else listed(self, *a, state=state, **k)

    monkeypatch.setattr(LocalTracker, "list_tickets", no_closed)
    product = _product_read(deployment)
    assert product["read"] and "done" not in product["windows"], product["windows"]
    assert "backlog" in product["windows"]
    assert "done" not in board_view(ROOM)["windows"]


def test_the_board_row_takes_show_all(deployment):
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    _delivered(deployment, 3)
    by = actions.Actor(id="po-admin-12", display="po", via="panel", admin=True,
                       scopes=frozenset({PRODUCT}))
    out = asyncio.run(actions.perform("product_board_columns", by=by, project=ROOM,
                                      show_all=True))
    assert out.ok, out.message
    window = out.data["windows"]["done"]
    assert {"shown", "total", "days"} <= set(window)


# ── the record is the truth ────────────────────────────────────────────────────────────────────

def _a_life() -> History:
    from beeverforge.runtime import endings

    skipped = {endings.ENDED: endings.stamp(endings.SKIPPED, "the spec was missing", "d1")}
    return History(rows=(
        _row(7, 1, "filed", after="backlog", ts="2026-11-01T09:00:00+00:00", by="po"),
        _row(7, 2, "promoted", after="todo", ts="2026-11-02T09:00:00+00:00", by="techlead"),
        _row(7, 3, "parked", after="waiting_on_a_person", ts="2026-11-02T10:00:00+00:00"),
        _row(7, 4, "skipped", after="backlog", ts="2026-11-02T11:00:00+00:00", by="ana",
             facts=skipped),
        _row(7, 5, "pr_opened", after="waiting_on_a_person", ts="2026-11-03T10:00:00+00:00",
             facts={"pr_url": "https://forge.example/acme/pull/9"}),
        _row(7, 6, "merged", after="merged", ts="2026-11-03T12:00:00+00:00",
             facts={"pr_url": "https://forge.example/acme/pull/9"}),
        _row(7, 7, "parked", after="merged", ts="2026-11-03T13:00:00+00:00",
             facts={"job_state": "on_hold", "note": "not deployed",
                    "deploy": {"status": "failure", "run": "41", "run_url": "https://ci/41",
                               "stage": "Deploy"}}),
        _row(7, 8, "delivered", after="delivered", ts="2026-11-04T08:00:00+00:00",
             by="the platform", facts={"note": "Delivered: run 44 contains the merge",
                                       "deploy": {"status": "success", "run": "44",
                                                  "run_url": "https://ci/44"}}),
    ))


def test_a_cards_story_says_every_fact_its_record_holds_with_dates_and_links():
    told = story.story(_a_life(), card="7")
    assert told.started.at.startswith("2026-11-02T10")
    assert [f.said for f in told.stopped] == ["the spec was missing"]
    assert told.pull_request.link == "https://forge.example/acme/pull/9"
    assert told.merged.at.startswith("2026-11-03T12")
    assert [(f.said, f.link) for f in told.deploys] == [
        ("failure Deploy not deployed", "https://ci/41"),
        ("success Delivered: run 44 contains the merge", "https://ci/44")]
    assert told.delivered.by == "the platform" and told.where == "delivered"


def test_what_the_record_does_not_hold_is_said_as_not_recorded():
    text = story.told({"7": _a_life(), "8": History(rows=(_row(8, 1, "promoted",
                                                                after="todo"),))}, project=ROOM)
    block = text[text.index("## #8"):]
    assert "- started: not recorded" in block and "- delivered: not recorded" in block
    assert "never \"I can't see it, please check\"" in text
    assert "- delivered: 2026-11-04 08:00 — by the platform" in text


def test_a_cards_story_is_rows_the_panel_draws_oldest_first_in_the_readers_words():
    """The panel owns neither the words nor the order: each row is a stable `kind`, the core's own
    `label` (the words `record.md` uses), and `by`, `said`, `link` as the fact says them — "" for
    none."""
    rows = story.rows(story.story(_a_life(), card="7"), language="en")
    assert [r["kind"] for r in rows] == ["filed", "queued", "started", "stopped", "pull_request",
                                         "merged", "deploy", "deploy", "delivered"], rows
    assert [r["label"] for r in rows][:5] == ["filed", "queued", "started", "stopped",
                                              "pull request"]
    assert [r["at"][:10] for r in rows] == sorted(r["at"][:10] for r in rows)
    assert rows[3]["said"] == "the spec was missing" and rows[3]["by"] == "ana"
    assert rows[4]["link"] == "https://forge.example/acme/pull/9"
    assert set(rows[0]) == {"at", "kind", "label", "by", "said", "link"}
    assert all(isinstance(r[k], str) for r in rows for k in ("by", "said", "link"))
    assert {r["kind"] for r in rows} <= set(story.KINDS)
    pt = story.rows(story.story(_a_life(), card="7"), language="pt-BR")
    assert [r["kind"] for r in pt] == [r["kind"] for r in rows]
    assert pt[-1]["label"] == "entregue" and pt[0]["label"] != rows[0]["label"]
    parked = story.story(History(rows=(_row(3, 1, "parked", after="waiting_on_a_person"),)),
                         card="3")
    assert story.where_said(parked, language="en") == "waiting on a person"
    assert story.where_said(parked, language="pt-BR") == "esperando uma pessoa"


def test_a_fact_with_no_time_keeps_the_place_its_record_row_holds():
    """A row written with no clock is still in the record where it happened — the record is
    written in the order things happen — so its fact keeps that place: sorted by time it would
    jump to the top, before the card was even filed."""
    life = History(rows=(
        _row(5, 1, "filed", after="backlog", ts="2026-11-01T09:00:00+00:00"),
        _row(5, 2, "picked_up", after="running", ts=""),
        _row(5, 3, "merged", after="merged", ts="2026-11-03T12:00:00+00:00"),
    ))
    rows = story.rows(story.story(life, card="5"), language="en")
    assert [(r["kind"], r["at"][:10]) for r in rows] == [
        ("filed", "2026-11-01"), ("started", ""), ("merged", "2026-11-03")], rows


def test_the_record_file_says_each_fact_in_the_rows_own_words():
    text = story.told({"7": _a_life()}, project=ROOM)
    for label in [r["label"] for r in story.rows(story.story(_a_life(), card="7"),
                                                   language="en")]:
        assert f"- {label}: " in text, label


def test_delivered_counts_the_cards_whose_latest_move_is_a_delivery():
    reopened = History(rows=(_row(9, 1, "delivered", after="delivered"),
                             _row(9, 2, "reopened", after="backlog")))
    found = story.delivered({"7": _a_life(), "9": reopened})
    assert [card for card, _when in found] == ["7"]


def test_a_card_is_asked_about_by_number_through_its_row(deployment):
    from beeverforge import actions
    from beeverforge.lifecycle import record
    from beeverforge.policy.authz import PRODUCT

    sink = record.keyed_sink()
    for row in _a_life().rows:
        record.write(sink, ROOM, row)
    by = actions.Actor(id="po-admin-12", display="po", via="panel", admin=True,
                       scopes=frozenset({PRODUCT}))
    out = asyncio.run(actions.perform("product_card_story", by=by, project=ROOM, number="7"))
    assert out.ok and out.data["story"]["delivered"]["by"] == "the platform", out.message
    # BESIDE THE STORY, ROWS THE PANEL DRAWS: the core's words and order, where it is, what is
    # missing
    assert [r["kind"] for r in out.data["rows"]][-1] == "delivered"
    assert out.data["where"] == "delivered" and out.data["missing"] == []
    unknown = asyncio.run(actions.perform("product_card_story", by=by, project=ROOM,
                                          number="99"))
    assert unknown.ok and unknown.data["story"]["delivered"] is None
    assert "not recorded" in unknown.message
    assert unknown.data["rows"] == [] and unknown.data["where"] == "not recorded"
    assert unknown.data["missing"] == ["filed", "started", "merged", "delivered"]


def test_the_board_reads_no_more_closed_cards_than_it_shows(deployment, monkeypatch):
    """The window is a bound on the READ too: a watched board is read every few seconds, and the
    whole history of closed cards is read only when a person asks for all of it."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.api.app import DELIVERED_SHOWN_AT_MOST, board_view

    asked: list = []
    real = LocalTracker.list_tickets

    def spy(self, *a, **k):
        if k.get("state") == "closed":
            asked.append(k.get("limit"))
        return real(self, *a, **k)

    monkeypatch.setattr(LocalTracker, "list_tickets", spy)
    board_view(ROOM)
    assert asked == [DELIVERED_SHOWN_AT_MOST]
