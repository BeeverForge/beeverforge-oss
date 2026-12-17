"""A card in a needs-action column always has a way out, and every control tells the truth about its
state (T1).

SEEN ON A DEPLOYMENT: a card returned by a start check that no longer exists sat in Needs Action for
a day with NO job behind it. "Retry from the top" answered that it was not parked; "resume with an
instruction" that it was not stopped waiting on a person; recording what it waits for that "the
factory has picked it up and works from the text it read when it started" — false, nothing had.
Only an operator's drag freed it.

THE RULE, held here:
  * ONE function says a card's real state (`runtime/card_state.py::of`): a live job (running, or
    parked on what), else its record (merged with its delivery to come, awaiting refinement, ended
    without delivering, a question waiting), else not started — never the column's name;
  * a card with no live job is NOT started: a decision or a correction on it is taken; "retry",
    "resume with an instruction" and "send back to work" write the instruction on the card and put
    it in the queue through the start doors, with the Tech Lead's answer; the ask to queue takes it;
  * a card a needs-action column holds with nothing behind it is moved to its real state, the
    backlog, through its door with one comment saying why — by the act that finds it, and once for
    all by an operator command that lists what it found (`settle_stranded`), idempotent;
  * a card a live job holds is still refused, with what holds it.

Driven on the local row: a real board, a real tracker, the card's real door and record; the engine
is the one seam (`card_state.running_jobs`), handed the rows it would list.
"""
# ruff: noqa: F811 — `deployment` is a fixture, imported by name

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from beeverforge.runtime import card_state
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    ASKER as K7_ASKER,
)
from tests.test_a_card_that_stopped_unchanged_is_not_started_again import (  # noqa: F401
    _queued,
    _tracker,
    deployment,
)
from tests.test_the_queue_runs_in_the_order_a_person_approved import QUEUE, ROOM, _local

ADMIN = "ana-requester-77"   # the local fixture's product admin
NEEDS_ACTION, BACKLOG = "Needs Tech Intervention", "Backlog"


def _act(name: str, *, floor: bool = False, **params):
    from beeverforge import actions
    from beeverforge.policy.authz import PRODUCT

    by = actions.Actor(id=ADMIN, display=ADMIN, via="panel", admin=True,
                       scopes=None if floor else frozenset({PRODUCT}))
    return asyncio.run(actions.perform(name, by=by, project=ROOM, **params))


@pytest.fixture
def jobs(monkeypatch) -> list[dict]:
    """The engine's live jobs, as `view.list_jobs` lists them — none unless a row adds one — and
    the same answer for one card, as the action rows ask it (`catalog._job_on_the_card`)."""
    from beeverforge.actions import catalog

    rows: list[dict] = []
    monkeypatch.setattr(card_state, "running_jobs", lambda: rows)

    async def on_the_card(project, issue):
        row = next((r for r in rows if str(r["issue"]) == str(issue).lstrip("#")), None)
        if row is None:
            return {}
        parked = row.get("attention") is True
        return {"running": True, "parked": parked, "waiting_on": "a person" if parked else "",
                "answer_it": "resume or skip" if parked else ""}

    async def no_job_on_the_card(project, issue):
        return catalog._JobOnTheCard(running=any(
            str(r["issue"]) == str(issue).lstrip("#") for r in rows))

    monkeypatch.setattr(catalog, "_live_on_the_card", on_the_card)
    monkeypatch.setattr(catalog, "_job_on_the_card", no_job_on_the_card)
    return rows


def _parked_row(issue: str) -> dict:
    return {"project": ROOM, "issue": issue, "status": "running", "state": "on_hold",
            "attention": True, "action": {"kind": "impediment"}}


