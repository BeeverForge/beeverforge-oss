"""Forwarded telemetry carries an allowlist of fields and a job's numbers, never titles or free text.

The external collector reads `job` and `card_transition` rows. The cell's own store and panel keep
the title and `why` they show today; what crosses the boundary is built from an explicit allowlist,
so a field added to a local row later is not sent until somebody adds it to the allowlist.
"""

from __future__ import annotations

import asyncio
import json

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
    "lanes", "queue_position", "ending",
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
                             role="executor", num_turns=4, title=SECRET_TITLE,
                             extra={"note": SECRET_WHY}))
    sink.record(MetricRecord(project="acme", ticket="room", ts=TS, kind="message",
                             extra={"text": SECRET_WHY}))

    sent = forwarding.forward_rows(sink.scan())

    typed = {row["kind"]: row for row in sent}
    assert set(typed) == {"job", "agent_run", "card_transition"}, sent
    assert typed["agent_run"] == {"project": "acme", "ticket": "8", "ts": TS, "kind": "agent_run",
                                  "role": "executor", "model": "", "harness": "", "num_turns": 4}
    assert set(typed["job"]) == JOB_ALLOWLIST - {"ending"}, "an attempt is no ending"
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


def test_a_row_with_no_context_handed_over_reads_the_projects_own_lane_and_budget(
        tmp_path, monkeypatch):
    from beeverforge import namespace
    from beeverforge.contracts.project import Project
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime.temporal import activities as act
    from beeverforge.runtime.temporal.io import JobMetricsInput

    sink = _sink(tmp_path, monkeypatch)
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    code = tmp_path / "code"
    (code / namespace.DIR).mkdir(parents=True)
    (code / namespace.MANIFEST).write_text(
        'version: 1\nvalidate:\n  test: "true"\neffort_budget_turns: 250\n')
    ProjectRegistry().add(Project(name="acme", repo_path=str(code), lane=3))

    asyncio.run(act.record_job_metrics(JobMetricsInput(project="acme", issue="7", ts=TS)))
    asyncio.run(act.record_job_metrics(JobMetricsInput(
        project="acme", issue="8", ts=TS, effort_budget_turns=600)))

    rows = {row["ticket"]: row for row in sink.records_of_kind("acme", "job")}
    assert (rows["7"]["lanes"], rows["7"]["effort_budget_turns"]) == (3, 250)
    assert (rows["8"]["lanes"], rows["8"]["effort_budget_turns"]) == (3, 600)


def test_a_jobs_ending_is_forwarded_as_an_ending_and_carries_no_number(tmp_path, monkeypatch):
    """The ending is a `job` row too: without its mark a collector counts it as one more attempt."""
    sink = _sink(tmp_path, monkeypatch)
    _a_job_row(sink)
    assert job_record.record_job_ending(project="acme", issue="7", state="merged",
                                        pr_url="https://forge.example/acme/pull/9")

    attempt, ending = sorted(forwarding.forward_rows(sink.scan()), key=lambda r: "ending" in r)

    assert "ending" not in attempt and attempt["turns_total"] == 40
    assert {k: v for k, v in ending.items() if v is not None and k != "ts"} == {
        "project": "acme", "ticket": "7", "kind": "job", "state": "merged", "knowledge": "",
        "ending": True}


def test_the_attended_poll_records_the_place_of_a_card_it_picked_up(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from beeverforge import cli
    from beeverforge.contracts.project import Project
    from beeverforge.contracts.run import RunResult
    from beeverforge.lifecycle import handed_back

    sink = _sink(tmp_path, monkeypatch)
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "logs"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setattr(handed_back, "apply", lambda *a, **k: None)
    monkeypatch.setattr(cli, "build_runner", lambda *a, **k: SimpleNamespace(
        run=lambda issue: RunResult(ticket_id=issue, state="failed", spent_turns=12,
                                    effort_budget_turns=300)))
    project = Project(name="acme", repo_path=str(tmp_path / "acme"))

    cli._drive_one(project, "7", sandbox="worktree", image="", queue_position=2)
    cli._drive_one(project, "8", sandbox="worktree", image="")

    rows = {row["ticket"]: row for row in sink.records_of_kind("acme", "job")
            if not (row.get("extra") or {}).get("ending")}
    assert (rows["7"]["queue_position"], rows["7"]["turns_total"],
            rows["7"]["effort_budget_turns"]) == (2, 12, 300)
    assert rows["8"]["queue_position"] is None, "a start by name has no place in the queue"


class _Starter:
    def __init__(self) -> None:
        self.params = []

    async def start_workflow(self, _name, params, **_kw):
        self.params.append(params)


def _poller_start(monkeypatch, tmp_path, issues: list[str], *, column, unread=()):
    """`start_jobs` for `issues`, the cards the scan and the door before the lane let by, while
    `column` is what the board shows in the pickup column (an exception: it does not answer)."""
    from beeverforge.adapters import board as boards
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry
    from beeverforge.runtime import job_branch
    from beeverforge.runtime.temporal import activities as act
    from beeverforge.runtime.temporal.io import StartJobsInput

    class _Board:
        def pickup_column(self):
            return "TO-DO"

        def items_in_status(self, status):
            assert status == "TO-DO"
            if isinstance(column, Exception):
                raise column
            return column

    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_OWN_WORK", "1")
    monkeypatch.delenv("BEEVERFORGE_DEPLOYMENT", raising=False)
    ProjectRegistry().add(Project(
        name="p", repo_path=str(tmp_path), tracker=ProviderRef(kind="local", repo="p",
                                                               options={})))
    engine = _Starter()
    monkeypatch.setattr(act, "engine_client", lambda: engine)
    monkeypatch.setattr(act, "_resolved_image", lambda project, sandbox: "img")
    monkeypatch.setattr(boards, "build_board", lambda *_a, **_kw: _Board())

    def for_a_new_job(project, issue):
        if issue in unread:
            raise job_branch.PullRequestUnread("the forge did not answer")
        return ""

    monkeypatch.setattr(job_branch, "for_a_new_job", for_a_new_job)
    asyncio.run(act.start_jobs(StartJobsInput(project="p", issues=issues, sandbox="worktree")))
    return [(p.issue, p.queue_position) for p in engine.params]


def test_the_poller_numbers_a_card_by_its_place_in_the_column_not_among_those_let_by(
        tmp_path, monkeypatch):
    """Card 9 waits for another and 1's pull request is unread: both still stand in the column."""
    assert _poller_start(monkeypatch, tmp_path, ["1", "2"], column=["#9", "#1", "#2", "#3"],
                         unread=("1",)) == [("2", 3)]


def test_a_column_that_does_not_answer_or_no_longer_holds_the_card_places_nobody(
        tmp_path, monkeypatch):
    from beeverforge.contracts.in_part import ListInPart

    assert _poller_start(monkeypatch, tmp_path, ["1"], column=RuntimeError("no")) == [("1", None)]
    assert _poller_start(monkeypatch, tmp_path, ["1"], column=["#4"]) == [("1", None)]
    assert _poller_start(monkeypatch, tmp_path, ["1"], column=ListInPart(
        ["#1"], why="the first 1 cards were read and there are more")) == [("1", None)]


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
