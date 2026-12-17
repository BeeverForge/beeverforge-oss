"""A card in a needs-action column is moved to the backlog only when EVERY fact says nothing is
behind it — and each door that offers a way out asks the same question (T1, review).

On the local row, the card's real door writes its record; the engine is the one seam
(`card_state.running_jobs`, and for the engine's own client the handle it describes).

WHAT IS HELD HERE:
  * a card whose change merged and whose deploy watch parked it is `merged` — read from what the
    record's door writes, with its delivery to come — whatever came after the park (a move made on
    the vendor's own screen included), and no door moves it or queues it again;
  * a record that could not be read, a deployment that keeps none, a ledger that could not be
    read and an engine list cut at its bound are `unknown` / `unreadable`, never "not started";
  * a move that failed is said as failed, never as "nothing to do";
  * a send-back refused by who-may or by the instruction's own limits has moved nothing;
  * the engine's own client answers `unreadable` when it cannot say, `no job` only when it says so;
  * a drag to the backlog of a card a job or a question holds is refused (a merged card's own
    drag back is allowed, and `test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person` holds it).
"""
# ruff: noqa: F811 — `stranded` and `jobs` are fixtures, imported by name

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from tests.test_a_card_in_needs_action_always_has_a_way_out import (  # noqa: F401
    ADMIN,
    BACKLOG,
    NEEDS_ACTION,
    _act,
    _column,
    _parked_row,
    _pen,
    jobs,
    stranded,
)


def _merged_and_parked_by_its_deploy(world, *, vendor_drag: bool = False) -> None:
    """What the card's door records when its change merged and the deploy watch it was last
    waiting on failed: `merged`, then the watch's park — and, when asked, a move a person made on
    the vendor's own screen after it (`reordered`), the card dragged back to Needs Action."""
    from beeverforge.lifecycle import CardEvent, transition

    for event, facts in ((CardEvent.MERGED, {"job_state": "merged"}),
                         (CardEvent.PARKED, {"job_state": "on_hold"})):
        moved = transition(world.project, "#2", event, by="the workflow", facts=facts,
                           tracker=world.tracker, board=world.board)
        assert not moved.refused, moved.refused
    if vendor_drag:
        moved = transition(world.project, "#2", CardEvent.REORDERED, by="someone-on-the-board",
                           why="moved on the vendor's screen", tracker=world.tracker,
                           board=world.board)
        assert not moved.refused, moved.refused
        assert world.board.set_column(issue="2", issue_url="", name=NEEDS_ACTION) is True
    assert _column(world, "2") == NEEDS_ACTION


def _comments(world) -> list[str]:
    return [c.body for c in world.tracker.comments("2")]


# ── 43 B1: the merged card its own deploy watch parked ─────────────────────────────────────────

@pytest.mark.parametrize("vendor_drag", [False, True])
def test_a_merged_card_its_deploy_watch_parked_is_merged_not_stranded(stranded, vendor_drag):
    _merged_and_parked_by_its_deploy(stranded, vendor_drag=vendor_drag)
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.MERGED and state.started and not state.stranded, state


@pytest.mark.parametrize("vendor_drag", [False, True])
def test_no_door_moves_or_queues_a_merged_card_its_deploy_parked(stranded, vendor_drag):
    _merged_and_parked_by_its_deploy(stranded, vendor_drag=vendor_drag)
    before = _comments(stranded)

    out = _act("settle_stranded", floor=True, apply=True)
    assert out.ok and out.data["moved"] == [], out.data
    assert [c["ref"] for c in out.data["stays"]] == ["2"]

    retried = _act("resume", floor=True, issue="2")
    assert "Queued." not in retried.message, retried.message
    sent_back = _act("product_resume_parked", number="2", instruction="Use the March file")
    assert "Queued." not in sent_back.message, sent_back.message
    asked = _act("product_ask_queue", card="2")
    assert asked.data["outcome"] != "queued", asked.message
    assert _column(stranded, "2") == NEEDS_ACTION
    assert _comments(stranded) == before, "something was written on a merged card"


def test_a_correction_of_a_merged_card_its_deploy_parked_says_what_holds_it(stranded, tmp_path):
    _merged_and_parked_by_its_deploy(stranded)
    out = _pen(stranded, tmp_path).correct_split("2", actor=ADMIN, depends_on=[])
    assert not out.ok and "delivery is still to come" in out.detail, out.detail
    assert _column(stranded, "2") == NEEDS_ACTION


# ── 43 B2: what could not be read is not "not started" ─────────────────────────────────────────

