"""A stopped night gets one recovery before merge and a separate Teams alert."""

import json
import os
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from scripts import nightly_alert as alerts
from scripts import nightly_release as night


def test_a_failed_push_gets_one_retry_even_if_github_still_lists_the_first_attempt():
    calls = []
    attempts = iter([1, 1, 2])

    def run(command):
        calls.append(command)
        if command[:3] == ["gh", "run", "list"]:
            return json.dumps([dict(databaseId=7, status="completed", conclusion="failure", url="u")])
        if command[:2] == ["gh", "api"]:
            return json.dumps(dict(run_attempt=next(attempts), head_sha="abc", head_branch="main",
                                   event="push"))
        if command[:3] == ["gh", "run", "view"]:
            return json.dumps({"jobs": [{"name": "integration", "conclusion": "failure"}]})
        assert command == ["gh", "run", "rerun", "7", "--repo", "o/r", "--failed"]
        return ""

    with pytest.raises(night.Stop, match="integration"):
        night.ci_green("abc", repo="o/r", run=run, retry=True, sleep=lambda _: None)
    assert sum("rerun" in c for c in calls) == 1


def test_a_green_rerun_allows_the_plan():
    answers = iter(['[{"databaseId":7,"status":"completed","conclusion":"failure"}]',
                    '{"run_attempt":1,"head_sha":"abc","head_branch":"main","event":"push"}',
                    '', '[{"databaseId":7,"status":"in_progress"}]',
                    '[{"databaseId":7,"status":"completed","conclusion":"success","url":"ok"}]'])
    assert night.ci_green("abc", repo="o/r", run=lambda _: next(answers), retry=True,
                          sleep=lambda _: None) == "ok"


@pytest.mark.parametrize("count,marker,tag,attempt,recover", [
    (1, "success", "skipped", 1, True),
    (2, "success", "skipped", 1, False),
    (1, "skipped", "skipped", 1, False),
    (1, "success", "failure", 1, False),
    (1, "success", "success", 1, False),
    (1, "success", "skipped", 2, False),
])
def test_only_one_explicitly_recoverable_night(count, marker, tag, attempt, recover):
    start = datetime(2027, 1, 1, 2, tzinfo=UTC)
    now = start.replace(hour=5)
    runs = [dict(id=i, event="schedule", head_branch="main", conclusion="failure",
                 run_attempt=attempt, created_at=start.replace(minute=i).isoformat())
            for i in range(count)]
    jobs = [dict(name=night.PLAN_JOB, steps=[dict(name=night.PLAN_STEP, status="completed",
                                                  conclusion="success")]),
            dict(name="the version pull request", conclusion="failure",
                 steps=[dict(name=night.RECOVERY_STEP, conclusion=marker)]),
            dict(name=night.TAG_JOB, conclusion=tag)]

    def run(command):
        if "/workflows/" in command[2]:
            return json.dumps({"workflow_runs": runs})
        return json.dumps({"jobs": jobs, "total_count": len(jobs)})

    taken = night.went_past(start, 42, repo="o/r", run=run, recover_at=now)
    assert night.due(None, now, taken) is recover
    assert len(night.went_past(start, 42, repo="o/r", run=run)) == count


def test_a_second_plan_consumes_the_night_even_if_it_cannot_be_recovered():
    start = datetime(2027, 1, 1, 2, tzinfo=UTC)
    runs = [dict(id=i, event="schedule", head_branch="main", conclusion="failure", run_attempt=1,
                 created_at=start.replace(minute=i).isoformat()) for i in range(2)]

    def run(command):
        if "/workflows/" in command[2]:
            return json.dumps({"workflow_runs": runs})
        marker = "success" if "/runs/0/" in command[2] else "skipped"
        jobs = [dict(name=night.PLAN_JOB, steps=[dict(name=night.PLAN_STEP, status="completed",
                                                      conclusion="success")]),
                dict(name="the version pull request", conclusion="failure",
                     steps=[dict(name=night.RECOVERY_STEP, conclusion=marker)]),
                dict(name=night.TAG_JOB, conclusion="skipped")]
        return json.dumps({"jobs": jobs, "total_count": len(jobs)})

    assert len(night.went_past(start, 42, repo="o/r", run=run,
                               recover_at=start.replace(hour=5))) == 2


