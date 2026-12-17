"""The time spent in the conversation with the product role is measured (#1017).

THE QUESTION THE CTO ASKED, in his words: the factory should read in the PO "the time it takes to
answer and the time it takes to analyse what I send it". The conversation kept the time of each
message and nothing else: neither how long the PO took to answer, nor how long the person took to
read and reply, was measured or shown.

WHAT IS HELD HERE, AGAINST CONVERSATIONS WHOSE TIMES ARE KNOWN (every second below is written in
the test, not measured by it):

  1. an answer's row says how long it took (`took_s`), from the person's message to the moment the
     reply was written; a person's row says how long after the PO's previous answer it came
     (`after_s`), `null` for the first message and when the previous line is the person's own;
  2. a row written before this change has neither, and every reader says UNKNOWN, never zero;
  3. one pause setting (`BEEVERFORGE_CONVERSATION_PAUSE_MINUTES`, 30): a person's gap above it is a
     pause and counts as nothing; the PO's answering time is always counted;
  4. `product_time` sums them per person and per UTC day or ISO week (Monday), says its rule in the
     reader's language, exports a CSV whose text is asserted whole, and shows each person only their
     own rows unless they are a product admin;
  5. `product_conversation_time` gives the conversation's header line, under the rules of reading
     the conversation;
  6. the `reply` frame and the history's turns carry `took_s`, declared in the event models.

THE CONVERSATIONS (UTC; Sunday 13 and Monday 14 December 2026 are a week boundary; the pause is 45
minutes; one of them is a shared room with two people in it):

  ana's own, Sunday:   09:00:00 ana asks · 09:00:42 PO (42 s) · 09:02:12 ana (90 s) · 09:03:02 PO
                       (50 s) · 09:48:02 ana (2,700 s: a PAUSE) · 09:48:32 PO (30 s)
  bruno's own, across  23:58:00 bruno · 23:58:20 PO (20 s) · 23:59:40 bruno (80 s) · 00:00:10 PO
  midnight:            (30 s, Monday) · 00:01:10 bruno (60 s) · 00:01:55 PO (45 s)
  the room, Monday:    07:59:00 ana and 07:59:30 PO, WRITTEN BEFORE THIS CHANGE (no durations) ·
                       08:00:00 ana (30 s after the old answer) · 08:00:15 PO (15 s) · 08:01:15
                       bruno (60 s) · 08:02:00 PO (45 s) · 08:02:30 ana (30 s) · 08:03:20 PO (50 s)
"""

from __future__ import annotations

import csv
import io
import logging
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.actions.base import Actor
from beeverforge.contracts.product import ProductConfig
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.memory import transcript
from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.registry import deployment_metrics_sink
from beeverforge.product.key import product_key

PAUSE_ENV = "BEEVERFORGE_CONVERSATION_PAUSE_MINUTES"
ANA_OWN, BRUNO_OWN, ROOM = "person:ana", "person:bruno", "books"


def at(day: int, h: int, m: int, s: int = 0) -> datetime:
    return datetime(2026, 12, day, h, m, s, tzinfo=UTC)


@pytest.fixture
def books(monkeypatch, tmp_path) -> Project:
    """The open distribution's store in a file of this test's own, and one registered product."""
    from beeverforge.registry import ProjectRegistry

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv(PAUSE_ENV, raising=False)
    project = Project(name="books", repo_path="/work/books", language="en",
                      tracker=ProviderRef(kind="local", repo="books", options={}),
                      product=ProductConfig(docs_repo="acme/books-docs", admins=["ana"],
                                            agent_name="Nina"))
    ProjectRegistry().add(project)
    return project


def _person(project, thread, who, when, mid, text="a question"):
    return transcript.record(project, thread=thread, role="person", text=text, actor=who,
                             message_id=mid, at=when.isoformat())