def _every_door_leaves_it(world, tmp_path) -> None:
    out = _act("settle_stranded", floor=True, apply=True)
    assert out.ok and out.data["moved"] == [], out.data
    assert "Queued." not in _act("resume", floor=True, issue="2").message
    assert _act("product_ask_queue", card="2").data["outcome"] != "queued"
    corrected = _pen(world, tmp_path).correct_split("2", actor=ADMIN, depends_on=[])
    assert not corrected.ok, "a card whose state could not be read was corrected"
    assert _column(world, "2") == NEEDS_ACTION
    assert not any("No job was behind" in b for b in _comments(world))


def test_a_record_that_could_not_be_read_is_not_a_card_that_never_started(
        stranded, tmp_path, monkeypatch, caplog):
    from beeverforge.lifecycle import record

    def down(*a, **k):
        raise OSError("the metrics store is down")

    monkeypatch.setattr(record, "read", down)
    with caplog.at_level(logging.INFO):
        state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.UNKNOWN and not state.stranded, state
    assert "record" in state.why, state.why
    _every_door_leaves_it(stranded, tmp_path)


def test_a_deployment_that_keeps_no_record_never_moves_a_card_as_not_started(
        stranded, tmp_path, monkeypatch):
    from beeverforge.lifecycle import record

    def none(*a, **k):
        raise record.Unrecordable("no store")

    monkeypatch.setattr(record, "keyed_sink", none)
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.UNKNOWN and not state.stranded, state
    _every_door_leaves_it(stranded, tmp_path)


def test_a_ledger_that_could_not_be_read_is_not_a_question_that_was_never_asked(
        stranded, tmp_path, monkeypatch):
    from beeverforge.observability import query

    def down(*a, **k):
        raise query.StoreUnreadable("the ledger is down")

    monkeypatch.setattr(query, "records_of_kind", down)
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.UNREADABLE and not state.stranded, state
    _every_door_leaves_it(stranded, tmp_path)


def test_a_job_list_cut_at_its_bound_cannot_say_a_card_has_no_job(stranded, tmp_path, monkeypatch):
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "RUNNING_LIMIT", 3)
    for n in range(3):
        stranded.jobs.append({"project": "elsewhere", "issue": f"9{n}", "status": "running",
                              "state": "running"})
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.UNREADABLE and not state.stranded, state
    assert "cut" in state.why or "bound" in state.why, state.why
    out = _act("settle_stranded", floor=True, apply=True)
    assert out.data["moved"] == [] and _column(stranded, "2") == NEEDS_ACTION, out.data


# ── 43 B4: a move that failed is never "nothing to do" ─────────────────────────────────────────

def test_a_card_that_could_not_be_moved_is_said_as_failed(stranded, monkeypatch):
    from beeverforge.adapters.board.local import LocalBoard

    monkeypatch.setattr(LocalBoard, "set_status", lambda self, **k: False)
    monkeypatch.setattr(LocalBoard, "set_column", lambda self, **k: False)
    out = _act("settle_stranded", floor=True, apply=True)
    assert not out.ok, "a failed move was answered as done"
    assert "nothing to do" not in out.message, out.message
    assert "could not be moved" in out.message and "#2" in out.message, out.message
    assert [c["ref"] for c in out.data["failed"]] == ["2"] and out.data["moved"] == []
    assert _column(stranded, "2") == NEEDS_ACTION


# ── 43 B3: a refused send-back has moved nothing ───────────────────────────────────────────────

def test_a_send_back_the_module_refuses_moves_and_comments_nothing(stranded):
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT
    from tests.test_the_queue_runs_in_the_order_a_person_approved import ROOM

    before = _comments(stranded)
    nobody = actions.Actor(id="drive-by-77", display="drive-by-77", via="panel", admin=False,
                           scopes=frozenset({PRODUCT}))
    out = asyncio.run(actions.perform("product_resume_parked", by=nobody, project=ROOM,
                                      number="2", instruction="Use the March file"))
    assert not out.ok, out.message
    assert _column(stranded, "2") == NEEDS_ACTION and _comments(stranded) == before, (
        "a refused send-back moved the card and wrote on it in the person's name")

    empty = _act("product_resume_parked", number="2", instruction="")
    assert not empty.ok
    assert _column(stranded, "2") == NEEDS_ACTION and _comments(stranded) == before


# ── 43 B5: the engine's own client, not a double of the row's question ─────────────────────────

class _Handle:
    def __init__(self, error: Exception | None = None, status="running"):
        self.error, self.status = error, status

    async def describe(self):
        if self.error is not None:
            raise self.error
        return SimpleNamespace(status=self.status)


def _the_engine(monkeypatch, *, reachable=True, error: Exception | None = None):
    from beeverforge.actions import catalog
    from beeverforge.runtime.temporal import view as tv

    async def connected():
        if not reachable:
            return None, SimpleNamespace(ok=False)
        return object(), None

    monkeypatch.setattr(catalog, "_connected", connected)
    monkeypatch.setattr(tv, "job_handle", lambda client, project, ref: _Handle(error))
    monkeypatch.setattr(tv, "status_label", lambda status: "completed")
    return catalog


