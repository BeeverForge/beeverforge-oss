"""#743 — the failing log a CI repair is briefed from carries its `##[error]` lines.

WHAT IT COST. `failed_ci_logs` (GitHub and Azure DevOps) handed the repair `truncated_tail` of the
failing log: its last 6,000 characters. A required check failed on its first step (a branch-name
validation exiting 255 with a clear `##[error]` line); the failed log was about 251,000 characters
and its last 6,000 were all post-job cleanup. CI repair ran twice and both passes changed nothing,
because neither saw what failed.

    GitHub       a ~250,000-character log whose error is far from the end keeps the error line,
                 its 40 lines of context, and the log's end, within `max_chars`
    Azure        the same for each failing step, each window naming its `### <step>` heading
    no error     a log with no `##[error]` line is exactly `truncated_tail`, as before
    the helper   windows merge, the bound holds under many errors, context is 40 lines, the end
                 fills the budget, the excerpt opens with `LOG_CUT_MARKER`
    the record   the worker log says when an excerpt was error-anchored, with counts only

The name this run adds (`error_anchored_excerpt`) is imported inside the tests
that use it, so the file still runs against the base code.

The mutation plan is `tools/mutations/743_a_repair_log_excerpt_carries_the_error.py`.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from beeverforge.adapters.forge import base
from beeverforge.runtime import repairable
from tests import test_a_failing_check_is_read_for_what_it_is as ado
from tests import test_a_red_check_the_diff_does_not_touch_is_rerun_before_an_agent_is_paid as rr
from tests.test_a_cut_ci_log_says_it_was_cut import _github

FIXTURES = Path(__file__).parent / "fixtures"
GH_SAMPLE = FIXTURES / "gh" / "run_view_log_failed_error.txt"
ADO_SAMPLE = FIXTURES / "azure-devops" / "build_log_failed_record.json"
STAMP = "2026-11-28T14:02:26.2098742Z"


def _gh_line(step: str, text: str) -> str:
    """One line in `gh run view --log-failed`'s shape: `<job>\\t<step>\\t<timestamp> <text>`."""
    return f"validate\t{step}\t{STAMP} {text}"


ERROR = _gh_line("UNKNOWN STEP", "##[error]branch name feature/x does not match issue-*")
#: 45 set-up lines, the error, then post-job cleanup to about 250,000 characters.
SETUP = [_gh_line("UNKNOWN STEP", f"setup line {i:03d}") for i in range(45)]
CLEANUP = [_gh_line("Post Run actions/checkout@v4", f"cleanup line {i:05d}")
           for i in range(2900)]
LONG_LOG = "\n".join([*SETUP, ERROR, *CLEANUP])


def _anchored(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records
            if r.name == "beeverforge.forge" and "error-anchored" in r.getMessage()]


# ═══ GitHub ═════════════════════════════════════════════════════════════════════════════════════

def test_github_a_long_failing_log_keeps_its_error_line(monkeypatch):
    assert len(LONG_LOG) > 245_000, "premise: the log is as long as the one measured"
    got = _github(monkeypatch, LONG_LOG).failed_ci_logs(pr=rr.PR, max_chars=6000)
    assert ERROR in got, "the repair was briefed without the line saying what failed"
    assert "\n".join(SETUP[-40:] + [ERROR]) in got, "the 40 lines before the error are missing"
    assert got.rstrip().endswith(CLEANUP[-1]), "the log's end is missing"
    assert base.LOG_CUT_MARKER in got
    assert len(got) <= 6000


def test_github_the_recorded_sample_keeps_its_error(monkeypatch):
    # gh prints colour codes as the text `^[` (measured: `runtime/repairable.py`'s `_COLOUR`), so
    # the sample keeps them that way — and a raw ESC byte would stop `gh pr diff` printing the diff.
    sample = GH_SAMPLE.read_text().rstrip("\n").split("\n")
    errors = [line for line in sample if "##[error]" in line]
    cleanup = [line for line in sample if "\tPost Run " in line]
    assert errors and cleanup, "premise: the sample holds an error and post-job cleanup"
    padded = "\n".join(sample + cleanup * 40)
    assert len(padded) > 6000
    got = _github(monkeypatch, padded).failed_ci_logs(pr=rr.PR, max_chars=6000)
    for line in errors:
        assert line in got
    assert len(got) <= 6000