def _po(project, thread, when, answers, received, text="an answer"):
    return transcript.record(project, thread=thread, role="agent", text=text,
                             in_reply_to=answers, at=when.isoformat(), received=received)


def _exchange(project, thread, who, asked, answered, mid):
    """One message and its answer; returns the answer's moment."""
    ts = _person(project, thread, who, asked, mid)
    _po(project, thread, answered, mid, ts)
    return answered


def _old(project, thread, role, when, *, mid="", who="", answers=""):
    """A row exactly as it was written before this change: no `took_s`, no `after_s`."""
    extra = {"text": "from before", "actor": who, "channel": "", "product": product_key(project)}
    if mid:
        extra["id"] = mid
    if answers:
        extra["in_reply_to"] = answers
    deployment_metrics_sink().record(MetricRecord(project=product_key(project), ticket=thread,
                                                  ts=when.isoformat(), kind=transcript.TRANSCRIPT_KIND,
                                                  role=role, extra=extra))


@pytest.fixture
def recorded(books):
    """The three conversations above, written through the real `record`."""
    _exchange(books, ANA_OWN, "ana", at(13, 9, 0, 0), at(13, 9, 0, 42), "a1")
    _exchange(books, ANA_OWN, "ana", at(13, 9, 2, 12), at(13, 9, 3, 2), "a2")
    _exchange(books, ANA_OWN, "ana", at(13, 9, 48, 2), at(13, 9, 48, 32), "a3")

    _exchange(books, BRUNO_OWN, "bruno", at(13, 23, 58, 0), at(13, 23, 58, 20), "b1")
    _exchange(books, BRUNO_OWN, "bruno", at(13, 23, 59, 40), at(14, 0, 0, 10), "b2")
    _exchange(books, BRUNO_OWN, "bruno", at(14, 0, 1, 10), at(14, 0, 1, 55), "b3")

    _old(books, ROOM, "person", at(14, 7, 59, 0), mid="old1", who="ana")
    _old(books, ROOM, "agent", at(14, 7, 59, 30), answers="old1")
    _exchange(books, ROOM, "ana", at(14, 8, 0, 0), at(14, 8, 0, 15), "r1")
    _exchange(books, ROOM, "bruno", at(14, 8, 1, 15), at(14, 8, 2, 0), "r2")
    _exchange(books, ROOM, "ana", at(14, 8, 2, 30), at(14, 8, 3, 20), "r3")
    return books


def _rows_of(project, thread):
    found, _full = transcript.rows(project)
    return [r for r in found if r["ticket"] == thread]


async def _as(who, row, **params):
    by = Actor(id=who, via="panel", conversation=f"person:{who}", scopes=frozenset({"product"}))
    return await actions.perform(row, by=by, project="books", **params)


@pytest.fixture(autouse=True)
def _the_module(monkeypatch, books):
    """The catalogue's product module is not what these reads are about."""
    monkeypatch.setattr(catalog, "_product_module",
                        lambda name, **kw: (SimpleNamespace(project=books), books, None))


# ── 1. each answer says how long it took; each message how long after the answer it came ───────

def test_each_answer_says_how_long_it_took(recorded):
    took = [r["extra"]["took_s"] for r in _rows_of(recorded, ANA_OWN) if r["role"] == "agent"]
    assert took == [42, 50, 30]
    took = [r["extra"]["took_s"] for r in _rows_of(recorded, BRUNO_OWN) if r["role"] == "agent"]
    assert took == [20, 30, 45]
    took = [r["extra"]["took_s"] for r in _rows_of(recorded, ROOM)
            if r["role"] == "agent" and "took_s" in r["extra"]]
    assert took == [15, 45, 50]