@pytest.fixture
def stranded(monkeypatch, tmp_path, jobs):
    """#2 sits in Needs Action with no job behind it and nothing on its record — the card the old
    start check returned. The start check itself is answered ready: these rows are about the doors
    before it."""
    from beeverforge.actions.catalog import _LiveWorld
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.product.board import forget_board

    project, board = _local(monkeypatch, tmp_path, lang="en")
    assert board.set_column(issue="2", issue_url="", name=NEEDS_ACTION) is True
    forget_board(ROOM)
    monkeypatch.setattr(_LiveWorld, "verdict", lambda self, card: None)
    return SimpleNamespace(project=project, board=board, tracker=build_tracker(project), jobs=jobs)


def _column(world, ref: str) -> str:
    from beeverforge.product.board import forget_board

    forget_board(ROOM)
    return (world.board.columns() or {}).get(ref, "")


# ── one function says the real state ──────────────────────────────────────────────────────────

def test_a_card_in_needs_action_with_no_job_is_not_started_and_stranded(stranded):
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.NOT_STARTED, state
    assert not state.live and not state.started and state.stranded
    assert state.column == NEEDS_ACTION and state.stage == "needs_action"
    assert card_state.said(state, language="en") == "#2 has no job: it is not started"


def test_a_live_job_is_running_or_parked_whatever_the_column(stranded):
    stranded.jobs.append({**_parked_row("2"), "state": "running", "attention": False})
    assert card_state.of(stranded.project, "2").kind == card_state.RUNNING
    stranded.jobs[0] = _parked_row("2")
    parked = card_state.of(stranded.project, "2")
    assert parked.kind == card_state.PARKED and parked.live and not parked.stranded
    assert parked.waiting_on == "a person"


def test_an_engine_that_could_not_be_asked_is_never_no_job(stranded, monkeypatch, caplog):
    monkeypatch.setattr(card_state, "running_jobs", lambda: None)
    with caplog.at_level("WARNING", logger="beeverforge.runtime.card_state"):
        state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.UNREADABLE and not state.stranded
    assert card_state.UNREAD in caplog.text


def _history(*events: tuple[str, dict, str]):
    from beeverforge.lifecycle.record import History, Row

    return History(rows=tuple(Row(card="2", seq=n, event_id=f"e{n}", event=event, by="x",
                                  facts=facts, after=after, ts="2026-12-08T10:00:00+00:00")
                              for n, (event, facts, after) in enumerate(events, start=1)))


def test_the_record_says_what_no_job_holds(stranded, monkeypatch):
    from beeverforge.runtime import endings

    # THE CARD AS IT READS NOW: a refinement holds only while it does (the one reading)
    now = endings.digest(stranded.tracker.get_ticket("2"))
    ended = {endings.ENDED: endings.stamp(endings.REFINEMENT, "the spec is missing", now)}
    monkeypatch.setattr(endings, "history_of", lambda project, card: _history(
        ("promoted", {}, "todo"), ("refused", ended, "backlog")))
    awaiting = card_state.of(stranded.project, "2")
    assert awaiting.kind == card_state.AWAITING_REFINEMENT and awaiting.stranded
    assert awaiting.why == "the spec is missing"
    # …and a card whose text changed since is no longer held by it: its last run ended, that is all
    ended[endings.ENDED] = endings.stamp(endings.REFINEMENT, "the spec is missing", "d1")
    assert card_state.of(stranded.project, "2").kind == card_state.ENDED

    skipped = {endings.ENDED: endings.stamp(endings.SKIPPED, "a person skipped it", "d1")}
    monkeypatch.setattr(endings, "history_of", lambda project, card: _history(
        ("parked", {}, "waiting_on_a_person"), ("skipped", skipped, "backlog")))
    assert card_state.of(stranded.project, "2").kind == card_state.ENDED

    monkeypatch.setattr(endings, "history_of", lambda project, card: _history(
        ("pr_opened", {}, "waiting_on_a_person"), ("merged", {}, "merged"),
        ("parked", {}, "merged")))
    merged = card_state.of(stranded.project, "2")
    assert merged.kind == card_state.MERGED and merged.started and not merged.stranded


