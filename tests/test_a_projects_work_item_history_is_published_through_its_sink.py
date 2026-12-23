"""A deployment publishes each project's work-item history through its metrics/event sink (#934).

WHAT WAS MISSING: a consumer that wants to chart how a project is going (items opened and closed
per week, their labels and parents, how long each stayed open) could only page through the
tracker itself, with the deployment's credentials or its own, sharing the tracker's rate budget
with the running jobs — and a file board has no history to ask for at all. The deployment already
knows how to read every tracker and already has a sink. The history now goes through it.

WHAT IS HELD HERE, with a fake clock, a fake sink and a fake tracker that has a rate budget (no
test waits on real time):
  · an unchanged project publishes nothing; one changed item publishes that one item;
  · each published item carries a content hash, and an item whose hash equals the last one
    published publishes nothing;
  · a backfill larger than the budget spans rounds, never reads more pages in a round than the
    budget allows, and says from which moment its history is complete until it is complete;
  · an item reopened publishes again with its closing moment absent;
  · a project that could not be read publishes a marker, never an empty history — and an empty
    project publishes an empty, readable history;
  · a sink without the capability is given nothing, and the tracker is not even read;
  · a publication the sink did not take is read and offered again next round;
  · the shipped SQLite store takes the publication and gives it back;
  · the read is its own, on its own schedule: the poller's pickup read is unchanged.
"""

from __future__ import annotations

import ast
import asyncio
import inspect
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beeverforge.adapters.tracker.base import (
    NOT_REPORTED,
    Budget,
    BudgetUnreadable,
    WorkItem,
    WorkItemPage,
)
from beeverforge.observability import publication, work_history
from beeverforge.observability.publication import Publication
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
T0 = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


class Clock:
    """Time that moves only when the test says so."""

    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def tick(self, minutes: int = 60) -> None:
        self.now += timedelta(minutes=minutes)


class Sink:
    """A sink that takes work history and remembers every publication it was given."""

    def __init__(self, *, lands: bool = True) -> None:
        self.given: list[Publication] = []
        self.lands = lands

    def takes(self, model: str) -> bool:
        return model == work_history.MODEL

    def publish(self, pub: Publication) -> bool:
        self.given.append(pub)
        return self.lands

    def rows(self) -> list:
        return [row for pub in self.given for row in pub.rows]


class PlainSink:
    """A sink from before this capability existed: it records metrics, nothing else."""

    def __init__(self) -> None:
        self.records: list = []

    def record(self, rec) -> bool:
        self.records.append(rec)
        return True


class Tracker:
    """A tracker whose items are read newest-updated first, a page at a time, against a budget
    of pages that refills when the test says so."""

    def __init__(self, items: list[WorkItem], *, budget: int | None = None) -> None:
        self.items = {i.ref: i for i in items}
        self.budget_left = budget
        self.pages_read = 0
        self.unreadable = False
        #: the page number (1-based, counted over the tracker's life) from which reads fail
        self.fails_from: int | None = None
        self.asked: list[dict] = []

    def budget(self):
        if self.budget_left is None:
            return NOT_REPORTED
        return Budget(remaining=self.budget_left, limit=100, floor=0, vendor="fake")

    def work_items(self, *, updated_since: str = "", cursor: str = "",
                   page_size: int = 50) -> WorkItemPage | None:
        self.asked.append({"since": updated_since, "cursor": cursor, "size": page_size})
        if self.budget_left is not None:
            assert self.budget_left > 0, "a page was read with no budget left for it"
            self.budget_left -= 1
        self.pages_read += 1
        if self.unreadable or (self.fails_from is not None and self.pages_read >= self.fails_from):
            return None
        ordered = sorted((i for i in self.items.values()
                          if not updated_since or i.updated_at >= updated_since),
                         key=lambda i: (i.updated_at, i.ref), reverse=True)
        start = int(cursor or 0)
        page = ordered[start:start + page_size]
        more = start + page_size < len(ordered)
        return WorkItemPage(items=page, cursor=str(start + page_size) if more else "")

    def change(self, ref: str, **fields) -> None:
        self.items[ref] = self.items[ref].model_copy(update=fields)