def test_an_engine_that_is_declared_and_unreachable_is_unreadable(monkeypatch):
    monkeypatch.setenv("TEMPORAL_ADDRESS", "engine.invalid:7233")
    catalog = _the_engine(monkeypatch, reachable=False)
    assert asyncio.run(catalog._live_on_the_card("acme", "2")) == {"unreadable": True}


def test_an_engine_that_answers_with_an_error_is_unreadable_not_no_job(monkeypatch):
    catalog = _the_engine(monkeypatch, error=RuntimeError("deadline exceeded"))
    assert asyncio.run(catalog._live_on_the_card("acme", "2")) == {"unreadable": True}


def test_an_engine_that_says_no_such_job_says_no_job(monkeypatch):
    catalog = _the_engine(monkeypatch, error=RuntimeError("workflow not found"))
    assert asyncio.run(catalog._live_on_the_card("acme", "2")) == {}


def test_a_retry_the_engine_could_not_answer_does_not_settle_or_queue_the_card(
        stranded, monkeypatch):
    from beeverforge.actions import catalog

    async def unreadable(project, ref):
        return {"unreadable": True}

    monkeypatch.setattr(catalog, "_live_on_the_card", unreadable)
    out = _act("resume", floor=True, issue="2")
    assert "Queued." not in out.message and _column(stranded, "2") == NEEDS_ACTION, out.message
    assert not any("No job was behind" in b for b in _comments(stranded))


# ── 43 B6: a drag to the backlog of a card something holds ─────────────────────────────────────

def test_a_drag_to_the_backlog_of_a_card_whose_job_is_parked_is_refused(stranded):
    stranded.jobs.append(_parked_row("2"))
    out = _act("card_move", floor=True, issue="2", column=BACKLOG)
    assert not out.ok, out.message
    assert _column(stranded, "2") == NEEDS_ACTION


def test_a_drag_to_the_backlog_of_a_card_with_a_question_waiting_is_refused(stranded):
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, open_loop

    loop_store.write("acme", [open_loop(CARD_QUESTION, "2", owner="techlead", about="q1",
                                        ts="2026-12-08T10:00:00+00:00")])
    out = _act("card_move", floor=True, issue="2", column=BACKLOG)
    assert not out.ok, out.message
    assert _column(stranded, "2") == NEEDS_ACTION


def test_a_drag_to_the_backlog_of_a_card_nothing_holds_still_works(stranded):
    out = _act("card_move", floor=True, issue="2", column=BACKLOG)
    assert out.ok, out.message
    assert _column(stranded, "2") == BACKLOG


# ── 43 B7: the role is told, in words, why an act was refused ──────────────────────────────────

def test_the_role_is_told_why_an_act_was_refused_and_never_to_press_a_button():
    from beeverforge.product import acts

    text = acts.files()["acts/refused.md"]
    assert text.strip(), "the refused-act grammar is empty"
    lowered = text.lower()
    assert "refus" in lowered and "reason" in lowered, text
    assert "never" in lowered and "button" in lowered, text


# ── minor: what is answered when the state could not be read ───────────────────────────────────

def test_a_run_is_not_handed_every_comment_ever_written_when_the_record_could_not_be_read(
        stranded, monkeypatch, caplog):
    from beeverforge.lifecycle import record
    from beeverforge.runtime import endings

    stranded.tracker.say("2", "Use the March file, please.", author="ana-asked-77")

    def down(*a, **k):
        raise OSError("the metrics store is down")

    monkeypatch.setattr(record, "read", down)
    with caplog.at_level(logging.WARNING):
        said = endings.instruction_for(stranded.project, "2", tracker=stranded.tracker)
    assert said == [], said
    assert endings.INSTRUCTION_UNREAD in caplog.text


def test_a_deployment_that_keeps_no_record_still_hands_a_run_what_people_said(stranded,
                                                                              monkeypatch):
    from beeverforge.lifecycle import record
    from beeverforge.runtime import endings

    stranded.tracker.say("2", "Use the March file, please.", author="ana-asked-77")

    def none(*a, **k):
        raise record.Unrecordable("no store")

    monkeypatch.setattr(record, "keyed_sink", none)
    said = endings.instruction_for(stranded.project, "2", tracker=stranded.tracker)
    assert [s["body"] for s in said] == ["Use the March file, please."], said


def test_an_ask_to_queue_for_a_card_whose_state_could_not_be_read_says_it_could_not_be_read(
        stranded, monkeypatch):
    from beeverforge.actions import catalog

    async def unreadable(project, ref):
        return {"unreadable": True}

    monkeypatch.setattr(catalog, "_live_on_the_card", unreadable)
    out = _act("product_ask_queue", card="2")
    assert out.data["outcome"] == "unreadable", out.data
    assert _column(stranded, "2") == NEEDS_ACTION