def test_a_question_waiting_on_the_card_is_something_behind_it(stranded):
    from beeverforge.memory import store as loop_store
    from beeverforge.memory.ledger import CARD_QUESTION, open_loop

    loop_store.write(ROOM, [open_loop(CARD_QUESTION, "2", owner="techlead", about="q1",
                                      ts="2026-12-08T10:00:00+00:00")])
    state = card_state.of(stranded.project, "2")
    assert state.kind == card_state.ASKED and not state.stranded and not state.started


# ── the doors ask it ───────────────────────────────────────────────────────────────────────────

def test_retry_on_a_card_with_no_job_puts_it_back_in_the_queue_through_the_start_doors(stranded):
    out = _act("resume", floor=True, issue="2")
    assert out.ok, out.message
    assert "not parked" not in out.message
    assert "#2 has no job: it is not started" in out.message, out.message
    assert "Queued." in out.message, out.message
    assert _column(stranded, "2") == QUEUE


def test_send_back_to_work_writes_the_instruction_and_queues_it(stranded):
    out = _act("product_resume_parked", number="2",
               instruction="Use the March file as the source")
    assert out.ok, out.message
    assert "nothing to send back" not in out.message
    assert "Queued." in out.message, out.message
    body = stranded.tracker.get_ticket("2").raw
    assert "Instruction for the next attempt" in body and "Use the March file" in body
    assert _column(stranded, "2") == QUEUE


def test_a_retry_the_start_doors_refuse_says_their_reason_and_leaves_it_in_the_backlog(
        stranded, monkeypatch):
    from beeverforge.actions.catalog import _LiveWorld

    monkeypatch.setattr(_LiveWorld, "unchanged",
                        lambda self, card: "Not started: nothing on the card changed since.")
    out = _act("resume", floor=True, issue="2")
    assert not out.ok
    assert "Not started: nothing on the card changed since." in out.message, out.message
    assert _column(stranded, "2") == BACKLOG, "the card stays where nothing holds it"


def _pen(stranded, tmp_path):
    """The product role's real pen over the local row (the module `product_correct_split` and the
    role's `[[ESPERA]]` act write through)."""
    from tests.test_a_queue_on_jira_says_what_it_queued import _pen as pen

    return pen(stranded.project, tmp_path, tracker=stranded.tracker, board=stranded.board)


def test_a_waits_decision_on_a_card_with_no_job_is_recorded(stranded, tmp_path):
    """Live: "recording what it waits for" answered that the factory had picked the card up —
    nothing had. A card no job holds is not started: the decision is written, and the card first
    goes to the backlog where it belongs."""
    out = _pen(stranded, tmp_path).correct_split("2", actor=ADMIN, depends_on=[],
                                                because="it waits for nothing")
    assert out.ok, out.detail
    card = stranded.tracker.get_ticket("2")
    assert card.waits_decided is not None and card.depends_on == []
    assert _column(stranded, "2") == BACKLOG


def test_a_correction_of_a_card_a_live_job_holds_is_still_refused(stranded, tmp_path):
    stranded.jobs.append(_parked_row("2"))
    out = _pen(stranded, tmp_path).correct_split("2", actor=ADMIN, depends_on=[])
    assert not out.ok and "picked it up" in out.detail, out.detail
    assert _column(stranded, "2") == NEEDS_ACTION


def test_a_correction_of_a_merged_card_says_what_holds_it(stranded, tmp_path, monkeypatch):
    from beeverforge.runtime import endings

    monkeypatch.setattr(endings, "history_of", lambda project, card: _history(
        ("merged", {}, "merged"), ("parked", {}, "merged")))
    out = _pen(stranded, tmp_path).correct_split("2", actor=ADMIN, depends_on=[])
    assert not out.ok and "delivery is still to come" in out.detail, out.detail