def _item(n: int, *, updated: int | None = None, **fields) -> WorkItem:
    stamp = (T0 - timedelta(days=400) + timedelta(hours=updated if updated is not None else n))
    return WorkItem(ref=str(n), state="open", type="Task", labels=["web"],
                    opened_at=(T0 - timedelta(days=500)).isoformat(),
                    updated_at=stamp.isoformat(), **fields)


def _round(tracker, sink, clock, state: Path, **kw):
    kw.setdefault("page_size", 5)
    kw.setdefault("max_pages", 10)
    return work_history.publish_round("acme", tracker=tracker, sink=sink, clock=clock,
                                      state_path=state, **kw)


@pytest.fixture
def state(tmp_path) -> Path:
    return tmp_path / "work-history.json"


# ── the hash guard ───────────────────────────────────────────────────────────────────────────────


def test_an_unchanged_project_publishes_nothing(state):
    tracker, sink, clock = Tracker([_item(n) for n in range(1, 4)]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    assert len(sink.rows()) == 3

    clock.tick()
    _round(tracker, sink, clock, state)

    assert len(sink.given) == 1, [p.model_dump() for p in sink.given[1:]]


def test_one_changed_item_publishes_that_item_and_nothing_else(state):
    tracker, sink, clock = Tracker([_item(n) for n in range(1, 6)]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    sink.given.clear()

    clock.tick()
    tracker.change("3", labels=["web", "urgent"], updated_at=clock().isoformat())
    _round(tracker, sink, clock, state)

    assert [r.key for r in sink.rows()] == ["3"]
    assert sink.rows()[0].body["labels"] == ["web", "urgent"]


def test_each_published_item_carries_the_hash_of_what_it_says(state):
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    _round(tracker, sink, clock, state)

    row = sink.rows()[0]
    assert row.hash == publication.content_hash(row.body)
    assert row.body["ref"] == "1"


def test_an_update_that_changes_no_published_field_publishes_nothing(state):
    """A comment moves an item's update time and nothing a consumer charts: the hash is over what
    is published, so the item is not published again."""
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    clock.tick()
    tracker.change("1", updated_at=clock().isoformat())

    _round(tracker, sink, clock, state)

    assert len(sink.given) == 1


def test_moving_an_item_to_another_release_republishes_it_and_nothing_else_does(state):
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    assert "release" not in sink.rows()[0].body
    sink.given.clear()

    clock.tick()
    tracker.change("1", release="2027 Q1", updated_at=clock().isoformat())
    _round(tracker, sink, clock, state)

    assert [r.key for r in sink.given[-1].rows] == ["1"]
    assert sink.rows()[-1].body["release"] == "2027 Q1"
    sink.given.clear()
    clock.tick()
    tracker.change("1", updated_at=clock().isoformat())
    _round(tracker, sink, clock, state)
    assert sink.given == [], "an update that changes no published field, release included, publishes nothing"


# ── paging within the budget, and the backfill across rounds ─────────────────────────────────────


def test_a_backfill_larger_than_the_budget_spans_rounds_and_never_exceeds_it(state):
    tracker = Tracker([_item(n) for n in range(1, 48)], budget=3)   # 10 pages of 5
    sink, clock = Sink(), Clock()
    per_round, complete_from = [], []
    for _ in range(6):
        before = tracker.pages_read
        _round(tracker, sink, clock, state)
        per_round.append(tracker.pages_read - before)
        header = sink.given[-1].meta if sink.given else {}
        complete_from.append(header.get("complete_from"))
        tracker.budget_left = 3       # the vendor's window refills
        clock.tick()

    assert per_round[:4] == [3, 3, 3, 1], per_round
    assert per_round[4:] == [1, 1], "a round after the backfill is one incremental page"
    assert sorted({r.key for r in sink.rows()}, key=int) == [str(n) for n in range(1, 48)]
    # until the backfill ends the publication says from which moment the history is complete,
    # and that moment moves back as older pages arrive
    froms = [f for f in complete_from[:3]]
    assert all(froms) and froms == sorted(froms, reverse=True), complete_from
    # the oldest item each round had read: 15, 30 and 45 items into the backfill
    assert froms == [tracker.items[r].updated_at for r in ("33", "18", "3")], froms
    # and once it reached the end, it says the history is complete
    assert sink.given[3].meta.get("complete") is True
    assert "complete_from" not in sink.given[3].meta


def test_a_round_reads_no_page_when_the_budget_has_nothing_to_spare(state):
    tracker = Tracker([_item(n) for n in range(1, 4)], budget=0)
    sink = Sink()

    _round(tracker, sink, Clock(), state)

    assert tracker.pages_read == 0
    assert sink.given == []


def test_the_floor_the_vendor_keeps_for_the_jobs_is_never_spent(state):
    """The poller pauses pickups below the vendor's floor; the history read leaves a cushion of
    that floor again above it, so it can never be the read that pauses the factory."""

    class Floored(Tracker):
        def budget(self):
            return Budget(remaining=self.budget_left, limit=100, floor=10, vendor="fake")

    tracker = Floored([_item(n) for n in range(1, 48)], budget=23)
    _round(tracker, Sink(), Clock(), state)

    assert tracker.pages_read == 3, tracker.pages_read
    assert tracker.budget_left >= 2 * 10


def test_a_budget_that_could_not_be_read_reads_nothing(state):
    class Unread(Tracker):
        def budget(self):
            raise BudgetUnreadable("the probe failed")

    tracker = Unread([_item(1)])
    _round(tracker, Sink(), Clock(), state)

    assert tracker.pages_read == 0


def test_a_vendor_that_reports_no_budget_reads_at_most_the_rounds_own_bound(state):
    tracker = Tracker([_item(n) for n in range(1, 48)], budget=None)
    _round(tracker, Sink(), Clock(), state, max_pages=4)

    assert tracker.pages_read == 4


def test_after_the_backfill_a_round_reads_only_what_changed_since_the_newest_item_it_saw(state):
    tracker, sink, clock = Tracker([_item(n) for n in range(1, 4)]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    clock.tick()

    _round(tracker, sink, clock, state)

    assert tracker.asked[-1]["since"] == tracker.items["3"].updated_at


# ── the absent-versus-zero distinction ───────────────────────────────────────────────────────────


def test_a_field_the_tracker_cannot_give_is_absent_never_zero_or_empty(state):
    bare = WorkItem(ref="9", state="closed", updated_at=T0.isoformat(), type="", parent="",
                    column="", closed_at="", opened_at="2026-01-01T00:00:00+00:00")
    tracker, sink = Tracker([bare]), Sink()

    _round(tracker, sink, Clock(), state)

    body = sink.rows()[0].body
    for absent in ("type", "parent", "column", "closed_at", "closing_reason", "labels"):
        assert absent not in body, (absent, body)
    assert body == {"ref": "9", "state": "closed", "opened_at": "2026-01-01T00:00:00+00:00"}


def test_no_labels_is_a_fact_and_is_published_as_one(state):
    tracker, sink = Tracker([_item(1).model_copy(update={"labels": []})]), Sink()

    _round(tracker, sink, Clock(), state)

    assert sink.rows()[0].body["labels"] == []


def test_a_closing_reason_outside_the_ports_words_is_refused():
    with pytest.raises(ValueError):
        WorkItem(ref="1", state="closed", updated_at=T0.isoformat(), closing_reason="completed")


# ── reopened, unreadable, empty ──────────────────────────────────────────────────────────────────


def test_an_item_reopened_publishes_again_with_its_closing_moment_absent(state):
    closed = _item(1).model_copy(update={"state": "closed", "closed_at": T0.isoformat(),
                                         "closing_reason": "done"})
    tracker, sink, clock = Tracker([closed]), Sink(), Clock()
    _round(tracker, sink, clock, state)
    assert sink.rows()[0].body["closed_at"] == T0.isoformat()
    sink.given.clear()

    clock.tick()
    tracker.change("1", state="open", closed_at=None, closing_reason=None,
                   updated_at=clock().isoformat())
    _round(tracker, sink, clock, state)

    body = sink.rows()[0].body
    assert body["state"] == "open"
    assert "closed_at" not in body and "closing_reason" not in body


def test_a_project_that_could_not_be_read_publishes_the_marker_never_an_empty_history(state):
    tracker, sink = Tracker([_item(1)]), Sink()
    tracker.unreadable = True

    _round(tracker, sink, Clock(), state)

    assert len(sink.given) == 1
    assert sink.given[0].unreadable is True
    assert sink.given[0].rows == []


def test_an_empty_project_publishes_an_empty_readable_history(state):
    tracker, sink = Tracker([]), Sink()

    _round(tracker, sink, Clock(), state)

    assert len(sink.given) == 1
    assert sink.given[0].unreadable is False
    assert sink.given[0].meta.get("complete") is True
    assert sink.given[0].rows == []


def test_a_project_unreadable_twice_says_so_once_and_says_when_it_reads_again(state):
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    tracker.unreadable = True
    _round(tracker, sink, clock, state)
    clock.tick()
    _round(tracker, sink, clock, state)
    assert len(sink.given) == 1

    tracker.unreadable = False
    clock.tick()
    _round(tracker, sink, clock, state)

    assert sink.given[-1].unreadable is False
    assert [r.key for r in sink.given[-1].rows] == ["1"]


def test_a_tracker_that_cannot_read_history_publishes_the_marker(state):
    class Silent:
        def budget(self):
            return NOT_REPORTED

    sink = Sink()
    _round(Silent(), sink, Clock(), state)

    assert len(sink.given) == 1 and sink.given[0].unreadable is True


# ── the sink's capability ────────────────────────────────────────────────────────────────────────


def test_a_sink_without_the_capability_is_given_nothing_and_the_tracker_is_not_read(state):
    tracker, sink = Tracker([_item(1)]), PlainSink()

    done = _round(tracker, sink, Clock(), state)

    assert sink.records == []
    assert tracker.pages_read == 0
    assert done.published == 0


def test_a_sink_that_declines_this_model_is_given_nothing(state):
    class OtherModels(Sink):
        def takes(self, model: str) -> bool:
            return model == "something_else"

    tracker, sink = Tracker([_item(1)]), OtherModels()
    _round(tracker, sink, Clock(), state)

    assert sink.given == [] and tracker.pages_read == 0


def test_a_sink_whose_capability_check_raises_is_given_nothing_and_raises_nothing(state):
    class Broken(Sink):
        def takes(self, model: str) -> bool:
            raise RuntimeError("boom")

    tracker, sink = Tracker([_item(1)]), Broken()
    _round(tracker, sink, Clock(), state)

    assert sink.given == []


def test_a_publication_the_sink_did_not_take_is_offered_again_next_round(state):
    tracker, clock = Tracker([_item(1), _item(2)]), Clock()
    failing = Sink(lands=False)
    _round(tracker, failing, clock, state)
    assert len(failing.rows()) == 2

    clock.tick()
    landing = Sink()
    _round(tracker, landing, clock, state)

    assert sorted(r.key for r in landing.rows()) == ["1", "2"]


# ── the cadence ──────────────────────────────────────────────────────────────────────────────────


def test_a_second_round_inside_the_cadence_reads_nothing(state):
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    _round(tracker, sink, clock, state, every_seconds=600)
    read = tracker.pages_read

    clock.tick(minutes=5)
    _round(tracker, sink, clock, state, every_seconds=600)
    assert tracker.pages_read == read

    clock.tick(minutes=6)
    _round(tracker, sink, clock, state, every_seconds=600)
    assert tracker.pages_read == read + 1


def test_the_publication_is_stamped_by_the_clock(state):
    tracker, sink, clock = Tracker([_item(1)]), Sink(), Clock()
    _round(tracker, sink, clock, state)

    assert sink.given[0].ts == T0.isoformat()
    assert sink.given[0].model == work_history.MODEL and sink.given[0].project == "acme"


# ── the shipped store ────────────────────────────────────────────────────────────────────────────


def test_the_sqlite_store_takes_the_history_and_gives_it_back(state, tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    tracker, clock = Tracker([_item(1), _item(2)]), Clock()
    _round(tracker, store, clock, state)
    clock.tick()
    tracker.change("2", state="closed", closed_at=clock().isoformat(), closing_reason="done",
                   updated_at=clock().isoformat())
    _round(tracker, store, clock, state)

    rows = {r["key"]: r for r in store.publications("acme", work_history.MODEL)}
    assert rows["2"]["body"]["closing_reason"] == "done"
    assert rows["2"]["hash"] == publication.content_hash(rows["2"]["body"])
    assert rows[""]["body"] == {"readable": True, "complete": True}
    assert set(rows) == {"", "1", "2"}
    # the metrics table, which every other consumer reads, holds no new row kind
    assert store.scan() == []


def test_the_sqlite_store_keeps_the_marker_apart_from_the_items(state, tmp_path):
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

    store = SqliteMetricsSink(tmp_path / "metrics.db")
    tracker, clock = Tracker([_item(1)]), Clock()
    _round(tracker, store, clock, state)
    tracker.unreadable = True
    clock.tick()
    _round(tracker, store, clock, state)

    rows = {r["key"]: r for r in store.publications("acme", work_history.MODEL)}
    assert rows[""]["body"]["readable"] is False
    assert "1" in rows, "an unreadable round must not take back what was already published"


def test_the_in_memory_and_null_sinks_do_not_take_it():
    from beeverforge.observability.metrics import InMemoryMetricsSink, NullMetricsSink

    assert not publication.takes(NullMetricsSink(), work_history.MODEL)
    assert not publication.takes(InMemoryMetricsSink(), work_history.MODEL)


def test_the_state_between_rounds_is_a_file_another_process_can_resume(state):
    tracker = Tracker([_item(n) for n in range(1, 20)], budget=1)
    _round(tracker, Sink(), Clock(), state)

    saved = json.loads(state.read_text())
    assert saved["cursor"] == "5"
    assert len(saved["hashes"]) == 5


# ── its own read, on its own schedule ────────────────────────────────────────────────────────────


def _names_in(path: str) -> set[str]:
    tree = parsed(ROOT / path)
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}


def test_the_pollers_pickup_read_is_unchanged_and_never_reads_history():
    from beeverforge.runtime.temporal import activities

    names = _names_in("beeverforge/runtime/temporal/poller.py")
    assert not names & {"publish_work_history", "work_history_projects", "WorkHistoryWorkflow"}
    source = inspect.getsource(activities.scan_todo)
    assert "work_items" not in source and "work_history" not in source


def test_the_history_runs_on_a_schedule_of_its_own():
    from beeverforge.runtime.temporal import schedule

    built = schedule._work_history_schedule(schedule.WORK_HISTORY_EVERY_MINUTES)

    assert built.action.workflow == "WorkHistoryWorkflow"
    assert built.action.id == schedule.WORK_HISTORY_SCHEDULE_ID
    assert [i.every.total_seconds() for i in built.spec.intervals] == [
        schedule.WORK_HISTORY_EVERY_MINUTES * 60]
    assert schedule.WORK_HISTORY_SCHEDULE_ID != schedule.SCHEDULE_ID


def test_the_worker_registers_the_history_and_reconciles_its_schedule_at_boot():
    from beeverforge.runtime.temporal import schedule
    from beeverforge.runtime.temporal.activities import (
        publish_work_history,
        work_history_projects,
    )
    from beeverforge.runtime.temporal.worker import WORKER_ACTIVITIES

    tree = parsed(ROOT / "beeverforge/runtime/temporal/worker.py")
    workflows = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "Worker":
            for kw in node.keywords:
                if kw.arg == "workflows" and isinstance(kw.value, ast.List):
                    workflows = {e.id for e in kw.value.elts if isinstance(e, ast.Name)}
    assert "WorkHistoryWorkflow" in workflows
    assert publish_work_history in WORKER_ACTIVITIES
    assert work_history_projects in WORKER_ACTIVITIES
    called = {n.func.id for n in ast.walk(ast.parse(inspect.getsource(schedule.ensure_all)))
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert "ensure_work_history" in called


def test_the_scheduled_activity_publishes_every_enabled_projects_history(tmp_path, monkeypatch):
    """End to end on a plain deployment: the shipped SQLite store, a file board, the activity the
    schedule runs. Nothing in it depends on a particular consumer."""
    from beeverforge.adapters.tracker.local import LocalTracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.observability.sqlite_metrics import SqliteMetricsSink
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import (
        publish_work_history,
        work_history_projects,
    )

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path / "acme"), language="en",
                                  tracker=ProviderRef(kind="local", repo="acme", options={})))
    board = LocalTracker("acme", db_path=tmp_path / "board.db")
    board.create_ticket(title="one", body="b")
    board.create_ticket(title="two", body="b")

    names = asyncio.run(work_history_projects())
    said = [asyncio.run(publish_work_history(name)) for name in names]

    assert names == ["acme"]
    rows = SqliteMetricsSink(tmp_path / "metrics.db").publications("acme", work_history.MODEL)
    assert sorted(r["key"] for r in rows) == ["", "1", "2"], (said, rows)
    assert "acme" in said[0], said


def test_a_sink_that_does_not_take_the_history_lists_no_project_to_read(tmp_path, monkeypatch):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal.activities import work_history_projects

    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "null")
    ProjectRegistry().add(Project(name="acme", repo_path=str(tmp_path / "acme"), language="en",
                                  tracker=ProviderRef(kind="local", repo="acme", options={})))

    assert asyncio.run(work_history_projects()) == []