def test_each_message_says_how_long_after_the_answer_it_came_and_the_first_says_null(recorded):
    waits = [r["extra"]["after_s"] for r in _rows_of(recorded, ANA_OWN) if r["role"] == "person"]
    assert waits == [None, 90, 2700]
    waits = [r["extra"]["after_s"] for r in _rows_of(recorded, BRUNO_OWN) if r["role"] == "person"]
    assert waits == [None, 80, 60]
    waits = [r["extra"]["after_s"] for r in _rows_of(recorded, ROOM)
             if r["role"] == "person" and "after_s" in r["extra"]]
    assert waits == [30, 60, 30], "in a room, after the PO's answer to whoever it answered"


def test_the_first_message_is_known_to_be_first_and_not_unknown(recorded):
    first = next(r for r in _rows_of(recorded, ANA_OWN) if r["role"] == "person")
    assert "after_s" in first["extra"] and first["extra"]["after_s"] is None


def test_a_message_that_follows_the_persons_own_has_no_wait(books):
    _person(books, ANA_OWN, "ana", at(13, 9, 0, 0), "m1")
    _person(books, ANA_OWN, "ana", at(13, 9, 0, 20), "m2")
    waits = [r["extra"]["after_s"] for r in _rows_of(books, ANA_OWN)]
    assert waits == [None, None]


def test_a_retried_message_is_one_row_with_the_same_wait(books):
    _exchange(books, ANA_OWN, "ana", at(13, 9, 0, 0), at(13, 9, 0, 40), "m1")
    _person(books, ANA_OWN, "ana", at(13, 9, 1, 0), "m2")
    _person(books, ANA_OWN, "ana", at(13, 9, 1, 0), "m2")
    mine = [r for r in _rows_of(books, ANA_OWN) if r["role"] == "person"]
    assert [r["extra"]["after_s"] for r in mine] == [None, 20]


def test_a_reply_written_without_the_message_it_answers_carries_no_duration(books, caplog):
    ts = _po(books, ANA_OWN, at(13, 9, 0, 42), "m1", "")
    assert ts
    assert "took_s" not in _rows_of(books, ANA_OWN)[0]["extra"]


def test_a_duration_that_cannot_be_read_is_logged_and_left_out(books, caplog):
    caplog.set_level(logging.WARNING)
    _po(books, ANA_OWN, at(13, 9, 0, 42), "m1", "not a time")
    assert "took_s" not in _rows_of(books, ANA_OWN)[0]["extra"]
    assert "could not measure how long the answer took" in caplog.text


def test_a_reply_said_before_the_message_it_answers_is_not_measured_as_negative(books, caplog):
    caplog.set_level(logging.WARNING)
    _po(books, ANA_OWN, at(13, 9, 0, 0), "m1", at(13, 9, 5, 0).isoformat())
    assert "took_s" not in _rows_of(books, ANA_OWN)[0]["extra"]
    assert "before the message it answers" in caplog.text


# ── the engine records the two durations where it records the turn ──────────────────────────────

