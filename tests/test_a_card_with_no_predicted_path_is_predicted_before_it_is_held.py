"""A card held only for having no predicted path has its paths predicted, once, and is compared by
them (#134).

With a place free, a card whose text names no path overlapped everything and never started beside a
running card: the answer that would let it start came only once it had started. The poller's scan
now has its paths predicted BESIDE the pass (a scan has two minutes, a model call may take more),
and the next pass reads them from the recorded verdict. The real board, record, hold and pre-flight
door are used; only the model is faked, at the harness.
"""

from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace

import pytest

from beeverforge.runtime import endings, lanes, overlap, ready
from beeverforge.runtime.temporal import activities as act
from tests import test_a_card_is_held_for_the_paths_it_will_change as shops
from tests import test_a_card_is_rehearsed_before_the_lane as doors
from tests.test_a_card_is_rehearsed_before_the_lane import git_bed, world

__all__ = ["git_bed", "world"]  # the fixtures, imported by name

pytestmark = pytest.mark.the_door


@pytest.fixture
def two(world):
    """A card running in the area `api`, and one waiting whose text names no path."""
    act._PREDICTED.clear()
    ready._LATEST_TOUCHES.clear()
    tracker = doors._tracker(world)
    running = tracker.create_ticket(title="R", body="---\nareas: [api]\n---\nx").lstrip("#")
    waiting = doors.queued(world)
    yield SimpleNamespace(w=world, model=world.model, tracker=tracker, running=running,
                          waiting=waiting)
    _answered()


def _scan(two, *, ask=True, waiting=None):
    waiting = waiting or [two.waiting]
    read = {ref: two.tracker.get_ticket(ref) for ref in (two.running, *waiting)}
    return asyncio.run(act.not_beside_an_overlapping_card(
        two.w.project, 2, [two.running], waiting, read, tracker=two.tracker,
        queue_map=act._QueueMap({}, [], [], {}), record=False, ask_paths=ask))


def _answered() -> None:
    """Every asking under way has ended."""
    for key in list(act._PREDICTED._data):
        act._PREDICTED[key].thread.join(60)
        assert not act._PREDICTED[key].thread.is_alive()


def _touching(*paths) -> dict:
    return {**doors.answer(doors.step()), "touches": list(paths)}


def _said(ref, hold, language="en") -> str:
    return lanes.said_overlaps("acme", ref, hold.behind, hold.area, unread=hold.unread,
                               cause=hold.cause, detail=hold.detail, language=language)


@pytest.fixture
def slow(two):
    """The model answers only once `slow` is set."""
    gate, ask = threading.Event(), two.model.ask
    two.model.ask = lambda **kw: gate.wait(60) and ask(**kw)
    yield gate
    gate.set()


def test_two_scans_start_a_card_whose_paths_do_not_overlap(two):
    two.model.answer = _touching("src/invoices")

    kept, held = _scan(two)
    assert kept == [] and held[two.waiting].cause == "predicting"
    _answered()
    kept, held = _scan(two)

    assert kept == [two.waiting] and held == {}
    assert len(two.model.prompts) == 1


def test_a_card_that_overlaps_by_its_predicted_paths_is_held_by_them(two):
    two.model.answer = _touching("api/routes.py")

    _scan(two)
    _answered()
    kept, held = _scan(two)

    assert kept == [] and held[two.waiting] == overlap.Hold(behind=two.running, area="api")


def test_the_scan_waits_for_no_model_and_its_hold_says_the_paths_are_being_predicted(two, slow):
    kept, held = _scan(two)       # returns while the model has not answered

    assert kept == [] and two.model.prompts == []
    hold = held[two.waiting]
    assert hold.area == overlap.UNKNOWN and hold.cause == "predicting"
    assert "being predicted" in _said(two.waiting, hold)
    assert "sendo previstos" in _said(two.waiting, hold, "pt-BR")


def test_one_card_of_a_project_is_asked_at_a_time(two, slow):
    other = doors.queued(two.w, "Show the total in the footer")
    first = _scan(two, waiting=[two.waiting, other])[1]
    second = _scan(two, waiting=[two.waiting, other])[1]

    for held in (first, second):
        assert (held[two.waiting].cause, held[other].cause) == ("predicting", "")
    assert len(act._PREDICTED) == 1


