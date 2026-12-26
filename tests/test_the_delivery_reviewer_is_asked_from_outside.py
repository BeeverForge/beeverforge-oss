"""An evaluation kept outside this repository asks the delivery reviewer through
`.bvl/delivery-reviewer.py`, which calls it as the calibration does (ADR-0071).

Nothing is stood in for but the harness's program, which prints what the pinned CLI prints.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path

import pytest

from tests import claude_cli_output as cli

ADAPTER = Path(__file__).resolve().parents[1] / ".bvl" / "delivery-reviewer.py"
CRITERION = "The export lists every row"
CHANGE = {
    "title": "Export the bookings", "objective": "A person downloads the bookings.",
    "criteria": [CRITERION], "diff": "--- a/export.py\n+++ b/export.py\n@@\n+def export(rows):\n",
    "validations": [{"name": "test", "command": "pytest", "passed": True, "exit_code": 0}],
}
_CLAUDE = """#!{python}
import pathlib, sys
here = pathlib.Path(__file__).parent
(here / "asked").write_text(sys.stdin.read())
sys.stdout.write((here / "says").read_text())
sys.exit(int((here / "ends").read_text()))
"""


@pytest.fixture
def ask():
    spec = importlib.util.spec_from_file_location("delivery_reviewer_adapter", ADAPTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.ask


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """The harness's program: `claude(stdout, code)` sets what it prints and how it ends."""
    room = tmp_path / "bin"
    room.mkdir()
    program = room / "claude"
    program.write_text(_CLAUDE.format(python=sys.executable))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{room}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("BEEVERFORGE_HARNESS_REVIEWER", "claude_code")
    monkeypatch.setenv("BEEVERFORGE_REVIEWER_MODEL", "the-reviewers-model")

    def says(stdout: str, code: int = 0) -> Path:
        (room / "says").write_text(stdout)
        (room / "ends").write_text(str(code))
        return room / "asked"

    return says


def _review(status: str, evidence: str, decision: str) -> str:
    return json.dumps({
        "decision": decision, "score": 80, "summary": "read", "findings": [],
        "acceptance": [{"criterion": f"1. {CRITERION}", "status": status, "evidence": evidence}]})


@pytest.mark.parametrize("review, outcome", [
    (_review("passed", "gate:test — tests/test_export.py", "approved"), "approve"),
    (_review("failed", "the export stops at ten rows", "rejected"), "reject"),
    # the reviewer's own word is "approved", and nothing executed what it says is met
    (_review("passed", "read in export.py", "approved"), "inconclusive"),
])
def test_the_outcome_is_what_the_platform_makes_of_the_answer(ask, claude, review, outcome):
    asked = claude(cli.stdout(cli.init_event(), cli.result_event(review, cost=0.25)))

    got = ask(CHANGE)

    assert got["values"] == {"outcome": outcome}
    assert got["model_used"] == "the-reviewers-model" and got["cost_usd"] == 0.25
    assert json.loads(got["answer"])["summary"] == "read" and "warnings" not in got
    prompt = asked.read_text()
    assert "# Ticket 1: Export the bookings" in prompt and CRITERION in prompt
    assert CHANGE["diff"] in prompt and "Review rubric" in prompt


@pytest.mark.parametrize("answer", ["", "I would rather talk about it."])
def test_an_answer_nobody_can_read_is_an_answer_and_says_so(ask, claude, answer):
    claude(cli.stdout(cli.init_event(), cli.result_event(answer)))

    got = ask(CHANGE)

    assert got["answer"] == answer and got["values"] == {"outcome": "inconclusive"}
    [warning] = got["warnings"]
    assert "could not be read" in warning


@pytest.mark.parametrize("stdout, code, why", [
    ("".join(json.dumps(e) + "\n" for e in cli.measured("stream-json-verbose.stdout.jsonl")), 1,
     "NEVER RAN"),                                    # the pinned CLI with no credential
    ("", 1, "did not complete|could not be parsed"),  # it died before it said anything
    ("sh: 1: claude: not found\n", 127, "never ran"),
])
def test_a_reviewer_that_was_not_asked_is_an_error_and_no_outcome(ask, claude, stdout, code, why):
    claude(stdout, code)

    with pytest.raises(RuntimeError, match=why):
        ask(CHANGE)