# ── one slow tracker cannot take the round of every other project ───────────────────────────────


@pytest.mark.owns_its_engine
def test_each_project_is_its_own_activity_and_one_that_fails_leaves_the_others_published():
    """The round was one activity walking every project under one ten-minute limit: a tracker that
    hung took the whole round, and the projects after it never ran. Each project is now its own
    activity with its own limit, and one that fails or times out is a line in the answer."""
    import uuid

    from temporalio import activity
    from temporalio.api.enums.v1 import EventType
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.workflow import WorkHistoryWorkflow

    @activity.defn(name="work_history_projects")
    async def _projects() -> list[str]:
        return ["slow", "quick"]

    @activity.defn(name="publish_work_history")
    async def _publish(project: str) -> str:
        if project == "slow":
            raise RuntimeError("the tracker did not answer")
        return f"{project}: 1 changed item(s) published"

    async def _run():
        env = await WorkflowEnvironment.start_time_skipping(
            data_converter=pydantic_data_converter)
        try:
            async with Worker(env.client, task_queue="wh", workflows=[WorkHistoryWorkflow],
                              activities=[_projects, _publish]):
                handle = await env.client.start_workflow(
                    WorkHistoryWorkflow.run, id=f"wh-{uuid.uuid4()}", task_queue="wh")
                said = await handle.result()
                history = await handle.fetch_history()
        finally:
            await env.shutdown()
        return said, history

    said, history = asyncio.run(_run())

    assert said[1] == "quick: 1 changed item(s) published", said
    assert said[0].startswith("slow: not published"), said
    scheduled = [e.activity_task_scheduled_event_attributes for e in history.events
                 if e.event_type == EventType.EVENT_TYPE_ACTIVITY_TASK_SCHEDULED]
    per_project = [a for a in scheduled if a.activity_type.name == "publish_work_history"]
    assert len(per_project) == 2
    assert all(a.start_to_close_timeout.ToTimedelta() <= timedelta(minutes=5)
               for a in per_project)