def test_a_prediction_that_takes_too_long_is_said_and_its_late_answer_is_still_used(
        two, slow, monkeypatch):
    two.model.answer = _touching("src/invoices")
    _scan(two)
    with monkeypatch.context() as m:
        m.setattr(act, "_PREDICTION_SECONDS", 0)
        kept, held = _scan(two)
        assert kept == [] and held[two.waiting].cause == "predict_timeout"
        assert "timed out" in _said(two.waiting, held[two.waiting])
        assert "excedeu o tempo" in _said(two.waiting, held[two.waiting], "pt-BR")

    slow.set()
    _answered()
    assert _scan(two)[0] == [two.waiting]


@pytest.mark.parametrize("stands", [ready.GATE, ready.SHADOW])
def test_a_prediction_that_fails_holds_the_card_with_its_cause_and_starts_nothing(
        two, monkeypatch, stands):
    monkeypatch.setattr(ready, "DEFAULT_DOOR", stands)
    two.model.down = "the harness is down"

    _scan(two)
    _answered()
    kept, held = _scan(two)

    assert kept == [] and held[two.waiting].cause == "predict_failed"
    assert "failed" in _said(two.waiting, held[two.waiting])
    assert "falhou" in _said(two.waiting, held[two.waiting], "pt-BR")


def test_a_card_whose_prediction_failed_is_asked_again_after_a_while_and_then_starts(
        two, monkeypatch):
    two.model.answer = _touching("src/invoices")
    two.model.down = "the harness is down"
    _scan(two)
    _answered()
    asked = len(two.model.prompts)
    two.model.down = ""

    assert _scan(two)[1][two.waiting].cause == "predict_failed"
    assert len(two.model.prompts) == asked      # not at every pass
    monkeypatch.setattr(act, "_ASKED_AGAIN_AFTER_SECONDS", 0)
    assert _scan(two)[1][two.waiting].cause == "predicting"
    _answered()

    assert _scan(two)[0] == [two.waiting]


def _asked_and_failed(two, monkeypatch, times: int) -> None:
    monkeypatch.setattr(act, "_ASKED_AGAIN_AFTER_SECONDS", 0)
    for _ in range(times):
        assert _scan(two)[0] == []
        _answered()
    assert {a.cause for a in act._PREDICTED._data.values()} == {"predict_failed"}


@pytest.mark.parametrize("stands", [ready.GATE, ready.SHADOW])
def test_an_asking_that_fails_is_no_start_nothing_is_recorded_counted_or_told(
        two, monkeypatch, stands):
    """The door also counts its failures, starts a card unchecked at the third and says so: all of
    it is about a START, and a card whose paths are asked for is not started."""
    monkeypatch.setattr(ready, "DEFAULT_DOOR", stands)
    two.model.down = "the harness is down"

    _asked_and_failed(two, monkeypatch, ready.TRIES + 1)

    assert ready.latest(two.w.project, two.waiting) is None
    assert two.w.told == [] and doors.comments(two.w, two.waiting) == []


def test_the_gates_own_tries_are_all_left_after_askings_that_failed(two, monkeypatch):
    two.model.down = "the harness is down"
    _asked_and_failed(two, monkeypatch, ready.TRIES)

    starts = [doors.door(two.w, two.waiting).ok for _ in range(ready.TRIES)]

    assert starts == [False] * (ready.TRIES - 1) + [True]


def test_a_split_that_fails_when_only_the_paths_were_asked_for_uses_no_try(two, monkeypatch):
    def refuse(_inp):
        raise RuntimeError("the forge refused a child")

    monkeypatch.setattr(act, "_do_split", refuse)
    two.model.answer = doors.answer(doors.step(), verdict="split", children=[
        {"title": "a", "objective": "o", "criteria": ["c"]},
        {"title": "b", "objective": "o2", "criteria": ["c2"]}])

    _asked_and_failed(two, monkeypatch, ready.TRIES)

    assert two.w.told == [] and ready._TRIED.get((two.w.project.name, two.waiting)) is None