class _Clock:
    """The transcript's clock, advanced by the test."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _module():
    from beeverforge.product.role import ProductAnswer

    class Module:
        def settle_acceptance(self, text):
            return None

        def confirmed(self, reply, *, proposal):
            return "neither"

        def close_decisions_answered(self, *, channel=""):
            return 0

        def context(self, **_kw):
            from beeverforge.product.corpus import Corpus

            return SimpleNamespace(available=True, reason="", corpus=Corpus())

        def answer(self, question, *, context="", conversation="", pending=""):
            clock.now = clock.now + timedelta(seconds=37)
            return ProductAnswer(ok=True, text="an answer")

        def draft(self, request, *, asked_by=""):
            return ProductAnswer(ok=False, error="nothing to draft")

        def release(self):
            return None

    clock = _Clock(at(13, 9, 0, 0))
    return Module(), clock


def test_a_turn_records_how_long_it_took_from_the_message_to_the_written_reply(books, monkeypatch):
    from beeverforge.product import engine

    module, clock = _module()
    monkeypatch.setattr(transcript, "clock", clock)
    monkeypatch.setattr(engine, "_with_elsewhere", lambda project, conversation, *a, **k:
                        conversation)
    message = engine.Message(id="m1", project="books", conversation=ANA_OWN, room="",
                             speaker="ana", text="what is the status of the late fees?",
                             at=at(13, 9, 0, 0).isoformat())

    replies = engine.turn(books, message, module=module)

    assert replies and replies[-1].took_s == 37
    answer = next(r for r in _rows_of(books, ANA_OWN) if r["role"] == "agent")
    assert answer["extra"]["took_s"] == 37
    assert answer["extra"]["in_reply_to"] == "m1"


def test_a_read_that_needs_no_turn_is_measured_too(books, monkeypatch):
    from beeverforge.product import engine

    module, clock = _module()
    monkeypatch.setattr(transcript, "clock", clock)
    monkeypatch.setattr(engine, "reads_only", lambda text: True)
    monkeypatch.setattr(engine, "intents", lambda ex: (
        setattr(clock, "now", clock.now + timedelta(seconds=3)) or engine.Reply(text="the board")))
    message = engine.Message(id="m1", project="books", conversation=ANA_OWN, room="",
                             speaker="ana", text="show the board", at=at(13, 9, 0, 0).isoformat())

    replies = engine.fast(books, message, module=module)

    assert replies[-1].took_s == 3
    assert [r["extra"]["took_s"] for r in _rows_of(books, ANA_OWN) if r["role"] == "agent"] == [3]


class _Ticking:
    """A clock that moves five seconds every time it is read."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        said, self.now = self.now, self.now + timedelta(seconds=5)
        return said


def _stopped(books, monkeypatch):
    from beeverforge.product import engine

    monkeypatch.setattr(transcript, "clock", _Ticking(at(13, 9, 0, 55)))
    message = engine.Message(id="m1", project="books", conversation=ANA_OWN, room="",
                             speaker="ana", text="a long question", at=at(13, 9, 0, 0).isoformat())
    ts = _person(books, ANA_OWN, "ana", at(13, 9, 0, 0), "m1")
    return engine.stopped_replies(books, message, shown="part of it", received=ts)


def test_a_stopped_turn_says_how_long_each_of_its_lines_took_and_the_last_is_the_answer(
        books, monkeypatch):
    said = _stopped(books, monkeypatch)

    assert [r.took_s for r in said] == [55, 60]
    answers = [r for r in _rows_of(books, ANA_OWN) if r["role"] == "agent"]
    assert [r["extra"]["took_s"] for r in answers] == [55, 60]


async def test_a_stopped_turn_is_one_answer_measured_by_its_last_line(books, monkeypatch):
    _stopped(books, monkeypatch)

    out = await _as("ana", "product_time", period="day")

    assert _figures(out.data)[("2026-12-13", "ana")] == (60, 0, 1, 0, 0)


# ── 3. the pause rule ───────────────────────────────────────────────────────────────────────────

def test_the_pause_is_thirty_minutes_unless_the_operator_says_otherwise(monkeypatch):
    from beeverforge.product import time_spent

    monkeypatch.delenv(PAUSE_ENV, raising=False)
    assert time_spent.pause_minutes() == 30
    monkeypatch.setenv(PAUSE_ENV, "45")
    assert time_spent.pause_minutes() == 45


def test_a_pause_that_is_not_a_positive_whole_number_is_said_once_and_read_as_the_default(
        monkeypatch, caplog):
    from beeverforge.product import time_spent

    caplog.set_level(logging.WARNING)
    monkeypatch.setenv(PAUSE_ENV, "half an hour")
    assert time_spent.pause_minutes() == 30
    assert time_spent.pause_minutes() == 30
    assert caplog.text.count(PAUSE_ENV) == 1


# ── 4. the read ─────────────────────────────────────────────────────────────────────────────────

