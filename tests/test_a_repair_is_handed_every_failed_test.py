"""#1124, part a — the pass that repairs a red gate reads why each test failed, not only which did.

WHAT HAPPENED. The brief carried the last 40 lines of the gate. With several failed tests those are
pytest's short summary: the assertion that says why each one failed is above them, and the agent
repaired what it could not see.

The output read here is real pytest's, from a project written by the test, except where a size no
real run would reach in a test's time is asked about.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
    ValidationResult,
)
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator.failed_tests_said import MOST_CHARS, failures_said
from beeverforge.orchestrator.machine import _failing_gates_said
from tests.test_walking_skeleton import (
    FakeTracker,
    _runner,
    repo,  # noqa: F401 — the fixture: a real repository with a bare origin to push to
)

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")

TICKET = Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])
PYTEST = f"{sys.executable} -m pytest -p no:cacheprovider -p no:randomly"

#: Three failures, each with an assertion diff of its own, and each longer than 40 lines.
THREE = "".join(f'''
def test_{name}():
    expected = [f"{name} line {{n}}" for n in range(60)]
    got = [*expected[:30], "{name} IS WRONG HERE", *expected[31:]]
    assert got == expected
''' for name in ("alpha", "beta", "gamma"))


class _Repairs:
    """Writes three failing tests, then mends them, and keeps what it was handed."""

    def __init__(self) -> None:
        self.handed: list[str] = []

    def execute(self, *, sandbox, workspace, context):
        (Path(workspace.path) / "test_three.py").write_text(THREE)
        return AgentRunResult(ok=True)

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.handed.append(failure_log)
        (Path(workspace.path) / "test_three.py").write_text("def test_it():\n    pass\n")
        return AgentRunResult(ok=True)


def test_every_failed_tests_diff_reaches_the_pass_and_the_journal(repo, tmp_path):  # noqa: F811
    agent, sink = _Repairs(), InMemoryEventSink()

    result = _runner(repo, FakeTracker(TICKET), Manifest(validate={"test": f"{PYTEST} -vv"}),
                     tmp_path, agent=agent, events=sink).run("#1")

    assert result.state is JobState.PR_OPEN, result.note
    brief, = agent.handed
    journal, = (e.data["failures"] for e in sink.events
                if e.kind == "validation" and "failures" in e.data)
    for said in (brief, journal):
        assert len(said.splitlines()) > 120
        for name in ("alpha", "beta", "gamma"):
            assert f"_ test_{name} _" in said
            assert f"At index 30 diff: '{name} IS WRONG HERE' != '{name} line 30'" in said
            assert f"'{name} line 0'" in said and f"'{name} line 59'" in said, "cut"
        assert "left out" not in said


def test_the_card_still_gets_the_short_tail(repo, tmp_path):  # noqa: F811
    """What a person reads on the card is the last lines, as before."""
    agent = _Repairs()
    agent.repair = lambda **_: AgentRunResult(ok=True)  # mends nothing
    tracker = FakeTracker(TICKET)

    result = _runner(repo, tracker, Manifest(validate={"test": PYTEST}), tmp_path,
                     agent=agent).run("#1")

    assert result.state is JobState.ON_HOLD
    assert len(result.validations[0].output_tail.splitlines()) == 40
    assert len(result.note.splitlines()) < 30
    assert "`test` exited 1, 3 failing tests:\n\n" in result.note, result.note
    assert ", on " not in result.note, result.note


def test_the_card_names_every_failed_test_when_pytest_expands_its_summary_like_ci():
    """On CI pytest writes each failure's explanation under its FAILED line in the short summary,
    so the last forty lines hold no FAILED line; the names and count come from the whole failure
    section the card already keeps, not from the clipped tail."""
    output_tail = "\n".join(f"    'gamma line {n}'," for n in range(40))
    failures = "\n".join([
        f"{' short test summary info ':=^80}",
        "FAILED test_a.py::test_alpha - AssertionError: assert [...]",
        *[f" +  where {n} = 'alpha line {n}'" for n in range(40)],
        "FAILED test_a.py::test_beta - AssertionError: assert [...]",
        "FAILED test_a.py::test_gamma - AssertionError: assert [...]",
        f"{' 3 failed in 0.03s ':=^80}",
    ])

    said = _failing_gates_said([ValidationResult(
        name="test", command="pytest -q", exit_code=1, passed=False,
        output_tail=output_tail, failures=failures)])

    assert "`test` exited 1, 3 failing tests:\n\n" in said, said
    assert "test_a.py::test_alpha" in said and "test_a.py::test_gamma" in said, said


def test_the_failures_do_not_cross_the_engine(repo, tmp_path):  # noqa: F811
    """Read in the process that ran the gate. The engine keeps a copy of all that crosses it."""
    agent = _Repairs()
    agent.repair = lambda **_: AgentRunResult(ok=True)

    result = _runner(repo, FakeTracker(TICKET), Manifest(validate={"test": PYTEST}), tmp_path,
                     agent=agent).run("#1")

    assert result.validations[0].failures
    assert "failures" not in result.model_dump()["validations"][0]
    assert '"failures"' not in result.model_dump_json()


# ═══ reading the sections ═══════════════════════════════════════════════════════════════════════

def _part(name: str, body: str) -> str:
    return f"{f' {name} ':_^80}\n\n{body}\nE   assert {name} is the last line\n"


def _output(*parts: str, summary: str = "", between: str = "",
            last: str = " 1 failed, 3 passed in 0.10s ") -> str:
    return (f"{' test session starts ':=^80}\ncollected 9 items\n\ntest_a.py FF..\n\n"
            f"{' FAILURES ':=^80}\n{''.join(parts)}{between}"
            f"{' short test summary info ':=^80}\n{summary}FAILED test_a.py::test_x - assert 0\n"
            f"{last:=^80}\n")


def test_what_is_not_about_a_failure_is_left_out():
    said = failures_said(_output(
        _part("test_x", "x = 1"),
        between=f"{' tests coverage ':=^80}\nshop.py 10 0 100%\n"
                f"{' warnings summary ':=^80}\nDeprecationWarning: a thousand of these\n"))

    assert said.startswith(f"{' FAILURES ':=^80}") and "test_x is the last line" in said
    assert "FAILED test_a.py::test_x" in said and "1 failed, 3 passed" in said
    for other in ("DeprecationWarning", "shop.py 10 0", "collected 9 items"):
        assert other not in said


def test_the_coverage_report_pytest_cov_prints_is_left_out():
    """pytest-cov writes its report between the failures and the summary under dashes."""
    said = failures_said(_output(
        _part("test_x", "x = 1"),
        between=f"{'-' * 10} coverage: platform linux, python 3.12.0-final-0 {'-' * 10}\n"
                "Name          Stmts   Miss  Cover\n"
                "---------------------------------\n"
                "shop.py          10      0   100%\n"
                "TOTAL            10      0   100%\n"))

    assert "test_x is the last line" in said and "FAILED test_a.py::test_x" in said
    for other in ("coverage:", "shop.py          10"):
        assert other not in said


def test_a_module_that_does_not_load_is_a_failure_too():
    output = (f"{' ERRORS ':=^80}\n{' ERROR collecting test_a.py ':_^80}\nE   ImportError: no shop\n"
              f"{' short test summary info ':=^80}\nERROR test_a.py\n{' 1 error in 0.1s ':=^80}\n")

    assert failures_said(output) == output.rstrip("\n")


def test_a_failing_test_that_ran_pytest_itself_ends_nothing():
    """Its part holds the headings of the run it made."""
    warned = f"{' warnings summary ':=^80}\nDeprecationWarning: said by "
    inner = _output(_part("test_inner", "inner"), between=f"{warned}the inner run\n")

    said = failures_said(_output(_part("test_outer", inner), _part("test_after", "after"),
                                 between=f"{warned}the gate\n"))

    assert "test_after is the last line" in said and "test_inner is the last line" in said
    assert "said by the inner run" in said and "said by the gate" not in said


@pytest.mark.parametrize("output", [
    "", "npm ERR! Test failed.", "FAIL src/a.test.js\n  ● adds\n    expected 3\n",
    "collected 4 items\nKilled\n"])
def test_an_output_with_no_such_section_says_nothing_here(output):
    """Another runner, or a run that was killed: its last lines stay what the pass is handed."""
    assert failures_said(output) == ""


# ═══ the size ═══════════════════════════════════════════════════════════════════════════════════

def test_past_the_size_the_longest_are_cut_in_the_middle_and_it_says_so():
    short = _part("test_short", "\n".join(f"short {n}" for n in range(50)))
    long = [_part(f"test_long_{i}", "\n".join(f"long {i} line {n}" for n in range(6000)))
            for i in range(2)]

    said = failures_said(_output(long[0], short, long[1]))

    assert MOST_CHARS * 0.95 < len(said) <= MOST_CHARS
    assert said.startswith(f"[cut to {MOST_CHARS} characters: ")
    assert short.strip() in said, "a short one was cut while a long one had room to give"
    for i in (0, 1):
        assert f"_ test_long_{i} _" in said
        assert f"long {i} line 0\n" in said and f"long {i} line 3000\n" not in said
        assert f"E   assert test_long_{i} is the last line" in said, "the assertion was cut"
    assert said.count("left out here …]") == 2
    assert "FAILED test_a.py::test_x" in said


def test_a_thousand_failures_are_each_named_for_as_long_as_there_is_room():
    parts = [_part(f"test_{n}", "\n".join(f"{n} {m}" for m in range(200))) for n in range(300)]

    said = failures_said(_output(*parts, summary="FAILED test_a.py::test_y - x\n" * 3000))

    assert len(said) <= MOST_CHARS
    assert all(f"_ test_{n} _" in said for n in range(300))
    assert "E   assert test_0 is the last line" in said, "not one is shown"


def test_so_many_failures_that_their_names_overflow_keep_the_summary_and_count_what_is_left():
    """Past a few hundred, the names alone fill the room: the cut is made among them, and says how
    many it left out, and the summary with the run's last line is still there."""
    total = 900
    name = "test_{:04}_" + "x" * 40
    parts = [_part(name.format(n), "boom") for n in range(total)]
    summary = "".join(f"FAILED test_a.py::{name.format(n)} - assert 0\n" for n in range(total))
    last = f" {total} failed in 12.34s "

    said = failures_said(_output(*parts, summary=summary, last=last))

    named = [n for n in range(total) if f" {name.format(n)} " in said]
    left_out = int(re.search(r"and (\d+) more failed tests are not named", said).group(1))
    assert len(said) <= MOST_CHARS and 0 < len(named) < total
    assert named == list(range(len(named))), "the first of them, in order"
    assert len(named) + left_out == total
    assert "every failed test is named" not in said
    assert f"{' short test summary info ':=^80}" in said
    assert said.endswith(f"{last:=^80}"), "the run's last line is gone"