def test_github_a_log_with_no_error_line_gets_the_tail(monkeypatch):
    plain = "\n".join([*SETUP, *CLEANUP])
    got = _github(monkeypatch, plain).failed_ci_logs(pr=rr.PR, max_chars=6000)
    assert got == base.truncated_tail(plain, 6000)
    short = "\n".join(SETUP[:3])
    got = _github(monkeypatch, short).failed_ci_logs(pr=rr.PR, max_chars=6000)
    assert got == short
    assert base.LOG_CUT_MARKER not in got


# ═══ Azure DevOps ═══════════════════════════════════════════════════════════════════════════════

def _azure(records: list[tuple[str, int, list[str]]]):
    """A real Azure DevOps forge whose build 41 has one failed timeline record per entry."""
    routes = {"GET build/builds/41/timeline": {"records": [
        {"name": name, "result": "failed", "log": {"id": log_id}} for name, log_id, _ in records]}}
    for _name, log_id, lines in records:
        routes[f"GET build/builds/41/logs/{log_id}"] = {"count": len(lines), "value": lines}
    return ado._ado([ado._evaluation(ado.BUILD, "rejected", blocking=True, build_id=41,
                                     name="fx-ado-ci")], routes)


def _ado_log(step: str, error_at: int, length: int) -> list[str]:
    lines = [f"{STAMP} {step} line {i:04d}" for i in range(length)]
    lines[error_at] = f"{STAMP} ##[error]{step} exited with code 255"
    return lines


def test_ado_each_failing_step_keeps_its_error_and_its_heading():
    compile_log = _ado_log("compile", 60, 2000)
    lint_log = _ado_log("lint", 60, 2000)
    got = _azure([("compile", 9, compile_log), ("lint", 10, lint_log)]).failed_ci_logs(
        pr=ado.PR, max_chars=6000)
    assert compile_log[60] in got and lint_log[60] in got, "a failing step lost its error line"
    assert "### compile" in got and "### lint" in got, "a window does not name its step"
    assert len(got) <= 6000


def test_ado_the_recorded_sample_keeps_its_error():
    sample = json.loads(ADO_SAMPLE.read_text())
    record, lines = sample["record"], sample["log"]["value"]
    errors = [line for line in lines if "##[error]" in line]
    assert errors, "premise: the sample holds an error"
    padded = lines + [f"{STAMP} ##[section]Async Command End: Upload artifact"] * 200
    got = _azure([(record["name"], record["log"]["id"], padded)]).failed_ci_logs(
        pr=ado.PR, max_chars=6000)
    for line in errors:
        assert line in got
    assert f"### {record['name']}" in got
    assert len(got) <= 6000


def test_ado_a_log_with_no_error_line_gets_the_tail():
    lines = [f"{STAMP} pytest line {i:04d}" for i in range(2000)]
    got = _azure([("pytest", 9, lines)]).failed_ci_logs(pr=ado.PR, max_chars=6000)
    assert got == base.truncated_tail("### pytest\n" + "\n".join(lines), 6000)
    got = _azure([("pytest", 9, lines[:3])]).failed_ci_logs(pr=ado.PR, max_chars=6000)
    assert got == "### pytest\n" + "\n".join(lines[:3])


def _azure_build(records: list[dict], logs: dict[int, list[str]]):
    """A real Azure DevOps forge whose build 41 has this timeline and these logs."""
    routes = {"GET build/builds/41/timeline": {"records": records}}
    for log_id, lines in logs.items():
        routes[f"GET build/builds/41/logs/{log_id}"] = {"count": len(lines), "value": lines}
    return ado._ado([ado._evaluation(ado.BUILD, "rejected", blocking=True, build_id=41,
                                     name="fx-ado-ci")], routes)


THE_STEP = [f"{STAMP} FAILED tests/unit/test_clock.py::test_the_hour", f"{STAMP} 1 failed",
            f"{STAMP} ##[error]Bash exited with code '2'."]
THE_JOB = [f"{STAMP} preparing the machine, line {i:04d}" for i in range(900)] + THE_STEP