def test_the_ask_to_queue_takes_a_card_no_job_holds(stranded):
    out = _act("product_ask_queue", card="2")
    assert out.ok and out.data["outcome"] == "queued", out.message
    assert _column(stranded, "2") == QUEUE


def test_the_ask_to_queue_refuses_a_card_a_live_job_holds_with_what_holds_it(stranded):
    stranded.jobs.append(_parked_row("2"))
    out = _act("product_ask_queue", card="2")
    assert out.data["outcome"] == "started", out.message
    assert "the job on #2 is stopped and waits on a person" in out.message, out.message
    assert _column(stranded, "2") == NEEDS_ACTION


# ── no card stays in a needs-action column with nothing behind it ──────────────────────────────

def test_the_operator_command_moves_every_stranded_card_and_says_why_once(stranded):
    from beeverforge.product.board import forget_board

    assert stranded.board.set_column(issue="3", issue_url="", name=NEEDS_ACTION) is True
    stranded.jobs.append(_parked_row("3"))
    forget_board(ROOM)

    # A DRY RUN FIRST (seen on a deployment): it lists, and writes nothing
    dry = _act("settle_stranded", floor=True)
    assert dry.ok and dry.data["applied"] is False and "a dry run" in dry.message, dry.message
    assert [c["ref"] for c in dry.data["moved"]] == ["2"] and _column(stranded, "2") == NEEDS_ACTION

    out = _act("settle_stranded", floor=True, apply=True)
    assert out.ok, out.message
    moved = {c["ref"]: c for c in out.data["moved"]}
    stays = {c["ref"]: c for c in out.data["stays"]}
    assert set(moved) == {"2"} and set(stays) == {"3"}, out.data
    assert moved["2"]["kind"] == card_state.NOT_STARTED and moved["2"]["column"] == BACKLOG
    assert "waits on a person" in stays["3"]["said"]
    assert _column(stranded, "2") == BACKLOG and _column(stranded, "3") == NEEDS_ACTION
    said = [c.body for c in stranded.tracker.comments("2")]
    assert sum("No job was behind this card" in b for b in said) == 1, said

    again = _act("settle_stranded", floor=True, apply=True)
    assert again.ok and again.data["moved"] == [], again.data
    assert sum("No job was behind this card" in c.body
               for c in stranded.tracker.comments("2")) == 1


def test_the_card_view_says_the_real_state_and_its_way_out(stranded):
    out = _act("product_board", card="2")
    shown = out.data["card"]
    assert shown["state"]["kind"] == card_state.NOT_STARTED
    assert shown["state"]["way_out"] == "queue", shown["state"]
    stranded.jobs.append(_parked_row("2"))
    shown = _act("product_board", card="2").data["card"]
    assert shown["state"]["kind"] == card_state.PARKED and shown["state"]["way_out"] == "answer"



# ── what was said on a card that never ended reaches its next run ──────────────────────────────

def _returned_at_start(project, ref: str) -> str:
    """What the old start check wrote: the card refused by the workflow — no ending. Its moment."""
    import time
    from datetime import UTC, datetime

    from beeverforge.lifecycle import record

    time.sleep(1.1)   # the thread's times are to the second
    at = datetime.now(UTC).isoformat(timespec="seconds")
    record.write(record.keyed_sink(), project.name, record.Row(
        card=ref, seq=1, event_id=f"returned-{ref}", event="refused", by="the workflow",
        after="waiting_on_a_person", ts=at))
    time.sleep(1.1)
    return at


