"""The queue's order is ONE answer on every surface — the confirmed sentence, the board read, the
Tech Lead's queue, the role's board and the reorder answer — also where a card is held, the board
is wide, the queue is long and a priority label outranks a placement (T6, review).

Driven on the local row, as `test_one_queue_order_is_said_the_same_everywhere.py` does: a real
board, a real tracker, the role's real pen and the pickup's own activity.

  * "Queued, in this order … The factory starts with the first" names a card the pickup STARTS
    first: a card held by an open card elsewhere is named after the ones that start;
  * the board read, the Tech Lead's queue and the role's board give the same number and the same
    `held_by` for a card whose prerequisite is outside the board read's usual window, and for a
    queue longer than the Tech Lead lists;
  * "already there" answers the number the board shows — none for a held card, and what it waits
    for;
  * a reorder that did not put the card where it was asked, in the order the cards START, says so
    instead of "Done. #3 is now after #2".
"""
# ruff: noqa: F811 — `local` is a fixture, imported by name

from __future__ import annotations

import pytest

from beeverforge.product import staging
from tests.test_one_queue_order_is_said_the_same_everywhere import (  # noqa: F401
    CONFIRMED,
    ROOM,
    _ask_reorder,
    _board,
    _clean,
    _picked,
    _queue_read,
    local,
)
from tests.test_the_queue_runs_in_the_order_a_person_approved import _local, _pen, _yes

pytestmark = pytest.mark.usefixtures("an_idle_engine_for_pickup")


def _held_by_an_open_card_elsewhere(local) -> str:
    """#1 waits for a card open in the Backlog, outside the column: the pickup holds it."""
    from beeverforge.product.board import forget_board

    six = local.tracker.create_ticket(title="Seis", body="x").lstrip("#")
    local.tracker.update_body("1", f"---\ndepends_on: ['#{six}']\n---\nx")
    forget_board(ROOM)
    assert "1" not in _picked()
    return six


# ── B2: the confirmed sentence ─────────────────────────────────────────────────────────────────

def test_the_confirmed_sentence_names_first_a_card_the_pickup_starts(monkeypatch, tmp_path):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.product.board import forget_board

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_MAX_CONCURRENT_JOBS", "9")
    monkeypatch.setattr("beeverforge.runtime.lanes.lane_of", lambda _project: 9)
    staging._PENDING.clear()
    project, _board_ = _local(monkeypatch, tmp_path, lang="en")
    # #1 waits for #2, which sits in the Backlog: the pickup starts #3 and holds #1
    build_tracker(project).update_body("1", "---\ndepends_on: ['#2']\n---\nx")
    forget_board(ROOM)
    said = _yes(project, _pen(project, tmp_path), ["1", "3"], lang="en")
    now = said.split("The queue now, in the order the cards start: ", 1)[1]
    assert now.startswith("#4, #3.") and "#1 is in the queue and does not start yet" in now, said
    assert _picked()[:2] == ["4", "3"]


# ── B3: "already there" answers what the board shows ───────────────────────────────────────────

def test_already_there_gives_the_number_the_board_shows_not_a_line_index(local):
    local.tracker.update_body("1", "---\ndepends_on: ['#2']\n---\nx")
    from beeverforge.product.board import forget_board

    forget_board(ROOM)
    shown = dict(_queue_read(local.project))
    assert shown["4"] == 4 and shown["1"] is None, shown   # the board says No. 4, and none for #1
    answer = _ask_reorder(local, "4", after="1")
    assert answer["outcome"] == "same" and answer["position"] == 4, answer


def test_already_there_for_a_held_card_says_it_has_no_number_and_what_it_waits_for(local):
    local.tracker.update_body("1", "---\ndepends_on: ['#2']\n---\nx")
    from beeverforge.product.board import forget_board

    forget_board(ROOM)
    # THE BOARD'S OWN COLUMN COUNTS TOO: #1 starts after #2 only because it waits for it, and the
    # board still had it above — where it would start first the day its wait ended. The first ask
    # writes it there; asked again, it is already there
    assert _ask_reorder(local, "1", after="2")["outcome"] == "moved"
    assert local.board.items_in_status("TO-DO").index("1") > \
        local.board.items_in_status("TO-DO").index("2")
    answer = _ask_reorder(local, "1", after="2")
    assert answer["outcome"] == "same" and answer["position"] is None, answer
    assert answer["waits_for"] == ["#2"], answer
    assert "waits for #2" in answer["said"] or "espera por #2" in answer["said"], answer["said"]


# ── B4: "after" and "before" are the order the cards start in ──────────────────────────────────

def test_a_placement_the_priority_outranks_is_not_said_to_have_moved_the_card_there(local):
    from beeverforge.registry import ProjectRegistry

    assert ProjectRegistry().set_pickup_priority(ROOM, ["urgent"])
    local.tracker.add_label("3", "urgent")
    local.project = ProjectRegistry().get(ROOM)
    from beeverforge.product.board import forget_board

    forget_board(ROOM)
    answer = _ask_reorder(local, "3", after="2")
    assert answer["ok"] and answer["position"] == 1, answer
    said = answer["said"]
    assert "now after #2" not in said and "agora está depois de #2" not in said, said
    assert "#3" in said and "#2" in said, said