def _figures(data):
    return {(r["period_start"], r["person"]): (r["po_answering_s"], r["person_time_s"],
                                               r["answers"], r["messages"], r["paused"])
            for r in data["rows"]}


async def test_the_days_are_summed_per_person_and_a_paused_message_counts_for_nothing(recorded):
    out = await _as("ana", "product_time", period="day")
    assert out.ok, out.message
    assert _figures(out.data) == {
        ("2026-12-13", "ana"): (122, 90, 3, 2, 1),
        ("2026-12-13", "bruno"): (20, 80, 1, 1, 0),
        ("2026-12-14", "ana"): (65, 60, 2, 2, 0),
        ("2026-12-14", "bruno"): (120, 120, 3, 2, 0),
    }
    assert out.data["totals"] == {"po_answering_s": 327, "person_time_s": 350, "answers": 9,
                                  "messages": 7, "paused": 1}


async def test_the_weeks_start_on_monday_so_sunday_and_monday_are_two_weeks(recorded):
    out = await _as("ana", "product_time", period="week")
    assert _figures(out.data) == {
        ("2026-12-07", "ana"): (122, 90, 3, 2, 1),
        ("2026-12-07", "bruno"): (20, 80, 1, 1, 0),
        ("2026-12-14", "ana"): (65, 60, 2, 2, 0),
        ("2026-12-14", "bruno"): (120, 120, 3, 2, 0),
    }


async def test_an_answer_belongs_to_the_day_it_was_written_even_when_the_question_was_the_day_before(
        recorded):
    out = await _as("ana", "product_time", period="day", person="bruno")
    assert _figures(out.data)[("2026-12-14", "bruno")][0] == 120, "00:00:10 is Monday's"
    assert _figures(out.data)[("2026-12-13", "bruno")][0] == 20


async def test_the_rows_that_came_before_the_change_are_unknown_and_not_counted_as_zero(recorded):
    out = await _as("ana", "product_time", period="day")
    assert out.data["unknown"] == {"answers": 1, "messages": 1}
    # the old answer and the old message add nothing to any figure
    assert out.data["totals"]["answers"] == 9 and out.data["totals"]["messages"] == 7


async def test_the_rule_is_stated_in_the_output_in_the_readers_language(recorded):
    out = await _as("ana", "product_time", period="day")
    rule = out.data["rule"]
    assert rule["pause_minutes"] == 30
    says = rule["says"]
    assert "30 minutes" in says and "UTC" in says and "Monday" in says and "pause" in says


async def test_a_longer_pause_setting_counts_the_forty_five_minute_gap(recorded, monkeypatch):
    monkeypatch.setenv(PAUSE_ENV, "60")
    out = await _as("ana", "product_time", period="day")
    assert _figures(out.data)[("2026-12-13", "ana")] == (122, 2790, 3, 2, 0)
    assert out.data["rule"]["pause_minutes"] == 60


async def test_a_gap_exactly_at_the_threshold_is_counted_and_one_second_over_is_a_pause(books):
    _exchange(books, ANA_OWN, "ana", at(13, 9, 0, 0), at(13, 9, 0, 10), "a1")
    _exchange(books, ANA_OWN, "ana", at(13, 9, 30, 10), at(13, 9, 30, 20), "a2")      # 1,800 s
    _exchange(books, ANA_OWN, "ana", at(13, 10, 0, 21), at(13, 10, 0, 30), "a3")      # 1,801 s
    out = await _as("ana", "product_time", period="day")
    assert _figures(out.data)[("2026-12-13", "ana")] == (29, 1800, 3, 2, 1)


async def test_since_and_until_cut_the_figures_and_an_until_date_includes_its_day(recorded):
    out = await _as("ana", "product_time", period="day", since="2026-12-14")
    assert {k[0] for k in _figures(out.data)} == {"2026-12-14"}
    out = await _as("ana", "product_time", period="day", until="2026-12-13")
    assert {k[0] for k in _figures(out.data)} == {"2026-12-13"}