def test_ado_the_failed_step_s_own_log_is_read_whole_and_not_the_job_s_around_it():
    """As a real build answers: the stage, the job and the phase fail with their step, and the job's
    log is every step's. Read beside the step's, nothing of it was whole, so no build could be told
    from one the change broke, and an agent was paid for a test that failed by chance."""
    forge = _azure_build([
        {"type": "Stage", "name": "Validate", "result": "failed", "log": None},
        {"type": "Job", "name": "validate", "result": "failed", "log": {"id": 15}},
        {"type": "Phase", "name": "validate", "result": "failed", "log": {"id": 3}},
        {"type": "Task", "name": "Lint", "result": "succeeded", "log": {"id": 9}},
        {"type": "Task", "name": "Unit tests", "result": "failed", "log": {"id": 10}},
    ], {15: THE_JOB, 3: THE_JOB[:30], 9: [f"{STAMP} ok"], 10: THE_STEP})

    got = forge.failed_ci_logs(pr=ado.PR, max_chars=6000)

    assert got == "### Unit tests\n" + "\n".join(THE_STEP)
    assert repairable.log_names_the_change(got, ["app/summary.py"]) is False, "re-run, not repaired"
    assert repairable.log_names_the_change(got, ["tests/unit/test_clock.py"]) is True


def test_ado_a_job_that_failed_with_no_failed_step_is_read_by_its_own_log():
    """An agent lost, a job past its time: nothing inside it says it failed."""
    forge = _azure_build([
        {"type": "Job", "name": "validate", "result": "failed", "log": {"id": 15}},
        {"type": "Task", "name": "Unit tests", "result": "canceled", "log": {"id": 10}},
    ], {15: [f"{STAMP} ##[error]The agent lost communication with the server."], 10: THE_STEP})

    assert "lost communication" in forge.failed_ci_logs(pr=ado.PR, max_chars=6000)


def test_ado_a_second_job_that_failed_with_no_failed_step_is_read_beside_the_first_step():
    """A failed step in one job must not hide another job that failed with no failed step."""
    forge = _azure_build([
        {"id": "stage", "type": "Stage", "name": "Validate", "result": "failed", "log": None},
        {"id": "job1", "parentId": "stage", "type": "Job", "name": "first job",
         "result": "failed", "log": {"id": 15}},
        {"id": "step1", "parentId": "job1", "type": "Task", "name": "Unit tests",
         "result": "failed", "log": {"id": 10}},
        {"id": "job2", "parentId": "stage", "type": "Job", "name": "second job",
         "result": "failed", "log": {"id": 16}},
        {"id": "step2", "parentId": "job2", "type": "Task", "name": "Deploy",
         "result": "canceled", "log": {"id": 11}},
    ], {
        15: THE_JOB + [f"{STAMP} first job end"],
        10: THE_STEP,
        16: [f"{STAMP} ##[error]The agent lost communication with the server."],
        11: THE_STEP,
    })

    got = forge.failed_ci_logs(pr=ado.PR, max_chars=6000)

    assert "### Unit tests" in got and "### second job" in got
    assert "lost communication" in got and "first job end" not in got


# ═══ the record ═════════════════════════════════════════════════════════════════════════════════

def test_an_error_anchored_excerpt_is_logged(monkeypatch, caplog):
    with caplog.at_level(logging.INFO, logger="beeverforge.forge"):
        _github(monkeypatch, LONG_LOG).failed_ci_logs(pr=rr.PR, max_chars=6000)
    got = _anchored(caplog)
    assert len(got) == 1, "the worker log does not say the brief was error-anchored"
    message = got[0].getMessage()
    assert "1 ##[error] line(s) found, 1 kept" in message
    assert str(len(LONG_LOG)) in message
    assert "does not match" not in message, "the record carries log content"


def test_a_tail_only_excerpt_is_not_logged(monkeypatch, caplog):
    plain = "\n".join([*SETUP, *CLEANUP])
    with caplog.at_level(logging.INFO, logger="beeverforge.forge"):
        _github(monkeypatch, plain).failed_ci_logs(pr=rr.PR, max_chars=6000)
    assert _anchored(caplog) == []


# ═══ the helper ═════════════════════════════════════════════════════════════════════════════════

def _numbered(prefix: str, n: int) -> list[str]:
    return [f"{prefix} {i:04d}" for i in range(n)]


def test_overlapping_windows_merge():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = _numbered("line", 3000)
    lines[100] = "##[error] first"
    lines[110] = "##[error] second"
    got = error_anchored_excerpt("\n".join(lines), 6000)
    window = "\n".join(lines[60:111])
    assert window in got, "the two windows are not one run of lines"
    for line in lines[60:111]:
        assert got.count(line + "\n") == 1, f"{line!r} is repeated"