def test_a_card_is_asked_once_for_the_same_text_and_the_hold_says_it_was_tried(two):
    two.model.answer = _touching()
    for _ in range(3):
        kept, held = _scan(two)
        _answered()

    assert kept == [] and len(two.model.prompts) == 1
    hold = held[two.waiting]
    assert hold.area == overlap.UNKNOWN and hold.cause == "tried"
    assert "none could be predicted" in _said(two.waiting, hold)
    assert "nenhum pôde ser previsto" in _said(two.waiting, hold, "pt-BR")

    body = two.tracker.get_ticket(two.waiting).raw
    two.tracker.update_body(two.waiting, body.replace("Round invoice", "Round every invoice"))
    _scan(two)
    _answered()
    assert len(two.model.prompts) == 2


def test_the_panels_button_asks_the_model_nothing(two):
    kept, held = _scan(two, ask=False)

    assert kept == [] and held[two.waiting].cause == ""
    assert len(act._PREDICTED) == 0 and two.model.prompts == []


def test_a_start_that_meets_the_door_meanwhile_waits_for_it_and_judges_nothing_twice(two, slow):
    _scan(two)
    answers: list = []
    start = threading.Thread(target=lambda: answers.append(doors.door(two.w, two.waiting)))
    start.start()
    slow.set()
    start.join(60)
    _answered()

    assert answers and answers[0].ok
    assert len(two.model.prompts) == 1


def test_the_pollers_own_scan_asks_for_the_paths_and_starts_the_card_on_its_next_pass(
        monkeypatch, tmp_path):
    """The shipped `scan_todo`, over a real board, manifest and store; the door is recorded here."""
    act._PREDICTED.clear()
    ready._LATEST_TOUCHES.clear()
    shop = shops._a_project(monkeypatch, tmp_path,
                            running={"R": shops._body("The API answers.", areas_=["api"])},
                            in_todo={"W": shops._body("The guide says how.")})
    asked: list[tuple[str, str]] = []

    def door(project, ref, *, by="the workflow"):
        asked.append((ref, by))
        ready.record(project, ready.Verdict(
            card=ref, digest=endings.digest(shop.tracker.get_ticket(ref)), ready=True,
            touches=("docs/guide.md",)))
        return ready.Ready(ok=True, card=ref)

    monkeypatch.setattr(ready, "before_the_lane", door)

    assert shops._scan() == []
    assert lanes.last_holds("shop")[shop.refs["W"]].cause == "predicting"
    _answered()
    assert shops._scan() == [shop.refs["W"]]
    assert asked == [(shop.refs["W"], "the scan")]


# ── what asking for a card's paths leaves as it was ─────────────────────────────────────────────

def _born_ready(w) -> str:
    """A card whose contract is complete and names no code path, queued."""
    front = ('---\ndepends_on: []\ndepends_on_decided_by: "tech-lead"\n'
             'proves_with: ["reading"]\nneeds: [[]]\n---\n')
    doors._commit(w.docs, "design-records/0001-totals.md", "# 1. Totals\n\nAccepted.\n",
                  "the product keeps its design records in its documents")
    return doors.queued(w, "Write the design record for the rounding of totals",
                        ("The record says totals are rounded half up, and why.",), front=front)


def _uncounted(two) -> None:
    key = (two.w.project.name, two.waiting)
    ready._TRIED.pop(key, None)
    ready._SPENT.pop(key, None)


def _asked_until_answered(two, born, scans: int = 3):
    """The scans of a card born ready, each after the asking of the one before has ended. The first
    asking may write on the card what it delivers, which is a new text."""
    for _ in range(scans):
        kept, held = _scan(two, waiting=[born])
        _answered()
    return kept, held


def test_a_card_born_ready_still_starts_with_no_model_call_after_its_paths_were_asked_for(two):
    born = _born_ready(two.w)
    two.model.answer = _touching("docs/records/")
    _asked_until_answered(two, born)
    assert two.model.prompts
    two.model.prompts.clear()

    out = doors.door(two.w, born)

    assert out.ok and out.kind == ready.CONTRACT and two.model.prompts == []


def test_a_card_born_ready_that_names_no_path_starts_beside_a_card_it_does_not_overlap(two):
    born = _born_ready(two.w)
    two.model.answer = _touching("src/invoices")

    assert _scan(two, waiting=[born])[0] == []
    _answered()
    kept, held = _asked_until_answered(two, born)

    assert kept == [born] and held == {}
    assert len(two.model.prompts) == 1


