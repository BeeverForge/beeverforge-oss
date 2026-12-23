"""Forwarded telemetry carries an allowlist of fields and a job's numbers, never titles or free text.

The external collector reads `job` and `card_transition` rows. The cell's own store and panel keep
the title and `why` they show today; what crosses the boundary is built from an explicit allowlist,
so a field added to a local row later is not sent until somebody adds it to the allowlist.
"""

from __future__ import annotations

import ast
import asyncio
import json
from types import SimpleNamespace

from beeverforge.api.metrics_view import dashboard
from beeverforge.lifecycle import record
from beeverforge.observability import forwarding, job_record
from beeverforge.observability.metrics import MetricRecord
from beeverforge.observability.sqlite_metrics import SqliteMetricsSink

TS = "2026-11-10T02:00:00+00:00"
SECRET_TITLE = "A customer's private payroll title"
SECRET_WHY = "the customer's private reason for parking it"

#: The allowlist the test itself asserts: a field not named here is not in what is sent.
JOB_ALLOWLIST = {
    "project", "ticket", "ts", "kind", "state", "wall_s", "total_cost_usd", "knowledge",
    "repair_passes", "review_rounds", "recoveries", "turns_total", "effort_budget_turns",
    "lanes", "queue_position",
}
CARD_RECORD_ALLOWLIST = {
    "project", "ticket", "ts", "kind", "event", "before", "after", "effects",
}


def _sink(tmp_path, monkeypatch) -> SqliteMetricsSink:
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    return SqliteMetricsSink(tmp_path / "metrics.db")


def _a_job_row(sink: SqliteMetricsSink, **over) -> None:
    fields = dict(
        project="acme", ticket="7", ts=TS, kind="job", role="_job_", state="merged",
        title=SECRET_TITLE, wall_s=12.5, total_cost_usd=1.25, knowledge="off",
        repair_passes=0, review_rounds=1, recoveries=0, turns_total=40,
        effort_budget_turns=400, lanes=2, queue_position=3)
    fields.update(over)
    sink.record(MetricRecord(**fields))


def _a_card_record_row(sink: SqliteMetricsSink, *, why: str = SECRET_WHY) -> None:
    assert record.write(sink, "acme", record.Row(
        card="7", seq=1, event_id="picked_up-card-7", event="picked_up", by="ana",
        why=why, before="todo", after="running", effects=("column:running",),
        facts={"title": SECRET_TITLE, "note": "a private note"}, ts=TS))