def test_many_errors_stay_within_max_chars():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = _numbered("before", 50) + [f"##[error] failure {i:03d}" for i in range(500)]
    lines += _numbered("after", 50)
    got = error_anchored_excerpt("\n".join(lines), 2000)
    assert len(got) <= 2000
    assert "##[error] failure 000" in got, "the first error, usually the cause, was dropped"
    kept = sum(1 for i in range(500) if f"##[error] failure {i:03d}" in got)
    assert 0 < kept < 500
    assert f"{500 - kept} ##[error] lines were left out" in got


def test_a_single_error_over_the_budget_is_cut():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = _numbered("before", 50) + ["##[error] " + "x" * 5000] + _numbered("after", 50)
    got = error_anchored_excerpt("\n".join(lines), 1000)
    assert len(got) <= 1000
    assert "##[error] xxxx" in got


def test_context_before_is_forty_lines():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    before = [f"before {d:03d}" for d in range(100, 0, -1)]  # distance from the error
    lines = before + ["##[error] boom"] + _numbered("after", 2000)
    got = error_anchored_excerpt("\n".join(lines), 4000)
    assert "before 040" in got
    assert "before 041" not in got


def test_the_tail_fills_the_rest_of_the_budget():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = _numbered("before", 10) + ["##[error] boom"] + _numbered("after", 5000)
    got = error_anchored_excerpt("\n".join(lines), 3000)
    assert got.endswith(lines[-1])
    assert 3000 - 20 <= len(got) <= 3000, f"the end does not fill the budget: {len(got)}"


def test_a_long_context_line_does_not_stop_shorter_ones_at_the_same_distance():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = _numbered("line", 3000)
    lines[99] = "long " + "y" * 3000
    lines[100] = "##[error] first"
    lines[199] = "short context of the second"
    lines[200] = "##[error] second"
    got = error_anchored_excerpt("\n".join(lines), 1000)
    assert len(got) <= 1000
    assert "short context of the second" in got, "one long line stopped every other window"
    assert lines[98] not in got, "context past the distance that did not fit was kept"


def test_a_heading_outside_the_window_is_kept():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    lines = ["### build"] + _numbered("step", 100) + ["##[error] boom"] + _numbered("after", 3000)
    text = "\n".join(lines)
    got = error_anchored_excerpt(text, 4000, heading=lambda line: line.startswith("### "))
    assert "### build" in got
    assert "### build" not in error_anchored_excerpt(text, 4000)


def test_the_excerpt_opens_with_the_cut_marker():
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    got = error_anchored_excerpt(LONG_LOG, 6000)
    assert got.startswith(base.LOG_CUT_MARKER)
    assert repairable.log_names_the_change(got, ["x/y.py"]) is True
    header = got.split("\n", 1)[0].replace(base.LOG_CUT_MARKER, "")
    assert not repairable.log_names_the_change(header, ["a/b.py", "x.ts", "README.md"])


def test_the_header_says_its_end_only_when_the_end_is_shown():
    """The review of #849: when the error lines and their context take the whole budget, nothing
    of the log's end is shown, and the header must not say it is."""
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    ends_on_its_error = "\n".join(f"setup {i}" for i in range(400)) + "\n##[error]boom"
    shown = error_anchored_excerpt(ends_on_its_error, max_chars=1200)
    assert "then its end" not in shown.split("\n", 1)[0], shown.split("\n", 1)[0]
    roomy = error_anchored_excerpt("noise\n##[error]boom\n" + "\n".join(
        f"cleanup {i}" for i in range(400)), max_chars=1200)
    assert "then its end" in roomy.split("\n", 1)[0], roomy.split("\n", 1)[0]


def test_under_a_tight_budget_the_end_goes_before_the_errors_nearest_context():
    """The maintainer's scope on #743: the end goes first, then context, then the error lines. Here
    the error and part of its context fit and the whole end does not: the nearest context is kept,
    the farthest is dropped, and the end is given only the scraps the context could not use — less
    than one more context line would need (the review of #849)."""
    from beeverforge.adapters.forge.base import error_anchored_excerpt

    setup = [f"setup line {i:02d} " + "s" * 30 for i in range(45)]
    log = "\n".join([*setup, "##[error]the step failed", *(f"cleanup {i}" for i in range(4000))])
    got = error_anchored_excerpt(log, max_chars=1000)
    assert "##[error]the step failed" in got, got
    assert setup[-1] in got and setup[-2] in got, got  # the nearest context is kept
    assert setup[0] not in got, got  # the farthest went first
    end = got.split("[... the end of the log:]", 1)[1] if "[... the end of the log:]" in got else ""
    assert len(end.strip()) < len(setup[0]), end  # the end had only what context could not use
