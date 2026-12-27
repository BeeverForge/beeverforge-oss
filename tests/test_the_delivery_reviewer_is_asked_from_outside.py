"""An evaluation kept outside this repository asks the delivery reviewer through
`.bvl/delivery-reviewer.py`, which calls it as the calibration does (ADR-0071).

Nothing is stood in for but the harness's program, which prints what the pinned CLI prints. The
pipeline that runs the evaluation is read as GitHub reads it: its YAML, parsed.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import yaml

from tests import claude_cli_output as cli

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / ".bvl" / "delivery-reviewer.py"
PIPELINE = ROOT / ".github" / "workflows" / "bvl-delivery-reviewer-calibration.yml"
RECORDED = ROOT / "tests" / "fixtures" / "review_calibration"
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


def _steps() -> dict[str, dict]:
    return {s["name"]: s for s in yaml.safe_load(PIPELINE.read_text())["jobs"]["evaluate"]["steps"]
            if "name" in s}


def test_the_pipeline_asks_the_model_the_recorded_calibration_asked(ask, claude, monkeypatch):
    """Two measurements of the reviewer are compared only when one model answered both."""
    recorded = json.loads(max(RECORDED.glob("*.json")).read_text())["reviewer"]
    settings = re.findall(r'^echo "(\w+)=(.+)" >> "\$GITHUB_ENV"$',
                          _steps()["Install the agent"]["run"], re.M)
    claude(cli.stdout(cli.init_event(), cli.result_event("")))
    for name in ("BEEVERFORGE_HARNESS_REVIEWER", "BEEVERFORGE_REVIEWER_MODEL"):
        monkeypatch.delenv(name)
    for name, value in settings:
        monkeypatch.setenv(name, value)

    assert ask(CHANGE)["model_used"] == recorded["model"]
    assert dict(settings)["BEEVERFORGE_HARNESS_REVIEWER"] == recorded["harness"]


@pytest.mark.parametrize("program, code", [
    (b"\x00claude-opus-5-5\x00claude-opus-5-6\x00", 0), (b"\x00claude-opus-5-5\x00", 1)])
def test_the_pipeline_ends_at_a_claude_code_that_does_not_know_the_model(tmp_path, program, code):
    """The pipeline's own line, run over a program that has the model's name and one that has not."""
    [asks] = [line for line in _steps()["Install the agent"]["run"].splitlines()
              if line.startswith("grep ")]
    (tmp_path / "agent" / "bin").mkdir(parents=True)
    (tmp_path / "agent" / "bin" / "claude").write_bytes(program)

    ended = subprocess.run(["bash", "-ec", asks],
                           env={"PATH": os.environ["PATH"], "RUNNER_TEMP": str(tmp_path)})

    assert ended.returncode == code


def test_what_the_installation_writes_in_the_checkout_is_ignored_by_git():
    """`pip install -e .` writes the package's metadata beside it, and a round of a checkout with
    changes is marked as one. Everything else the step writes is under `$RUNNER_TEMP`."""
    name = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["name"]
    written = [f"{name}.egg-info/PKG-INFO", f"build/lib/{name}/__init__.py"]

    seen = subprocess.run(["git", "check-ignore", "--no-index", *written], cwd=ROOT,
                          capture_output=True, text=True)

    assert seen.stdout.split() == written, seen.stderr


def test_the_pipeline_hands_the_credential_to_the_round_alone():
    """What it installs and what it downloads run without the credential of the model: outside the
    `env` of the round's own step, nothing of the file names it — the file's `env`, the job's or a
    step with no name included."""
    whole = yaml.safe_load(PIPELINE.read_text())
    [the_round] = [step for step in whole["jobs"]["evaluate"]["steps"]
                   if step.get("name") == "Run the round"]

    assert the_round.pop("env") == {
        "CLAUDE_CODE_OAUTH_TOKEN": "${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}"}
    # an expression reads `SECRETS` as `secrets`
    rest = json.dumps(whole).lower()
    assert "secrets" not in rest and "claude_code_oauth_token" not in rest
    assert ".bvl/delivery-reviewer.py" in the_round["run"] and ADAPTER.is_file()