def test_a_forwarded_job_and_card_row_carry_no_title_or_free_text(tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    _a_job_row(sink)
    _a_card_record_row(sink)
    sink.record(MetricRecord(project="acme", ticket="8", ts=TS, kind="agent_run",
                             role="executor", title=SECRET_TITLE))

    sent = forwarding.forward_rows(sink.scan())

    typed = {row["kind"]: row for row in sent}
    assert set(typed) == {"job", "card_transition"}, sent
    assert set(typed["job"]) == JOB_ALLOWLIST
    assert set(typed["card_transition"]) == CARD_RECORD_ALLOWLIST
    text = json.dumps(sent)
    assert SECRET_TITLE not in text and SECRET_WHY not in text
    for row in sent:
        assert not ({"title", "why", "facts", "note", "by", "pr_url", "extra"} & set(row)), row


def test_a_new_local_field_is_not_forwarded_until_it_is_added_to_the_allowlist(
        tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    _a_job_row(sink)
    _a_card_record_row(sink)
    stored = sink.scan()
    for row in stored:
        if row.get("kind") == "job":
            row["new_local_field"] = "added after the allowlist"
        elif row.get("kind") == "card_transition":
            row["extra"]["new_local_field"] = "added after the allowlist"

    sent = forwarding.forward_rows(stored)

    assert all("new_local_field" not in row for row in sent), sent
    monkeypatch.setattr(forwarding, "JOB_FIELDS",
                        (*forwarding.JOB_FIELDS, "new_local_field"))
    (job,) = [row for row in forwarding.forward_rows(stored) if row["kind"] == "job"]
    assert job["new_local_field"] == "added after the allowlist"
    monkeypatch.setattr(forwarding, "CARD_RECORD_FIELDS",
                        (*forwarding.CARD_RECORD_FIELDS, "new_local_field"))
    (card,) = [row for row in forwarding.forward_rows(stored)
               if row["kind"] == "card_transition"]
    assert card["new_local_field"] == "added after the allowlist"


def test_the_local_store_and_panel_still_show_titles_and_why(tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    _a_job_row(sink)
    sink.record(MetricRecord(project="acme", ticket="7", ts=TS, kind="agent_run",
                             role="executor", cost_usd=1.0, num_turns=10))
    _a_card_record_row(sink)

    (job,) = sink.records_of_kind("acme", "job")
    assert job["title"] == SECRET_TITLE
    tasks = dashboard(sink.scan(), project="acme")["tasks"]
    assert next(task["title"] for task in tasks if task["ticket"] == "7") == SECRET_TITLE
    history = record.read(sink, "acme", "7")
    assert history.rows[0].why == SECRET_WHY


def test_a_job_row_carries_the_seven_numbers_and_zero_repairs_is_zero(
        tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    runs = [
        {"role": "executor", "num_turns": 10},
        {"role": "repair", "num_turns": 5},
        {"role": "review_repair", "num_turns": 3},
        {"role": "review", "num_turns": 7},
        {"role": "recovery", "num_turns": 4},
    ]
    job_record.record_job(
        project="acme", issue="7", ts=TS, state="merged", title=SECRET_TITLE,
        wall_s=12.5, total_cost_usd=1.25, agent_runs=runs, spent_turns=64,
        effort_budget_turns=400, lanes=2, queue_position=3)

    (job,) = sink.records_of_kind("acme", "job")
    assert job["repair_passes"] == 2      # repair + review_repair; recovery is its own number
    assert job["review_rounds"] == 1
    assert job["recoveries"] == 1
    assert job["turns_total"] == 64
    assert job["effort_budget_turns"] == 400
    assert job["lanes"] == 2
    assert job["queue_position"] == 3
    assert job["title"] == SECRET_TITLE


def test_a_job_with_no_repair_records_zero_and_an_unread_queue_position_is_absent(
        tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    job_record.record_job(
        project="acme", issue="8", ts=TS, state="merged",
        agent_runs=[{"role": "executor", "num_turns": 10}], spent_turns=10,
        effort_budget_turns=400, lanes=1)

    (job,) = sink.records_of_kind("acme", "job")
    assert job["repair_passes"] == 0 and job["review_rounds"] == 0 and job["recoveries"] == 0
    assert job["queue_position"] is None
    (sent,) = forwarding.forward_rows([job])
    assert "queue_position" not in sent
    assert sent["repair_passes"] == 0 and sent["review_rounds"] == 0 and sent["recoveries"] == 0


def test_a_result_charged_without_a_manifest_leaves_the_budget_unread():
    from beeverforge.contracts.run import RunResult
    from beeverforge.orchestrator.machine import JobRunner

    runner = JobRunner.__new__(JobRunner)
    runner._agent_runs = []
    parked = runner._charged(RunResult(ticket_id="7", state="on_hold"))
    assert parked.effort_budget_turns is None

    runner.manifest = type("M", (), {"effort_budget_turns": 250})()
    stamped = runner._charged(RunResult(ticket_id="7", state="on_hold"))
    assert stamped.effort_budget_turns == 250


def test_existing_readers_of_the_job_row_keep_working(tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    _a_job_row(sink)
    sink.record(MetricRecord(project="acme", ticket="7", ts=TS, kind="agent_run",
                             role="executor", cost_usd=1.0, num_turns=10))

    by_ticket = {task["ticket"]: task for task in dashboard(sink.scan(), project="acme")["tasks"]}
    assert by_ticket["7"]["state"] == "merged"
    assert by_ticket["7"]["wall_s"] == 12.5 and by_ticket["7"]["title"] == SECRET_TITLE


def test_an_effect_outcome_row_is_not_forwarded(tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    row = record.Row(
        card="7", seq=1, event_id="picked_up-card-7", event="picked_up", by="ana",
        why=SECRET_WHY, before="todo", after="running", effects=("column:running",),
        facts={"title": SECRET_TITLE}, ts=TS)
    assert record.write(sink, "acme", row)
    record.write_outcome(sink, "acme", row, 0, "applied")

    sent = forwarding.forward_rows(sink.scan())

    assert sent == [{
        "project": "acme", "ticket": "7", "ts": TS, "kind": "card_transition",
        "event": "picked_up", "before": "todo", "after": "running",
        "effects": ["column:running"],
    }]


def test_an_older_metrics_payload_without_spent_turns_sums_the_runs(tmp_path, monkeypatch):
    from beeverforge.runtime.temporal import activities as act
    from beeverforge.runtime.temporal.io import JobMetricsInput

    sink = _sink(tmp_path, monkeypatch)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.delenv("BEEVERFORGE_JOBS_PER_PROJECT", raising=False)
    inp = JobMetricsInput(
        project="acme", issue="7", ts=TS, state="merged",
        agent_runs=[{"role": "executor", "num_turns": 10},
                    {"role": "repair", "num_turns": 5}])
    assert "spent_turns" not in inp.model_fields_set, (
        "this payload is shaped like one written before the field existed")

    asyncio.run(act.record_job_metrics(inp))

    (job,) = sink.records_of_kind("acme", "job")
    assert job["turns_total"] == 15
    assert job["repair_passes"] == 1


class _Starter:
    def __init__(self, *, busy: tuple[str, ...] = ()) -> None:
        self.busy = set(busy)
        self.params = []

    async def start_workflow(self, _name, params, **_kw):
        if params.issue in self.busy:
            raise type("AlreadyStartedError", (Exception,), {})("already started")
        self.params.append(params)


def _poller_start(monkeypatch, tmp_path, issues: list[str], *, busy=(), unread=(), column=None):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import job_branch
    from beeverforge.runtime.temporal import activities as act
    from beeverforge.runtime.temporal.io import StartJobsInput

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")
    monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT", raising=False)
    ProjectRegistry().add(Project(
        name="p", repo_path=str(tmp_path), tracker=ProviderRef(kind="local", repo="p",
                                                               options={})))
    engine = _Starter(busy=busy)
    monkeypatch.setattr(act, "engine_client", lambda: engine)
    monkeypatch.setattr(act, "_resolved_image", lambda project, sandbox: "img")

    def for_a_new_job(project, issue):
        if issue in unread:
            raise job_branch.PullRequestUnread("the forge did not answer")
        return ""

    monkeypatch.setattr(job_branch, "for_a_new_job", for_a_new_job)
    waiting = list(issues if column is None else column)
    monkeypatch.setattr("beeverforge.adapters.board.build_board", lambda *_a, **_kw: SimpleNamespace(
        items_in_status=lambda _status: waiting))
    asyncio.run(act.start_jobs(StartJobsInput(project="p", issues=issues, sandbox="worktree")))
    return engine.params


def test_the_poller_numbers_a_card_by_its_place_in_the_waiting_queue(tmp_path, monkeypatch):
    params = _poller_start(monkeypatch, tmp_path, ["1", "2"], unread=("1",))

    assert [(p.issue, p.queue_position) for p in params] == [("2", 2)]


def test_a_second_scan_numbers_a_new_card_by_its_place_in_the_waiting_queue(tmp_path, monkeypatch):
    params = _poller_start(monkeypatch, tmp_path, ["1", "2"], busy=("1",))

    assert [(p.issue, p.queue_position) for p in params] == [("2", 2)]


def test_the_poller_hands_over_the_column_the_project_picks_up_from(monkeypatch):
    """A project may wait in a column of its own name: read under another, no card has a place."""
    from beeverforge.runtime.temporal import poller
    from beeverforge.runtime.temporal.io import PollInput

    handed = []

    async def execute(activity, *args, **_kw):
        name = activity.__name__
        if name == "start_jobs":
            handed.append(args[0])
            return args[0].issues
        return {"available_slots": 1, "scan_todo": ["7"], "ready_to_start": ["7"]}[name]

    async def tick(_self):
        return [{"project": "p", "pickup_status": "Ready", "board_owner": "p", "board_number": "p"}], None

    monkeypatch.setattr(poller.workflow, "execute_activity", execute)
    monkeypatch.setattr(poller.workflow, "patched", lambda _name: True)
    monkeypatch.setattr(poller.PollWorkflow, "_tick_around_each_vendors_budget", tick)
    asyncio.run(poller.PollWorkflow().run(PollInput()))

    assert [one.pickup_status for one in handed] == ["Ready"]


def test_the_manual_scan_numbers_a_card_by_its_place_in_the_waiting_queue(monkeypatch):
    from beeverforge import actions
    from beeverforge.registry import ProjectRegistry
    from tests.test_the_action_layer import (
        _AsyncReturns,
        _CardsThatWaitOn,
        _FakeBoard,
        _FakeTemporalClient,
        _scan_project,
    )

    project = _scan_project()
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: project)
    monkeypatch.setattr("beeverforge.credentials.tracker_token", lambda: "tok")
    monkeypatch.setattr("beeverforge.factory.resolve_box_image",
                        lambda *_a, **_kw: "beeverforge-python")
    monkeypatch.setattr("beeverforge.runtime.temporal.activities._tracker_for",
                        lambda p: _CardsThatWaitOn())
    client = _FakeTemporalClient(fail_started={"1"})
    monkeypatch.setattr("beeverforge.adapters.board.build_board",
                        lambda *_a, **_kw: _FakeBoard(["1", "2", "3"]))
    monkeypatch.setattr("beeverforge.runtime.temporal.view.connect",
                        lambda: _AsyncReturns(client))
    monkeypatch.setattr("beeverforge.runtime.temporal.max_concurrent_jobs", lambda: 5)
    monkeypatch.setenv("BEEVERFORGE_JOBS_PER_PROJECT", "5")

    out = asyncio.run(actions.perform("scan", by=actions.SYSTEM, project="demo"))

    assert out.ok is True
    assert [(p.issue, p.queue_position) for _, p in client.launched] == [("2", 2), ("3", 3)]


def test_a_result_charged_with_turns_carries_them_on_a_park():
    from beeverforge.contracts.run import RunResult
    from beeverforge.orchestrator.machine import JobRunner

    runner = JobRunner.__new__(JobRunner)
    runner._agent_runs = []
    runner._turns = 37
    parked = runner._charged(RunResult(ticket_id="7", state="on_hold"))
    assert parked.spent_turns == 37


def _calls_in(path: str, function: str, called: str) -> list[ast.Call]:
    from tests.the_tree_read_once import parsed

    for node in ast.walk(parsed(path)):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function:
            return [call for call in ast.walk(node)
                    if isinstance(call, ast.Call)
                    and (getattr(call.func, "id", None) == called
                         or getattr(call.func, "attr", None) == called)]
    raise AssertionError(f"{function} is not in {path}")


def _keywords(call: ast.Call) -> dict[str, ast.expr]:
    return {kw.arg: kw.value for kw in call.keywords if kw.arg}


def test_every_driver_records_the_jobs_turns_and_budget():
    for path, function in (
        ("beeverforge/cli.py", "_drive_one"),
        ("beeverforge/runtime/temporal/activities.py", "record_job_metrics"),
    ):
        calls = _calls_in(path, function, "record_job")
        assert calls, f"{path}::{function} no longer calls record_job"
        for call in calls:
            fields = _keywords(call)
            for field in ("spent_turns", "effort_budget_turns"):
                assert field in fields, f"{path}::{function} records a job without {field}"
    (input_call,) = _calls_in("beeverforge/runtime/temporal/workflow.py",
                              "_run_job_once", "JobMetricsInput")
    fields = _keywords(input_call)
    for field in ("spent_turns", "effort_budget_turns", "queue_position"):
        assert field in fields, f"the workflow records a job without {field}"


def test_both_pickup_doors_stamp_the_queue_position():
    for path, function in (
        ("beeverforge/runtime/temporal/activities.py", "start_jobs"),
        ("beeverforge/actions/catalog.py", "_scan"),
    ):
        calls = _calls_in(path, function, "JobParams")
        assert calls, f"{path}::{function} no longer builds JobParams"
        for call in calls:
            assert "queue_position" in _keywords(call), (
                f"{path}::{function} starts a job without the pickup position")


def test_a_card_the_pre_flight_left_out_still_holds_its_place(tmp_path, monkeypatch):
    params = _poller_start(monkeypatch, tmp_path, ["2"], column=["9", "1", "2"])

    assert [(p.issue, p.queue_position) for p in params] == [("2", 3)]


def test_a_column_that_cannot_be_read_leaves_the_position_absent(tmp_path, monkeypatch):
    params = _poller_start(monkeypatch, tmp_path, ["2"], column=[])

    assert [(p.issue, p.queue_position) for p in params] == [("2", None)]


def test_a_forwarded_ending_row_says_so_and_carries_no_null_count(tmp_path, monkeypatch):
    sink = _sink(tmp_path, monkeypatch)
    job_record.record_job_ending(project="acme", issue="7", state="merged")

    (sent,) = forwarding.forward_rows(sink.scan())

    assert sent["ending"] is True and sent["state"] == "merged"
    assert not forwarding._ABSENT_WHEN_UNSET & set(sent), sent


def test_the_attended_poll_records_each_cards_place_in_the_column(monkeypatch):
    for call in _calls_in("beeverforge/cli.py", "poll", "_drive_one"):
        assert "queue_position" in _keywords(call)
    (call,) = _calls_in("beeverforge/cli.py", "_drive_one", "record_job")
    assert "queue_position" in _keywords(call)


def test_the_row_takes_the_lane_and_the_budget_of_a_registered_project(tmp_path, monkeypatch):
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    sink = _sink(tmp_path, monkeypatch)
    repo = tmp_path / "repo"
    (repo / ".beeverforge").mkdir(parents=True)
    (repo / ".beeverforge" / "project.yaml").write_text("effort_budget_turns: 250\n")
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    ProjectRegistry().add(Project(
        name="acme", repo_path=str(repo), lane=3,
        tracker=ProviderRef(kind="local", repo="acme", options={})))

    job_record.record_job(project="acme", issue="7", ts=TS, state="merged", spent_turns=10)

    (job,) = sink.records_of_kind("acme", "job")
    assert job["lanes"] == 3 and job["effort_budget_turns"] == 250
