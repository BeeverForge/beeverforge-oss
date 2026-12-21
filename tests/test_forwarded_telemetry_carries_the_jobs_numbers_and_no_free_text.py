"""Forwarded telemetry carries an allowlist of fields and a job's numbers, never titles or free text.

The external collector reads `job` and `card_transition` rows. The cell's own store and panel keep
the title and `why` they show today; what crosses the boundary is built from an explicit allowlist,
so a field added to a local row later is not sent until somebody adds it to the allowlist.
"""

from __future__ import annotations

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
