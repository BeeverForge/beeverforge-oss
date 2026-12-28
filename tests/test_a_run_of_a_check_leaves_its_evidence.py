"""Every run of a project's check leaves its time, its limit and its test counts: on the result,
in the job's journal, on the pull request and in the metrics store."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.run import CountedTests, ValidationResult
from beeverforge.observability.events import FileEventSink, JobEvent, now_iso
from beeverforge.observability.job_record import record_gate_runs
from beeverforge.observability.registry import deployment_metrics_sink
from beeverforge.orchestrator import gate_evidence, machine, tests_counted
from beeverforge.paths import events_file
from beeverforge.registry import Project, ProjectRegistry


def _counts(**numbers):
    return {"collected": None, "passed": None, "failed": None, "skipped": None, "errors": None,
            "deselected": None, **numbers}


PYTEST_VERBOSE = """\
============================= test session starts ==============================
collected 125 items / 3 deselected / 122 selected

tests/test_a.py::test_one PASSED                                         [  0%]
================= 120 passed, 2 skipped, 3 deselected in 75.00s (0:01:15) ======
"""
PYTEST_QUIET = "....ss\n120 passed, 2 skipped in 3.21s\n"
PYTEST_FAILURES = """\
collected 126 items
=========================== short test summary info ============================
FAILED tests/test_a.py::test_one - assert 0
=== 3 failed, 120 passed, 2 skipped, 1 error in 12.34s ===
"""
PYTEST_COLLECTION = """\
collected 0 items / 1 error
==================================== ERRORS ====================================
________________________ ERROR collecting tests/t.py ___________________________
=========================== short test summary info ============================
ERROR tests/t.py
!!!!!!!!!!!!!!!!!!!! Interrupted: 1 error during collection !!!!!!!!!!!!!!!!!!!!
=============================== 1 error in 0.20s ===============================
"""
DOTNET_ONE = ("Passed!  - Failed:     0, Passed:   120, Skipped:     2, Total:   122, "
              "Duration: 3 s - X.dll (net8.0)\n")
DOTNET_TWO = DOTNET_ONE + ("Failed!  - Failed:     1, Passed:     9, Skipped:     0, "
                           "Total:    10, Duration: 40 ms - Y.dll (net8.0)\n")
JEST = """\
Test Suites: 1 failed, 4 passed, 5 total
Tests:       1 failed, 2 skipped, 30 passed, 33 total
Time:        4.1 s
"""
VITEST = """\
 Test Files  1 failed | 4 passed (5)
      Tests  1 failed | 30 passed | 2 skipped (33)
   Duration  1.02s