def test_a_card_returned_at_start_hands_its_next_run_what_a_person_said_since(deployment):
    """Live: returned at start by a check that is no ending, a person's decision written as a
    comment, the card queued and run — the run was handed nothing, because the cut was "the last
    ending" and there was none. The cut is the card's last run now, and the comment reaches it."""
    from beeverforge.runtime import endings
    from beeverforge.runtime.temporal.activities import _said_since, _the_said_env

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "said before it ever ran", author=K7_ASKER)
    at = _returned_at_start(deployment, ref)
    decision = "use the records the two other cards delivered, and do not wait for the rest"
    tracker.say(ref, decision, author=K7_ASKER)

    said = _said_since(deployment, ref, tracker)
    assert [c["body"] for c in said] == [decision], "cut at the card's last run"
    assert decision in _the_said_env(said)["BEEVERFORGE_SAID_SINCE"]
    assert endings.since_the_last_run(endings.history_of(deployment, ref)) == at


def test_a_card_that_never_ran_hands_its_first_run_everything_people_said(deployment):
    from beeverforge.runtime import endings

    ref = _queued(deployment)
    tracker = _tracker(deployment)
    tracker.say(ref, "use the March file", author=K7_ASKER)
    got = endings.instruction_for(deployment, ref, tracker=tracker)
    assert [c["body"] for c in got] == ["use the March file"]


def test_send_back_to_the_queue_with_an_instruction_reaches_the_next_runs_brief(stranded):
    """The T1 control itself: the instruction is written on the card's text, which the next run
    reads whole (`ticket_brief`)."""
    from beeverforge.adapters.agent.base import AgentContext, ticket_brief

    out = _act("product_resume_parked", number="2",
               instruction="Use the March file as the source")
    assert out.ok, out.message
    ticket = stranded.tracker.get_ticket("2")
    assert "Use the March file as the source" in ticket_brief(AgentContext(ticket=ticket))


def test_the_board_read_says_whether_a_job_is_behind_a_needs_action_card(stranded):
    from beeverforge.product import board_view
    from beeverforge.product.board import forget_board

    assert stranded.board.set_column(issue="3", issue_url="", name=NEEDS_ACTION) is True
    forget_board(ROOM)
    jobs = [{**_parked_row("3")}]
    read = board_view.product_board(stranded.project, jobs=jobs, language="en")
    by_ref = {c["ref"]: c for c in read["columns"]["needs_action"]}
    assert by_ref["2"]["has_job"] is False and by_ref["3"]["has_job"] is True
    unread = board_view.product_board(stranded.project, jobs=None, language="en")
    assert all(c["has_job"] is None for c in unread["columns"]["needs_action"])


# ── an install without the engine's client ─────────────────────────────────────────────────────

def test_without_the_engines_client_a_cards_job_is_unread_never_a_crash(monkeypatch):
    """An install made without the runtime extra cannot list the engine's jobs: the engine's own
    reader answers None (`parked._jobs`, which says why in the log). Whether a job holds a card is
    then NOT KNOWN — None — never a ModuleNotFoundError; and a deployment with no engine at all
    still answers "no job", which is a fact."""
    from beeverforge.product import parked

    monkeypatch.setattr(parked, "_jobs", lambda: None)
    monkeypatch.setenv("TEMPORAL_ADDRESS", "engine.example:7233")
    assert card_state._engine_rows() is None
    for name in ("TEMPORAL_ADDRESS", "TEMPORAL_ENDPOINT"):
        monkeypatch.delenv(name, raising=False)
    assert card_state._engine_rows() == []


def test_without_the_engines_client_the_board_says_has_job_null_and_why(stranded, monkeypatch):
    """The board row, on an install without the runtime extra: the engine cannot be reached, the
    needs-action cards say `has_job: null`, and the read says why in words."""
    from beeverforge.actions import catalog

    async def no_client():
        raise ModuleNotFoundError("No module named 'temporalio'", name="temporalio")

    monkeypatch.setattr(catalog, "_connected", no_client)
    out = _act("product_board_columns")
    assert out.ok, out.message
    needs = out.data["columns"]["needs_action"]
    assert needs and all(c["has_job"] is None for c in needs), needs
    assert any("whether a job is behind" in g for g in out.data["gaps"]), out.data["gaps"]