def test_a_held_card_that_was_placed_is_said_to_wait_not_to_have_moved_there(local):
    six = _held_by_an_open_card_elsewhere(local)
    answer = _ask_reorder(local, "1", after="2")
    assert answer["outcome"] == "moved" and answer["position"] is None, answer
    assert answer["waits_for"] == [f"#{six}"], answer
    said = answer["said"]
    assert f"#{six}" in said, said
    assert "waits for" in said or "espera por" in said, said
    assert "does not start until then" in said or "não começa até lá" in said, said
    assert "now after #2" not in said and "agora está depois de #2" not in said, said


def test_a_reorder_that_did_land_where_it_was_asked_still_says_so(local):
    answer = _ask_reorder(local, "4", before="1")
    assert answer["outcome"] == "moved"
    assert "now before #1" in answer["said"] or "agora está antes de #1" in answer["said"]


# ── B1: one number on every surface, a wide board and a long queue ─────────────────────────────

def _every_surface(local) -> dict[str, dict[str, int | None]]:
    from types import SimpleNamespace

    from beeverforge.product.model import _queue_of
    from beeverforge.techlead import sight

    found = sight.queue(local.project)
    model = SimpleNamespace(gaps=[])
    return {
        "board": dict(_queue_read(local.project)),
        "techlead": {r: (found.place(r).position if found.place(r) else None)
                     for r in CONFIRMED},
        "role": {c["ref"]: c["position"] for c in _queue_of(local.project, model)},
    }


def test_a_prerequisite_outside_the_board_reads_usual_window_holds_the_card_everywhere(local):
    """#1 waits for an old card of the Backlog; 305 newer cards push it out of the 300 a read
    keeps by default. The pickup holds #1, and every surface says so."""
    from beeverforge.product.board import forget_board

    old = local.tracker.create_ticket(title="Old", body="x").lstrip("#")
    local.tracker.update_body("1", f"---\ndepends_on: ['#{old}']\n---\nx")
    for n in range(305):
        local.tracker.create_ticket(title=f"Filler {n}", body="x")
    forget_board(ROOM)
    assert "1" not in _picked()
    seen = _every_surface(local)
    assert seen["board"]["1"] is None, seen
    assert seen["techlead"] == {r: seen["board"][r] for r in CONFIRMED}, seen
    assert seen["role"] == seen["board"], seen


def test_a_card_waiting_for_one_past_the_lists_cap_is_held_on_every_surface(local, monkeypatch):
    from beeverforge.product.board import forget_board
    from beeverforge.techlead import sight

    monkeypatch.setattr(sight, "QUEUE_CAP", 3)
    local.tracker.update_body("3", "---\ndepends_on: ['#4']\n---\nx")   # #4 is 5th in the column
    forget_board(ROOM)
    assert "3" not in _picked()
    board = dict(_queue_read(local.project))
    assert board["3"] is None, board
    found = sight.queue(local.project)
    assert found.place("3").position is None, found.places


# ── B5: a card of another repository of the product ────────────────────────────────────────────

def test_a_card_of_another_repository_has_its_place_on_every_surface(monkeypatch):
    """The column answers `acme/web#9`, the card itself `#9`: every reader asks by the card's own
    id and gets the place the pickup gives it — and a place is never printed as `None`."""
    from types import SimpleNamespace

    from beeverforge.contracts.ticket import Ticket
    from beeverforge.product import model
    from beeverforge.product import queue as board_queue
    from beeverforge.techlead import sight

    # as a tracker answers them: the queue lists each under the reference the column holds it by
    cards = {"acme/web#9": Ticket(id="#9", title="Nine", objective="x", state="open",
                                  repo="acme/web"),
             "4": Ticket(id="#4", title="Four", objective="x", depends_on=["#7"], state="open",
                         repo="acme/api")}
    monkeypatch.setattr("beeverforge.product.board.read_board", lambda project, **k: (
        [SimpleNamespace(number="7", state="open", column="Backlog", title="Seven", body="")],
        ""))
    monkeypatch.setattr("beeverforge.product.board.stages_for", lambda *a, **k: {})
    monkeypatch.setattr(board_queue, "readiness", lambda tickets, stages: SimpleNamespace(
        todo=["4", "acme/web#9"]))
    monkeypatch.setattr(sight, "_pickup_column", lambda project, token: (
        [("4", []), ("acme/web#9", [])], ""))
    monkeypatch.setattr("beeverforge.credentials.tracker_token_for", lambda project: "")
    monkeypatch.setattr("beeverforge.credentials.deployment_tracker_token", lambda project: "")
    tracker = SimpleNamespace(get_ticket=lambda ref: cards[ref])
    project = SimpleNamespace(name="acme", pickup_priority=[])

    found = sight.queue(project, tracker=tracker)
    assert found.place("9").position == 1 and found.place("4").position is None, found.places
    text = sight.render_queue(found.cards, {}, places=found.places)
    assert "No. None" not in text and "No. 1" in text, text
    lines = model._queue_lines({"queue": [
        {"ref": "9", "title": "Nine", "position": None, "held_by": []}]})
    assert not any("No. None" in line for line in lines), lines


def test_a_card_the_places_hold_no_place_for_is_not_given_the_number_of_its_line():
    from types import SimpleNamespace

    from beeverforge.techlead import sight

    card = SimpleNamespace(id="#9", title="Nine", depends_on=[])
    text = sight.render_queue([card], {}, places={"4": SimpleNamespace(position=1, held_by=())})
    assert "- #9 Nine: its place in the queue is not known" in text, text
