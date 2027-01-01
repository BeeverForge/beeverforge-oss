"""A reviewer's finding names a file, and a line when it knows one. Every place a person or a pass
is told where it points says `file:line`, or the file alone — never a line nobody gave, and never
without the line somebody did."""

import pytest

from beeverforge.contracts import AcceptanceCheck, JobState, ReviewResult, RunResult
from beeverforge.contracts.review import Finding
from beeverforge.orchestrator.machine import _review_lines, _review_repair_brief
from beeverforge.orchestrator.merge_policy import format_review
from beeverforge.review import settles, verdict

FILE = "tests/test_marker.py"


def _review(line):
    return ReviewResult(
        decision="rejected", score=30, summary="the marker is not checked",
        acceptance=[AcceptanceCheck(criterion="the marker is checked", status="failed")],
        findings=[Finding(severity="high", description="nothing asserts the marker", file=FILE,
                          line=line, criterion="the marker is checked")])


def _run(review):
    return RunResult(ticket_id="#1", state=JobState.PR_OPEN, review=review,
                     criteria=["the marker is checked"])


def _at_the_gate(review):
    return verdict.of_result(_run(review))


#: everything that writes a finding's place, as the words somebody is given
WRITERS = {
    "the review posted on the pull request": format_review,
    "the pull request's description": lambda r: "\n".join(_review_lines(r)),
    "what a repair is told": lambda r: _review_repair_brief(r).words,
    "the pass for an unmet criterion": lambda r: settles.by_a_pass(_run(r)).instruction,
    "the merge gate's points": lambda r: "\n".join(verdict.headline(_at_the_gate(r))["points"]),
    "the merge gate's one line": lambda r: verdict.line(_at_the_gate(r)),
}


@pytest.mark.parametrize("written", WRITERS.values(), ids=WRITERS.keys())
def test_a_finding_with_no_line_names_the_file_alone(written):
    said = written(_review(None))

    assert FILE in said
    assert f"{FILE}:" not in said.replace(f"{FILE}: nothing", "")
    assert "None" not in said


@pytest.mark.parametrize("written", WRITERS.values(), ids=WRITERS.keys())
def test_a_finding_with_a_line_is_named_with_it(written):
    assert f"{FILE}:42" in written(_review(42))


def test_a_finding_at_the_merge_gate_carries_its_line():
    assert _at_the_gate(_review(42))["findings"][0]["line"] == 42


def test_a_finding_with_no_line_carries_none_to_the_merge_gate():
    assert "line" not in _at_the_gate(_review(None))["findings"][0]
