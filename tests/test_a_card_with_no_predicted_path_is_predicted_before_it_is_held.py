"""A card held only for having no predicted path is predicted, once, before it is held (#BOSS-134).

With a lane free, a card whose text names no path overlapped everything and never started beside a
running card: the answer that would let it start came only once it had started. The scan now asks
for its paths (`activities._ask_for_the_paths`, the model's part, the only double here), reads them
back from the verdict recorded for the card's digest, compares it by them and starts it when they
do not overlap. The real board, the real record and the real hold are used.
"""

from __future__ import annotations

import asyncio

import pytest

from beeverforge.runtime import endings, lanes, overlap, ready
from beeverforge.runtime.temporal import activities as act


@pytest.fixture
def board(monkeypatch, tmp_path):
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language="en",
                         tracker=ProviderRef(kind="local", repo="shop", options={})))
    project = registry.get("shop")
    tracker = build_tracker(project)
    running = tracker.create_ticket(title="R", body="---\nareas: [api]\n---\nx").lstrip("#")
    waiting = tracker.create_ticket(title="W", body="a card that names no path").lstrip("#")
    ready._LATEST.clear()
    ready._LATEST_TOUCHES.clear()
    act._PREDICTED.clear()
    return project, tracker, running, waiting


def _scan(project, tracker, running, waiting):
    read = {running: tracker.get_ticket(running), waiting: tracker.get_ticket(waiting)}
    return asyncio.run(act.not_beside_an_overlapping_card(
        project, 2, [running], [waiting], read, tracker=tracker,
        queue_map=act._QueueMap({}, [], [], {}), record=False))


def _a_predictor(project, tracker, calls, paths=(), fail=None):
    async def ask(proj, ref):
        calls.append(ref)
        if fail:
            raise fail
        if paths:
            ready.record(proj, ready.Verdict(
                card=ref, digest=endings.digest(tracker.get_ticket(ref)), ready=True,
                touches=tuple(paths)))
    return ask


def test_a_card_with_no_path_is_predicted_and_starts_when_its_paths_do_not_overlap(
        board, monkeypatch):
    project, tracker, running, waiting = board
    calls: list[str] = []
    monkeypatch.setattr(act, "_ask_for_the_paths",
                        _a_predictor(project, tracker, calls, paths=["docs/guide.md"]))

    kept, held = _scan(project, tracker, running, waiting)

    assert kept == [waiting] and held == {}
    assert calls == [waiting]


def test_a_card_whose_paths_cannot_be_predicted_is_held_and_the_reading_says_it_was_tried(
        board, monkeypatch):
    project, tracker, running, waiting = board
    calls: list[str] = []
    monkeypatch.setattr(act, "_ask_for_the_paths", _a_predictor(project, tracker, calls))

    kept, held = _scan(project, tracker, running, waiting)

    assert kept == []
    hold = held[waiting]
    assert hold.area == overlap.UNKNOWN and hold.cause == "tried"
    for language, words in (("en", "predict"), ("pt-BR", "previsto")):
        said = lanes.said_overlaps("shop", waiting, hold.behind, hold.area, unread=hold.unread,
                                   cause=hold.cause, detail=hold.detail, language=language)
        assert words in said


def test_a_card_is_predicted_at_most_once_for_the_same_text(board, monkeypatch):
    project, tracker, running, waiting = board
    calls: list[str] = []
    monkeypatch.setattr(act, "_ask_for_the_paths", _a_predictor(project, tracker, calls))

    first = _scan(project, tracker, running, waiting)
    second = _scan(project, tracker, running, waiting)

    assert calls == [waiting]
    assert second[1][waiting].cause == "tried" and first[1][waiting].cause == "tried"

    tracker.update_body(waiting, "the same card, now with other words")
    _scan(project, tracker, running, waiting)
    assert calls == [waiting, waiting]


@pytest.mark.parametrize("fail,cause", [(RuntimeError("the harness is down"), "predict_failed"),
                                        (TimeoutError("too slow"), "predict_timeout")])
def test_a_prediction_that_fails_or_times_out_holds_the_card_with_its_cause_and_starts_nothing(
        board, monkeypatch, fail, cause):
    project, tracker, running, waiting = board
    calls: list[str] = []
    monkeypatch.setattr(act, "_ask_for_the_paths",
                        _a_predictor(project, tracker, calls, fail=fail))

    kept, held = _scan(project, tracker, running, waiting)

    assert kept == []
    assert held[waiting].cause == cause
    said = lanes.said_overlaps("shop", waiting, held[waiting].behind, held[waiting].area,
                               unread=held[waiting].unread, cause=held[waiting].cause,
                               detail=held[waiting].detail, language="en")
    assert "predict" in said


def test_a_card_that_overlaps_after_its_prediction_is_still_held_behind_the_running_card(
        board, monkeypatch):
    project, tracker, running, waiting = board
    monkeypatch.setattr(act, "_ask_for_the_paths",
                        _a_predictor(project, tracker, [], paths=["api/routes.py"]))

    kept, held = _scan(project, tracker, running, waiting)

    assert kept == [] and held[waiting] == overlap.Hold(behind=running, area="api")
