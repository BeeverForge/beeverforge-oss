"""What the overlap hold did, from the card's record (#1304, part b).

Each wait for a lane is a lifecycle record with its cause (`overlap` or `lane_full`), the card it
waited behind and, for an overlap, the paths that held it, written once when the wait begins and
once when it ends — never once a scan. The prediction and the paths the run changed are on the
card's record too. From those records one function (`observability/lane_measure.py::measure`)
answers per project, for the panel and the command line, what share of cards had a usable
prediction, how often a card changed a path nobody predicted and what share of the time cards
waited for a lane was a lane free for an overlap; too few cards says so instead of a percentage,
and no wait says so and gives no share. A one-lane project reads and computes no prediction.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from beeverforge.contracts import JobState
from beeverforge.contracts.run import HandedBack, RunResult
from beeverforge.lifecycle import record
from beeverforge.observability import lane_measure
from tests.test_a_card_is_held_for_the_paths_it_will_change import (
    LANE,
    _a_project,
    _body,
    _Engine,
    _scan,
)

DAY = "2026-12-20"
ENV = lane_measure.ENV_MIN_CARDS


def _rows(shop, title: str) -> list:
    return list(record.read(record.keyed_sink(), "shop", shop.refs[title]).rows)


# ── each wait for an overlap is a lifecycle record, once on each end ────────────────────────────

def test_a_wait_for_a_path_is_one_record_when_it_begins_and_one_when_it_ends(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, running={
        "Running": _body("Change api/orders.py and api/extra.py")},
        in_todo={"Waiting": _body("Change api/orders.py and api/extra.py")})

    assert _scan() == []
    assert _scan() == []                     # a second scan of the same wait writes nothing new

    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind"]
    facts = rows[0].facts
    assert facts["behind"] == shop.refs["Running"]
    assert facts["paths"] == ["api/orders.py", "api/extra.py"]
    assert facts["path"] == "api/orders.py"
    assert facts["cause"] == "overlap" and facts["area"] == "api/orders.py"
    assert facts["lane_idle"] is True
    assert facts["predicted_kind"] == "paths"
    assert facts["predicted_paths"] == ["api/orders.py", "api/extra.py"]
    assert rows[0].by == "the factory" and "api/orders.py" in rows[0].why

    # the running card's job ends: the wait is over, written once
    monkeypatch.setattr("beeverforge.runtime.temporal.activities.engine_client",
                        lambda: _Engine([]))
    assert _scan() == [shop.refs["Waiting"]]
    assert _scan() == [shop.refs["Waiting"]]

    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind", "hold_lifted"]
    assert rows[1].facts["behind"] == shop.refs["Running"]
    assert rows[1].facts["paths"] == ["api/orders.py", "api/extra.py"]
    assert rows[1].facts["cause"] == "overlap"
    assert rows[1].facts["predicted_paths"] == ["api/orders.py", "api/extra.py"]


def test_an_unknown_hold_is_recorded_too_with_the_card_it_waited_behind(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, running={"Running": _body("Make it faster")},
                      in_todo={"Waiting": _body("Change web/page.tsx")})

    assert _scan() == []
    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind"]
    assert rows[0].facts["behind"] == shop.refs["Running"]
    assert rows[0].facts["cause"] == "overlap" and rows[0].facts["area"] == "unknown"


def test_a_wait_for_a_path_whose_card_leaves_the_queue_is_lifted(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, running={
        "Running": _body("Change api/orders.py")},
        in_todo={"Waiting": _body("Change api/orders.py")},
        pickup_requires_any=["ready"])
    shop.tracker.add_label(shop.refs["Waiting"], "ready")
    assert _scan() == []
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]

    shop.tracker.remove_label(shop.refs["Waiting"], "ready")
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]


def test_a_wait_whose_only_queued_card_is_dragged_out_is_lifted(monkeypatch, tmp_path):
    from beeverforge.adapters.board import build_board
    from beeverforge.runtime import lanes

    shop = _a_project(monkeypatch, tmp_path, running={
        "Running": _body("Change api/orders.py")},
        in_todo={"Waiting": _body("Change api/orders.py")})
    assert _scan() == []
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]

    board = build_board(shop.project)
    assert board.set_column(issue=shop.refs["Waiting"], issue_url="", name="Backlog") is True
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]
    assert lanes.recorded("shop") == {}


def test_a_wait_whose_card_leaves_the_queue_is_lifted_without_an_empty_queue(
        monkeypatch, tmp_path):
    from beeverforge.adapters.board import build_board

    shop = _a_project(monkeypatch, tmp_path, running={
        "Running": _body("Change api/orders.py")},
        in_todo={"Waiting": _body("Change api/orders.py"),
                 "Elsewhere": _body("Change docs/guide.md")})
    assert _scan() == [shop.refs["Elsewhere"]]
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]

    board = build_board(shop.project)
    assert board.set_column(issue=shop.refs["Waiting"], issue_url="", name="Backlog") is True
    assert _scan() == [shop.refs["Elsewhere"]]

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]


def test_a_wait_for_a_full_lane_is_one_record_when_it_begins_and_one_when_it_ends(
        monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, lane="2", running={
        "One": _body("Change api/orders.py"), "Two": _body("Change docs/guide.md")},
        in_todo={"Waiting": _body("Change web/page.tsx")})

    assert _scan() == []
    assert _scan() == []                     # a second scan of the same wait writes nothing new
    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind"]
    facts = rows[0].facts
    assert facts["cause"] == "lane_full" and facts["lane_idle"] is False
    assert facts["behind"] == shop.refs["One"] and facts["paths"] == []

    # both running jobs end: the card starts, and the wait is over, written once
    monkeypatch.setattr("beeverforge.runtime.temporal.activities.engine_client",
                        lambda: _Engine([]))
    assert _scan() == [shop.refs["Waiting"]]
    assert _scan() == [shop.refs["Waiting"]]
    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind", "hold_lifted"]
    assert rows[1].facts["cause"] == "lane_full" and rows[1].facts["behind"] == shop.refs["One"]


def test_a_wait_for_a_full_lane_whose_card_leaves_the_queue_is_lifted(monkeypatch, tmp_path):
    from beeverforge.adapters.board import build_board

    shop = _a_project(monkeypatch, tmp_path, lane="2", running={
        "One": _body("Change api/orders.py"), "Two": _body("Change docs/guide.md")},
        in_todo={"Waiting": _body("Change web/page.tsx")})
    assert _scan() == []
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]

    board = build_board(shop.project)
    assert board.set_column(issue=shop.refs["Waiting"], issue_url="", name="Backlog") is True
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]
    assert _rows(shop, "Waiting")[1].facts["cause"] == "lane_full"


def test_an_overlap_wait_with_every_lane_busy_is_recorded_without_a_free_lane(monkeypatch,
                                                                              tmp_path):
    shop = _a_project(monkeypatch, tmp_path, running={
        "One": _body("Change api/orders.py"), "Two": _body("Change docs/guide.md")},
        in_todo={"Waiting": _body("Change api/orders.py")})

    assert _scan() == []
    rows = _rows(shop, "Waiting")
    assert [r.event for r in rows] == ["held_behind"]
    assert rows[0].facts["cause"] == "overlap" and rows[0].facts["lane_idle"] is False


def test_a_serial_hold_whose_path_is_not_known_records_no_path(monkeypatch, tmp_path):
    from beeverforge.lifecycle import serial_hold
    from beeverforge.runtime import overlap

    shop = _a_project(monkeypatch, tmp_path, in_todo={"Waiting": _body("Change api/orders.py")})
    ref = shop.refs["Waiting"]
    for area, detail in ((overlap.SERIAL_UNREAD, "the forge timed out"),
                         (overlap.SERIAL_REFUSED, "'/etc/**'")):
        hold = overlap.Hold(behind="1", area=area, unread="1", cause="forge", detail=detail)
        assert serial_hold.record_held(shop.project, ref, hold, said="waiting",
                                       tracker=shop.tracker)
        facts = _rows(shop, "Waiting")[-1].facts
        assert facts["path"] == "" and facts["paths"] == []
        assert facts["detail"] == detail
        assert serial_hold.record_lifted(shop.project, ref, tracker=shop.tracker,
                                         cause=serial_hold.OVERLAP)
        lifted = _rows(shop, "Waiting")[-1]
        assert lifted.event == "hold_lifted"
        assert lifted.facts["path"] == "" and lifted.facts["paths"] == []


@pytest.mark.parametrize("legacy", ["serial", "serial_unread", "serial_refused"])
def test_a_serial_wait_left_open_by_the_previous_release_is_lifted(monkeypatch, tmp_path, legacy):
    from beeverforge.runtime import lanes, overlap

    shop = _a_project(monkeypatch, tmp_path, lane="2",
                      in_todo={"Waiting": _body("Change api/orders.py")})
    ref = shop.refs["Waiting"]
    assert record.write(record.keyed_sink(), "shop", record.Row(
        card=ref, seq=1, event_id="old-wait", event="held_behind", by="test",
        facts={"behind": "1", "cause": legacy, "path": "", "reason": "", "unread": "",
               "detail": legacy}, ts="2026-12-20T10:00:00+00:00"))
    lanes.record("shop", {ref: ["1"]},
                 {ref: overlap.Hold(behind="1", area=overlap.SERIAL, detail="migrations/**")})

    assert _scan() == [ref]

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]


def test_with_one_lane_no_wait_is_recorded_and_no_card_record_is_read(monkeypatch, tmp_path):
    from beeverforge.lifecycle import serial_hold

    shop = _a_project(monkeypatch, tmp_path, lane="1",
                      in_todo={"First": _body("Change api/orders.py"),
                               "Second": _body("Change web/page.tsx")})
    reads: list[str] = []
    real = serial_hold._latest
    monkeypatch.setattr(serial_hold, "_latest",
                        lambda project, card, tracker: reads.append(str(card))
                        or real(project, card, tracker))
    writes: list[str] = []
    real_write = serial_hold._write
    monkeypatch.setattr(serial_hold, "_write",
                        lambda *a, **kw: writes.append("write") or real_write(*a, **kw))

    assert _scan() == [shop.refs["First"]]
    assert _scan() == [shop.refs["First"]]

    assert reads == [] and writes == []
    assert _rows(shop, "Second") == []


def test_a_wait_left_open_when_recording_turns_off_is_lifted(monkeypatch, tmp_path):
    from beeverforge.runtime import lanes

    shop = _a_project(monkeypatch, tmp_path, lane="2", running={
        "Running": _body("Change api/orders.py")},
        in_todo={"Waiting": _body("Change api/orders.py")})
    assert _scan() == []
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]
    assert lanes.recorded_waits("shop") == {shop.refs["Waiting"]: "overlap"}

    monkeypatch.setenv(LANE, "1")
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]
    assert lanes.recorded_waits("shop") == {}


def test_a_wait_only_the_panel_button_recorded_is_lifted_when_its_card_leaves(
        monkeypatch, tmp_path):
    from beeverforge.adapters.board import build_board
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import lanes
    from tests.test_a_card_waits_while_a_running_card_touches_the_same_areas import (
        _a_board,
        _press,
        _the_button,
    )

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    refs = _a_board(monkeypatch, tmp_path, running={"X": "a"}, in_todo={"Y": "a", "Z": "b"})
    _the_button(monkeypatch, [f"beeverforge-shop-{refs['X']}"])
    out = _press()
    assert out.ok, out.message
    assert refs["Y"] in out.data["skipped"]
    rows = list(record.read(record.keyed_sink(), "shop", refs["Y"]).rows)
    assert [r.event for r in rows] == ["held_behind"]

    board = build_board(ProjectRegistry().get("shop"))
    assert board.set_column(issue=refs["Y"], issue_url="", name="Backlog") is True
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    lanes.record("shop", {})                 # a previous pass left nothing on the board
    assert _scan() == []                     # Z has the place the button gave it

    rows = list(record.read(record.keyed_sink(), "shop", refs["Y"]).rows)
    assert [r.event for r in rows] == ["held_behind", "hold_lifted"]
    assert lanes.recorded_waits("shop") == {}


def test_the_panel_scan_lifts_the_full_lane_wait_of_the_card_it_starts_and_no_other(
        monkeypatch, tmp_path):
    from beeverforge.runtime import lanes
    from tests.test_a_card_waits_while_a_running_card_touches_the_same_areas import (
        _a_board,
        _press,
        _the_button,
    )

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    refs = _a_board(monkeypatch, tmp_path, lane="3",
                    running={"X": "a", "W": "b", "V": "c"},
                    in_todo={"Y": "d", "Z": "e"})
    assert _scan() == []                     # the lane of three is full: Y and Z wait for it
    assert lanes.recorded_waits("shop") == {refs["Y"]: "lane_full",
                                            refs["Z"]: "lane_full"}
    _the_button(monkeypatch, [f"beeverforge-shop-{refs['X']}",
                              f"beeverforge-shop-{refs['W']}"])
    out = _press()

    assert out.ok, out.message
    assert out.data["started"] == [refs["Y"]]
    assert refs["Z"] in out.data["skipped"]
    rows = list(record.read(record.keyed_sink(), "shop", refs["Y"]).rows)
    assert [r.event for r in rows] == ["held_behind", "hold_lifted"]
    assert rows[1].facts["cause"] == "lane_full"
    rows = list(record.read(record.keyed_sink(), "shop", refs["Z"]).rows)
    assert [r.event for r in rows] == ["held_behind"]
    assert lanes.recorded_waits("shop") == {refs["Z"]: "lane_full"}


def test_the_panel_scan_keeps_open_the_wait_of_a_card_that_loses_the_last_free_place(
        monkeypatch, tmp_path):
    from beeverforge.runtime import lanes
    from tests.test_a_card_waits_while_a_running_card_touches_the_same_areas import (
        _a_board,
        _press,
        _the_button,
    )

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    refs = _a_board(monkeypatch, tmp_path, lane="2",
                    running={"X": "a", "Z": "b"},
                    in_todo={"V": "c", "Y": "a"})
    assert _scan() == []
    assert lanes.recorded_waits("shop") == {refs["V"]: "lane_full",
                                            refs["Y"]: "overlap"}
    _the_button(monkeypatch, [f"beeverforge-shop-{refs['Z']}"])
    out = _press()

    assert out.ok, out.message
    assert out.data["started"] == [refs["V"]]
    assert refs["Y"] in out.data["skipped"]
    rows = list(record.read(record.keyed_sink(), "shop", refs["Y"]).rows)
    assert [r.event for r in rows] == ["held_behind"]
    assert rows[0].facts["cause"] == "overlap"
    assert lanes.recorded_waits("shop") == {refs["Y"]: "overlap"}

    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setattr(
        "beeverforge.runtime.temporal.activities.engine_client",
        lambda: _Engine([f"beeverforge-shop-{refs['Z']}", f"beeverforge-shop-{refs['V']}"]))
    assert _scan() == []
    rows = list(record.read(record.keyed_sink(), "shop", refs["Y"]).rows)
    assert [r.event for r in rows] == ["held_behind", "held_behind"]
    assert [r.facts["cause"] for r in rows] == ["overlap", "lane_full"]
    assert lanes.recorded_waits("shop") == {refs["Y"]: "lane_full"}


def test_a_scan_waits_for_the_recorded_waits_lock_before_writing(monkeypatch, tmp_path):
    import threading

    from beeverforge.runtime import lanes, overlap
    from beeverforge.runtime.temporal import activities as act

    shop = _a_project(monkeypatch, tmp_path, lane="2",
                      in_todo={"Waiting": _body("Change api/orders.py")})
    ref = shop.refs["Waiting"]
    hold = overlap.Hold(behind="1", area="api/orders.py", path=True)
    monkeypatch.setattr(act, "_WAITS_LOCK_SECONDS", 0.05)
    errors: list[BaseException] = []

    def _record_wait():
        try:
            act._record_the_serial_waits(shop.project, shop.tracker, [ref], {ref: hold}, None, {})
        except BaseException as exc:  # noqa: BLE001 — reported by the test, not swallowed
            errors.append(exc)

    with lanes.waits_lock("shop").held(timeout=1.0):
        worker = threading.Thread(target=_record_wait)
        worker.start()
        worker.join(timeout=5)
        assert not worker.is_alive()
        assert errors == []
        assert _rows(shop, "Waiting") == []
        assert lanes.recorded_waits("shop") == {}
    act._record_the_serial_waits(shop.project, shop.tracker, [ref], {ref: hold}, None, {})
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]
    assert lanes.recorded_waits("shop") == {ref: "overlap"}


def test_a_wait_the_box_gate_interrupts_is_lifted(monkeypatch, tmp_path):
    from beeverforge.runtime import lanes

    shop = _a_project(monkeypatch, tmp_path, running={
        "Running": _body("Change api/orders.py")},
        in_todo={"Waiting": _body("Change api/orders.py")})
    assert _scan() == []
    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind"]

    monkeypatch.setattr("beeverforge.box_prove.gate_reason",
                        lambda *a, **kw: "the box was never proven")
    monkeypatch.setattr("beeverforge.box_prove.foreign_proofs_recorded",
                        lambda *a, **kw: False)
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Waiting")] == ["held_behind", "hold_lifted"]
    assert lanes.recorded("shop") == {}


# ── prediction and what the run changed are on the card's record ────────────────────────────────

def test_the_outcome_records_the_prediction_and_the_paths_the_run_changed(monkeypatch, tmp_path):
    from beeverforge.lifecycle import handed_back, started

    shop = _a_project(monkeypatch, tmp_path, in_todo={"Card": _body("Change api/orders.py")})
    ref = shop.refs["Card"]
    assert started.record_start(shop.project, ref, tracker=shop.tracker)
    result = RunResult(ticket_id=f"#{ref}", state=JobState.ON_HOLD,
                       handed_back=[HandedBack(state=JobState.ON_HOLD, reason="waiting")],
                       changed_paths=["api/orders.py", "web/page.tsx"], changed_count=2)

    moved = handed_back.apply(shop.project, ref, result, event_id="run-1", tracker=shop.tracker)

    assert moved and not moved[0].refused
    rows = _rows(shop, "Card")
    assert rows[0].event == "picked_up"
    assert rows[0].facts["predicted_kind"] == "paths"
    assert rows[0].facts["predicted_paths"] == ["api/orders.py"]
    facts = rows[-1].facts
    assert facts["predicted_kind"] == "paths"
    assert facts["predicted_paths"] == ["api/orders.py"]
    assert facts["changed_paths"] == ["api/orders.py", "web/page.tsx"]
    assert facts["changed_count"] == 2


def test_a_declared_areas_map_covers_the_paths_it_names(monkeypatch, tmp_path):
    from beeverforge.lifecycle import handed_back, started

    shop = _a_project(monkeypatch, tmp_path,
                      manifest="areas:\n  frontend: ['web/**']\n",
                      in_todo={"Card": _body("Change web/page.tsx")})
    ref = shop.refs["Card"]
    assert started.record_start(shop.project, ref, tracker=shop.tracker)
    result = RunResult(ticket_id=f"#{ref}", state=JobState.ON_HOLD,
                       handed_back=[HandedBack(state=JobState.ON_HOLD, reason="waiting")],
                       changed_paths=["web/page.tsx"], changed_count=1)

    moved = handed_back.apply(shop.project, ref, result, event_id="run-1", tracker=shop.tracker)

    assert moved and not moved[0].refused
    got = lane_measure.measure(_store(tmp_path).scan(), "shop", language="en",
                               settings=lane_measure.Settings(min_cards=1))
    assert (got["cards"], got["usable"], got["changed_known"], got["missed"]) == (1, 1, 1, 0)


def test_the_recorded_prediction_is_the_one_the_hold_compares(monkeypatch, tmp_path):
    """The prediction on the record is the hold's own: a derived path is removed and a directory's
    hot path is added, so the measurement reads what the hold actually compared (#1304 parts b
    and c)."""
    from beeverforge.lifecycle import lane_prediction
    from beeverforge.runtime import hot_paths

    shop = _a_project(monkeypatch, tmp_path,
                      manifest="derived_files:\n  'api/schema.py': 'make schema'\n",
                      in_todo={"Card": _body("Change api/orders.py and api/schema.py")})
    hot_paths.write(shop.project, {
        "status": hot_paths.KEPT, "paths": ["api/shared.py"], "changes": 10, "needed": 1,
        "settings": {}, "why": ""})

    pred = lane_prediction.prediction_for(shop.project, shop.refs["Card"], tracker=shop.tracker)

    assert pred.kind == "paths"
    assert "api/schema.py" not in pred.values
    assert set(pred.values) == {"api/orders.py", "api/shared.py"}


def test_a_sizer_digest_that_cannot_be_read_is_an_unknown_prediction_with_its_cause(
        monkeypatch, tmp_path, caplog):
    from beeverforge.lifecycle import lane_prediction
    from tests.test_a_card_is_held_for_the_paths_it_will_change import _record

    shop = _a_project(monkeypatch, tmp_path, in_todo={"Card": _body("Change api/orders.py")})
    _record(shop, "Card", touches=["api/orders.py"])

    def unread(_ticket):
        raise RuntimeError("the digest could not be read")

    monkeypatch.setattr("beeverforge.runtime.endings.digest", unread)
    with caplog.at_level("INFO"):
        pred = lane_prediction.prediction_for(shop.project, shop.refs["Card"],
                                              tracker=shop.tracker)
    assert pred.kind == "unknown" and pred.cause == "card"
    assert "could not be read" in pred.detail
    assert "BEEVERFORGE_LANE_PREDICTION_UNREAD" in caplog.text


def test_a_lane_that_cannot_be_read_is_said_and_not_taken_for_one_lane(
        monkeypatch, tmp_path, caplog):
    from beeverforge.lifecycle import lane_prediction
    from beeverforge.runtime import lanes

    shop = _a_project(monkeypatch, tmp_path, in_todo={"Card": _body("Change a.py")})

    def unread(_project):
        raise RuntimeError("the lane could not be read")

    monkeypatch.setattr(lanes, "lane_of", unread)
    with caplog.at_level("INFO"):
        assert lane_prediction.recording_on(shop.project) is False
    assert "BEEVERFORGE_LANE_PREDICTION_UNREAD" in caplog.text
    assert "the lane could not be read" in caplog.text


def test_with_one_lane_no_prediction_is_read_or_computed(monkeypatch, tmp_path):
    from beeverforge import areas
    from beeverforge.lifecycle import started

    shop = _a_project(monkeypatch, tmp_path, lane="1", in_todo={"Card": _body("Change a.py")})
    read: list[str] = []

    def seen(what):
        def call(*_a, **_kw):
            read.append(what)
            raise RuntimeError("read for a one-lane project")
        return call

    monkeypatch.setattr(areas, "prediction_of", seen("prediction"))
    monkeypatch.setattr("beeverforge.loader.load_manifest", seen("manifest"))
    monkeypatch.setattr("beeverforge.runtime.ready.verdicts_of", seen("verdicts"))

    assert started.record_start(shop.project, shop.refs["Card"], tracker=shop.tracker)
    result = RunResult(ticket_id=f"#{shop.refs['Card']}", state=JobState.ON_HOLD,
                       handed_back=[HandedBack(state=JobState.ON_HOLD)], changed_paths=["a.py"],
                       changed_count=1)
    moved = __import__("beeverforge.lifecycle.handed_back", fromlist=["apply"]).apply(
        shop.project, shop.refs["Card"], result, event_id="one-lane", tracker=shop.tracker)
    assert moved and not moved[0].refused
    assert read == [], f"a one-lane project read or computed {read}"
    facts = _rows(shop, "Card")[-1].facts
    assert "predicted" not in facts and "changed_paths" not in facts


# ── the measurement from records, pure ──────────────────────────────────────────────────────────

def _life(sink, card: str, rows: list[tuple[str, str, dict]], project: str = "acme") -> None:
    for seq, (event, ts, facts) in enumerate(rows, 1):
        assert record.write(sink, project, record.Row(
            card=card, seq=seq, event_id=f"{card}-{seq}", event=event, by="test",
            facts=facts, ts=ts))


def _records(sink) -> list[dict]:
    return sink.scan()


def _store(tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    return SqliteMetricsSink(tmp_path / "metrics.db")


def _prediction_row(paths=None, kind="paths", ts=f"{DAY}T09:00:00+00:00", card="A"):
    values = list(paths or [])
    return ("picked_up", ts, {
        "note": "", "predicted": {"kind": kind, "values": values},
        "predicted_kind": kind, "predicted_paths": values})


def _run_row(paths, count, ts, card="A"):
    return ("pr_opened", ts, {"note": "", "changed_paths": list(paths), "changed_count": count})


def test_the_three_figures_come_from_the_records(tmp_path):
    sink = _store(tmp_path)
    # five cards: 4 usable predictions, 3 known whole changes and 1 missed, 2 h of waits in 4 h
    _life(sink, "A", [
        _prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card="A"),
        _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card="A"),
        ("held_behind", f"{DAY}T10:00:00+00:00", {"behind": "Z", "paths": ["a.py"],
                                                   "path": "a.py", "cause": "overlap"}),
        ("hold_lifted", f"{DAY}T11:00:00+00:00", {"behind": "Z", "paths": ["a.py"],
                                                   "path": "a.py", "cause": "overlap"})])
    _life(sink, "B", [
        _prediction_row(["b.py"], ts=f"{DAY}T09:00:00+00:00", card="B"),
        _run_row(["b.py", "c.py"], 2, f"{DAY}T09:10:00+00:00", card="B"),
        ("held_behind", f"{DAY}T10:30:00+00:00", {"behind": "Z", "cause": "lane_full",
                                                   "lane_idle": False}),
        ("hold_lifted", f"{DAY}T12:00:00+00:00", {"behind": "Z", "cause": "lane_full",
                                                   "lane_idle": False})])
    _life(sink, "C", [
        _prediction_row([], kind="unknown", ts=f"{DAY}T09:00:00+00:00", card="C"),
        _run_row(["d.py"], 1, f"{DAY}T09:10:00+00:00", card="C")])
    _life(sink, "D", [
        _prediction_row(["d.py"], ts=f"{DAY}T09:00:00+00:00", card="D"),
        _run_row([], None, f"{DAY}T09:10:00+00:00", card="D")])
    _life(sink, "E", [
        _prediction_row(["e.py"], ts=f"{DAY}T09:00:00+00:00", card="E"),
        _run_row([], 0, f"{DAY}T13:00:00+00:00", card="E")])

    got = lane_measure.measure(_records(sink), "acme", language="en",
                               settings=lane_measure.Settings(min_cards=5))

    assert (got["readable"], got["enough"], got["cards"]) == (True, True, 5)
    assert (got["usable"], got["usable_pct"]) == (4, 80)
    assert (got["changed_known"], got["missed"], got["missed_pct"]) == (3, 1, 33)
    assert got["idle_pct"] == 50 and got["idle_seconds"] == 3600
    assert got["wait_seconds"] == 7200
    assert "4 of 5" in got["said"]["headline"] and "80%" in got["said"]["headline"]
    assert "1 of 3" in got["said"]["changed"] and "33%" in got["said"]["changed"]
    assert "50%" in got["said"]["idle"]


def test_a_path_under_a_predicted_directory_or_area_is_not_missed(tmp_path):
    sink = _store(tmp_path)
    _life(sink, "A", [("picked_up", f"{DAY}T09:00:00+00:00",
                       {"predicted": {"kind": "paths", "values": ["tests/"]},
                        "predicted_kind": "paths", "predicted_paths": ["tests/"]}),
                      _run_row(["tests/test_a.py"], 1, f"{DAY}T10:00:00+00:00", card="A")])
    _life(sink, "B", [("picked_up", f"{DAY}T09:00:00+00:00",
                       {"predicted": {"kind": "areas", "values": ["api"]},
                        "predicted_kind": "areas", "predicted_paths": ["api"]}),
                      _run_row(["api/orders.py"], 1, f"{DAY}T10:00:00+00:00", card="B")])

    got = lane_measure.measure(_records(sink), "acme", language="en",
                               settings=lane_measure.Settings(min_cards=2))

    assert (got["usable"], got["changed_known"], got["missed"]) == (2, 2, 0)


def test_the_share_is_overlap_wait_with_a_free_lane_over_every_wait(tmp_path):
    sink = _store(tmp_path)
    _life(sink, "A", [
        _prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card="A"),
        ("held_behind", f"{DAY}T10:00:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": True}),
        ("hold_lifted", f"{DAY}T10:30:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": True})])
    _life(sink, "B", [
        _prediction_row(["b.py"], ts=f"{DAY}T09:00:00+00:00", card="B"),
        ("held_behind", f"{DAY}T11:00:00+00:00",
         {"behind": "Z", "cause": "lane_full", "lane_idle": False}),
        ("hold_lifted", f"{DAY}T12:00:00+00:00",
         {"behind": "Z", "cause": "lane_full", "lane_idle": False})])

    got = lane_measure.measure(_records(sink), "acme", language="en",
                               settings=lane_measure.Settings(min_cards=2))

    assert (got["idle_seconds"], got["wait_seconds"], got["idle_pct"]) == (1800, 5400, 33)
    assert "33%" in got["said"]["idle"] and "1800 s" in got["said"]["idle"]


def test_a_wait_without_a_free_lane_is_in_the_denominator_but_not_the_share(tmp_path):
    sink = _store(tmp_path)
    _life(sink, "A", [
        _prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card="A"),
        _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card="A"),
        ("held_behind", f"{DAY}T10:00:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": False}),
        ("hold_lifted", f"{DAY}T11:00:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": False})])

    got = lane_measure.measure(_records(sink), "acme", language="en",
                               settings=lane_measure.Settings(min_cards=1))

    assert (got["idle_seconds"], got["wait_seconds"], got["idle_pct"]) == (0, 3600, 0)


def test_no_wait_gives_no_share_and_says_no_card_waited(tmp_path):
    sink = _store(tmp_path)
    for index in range(8):
        card = f"C{index}"
        _life(sink, card, [
            _prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card=card),
            _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card=card)])

    got = lane_measure.measure(_records(sink), "acme", language="en")

    assert (got["cards"], got["enough"]) == (8, True)
    assert (got["idle_seconds"], got["wait_seconds"], got["idle_pct"]) == (0, 0, None)
    assert "No card waited for a lane" in got["said"]["idle"]
    assert "no share" in got["said"]["idle"]


def test_cards_without_a_recorded_prediction_are_not_in_the_share_or_too_few_check(tmp_path):
    sink = _store(tmp_path)
    for index in range(50):
        _life(sink, f"old{index:02d}",
              [("promoted", "2026-12-01T09:00:00+00:00", {"note": ""})])
    for card in "ABC":
        _life(sink, card, [_prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card=card)])

    got = lane_measure.measure(_records(sink), "acme", language="en")

    assert (got["enough"], got["cards"], got["reason"]) == (False, 3, "too_few_cards")
    assert got["usable_pct"] is None


def test_the_share_divides_by_the_time_cards_waited_not_the_span_of_records(tmp_path):
    sink = _store(tmp_path)
    for index in range(50):
        _life(sink, f"old{index:02d}",
              [("filed", "2026-12-01T09:00:00+00:00", {"note": ""})])
    for index in range(10):
        card = f"C{index:02d}"
        rows = [_prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card=card),
                _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card=card)]
        if index == 0:
            rows += [("held_behind", f"{DAY}T10:00:00+00:00",
                      {"behind": "Z", "cause": "overlap", "paths": ["a.py"],
                       "path": "a.py"}),
                     ("hold_lifted", f"{DAY}T11:00:00+00:00",
                      {"behind": "Z", "cause": "overlap", "paths": ["a.py"],
                       "path": "a.py"})]
        _life(sink, card, rows)

    got = lane_measure.measure(_records(sink), "acme", language="en")

    assert (got["cards"], got["usable"], got["usable_pct"]) == (10, 10, 100)
    assert (got["wait_seconds"], got["idle_seconds"], got["idle_pct"]) == (3600, 3600, 100)


def test_fewer_cards_than_the_minimum_says_so_and_gives_no_percentage(tmp_path):
    sink = _store(tmp_path)
    _life(sink, "A", [_prediction_row(["a.py"], card="A"),
                      _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card="A")])

    en = lane_measure.measure(_records(sink), "acme", language="en",
                              settings=lane_measure.Settings(min_cards=2))
    pt = lane_measure.measure(_records(sink), "acme", language="pt-BR",
                              settings=lane_measure.Settings(min_cards=2))

    assert (en["readable"], en["enough"], en["reason"]) == (True, False, "too_few_cards")
    assert (en["usable_pct"], en["missed_pct"], en["idle_pct"]) == (None, None, None)
    assert "Only 1 card(s)" in en["said"]["headline"] and "2" in en["said"]["headline"]
    assert "%" not in " ".join(en["said"][k] for k in ("title", "headline", "changed", "idle"))
    assert "Só 1 card(s)" in pt["said"]["headline"]
    assert en["said"]["changed"] == "" and en["said"]["idle"] == ""


def test_the_minimum_defaults_to_eight_and_reads_the_environment(monkeypatch, caplog):
    monkeypatch.delenv(ENV, raising=False)
    assert lane_measure.settings().min_cards == lane_measure.DEFAULT_MIN_CARDS == 8
    monkeypatch.setenv(ENV, "12")
    assert lane_measure.settings().min_cards == 12
    monkeypatch.setenv(ENV, "many")
    with caplog.at_level("WARNING"):
        assert lane_measure.settings().min_cards == 8
    assert ENV in caplog.text


def test_fewer_than_eight_cards_gives_no_share(tmp_path, monkeypatch):
    monkeypatch.delenv(ENV, raising=False)
    sink = _store(tmp_path)
    for index in range(7):
        card = f"C{index}"
        rows = [_prediction_row(["a.py"], ts=f"{DAY}T09:00:00+00:00", card=card)]
        if index == 0:
            rows += [("held_behind", f"{DAY}T10:00:00+00:00",
                      {"behind": "Z", "cause": "overlap", "paths": ["a.py"],
                       "path": "a.py"}),
                     ("hold_lifted", f"{DAY}T11:00:00+00:00",
                      {"behind": "Z", "cause": "overlap", "paths": ["a.py"],
                       "path": "a.py"})]
        _life(sink, card, rows)

    got = lane_measure.measure(_records(sink), "acme", language="en")

    assert (got["cards"], got["enough"], got["reason"]) == (7, False, "too_few_cards")
    assert (got["idle_pct"], got["usable_pct"], got["missed_pct"]) == (None, None, None)
    assert "fewer than 8" in got["said"]["headline"]


# ── one function's answer on the command and the panel ──────────────────────────────────────────

def _registered(monkeypatch, tmp_path):
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv(ENV, "1")
    for var in ("BEEVERFORGE_PANEL_TOKEN", "BEEVERFORGE_PANEL_TOKENS",
                "BEEVERFORGE_PRODUCT_TOKEN", "BEEVERFORGE_PRODUCT_TOKENS",
                "BEEVERFORGE_METRICS_TABLE"):
        monkeypatch.delenv(var, raising=False)
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path / "acme"), language="en"))
    sink = _store(tmp_path)
    _life(sink, "A", [_prediction_row(["a.py"], card="A"),
                      _run_row(["a.py"], 1, f"{DAY}T09:10:00+00:00", card="A"),
                      ("held_behind", f"{DAY}T10:00:00+00:00", {"behind": "Z",
                                                                 "paths": ["a.py"]}),
                      ("hold_lifted", f"{DAY}T11:00:00+00:00", {"behind": "Z",
                                                                 "paths": ["a.py"]})])
    return sink


def test_the_cli_json_and_the_dashboard_carry_the_same_measurement(monkeypatch, tmp_path):
    _registered(monkeypatch, tmp_path)
    from beeverforge.cli import app

    printed = CliRunner().invoke(app, ["autonomy", "acme", "--json"])
    assert printed.exit_code == 0, printed.output
    block = json.loads(printed.stdout)["lane_measure"]
    got = TestClient(__import__("beeverforge.api.app", fromlist=["app"]).app).get(
        "/api/metrics", params={"project": "acme"})
    assert got.status_code == 200, got.text
    assert got.json()["autonomy"]["lane_measure"] == block
    assert (block["cards"], block["usable_pct"], block["idle_pct"]) == (1, 100, 100)

    plain = CliRunner().invoke(app, ["autonomy", "acme"])
    assert plain.exit_code == 0, plain.output
    assert "usable prediction" in plain.stdout and "waited for a lane" in plain.stdout


def test_the_days_window_narrows_the_lane_measurement(monkeypatch, tmp_path):
    from beeverforge.observability import autonomy as autonomy_module

    monkeypatch.setenv(ENV, "1")
    sink = _store(tmp_path)
    _life(sink, "Old", [_prediction_row(["a.py"], ts="2026-08-01T09:00:00+00:00", card="Old")])
    _life(sink, "New", [_prediction_row(["b.py"], ts=f"{DAY}T09:00:00+00:00", card="New")])
    records = _records(sink)

    whole = autonomy_module.autonomy(records, "acme", language="en")
    narrow = autonomy_module.autonomy(records, "acme", language="en",
                                      since=f"{DAY}T00:00:00+00:00")

    assert whole["lane_measure"]["cards"] == 2
    assert narrow["lane_measure"]["cards"] == 1


def test_a_wait_that_began_before_the_days_window_counts_from_the_window(tmp_path):
    sink = _store(tmp_path)
    _life(sink, "A", [
        ("held_behind", f"{DAY}T10:00:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": True}),
        ("hold_lifted", f"{DAY}T12:00:00+00:00",
         {"behind": "Z", "cause": "overlap", "paths": ["a.py"], "path": "a.py",
          "lane_idle": True}),
        _prediction_row(["a.py"], ts=f"{DAY}T12:01:00+00:00", card="A")])

    got = lane_measure.measure(_records(sink), "acme", language="en",
                               settings=lane_measure.Settings(min_cards=1),
                               since=f"{DAY}T11:00:00+00:00")

    assert (got["cards"], got["wait_seconds"], got["idle_seconds"], got["idle_pct"]) == \
        (1, 3600, 3600, 100)


def test_the_panel_draws_the_measurement_and_no_percentage_when_too_few(monkeypatch, tmp_path):
    from tests.test_the_history_says_what_more_lanes_would_give import _panel_autonomy

    labels = {k: f"LM-{k}" for k in ("title", "usable", "changed", "idle", "cards")}
    said = {"labels": labels, "headline": "LM-HEADLINE", "changed": "LM-CHANGED",
            "idle": "LM-IDLE"}
    enough = {"enough": True, "cards": 9, "usable_pct": 80, "missed_pct": 33,
              "idle_pct": 50, "said": said}
    page = {"readable": True, "said": {"headline": "AUTONOMY", "labels": {}},
            "lane_measure": enough}

    drawn = _panel_autonomy(page)
    for text in ("LM-title", "LM-HEADLINE", "LM-CHANGED", "LM-IDLE", ">80%</div>",
                 ">33%</div>", ">50%</div>"):
        assert text in drawn, text

    too_few = _panel_autonomy({**page, "lane_measure": {
        **enough, "enough": False, "usable_pct": None, "missed_pct": None, "idle_pct": None,
        "said": {**said, "headline": "LM-TOO-FEW", "changed": "", "idle": ""}}})
    assert "LM-title" in too_few and "LM-TOO-FEW" in too_few
    for detail in ("LM-CHANGED", "LM-IDLE", "80%", "33%", "50%"):
        assert detail not in too_few, f"a too-few-cards project drew {detail}"

    no_wait = _panel_autonomy({**page, "lane_measure": {
        **enough, "idle_pct": None, "idle_seconds": 0, "wait_seconds": 0,
        "said": {**said, "idle": "No card waited for a lane in the recorded time, so no share "
                                 "is given."}}})
    assert "No card waited for a lane" in no_wait and ">—</div>" in no_wait


# ── a project's records are forgotten with the project ──────────────────────────────────────────

def test_a_projects_wait_records_are_forgotten_with_it(monkeypatch, tmp_path):
    from beeverforge.product import forget
    from beeverforge.runtime import lanes

    _registered(monkeypatch, tmp_path)
    lanes.record("acme", {"2": ["1"]}, {"2": __import__("beeverforge.runtime.overlap",
                                                       fromlist=["Hold"]).Hold(
        behind="1", area="a.py")})
    lanes.note_recorded_waits("acme", {"2": "overlap"})
    _life(_store(tmp_path), "B", [_prediction_row(["b.py"], card="B")], project="other")
    assert lanes.recorded("acme") == {"2": ["1"]} and lanes.last_holds("acme")
    target = forget.target("acme")

    went = forget._records(target)

    assert went.counts["card transitions"] == 4
    assert not lanes.recorded("acme") and lanes.last_holds("acme") is None
    assert lanes.recorded_waits("acme") == {}
    rows = record.histories(
        [r for r in _store(tmp_path).scan() if (r.get("pk") or r.get("project")) == "acme"
         and r.get("kind") == record.KIND])
    assert rows == {}
    other = [r for r in _store(tmp_path).scan()
             if (r.get("pk") or r.get("project")) == "other"]
    assert other, "another project's records went"