@pytest.mark.parametrize("wrong", ["branch", "listing", "job"])
def test_a_night_that_is_not_plainly_unmerged_is_not_recovered(wrong):
    start = datetime(2027, 1, 1, 2, tzinfo=UTC)
    listed = dict(id=1, event="schedule", head_branch="main", conclusion="failure",
                  run_attempt=1, created_at=start.isoformat())
    jobs = [dict(name=night.PLAN_JOB, steps=[dict(name=night.PLAN_STEP, status="completed",
                                                  conclusion="success")]),
            dict(name="the version pull request", conclusion="failure",
                 steps=[dict(name=night.RECOVERY_STEP, conclusion="success")]),
            dict(name=night.TAG_JOB, conclusion="skipped")]
    total = len(jobs)
    if wrong == "branch":
        listed["head_branch"] = "release/0.3"
    elif wrong == "listing":
        total += 1
    else:
        jobs[1]["conclusion"] = "cancelled"

    def run(command):
        if "/workflows/" in command[2]:
            return json.dumps({"workflow_runs": [listed]})
        return json.dumps({"jobs": jobs, "total_count": total})

    assert night.went_past(start, 42, repo="o/r", run=run, recover_at=start.replace(hour=5))


def test_the_version_pull_request_is_waited_for_55_minutes(monkeypatch):
    asked = {}
    monkeypatch.setattr(night, "pull_request", lambda version, **given: asked.update(given) or "abc")
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    for name in ("RELEASE_PR_TIMEOUT", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY"):
        monkeypatch.delenv(name, raising=False)
    assert night.main(["pull-request", "0.3.16"]) == 0
    assert asked["timeout"] == 55 * 60


def _run_step(tmp_path, job: str, step_id: str, python: str, exits: int = 0, **env):
    """One step of the nightly workflow in the runner's shell, its interpreter a stand-in that
    keeps what it was asked. Returns the arguments, and the lines the step wrote as outputs."""
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/nightly-release.yml"
    jobs = yaml.safe_load(workflow.read_text())["jobs"]
    step, = [s for s in jobs[job]["steps"] if s.get("id") == step_id]
    stand_in = tmp_path / python
    stand_in.write_text(f'#!/bin/sh\necho "$@" >> "{tmp_path}/asked"\necho abc\nexit {exits}\n')
    stand_in.chmod(0o755)
    (tmp_path / "outputs").write_text("")
    subprocess.run(["bash", "-eo", "pipefail", "-c", step["run"]], capture_output=True, text=True,
                   timeout=60, env={"PATH": f"{tmp_path}:{os.environ['PATH']}",
                                    "GITHUB_OUTPUT": str(tmp_path / "outputs"), **env})
    return (tmp_path / "asked").read_text(), (tmp_path / "outputs").read_text().splitlines()


@pytest.mark.parametrize("kind,retries", [("nightly", True), ("patch", False), ("minor", False)])
def test_only_a_nightly_plan_runs_ci_again(tmp_path, kind, retries):
    asked, _ = _run_step(tmp_path, "plan", "ci", "python3", KIND=kind, SHA="abc")
    assert ("--retry" in asked.split()) is retries


@pytest.mark.parametrize("exits,marked", [(night.MOVED, True), (1, False), (0, False)])
def test_a_main_that_moved_twice_marks_the_night_recoverable(tmp_path, exits, marked):
    _, outputs = _run_step(tmp_path, "version", "second", "python", exits,
                           VERSION="0.3.16", ISSUE="", AUTHOR="app")
    assert ("retryable=true" in outputs) is marked


def test_workflow_records_the_recovery_marker_only_before_merge():
    workflows = Path(__file__).resolve().parents[1] / ".github/workflows"
    jobs = yaml.safe_load((workflows / "nightly-release.yml").read_text())["jobs"]
    assert jobs["version"]["name"] == "the version pull request"
    step, = [s for s in jobs["version"]["steps"] if s.get("name") == night.RECOVERY_STEP]
    assert "failure()" in step["if"] and "outputs.retryable" in step["if"]
    assert "--retry" in next(s["run"] for s in jobs["plan"]["steps"] if s.get("id") == "ci")
    alert = yaml.safe_load((workflows / "nightly-alert.yml").read_text())
    assert alert["permissions"] == {"contents": "read", "actions": "read"}
    released = yaml.safe_load((workflows / "nightly-release.yml").read_text())
    assert alert[True]["workflow_run"] == {
        "workflows": [released["name"]], "types": ["completed"], "branches": [night.MAIN]}
    # the lines the script tells summer from winter by (YAML reads the key `on` as true)
    assert [one["cron"] for one in alert[True]["schedule"]] == ["7 5 * * *", "7 6 * * *"]
    steps = alert["jobs"]["alert"]["steps"]
    assert "NIGHTLY_TEAMS_WEBHOOK" not in str(steps[:-1])
    assert steps[-1]["run"] == "python3 -m scripts.nightly_teams"
    assert steps[-1]["if"] == "steps.check.outputs.alert == 'true'"


@pytest.mark.parametrize("month,hour", [(1, 6), (7, 5)])
def test_deadline_is_in_lisbon_even_if_the_runner_is_late(monkeypatch, month, hour):
    now = datetime(2027, month, 5, 10, tzinfo=UTC)
    event = {"schedule": f"7 {hour} * * *"}
    release = dict(draft=False, prerelease=False, tag_name="v1.2.3",
                   published_at=now.replace(hour=hour).isoformat())
    monkeypatch.setattr(alerts.subprocess, "check_output", lambda *a, **k: json.dumps([release]))
    assert alerts.alert(event, now, "") is None
    release["draft"] = True
    assert "06:00" in alerts.alert(event, now, "")
    release.update(draft=False, published_at=now.isoformat())
    assert "06:00" in alerts.alert(event, now, "")
    assert alerts.alert({"schedule": f"7 {11-hour} * * *"}, now, "") is None


# Lisbon's clocks change on 28 March and 31 October 2027.
@pytest.mark.parametrize("day", [date(2027, 1, 5), date(2027, 3, 27), date(2027, 3, 28),
                                 date(2027, 3, 29), date(2027, 7, 5), date(2027, 10, 30),
                                 date(2027, 10, 31), date(2027, 11, 1)])
@pytest.mark.parametrize("late", [timedelta(0), timedelta(hours=19)],
                         ids=["on time", "past midnight"])
def test_one_schedule_alone_tells_of_each_night_however_late_it_starts(monkeypatch, day, late):
    monkeypatch.setattr(alerts.subprocess, "check_output", lambda *a, **k: "[]")
    said = []
    for hour in (5, 6):
        started = datetime(day.year, day.month, day.day, hour, 7, tzinfo=UTC) + late
        said.append(alerts.alert({"schedule": f"7 {hour} * * *"}, started, ""))
    told, = [one for one in said if one]
    assert str(day) in told


def test_failure_alert_only_for_automatic_runs():
    run = dict(event="workflow_dispatch", actor={"login": "bot"}, run_attempt=1,
               conclusion="failure", id=45)
    now = datetime(2027, 1, 1, 3, tzinfo=UTC)
    assert "/runs/45" in alerts.alert({"workflow_run": run}, now, "bot")
    assert alerts.alert({"workflow_run": run}, now, "other") is None
    run["event"] = "schedule"
    assert "/runs/45" in alerts.alert({"workflow_run": run}, now, "")
    run["conclusion"] = "success"
    assert alerts.alert({"workflow_run": run}, now, "") is None


@pytest.mark.parametrize("jobs,told", [
    ([], False),
    ([{"name": "the plan", "steps": []}], False),
    ([{"name": "the plan", "steps": [{"name": "Set up job"}]}], True),
])
def test_a_run_cancelled_in_the_queue_is_no_failure(monkeypatch, jobs, told):
    run = dict(event="schedule", actor={"login": "bot"}, run_attempt=1, conclusion="cancelled", id=45)
    monkeypatch.setattr(alerts.subprocess, "check_output", lambda *a, **k: json.dumps({"jobs": jobs}))
    said = alerts.alert({"workflow_run": run}, datetime(2027, 1, 1, 3, tzinfo=UTC), "")
    assert bool(said) is told


def test_an_alert_writes_the_card_and_asks_for_it_to_be_sent(tmp_path, monkeypatch):
    run = dict(event="schedule", actor={"login": "bot"}, run_attempt=1, conclusion="failure", id=45)
    (tmp_path / "event").write_text(json.dumps({"workflow_run": run}))
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(tmp_path / "event"))
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "output"))
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    alerts.main()
    assert (tmp_path / "output").read_text() == "alert=true\n"
    assert "/runs/45" in (tmp_path / "card.json").read_text()


@pytest.mark.parametrize("error,allowed", [
    (night.ChecksTimedOut("checks still running"), True),
    (night.Stop("review refused"), False),
])
def test_only_a_pre_merge_timeout_marks_a_stopped_pull_request(tmp_path, monkeypatch, error, allowed):
    def fail(*args, **kwargs):
        raise error

    output = tmp_path / "output"
    monkeypatch.setattr(night, "pull_request", fail)
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert night.main(["pull-request", "0.3.16"]) == 1
    assert ("retryable=true" in output.read_text().splitlines()) is allowed