# ── the review of c8e76e6: a round is all or nothing, its header keeps what it knew ──────────────


def test_a_page_failing_mid_round_publishes_nothing_of_that_round_and_the_next_reads_it_again(
        state):
    tracker = Tracker([_item(n) for n in range(1, 13)])     # three pages of five
    sink, clock = Sink(), Clock()
    tracker.fails_from = 2                                   # the first page reads, the second not

    _round(tracker, sink, clock, state)

    assert [p.unreadable for p in sink.given] == [True]
    assert sink.given[0].rows == [], "a round that could not finish publishes none of its rows"
    tracker.fails_from = None
    clock.tick()
    _round(tracker, sink, clock, state)

    assert sorted((r.key for r in sink.rows()), key=int) == [str(n) for n in range(1, 13)]
    assert tracker.asked[2]["cursor"] == "", "the next round starts where the failed one started"


def test_an_unreadable_round_keeps_what_the_header_knew_of_the_backfill(state):
    tracker = Tracker([_item(n) for n in range(1, 13)], budget=1)
    sink, clock = Sink(), Clock()
    _round(tracker, sink, clock, state)
    known = dict(sink.given[-1].meta)
    assert known["complete"] is False and known["complete_from"]

    tracker.unreadable, tracker.budget_left = True, 1
    clock.tick()
    _round(tracker, sink, clock, state)

    assert sink.given[-1].unreadable is True
    assert sink.given[-1].meta == known