async def test_a_period_nobody_knows_is_refused_and_so_is_a_date_nobody_can_read(recorded):
    bad = await _as("ana", "product_time", period="fortnight")
    assert not bad.ok and bad.code == actions.INVALID
    bad = await _as("ana", "product_time", since="yesterday-ish")
    assert not bad.ok and bad.code == actions.INVALID
    bad = await _as("ana", "product_time", format="xml")
    assert not bad.ok and bad.code == actions.INVALID


async def test_the_display_name_is_the_peoples_when_the_store_knows_one(recorded, monkeypatch):
    from beeverforge.product import engine

    monkeypatch.setattr(engine, "_name_of", lambda user: {"ana": "Ana Souza"}.get(user, ""))
    out = await _as("ana", "product_time", period="week")
    shown = {r["person"]: r["display"] for r in out.data["rows"]}
    assert shown == {"ana": "Ana Souza", "bruno": "bruno"}


# ── the export ──────────────────────────────────────────────────────────────────────────────────

EXPECTED_CSV = (
    "period,period_start,person,display,po_answering_s,person_time_s,answers,messages,paused\n"
    "day,2026-12-13,ana,ana,122,90,3,2,1\n"
    "day,2026-12-13,bruno,bruno,20,80,1,1,0\n"
    "day,2026-12-14,ana,ana,65,60,2,2,0\n"
    "day,2026-12-14,bruno,bruno,120,120,3,2,0\n")


async def test_the_csv_is_the_figures_exactly(recorded):
    out = await _as("ana", "product_time", period="day", format="csv")
    assert out.ok, out.message
    assert out.data["csv"] == EXPECTED_CSV


async def test_the_csv_of_the_weeks(recorded):
    out = await _as("ana", "product_time", period="week", format="csv")
    assert out.data["csv"].splitlines()[1:] == [
        "week,2026-12-07,ana,ana,122,90,3,2,1", "week,2026-12-07,bruno,bruno,20,80,1,1,0",
        "week,2026-12-14,ana,ana,65,60,2,2,0", "week,2026-12-14,bruno,bruno,120,120,3,2,0"]


async def test_the_csv_is_one_that_a_spreadsheet_reads_back_to_the_same_numbers(recorded):
    out = await _as("ana", "product_time", period="day", format="csv")
    read = list(csv.DictReader(io.StringIO(out.data["csv"])))
    assert sum(float(r["po_answering_s"]) for r in read) == out.data["totals"]["po_answering_s"]
    assert sum(float(r["person_time_s"]) for r in read) == out.data["totals"]["person_time_s"]


async def test_a_name_that_a_spreadsheet_would_run_as_a_formula_is_written_as_text(
        recorded, monkeypatch):
    from beeverforge.product import engine

    monkeypatch.setattr(engine, "_name_of", lambda user: "=HYPERLINK(1)" if user == "bruno" else "")
    out = await _as("ana", "product_time", period="day", format="csv")
    assert "'=HYPERLINK(1)" in out.data["csv"] and ",=HYPERLINK" not in out.data["csv"]


async def test_without_the_csv_format_there_is_no_csv(recorded):
    out = await _as("ana", "product_time", period="day")
    assert "csv" not in out.data


# ── who may read it ─────────────────────────────────────────────────────────────────────────────

async def test_a_product_admin_reads_everybody_and_may_ask_for_one_person(recorded):
    everyone = await _as("ana", "product_time", period="day")
    assert {r["person"] for r in everyone.data["rows"]} == {"ana", "bruno"}
    one = await _as("ana", "product_time", period="day", person="bruno")
    assert {r["person"] for r in one.data["rows"]} == {"bruno"}