def test_a_card_born_ready_whose_predicted_paths_overlap_is_held_by_them(two):
    born = _born_ready(two.w)
    two.model.answer = _touching("api/routes.py")

    kept, held = _asked_until_answered(two, born)

    assert kept == [] and held[born] == overlap.Hold(behind=two.running, area="api")


@pytest.mark.parametrize("said", [
    {"verdict": "split", "children": [{"title": "A", "objective": "a", "criteria": ["a"]},
                                      {"title": "B", "objective": "b", "criteria": ["b"]}]},
    {"verdict": "unclear", "questions": ["Which rounding?"]},
    {"missing": [{"criterion": 1, "needed": "the rounding rule", "kind": "material",
                  "who": "requester", "looked": ["the card"]}]},
], ids=["split", "unclear", "missing"])
def test_only_the_paths_are_taken_from_what_the_model_says_of_a_card_born_ready(two, said):
    born = _born_ready(two.w)
    doors.door(two.w, born)   # what its door writes on it is written
    before = two.tracker.get_ticket(born)
    cards, comments = len(two.tracker.list_tickets()), doors.comments(two.w, born)
    two.model.answer = {**_touching("src/invoices"), **said}

    kept, _held = _asked_until_answered(two, born)

    assert two.model.prompts and kept == [born]
    assert two.tracker.get_ticket(born).raw == before.raw
    assert len(two.tracker.list_tickets()) == cards and doors.comments(two.w, born) == comments
    out = doors.door(two.w, born)
    assert out.ok and out.kind == ready.CONTRACT


def test_a_card_born_ready_whose_paths_could_not_be_asked_for_is_held_with_the_cause(two):
    born = _born_ready(two.w)
    two.model.down = "the harness is down"

    kept, held = _asked_until_answered(two, born)

    assert kept == [] and held[born].cause == "predict_failed"
    assert "the harness is down" in held[born].detail
    out = doors.door(two.w, born)
    assert out.ok and out.kind == ready.CONTRACT


def test_a_card_born_ready_starts_while_its_paths_are_still_being_asked_for(two, slow):
    born = _born_ready(two.w)
    doors.door(two.w, born)
    _scan(two, waiting=[born])
    started = []

    start = threading.Thread(target=lambda: started.append(doors.door(two.w, born)), daemon=True)
    start.start()
    start.join(30)            # the model answers only once `slow` is set

    assert started and started[0].ok and started[0].kind == ready.CONTRACT


def test_a_proof_plan_that_cannot_be_written_when_only_the_paths_were_asked_for_is_not_said(
        two, monkeypatch):
    from beeverforge.product import criterion_kinds

    def broken(raw, proofs):
        raise ValueError("the front matter does not read")

    monkeypatch.setattr("beeverforge.product.authoring.with_proves_with", broken)
    criterion_kinds.HELD.clear()
    _uncounted(two)

    _asked_and_failed(two, monkeypatch, ready.TRIES + 1)

    key = (two.w.project.name, two.waiting)
    assert doors.comments(two.w, two.waiting) == [] and two.w.told == []
    assert criterion_kinds.HELD.get(key) is None
    assert ready._TRIED.get(key) is None and ready._SPENT.get(key) is None


def test_waits_that_cannot_be_read_when_only_the_paths_were_asked_for_use_no_try(two, monkeypatch):
    from beeverforge.runtime import circles

    monkeypatch.setattr(circles, "of_a_card", lambda *a, **kw: (None, "the board did not answer"))
    _uncounted(two)

    _asked_and_failed(two, monkeypatch, ready.TRIES + 1)

    assert ready._TRIED.get((two.w.project.name, two.waiting)) is None
    assert two.w.told == [] and two.model.prompts == []


@pytest.mark.parametrize(("lane", "hold_overlap"), [(1, None), (2, False)])
def test_a_project_that_compares_no_paths_has_none_asked_for(two, lane, hold_overlap):
    project = two.w.project.model_copy(update={"lane": lane, "hold_overlap": hold_overlap})
    read = {ref: two.tracker.get_ticket(ref) for ref in (two.running, two.waiting)}

    kept, held = asyncio.run(act.not_beside_an_overlapping_card(
        project, lane, [two.running], [two.waiting], read, tracker=two.tracker,
        queue_map=act._QueueMap({}, [], [], {}), record=False, ask_paths=True))

    assert kept == [two.waiting] and held == {}
    assert len(act._PREDICTED) == 0 and two.model.prompts == []