def test_an_item_read_twice_in_one_round_is_published_as_its_newest_read(state):
    class Twice(Tracker):
        def work_items(self, **kw):
            page = super().work_items(**kw)
            if page and page.items and kw.get("cursor"):
                # the same item again on a later page of the round, as it is now
                page.items.append(self.items["9"].model_copy(update={"labels": ["moved"]}))
            return page

    tracker, sink = Twice([_item(n) for n in range(1, 10)]), Sink()
    _round(tracker, sink, Clock(), state)

    nine = [r for r in sink.rows() if r.key == "9"]
    assert len(nine) == 1 and nine[0].body["labels"] == ["moved"]


def test_a_round_while_another_still_reads_the_project_reads_nothing(state):
    """A timed-out activity's read runs on in its thread and cannot be cancelled: the next round
    must not read and write the same project's state beside it."""
    import fcntl

    tracker, sink = Tracker([_item(1)]), Sink()
    state.parent.mkdir(parents=True, exist_ok=True)
    with open(work_history.lock_path(state), "w") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        done = _round(tracker, sink, Clock(), state)

    assert tracker.pages_read == 0 and sink.given == []
    assert "still" in done.said
    _round(tracker, sink, Clock(), state)
    assert tracker.pages_read == 1


def test_the_schedule_sets_no_limit_of_its_own_on_a_round_of_many_projects():
    from beeverforge.runtime.temporal import schedule

    built = schedule._work_history_schedule(schedule.WORK_HISTORY_EVERY_MINUTES)

    assert built.action.execution_timeout is None