async def test_a_person_who_is_not_an_admin_reads_only_their_own_rows(recorded):
    out = await _as("bruno", "product_time", period="day")
    assert out.ok
    assert {r["person"] for r in out.data["rows"]} == {"bruno"}
    assert out.data["totals"] == {"po_answering_s": 140, "person_time_s": 200, "answers": 4,
                                  "messages": 3, "paused": 0}


async def test_asking_for_somebody_else_as_a_person_shows_nothing_of_theirs(recorded):
    out = await _as("bruno", "product_time", period="day", person="ana")
    assert out.ok and out.data["rows"] == []
    assert out.data["totals"]["answers"] == 0 and out.data["unknown"] == {"answers": 0,
                                                                          "messages": 0}
    out = await _as("bruno", "product_time", period="day", format="csv", person="ana")
    assert out.data["csv"].count("\n") == 1, "the header and no row"


async def test_a_person_the_product_does_not_know_reads_nothing(recorded):
    out = await _as("carla", "product_time", period="day")
    assert out.ok and out.data["rows"] == []


def test_the_row_is_a_read_of_the_product_area_open_to_any_person():
    spec = catalog.CATALOG["product_time"]
    assert spec.scope == "product" and spec.needs_admin is False and spec.needs_code is False
    assert set(spec.optional) >= {"period", "since", "until", "person", "format"}
    assert spec.required == ("project",)
    spec = catalog.CATALOG["product_conversation_time"]
    assert spec.scope == "product" and spec.needs_admin is False
    assert set(spec.optional) == {"session", "thread"}


# ── 5. the conversation's header line ───────────────────────────────────────────────────────────

async def test_the_header_line_of_a_private_conversation(recorded):
    out = await _as("ana", "product_conversation_time", session="")
    assert out.ok, out.message
    assert out.data["answers"] == 3 and out.data["messages"] == 2 and out.data["paused"] == 1
    assert out.data["po_answered_avg_s"] == 40.67, "(42 + 50 + 30) / 3"
    assert out.data["person_replied_avg_s"] == 90.0, "the paused 2,700 s is not in the average"


async def test_the_header_line_of_the_room_says_what_was_measured_of_it(recorded):
    out = await _as("ana", "product_conversation_time", thread=ROOM)
    assert out.ok, out.message
    d = out.data
    assert (d["answers"], d["messages"], d["paused"]) == (3, 3, 0)
    assert d["po_answered_avg_s"] == pytest.approx(36.67, abs=0.01)
    assert d["person_replied_avg_s"] == pytest.approx(40.0)


async def test_a_conversation_with_nothing_measured_has_no_averages_and_not_zero(books):
    _old(books, ANA_OWN, "person", at(13, 9, 0, 0), mid="o1", who="ana")
    _old(books, ANA_OWN, "agent", at(13, 9, 0, 30), answers="o1")
    out = await _as("ana", "product_conversation_time", session="")
    assert out.data["po_answered_avg_s"] is None and out.data["person_replied_avg_s"] is None
    assert out.data["answers"] == 0 and out.data["messages"] == 0


async def test_somebody_elses_private_conversation_is_not_found_by_another_person(recorded):
    out = await _as("bruno", "product_conversation_time", thread=ANA_OWN)
    assert not out.ok and out.code in (actions.NOT_FOUND, actions.DENIED)


async def test_a_session_of_ones_own_is_the_only_private_one_a_person_may_name(recorded):
    out = await _as("bruno", "product_conversation_time", session="!!")
    assert not out.ok and out.code == actions.INVALID


# ── 6. the frames carry took_s ──────────────────────────────────────────────────────────────────

def test_the_reply_frame_carries_how_long_the_answer_took():
    from beeverforge.api.product_chat import Subscriber, frames_of

    sub = Subscriber(person="ana", own="person:ana", product="books", project="books",
                     conversation="person:ana", may_read_room=True, frames=None)
    entry = {"seq": 3, "type": "reply", "final": True,
             "replies": [{"text": "an answer", "kind": "answer", "in_reply_to": "m1",
                          "took_s": 37.5}, {"text": "another", "kind": "answer",
                                            "in_reply_to": "m1"}]}
    frames = frames_of(entry, sub)
    assert [f["took_s"] for f in frames] == [37.5, None]