"""
ANSI = ("\x1b[32m=================== \x1b[32m\x1b[1m7 passed\x1b[0m\x1b[32m in 0.50s"
        "\x1b[0m\x1b[32m ===================\x1b[0m\n")


@pytest.mark.parametrize("output, tool, counts", [
    (PYTEST_VERBOSE, "pytest", _counts(collected=122, deselected=3, passed=120, failed=0,
                                       skipped=2, errors=0)),
    ("collected 9 items / 1 error / 2 deselected / 1 skipped / 7 selected\n"
     "7 passed, 1 skipped, 2 deselected, 1 error in 1.00s\n", "pytest",
     _counts(collected=7, deselected=2, passed=7, failed=0, skipped=1, errors=1)),
    ("120 passed, 3 deselected in 3.21s\n", "pytest",
     _counts(deselected=3, passed=120, failed=0, skipped=0, errors=0)),
    (PYTEST_QUIET, "pytest", _counts(passed=120, failed=0, skipped=2, errors=0)),
    (PYTEST_FAILURES, "pytest",
     _counts(collected=126, passed=120, failed=3, skipped=2, errors=1)),
    (PYTEST_COLLECTION, "pytest", _counts(collected=0, passed=0, failed=0, skipped=0, errors=1)),
    (DOTNET_ONE, "dotnet", _counts(collected=122, passed=120, failed=0, skipped=2)),
    (DOTNET_TWO, "dotnet", _counts(collected=132, passed=129, failed=1, skipped=2)),
    (JEST, "jest", _counts(collected=33, passed=30, failed=1, skipped=2)),
    (VITEST, "vitest", _counts(collected=33, passed=30, failed=1, skipped=2)),
    (ANSI, "pytest", _counts(passed=7, failed=0, skipped=0, errors=0)),
])
def test_each_tools_summary_is_counted(output, tool, counts):
    read = tests_counted.read(output)

    assert read is not None and read.model_dump() == {**counts, "tool": tool}


def test_the_last_tools_summary_is_the_whole_answer():
    read = tests_counted.read(PYTEST_FAILURES + DOTNET_ONE)

    assert read.model_dump() == {**_counts(collected=122, passed=120, failed=0, skipped=2),
                                 "tool": "dotnet"}


@pytest.mark.parametrize("output", [
    "",
    "app.py:3:1: F401 'os' imported but unused\nFound 1 error.\n",
    "All checks passed!\n",
    "Last week 3 passed in 2.00s of review and the rest did not.\n",
    "Tests: we expect 30 passed, 33 total by Friday\n",
])
def test_output_with_no_summary_counts_nothing(output):
    assert tests_counted.read(output) is None


# ── running the checks ──────────────────────────────────────────────────────────────────────────

def test_each_run_keeps_its_time_its_limit_and_its_counts(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(machine, "_gate_clock", lambda: now[0])
    said = {"run-tests": (0, PYTEST_QUIET, 724.04), "run-lint": (0, "clean\n", 2.0),
            "run-scan": (127, f"sh: 1: scan: not found\n{PYTEST_QUIET}", 0.1)}

    def run(*, workspace, command, timeout):
        rc, out, took = said[command]
        now[0] += took
        return rc, out

    events = {}
    host = SimpleNamespace(
        sandbox=SimpleNamespace(run=run),
        manifest=Manifest(validate={
            "test": {"command": "run-tests", "timeout_minutes": 60}, "lint": "run-lint",
            "security": "run-scan"}, timeouts={"gate_minutes": 7}),
        _emit=lambda ticket, kind, text, **data: events.update({data["command"]: data}))

    ran = {v.name: v for v in machine.JobRunner._run_validations(host, None, [], None)}

    assert (ran["test"].seconds, ran["test"].limit_seconds) == (724.0, 3600)
    assert ran["test"].tests.passed == 120 and ran["test"].tests.skipped == 2
    assert (ran["lint"].seconds, ran["lint"].limit_seconds, ran["lint"].tests) == (2.0, 420, None)
    lost = ran["security"]
    assert lost.unrunnable and (lost.seconds, lost.limit_seconds, lost.tests) == (None,) * 3

    tests = events["run-tests"]
    assert (tests["seconds"], tests["limit_seconds"]) == (724.0, 3600)
    assert tests["tests"] == {"passed": 120, "failed": 0, "skipped": 2, "errors": 0,
                              "tool": "pytest"}
    assert (tests["gate"], tests["passed"], tests["advisory"]) == ("test", True, False)
    assert events["run-lint"]["limit_seconds"] == 420 and "tests" not in events["run-lint"]
    assert events["run-scan"]["passed"] is False
    assert not {"seconds", "limit_seconds", "tests"} & set(events["run-scan"])


# ── the pull request ────────────────────────────────────────────────────────────────────────────

def _result(name="test", **evidence) -> ValidationResult:
    return ValidationResult(name=name, command=f"run-{name}", exit_code=0, passed=True,
                            **evidence)


def _lines(*results) -> dict[str, str]:
    from beeverforge.orchestrator.machine import JobRunner
    from tests.test_a_failing_setup_is_not_silent import _ticket

    host = SimpleNamespace(_say=lambda key, **kw: key, manifest=Manifest())
    body = JobRunner._pr_body(host, _ticket(), RunResult(
        ticket_id="#1", state=JobState.PR_OPEN, validations=list(results)))
    return {r.name: next(row for row in body.splitlines() if f"`{r.command}`" in row)
            for r in results}


def test_each_line_of_the_pull_request_carries_its_evidence():
    before = "- ✅ `old`: `run-old` (exit 0)"
    lines = _lines(
        _result(seconds=724.0, limit_seconds=3600, tests=CountedTests(
            collected=122, passed=120, failed=0, skipped=2, errors=0, tool="pytest")),
        _result("lint", seconds=47.2, limit_seconds=1800),
        _result("old"))

    for said in ("12 min 04 s", "60 min", "122 tests", "120 passed", "0 failed", "2 skipped"):
        assert said in lines["test"]
    assert "error" not in lines["test"]
    for said in ("47 s", "30 min", "no test counts"):
        assert said in lines["lint"]
    assert lines["old"] == before


def test_a_line_says_the_deselected_after_the_outcomes_and_only_when_there_are_any():
    def line(output):
        return gate_evidence.said(_result(seconds=5.0, limit_seconds=60,
                                          tests=tests_counted.read(output)))

    some = line(PYTEST_VERBOSE)
    assert "122 tests" in some and some.endswith("3 deselected")
    assert "deselected" not in line(PYTEST_QUIET)
    assert "deselected" not in tests_counted.read(PYTEST_QUIET).model_dump(exclude_none=True)


def test_a_figure_the_tool_did_not_give_is_left_out():
    said = gate_evidence.said(_result(seconds=5.0, limit_seconds=90, tests=CountedTests(
        passed=4, errors=2, tool="pytest")))

    assert "4 passed" in said and "2 errors" in said and "1 min 30 s" in said
    assert "failed" not in said and "skipped" not in said and "tests:" not in said


# ── the records ─────────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_METRICS_TABLE", raising=False)
    monkeypatch.delenv("BEEVERFORGE_FORWARD_ENDPOINT", raising=False)
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv("BEEVERFORGE_LOG_DIR", str(tmp_path / "journals"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    return lambda: deployment_metrics_sink().records_of_kind("acme", "gate_run")


@pytest.fixture
def project(store, tmp_path) -> Project:
    made = Project(name="acme", repo_path=str(tmp_path))
    ProjectRegistry().add(made)
    return made


def _event(ts: str, **data) -> JobEvent:
    return JobEvent(ts=ts, job_id="#7", ticket_id="#7", kind="validation", message=data["gate"],
                    data=data)


BUILD, REPAIR = "2026-01-02T03:00:00+00:00", "2026-01-02T04:00:00+00:00"


def _journal(project) -> None:
    """A build's run and a repair's of one check, an event with no time, and a torn line."""
    sink = FileEventSink(events_file(project, "7"))
    sink.emit(_event(BUILD, gate="test", exit_code=1, passed=False, advisory=False,
                     seconds=724.0, limit_seconds=3600))
    sink.emit(_event(BUILD, gate="old", exit_code=0))
    with events_file(project, "7").open("a") as torn:
        torn.write('{"kind": "validation", "da\n[1]\n')
    sink.emit(_event(REPAIR, gate="test", exit_code=0, passed=True, advisory=False,
                     seconds=610.5, limit_seconds=3600,
                     tests={"passed": 120, "failed": 0, "tool": "pytest"}))


def test_every_run_in_the_journal_is_a_row_and_is_written_once(store, project):
    _journal(project)

    record_gate_runs(project="acme", issue="7")
    first = store()
    record_gate_runs(project="acme", issue="7")

    assert [(r["ts"], r["wall_s"], r["extra"]["gate"]) for r in first] == [
        (BUILD, 724.0, "test"), (REPAIR, 610.5, "test")]
    assert first[1]["extra"] == {
        "gate": "test", "limit_seconds": 3600, "exit_code": 0, "passed": True,
        "advisory": False, "tests": {"passed": 120, "failed": 0, "tool": "pytest"}}
    assert first[0]["extra"]["passed"] is False and first[0]["extra"]["tests"] is None
    assert store() == first


def test_a_later_passs_runs_are_rows_when_the_job_ends(store, project):
    import asyncio

    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import HoldSyncInput

    sink = FileEventSink(events_file(project, "7"))
    sink.emit(_event(BUILD, gate="test", exit_code=0, passed=True, seconds=724.0))
    record_gate_runs(project="acme", issue="7")
    sink.emit(_event(REPAIR, gate="test", exit_code=0, passed=True, seconds=610.5))

    asyncio.run(activities.record_outcome(
        HoldSyncInput(project="acme", issue="7", state="merged", note="")))

    assert [(r["ts"], r["wall_s"]) for r in store()] == [(BUILD, 724.0), (REPAIR, 610.5)]


def test_a_store_that_cannot_write_by_key_is_given_no_rows(store, project, monkeypatch):
    from beeverforge.observability import registry

    taken = []
    monkeypatch.setattr(registry, "deployment_metrics_sink",
                        lambda: SimpleNamespace(record=taken.append))
    _journal(project)

    record_gate_runs(project="acme", issue="7")

    assert taken == []


def test_a_job_with_no_journal_records_nothing(store, project):
    record_gate_runs(project="acme", issue="8")
    record_gate_runs(project="nobody-registered", issue="8")

    assert store() == []


def test_a_run_of_the_checks_is_read_back_from_its_journal(store, project, monkeypatch):
    now = [0.0]
    monkeypatch.setattr(machine, "_gate_clock", lambda: now[0])

    def run(*, workspace, command, timeout):
        now[0] += 33.0
        return (0, PYTEST_QUIET) if command == "run-tests" else (127, "sh: scan: not found")

    journal = FileEventSink(events_file(project, "7"))
    host = SimpleNamespace(
        sandbox=SimpleNamespace(run=run),
        manifest=Manifest(validate={"test": {"command": "run-tests", "timeout_minutes": 60},
                                    "security": "run-scan"}),
        _emit=lambda ticket, kind, text, **data: journal.emit(JobEvent(
            ts=now_iso(), job_id="#7", ticket_id="#7", kind=kind, message=text, data=data)))
    machine.JobRunner._run_validations(host, None, [], None)

    record_gate_runs(project="acme", issue="7")

    [row] = [r for r in store() if r["extra"]["gate"] == "test"]
    assert (row["wall_s"], row["extra"]["limit_seconds"], row["extra"]["passed"]) == (
        33.0, 3600, True)
    assert row["extra"]["tests"]["passed"] == 120 and row["extra"]["tests"]["skipped"] == 2
    assert "security" not in {r["extra"]["gate"] for r in store()}


def test_the_durable_driver_records_them(store, project):
    import asyncio

    from beeverforge.runtime.temporal import activities
    from beeverforge.runtime.temporal.io import JobMetricsInput

    _journal(project)
    asyncio.run(activities.record_job_metrics(JobMetricsInput(
        project="acme", issue="7", ts="2026-01-02T05:00:00+00:00")))

    assert sorted(row["wall_s"] for row in store()) == [610.5, 724.0]


def test_the_attended_driver_records_them(store, project, monkeypatch):
    from beeverforge import cli

    _journal(project)
    runner = SimpleNamespace(run=lambda issue: RunResult(ticket_id=issue, state=JobState.PR_OPEN))
    monkeypatch.setattr(cli, "build_runner", lambda *a, **kw: runner)

    cli._drive_one(project, "7", sandbox="worktree", image="")  # noqa: SLF001

    assert sorted(row["wall_s"] for row in store()) == [610.5, 724.0]


# ── what crosses the engine ─────────────────────────────────────────────────────────────────────

def test_nothing_of_the_evidence_travels_on_a_gates_result():
    measured = _result(seconds=724.0, limit_seconds=3600,
                       tests=CountedTests(passed=120, tool="pytest"))

    assert measured.model_dump() == _result().model_dump()