@pytest.mark.owns_its_engine
def test_many_slow_projects_cost_no_other_project_its_round():
    """Thirteen projects whose trackers do not answer, then one that does. Run one after another
    under one round limit, the last never ran; run a few at a time, each under its own limit, it
    is published.

    NO REAL WAIT: a slow project's activity holds until the round has as many running at once as
    its bound allows, then fails as a timed-out read would. A round that ran them one at a time
    never reaches that number and the test fails on its own bound, which is the only wait in it."""
    import uuid

    from temporalio import activity
    from temporalio.contrib.pydantic import pydantic_data_converter
    from temporalio.exceptions import ApplicationError
    from temporalio.testing import WorkflowEnvironment
    from temporalio.worker import Worker

    from beeverforge.runtime.temporal.workflow import WORK_HISTORY_AT_ONCE, WorkHistoryWorkflow

    names = [f"slow-{n}" for n in range(13)] + ["quick"]
    running = {"now": 0, "most": 0}
    full = asyncio.Event()

    @activity.defn(name="work_history_projects")
    async def _projects() -> list[str]:
        return names

    @activity.defn(name="publish_work_history")
    async def _publish(project: str) -> str:
        running["now"] += 1
        running["most"] = max(running["most"], running["now"])
        if running["now"] >= WORK_HISTORY_AT_ONCE:
            full.set()
        try:
            if project.startswith("slow"):
                await full.wait()
                raise ApplicationError("the tracker did not answer in time", non_retryable=True)
            return f"{project}: 1 changed item(s) published"
        finally:
            running["now"] -= 1

    async def _run():
        env = await WorkflowEnvironment.start_time_skipping(
            data_converter=pydantic_data_converter)
        try:
            async with Worker(env.client, task_queue="wh2", workflows=[WorkHistoryWorkflow],
                              activities=[_projects, _publish]):
                return await env.client.execute_workflow(
                    WorkHistoryWorkflow.run, id=f"wh-{uuid.uuid4()}", task_queue="wh2")
        finally:
            await env.shutdown()

    said = asyncio.run(asyncio.wait_for(_run(), timeout=60))

    assert "quick: 1 changed item(s) published" in said, said
    assert sum(line.startswith("slow-") and "not published" in line for line in said) == 13
    assert running["most"] == WORK_HISTORY_AT_ONCE == 4, running