def test_the_frame_models_declare_took_s_and_the_committed_schema_says_so():
    from beeverforge.api import events

    reply = events.ReplyData(seq=1, id="1.0", text="x", type="answer", in_reply_to="m1",
                             options=None, proposal=None, batch=None, final=True, took_s=12.5,
                             filed=[], performed=[])
    assert reply.took_s == 12.5
    unmeasured = events.ReplyData(seq=1, id="1.0", text="x", type="answer", in_reply_to="m1",
                                  options=None, proposal=None, batch=None, final=True,
                                  took_s=None, filed=[], performed=[])
    assert unmeasured.took_s is None, "unknown is null"
    shown = events.schema()["$defs"]
    for name in ("ReplyData", "Turn"):
        assert "took_s" in shown[name]["properties"]
        assert "took_s" in shown[name]["required"], "every frame writes it, so it is required"
        assert {"type": "null"} in shown[name]["properties"]["took_s"]["anyOf"]


def test_the_history_turns_carry_took_s_for_the_answers_and_null_for_the_rest(recorded):
    from beeverforge.api.product_chat import _history

    turns, _before = _history(recorded, ANA_OWN, "ana")
    assert [t["took_s"] for t in turns if t["role"] == "agent"] == [42, 50, 30]
    assert all(t["took_s"] is None for t in turns if t["role"] == "person")
    old = [t for t in _history(recorded, ROOM, "ana")[0] if t["text"] == "from before"]
    assert [t["took_s"] for t in old] == [None, None], "unknown is null, never zero"


# ── the rule, in three voices ───────────────────────────────────────────────────────────────────

def test_the_rule_is_said_in_every_voice_the_platform_speaks():
    from beeverforge.product import voice

    said = {lang: voice.time_rule(minutes=30, language=lang) for lang in ("en", "pt-BR", "pt-PT")}
    assert len(set(said.values())) == 3, "each voice has its own sentence"
    assert all("30" in s for s in said.values())
    assert "pausa" in said["pt-BR"] and "pausa" in said["pt-PT"] and "pause" in said["en"]
    assert "UTC" in said["en"]
    assert "segunda-feira" in said["pt-BR"] and "Monday" in said["en"]


# ── what a spreadsheet may run, and what the rule says of a room ───────────────────────────────

@pytest.mark.parametrize("risky", ["=1+1", "+1", "-1", "@SUM(A1)", "\t=1+1", "\r=1+1", "\n=1+1"])
def test_a_name_that_a_spreadsheet_would_run_is_written_with_a_quote_before_it(risky):
    """A leading tab or carriage return is read by spreadsheets as the start of a formula too:
    `=`, `+`, `-` and `@` alone left the other two open."""
    from beeverforge.product import time_spent

    cell = time_spent._cell(risky)

    assert cell.startswith("'"), repr(cell)
    assert cell[1:] == risky


@pytest.mark.parametrize("plain", ["ana", "Ana Silva", "12", "a=b", "x\ty"])
def test_a_plain_name_is_not_quoted(plain):
    from beeverforge.product import time_spent

    assert time_spent._cell(plain) == plain


@pytest.mark.parametrize("language", ["en", "pt-BR", "pt-PT"])
def test_the_rule_says_a_wait_in_a_room_is_counted_to_whoever_writes_next(language):
    """`_since_the_answer` credits a wait in a room to the person who writes next: the sentence
    that states the rule says so, in each voice."""
    from beeverforge.product import voice

    said = voice.time_rule(minutes=30, language=language)

    key = {"en": "room", "pt-BR": "sala", "pt-PT": "sala"}[language]
    assert key in said and ("next" in said or "seguir" in said)