def test_a_long_summary_cut_short_leaves_every_traceback_whole_when_they_all_fit():
    """Once the summary is bounded, the few short bodies fit; none is cut or reduced to its name."""
    parts = [f"___ test_{n:03} ___\n{'y' * 80}\n" for n in range(300)]

    said = failures_said(_output(*parts, summary="z" * 20_000))

    assert len(said) <= MOST_CHARS
    assert said.count("y" * 80) == len(parts)
    assert all(f"___ test_{n:03} ___" in said for n in range(len(parts)))


def test_a_test_name_longer_than_its_share_never_pushes_the_output_past_the_cap():
    """The first line of a failure is kept whole; when the names alone overflow, they are cut by
    count and the summary and last line stay."""
    name = "test_{:04}_" + "x" * 700
    parts = [f"____ {name.format(n)} ____\n\nboom\n"
             f"E   assert {name.format(n)} is the last line\n" for n in range(60)]
    summary = "".join(f"FAILED test_a.py::{name.format(n)} - assert 0\n" for n in range(60))
    last = " 60 failed in 1.00s "

    said = failures_said(_output(*parts, summary=summary, last=last))

    named = [n for n in range(60) if f" {name.format(n)} " in said]
    left_out = int(re.search(r"and (\d+) more failed tests are not named", said).group(1))
    assert len(said) <= MOST_CHARS
    assert 0 < len(named) < 60 and len(named) + left_out == 60
    assert said.endswith(f"{last:=^80}"), "the run's last line is gone"


def test_just_within_the_size_nothing_is_cut():
    output = _output(_part("test_x", ""))
    fill = MOST_CHARS - len(failures_said(output))

    exact = failures_said(_output(_part("test_x", "y" * fill)))
    over = failures_said(_output(_part("test_x", "y" * (fill + 1))))

    assert len(exact) == MOST_CHARS and "left out" not in exact
    assert len(over) <= MOST_CHARS and "left out here" in over
