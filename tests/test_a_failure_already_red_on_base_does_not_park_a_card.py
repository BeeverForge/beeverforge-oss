# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest
import test_walking_skeleton as spine

from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)

_RED = "def test_{n}():\n    assert False, 'red'\n"


_GREEN = "def test_{n}():\n    assert True\n"


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return spine.repo.__wrapped__(tmp_path)


def _git(args: list[str], cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def _base_with(repo: Path, tests: dict[str, str]) -> None:
    (repo / "tests").mkdir(exist_ok=True)
    for name, body in tests.items():
        (repo / "tests" / f"test_{name}.py").write_text(body.format(n=name))
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "tests on main"], repo)
    _git(["push", "origin", "main"], repo)


class _Agent:
    """Writes `feature.py` and, per `card_tests`, tests of its own; counts and records repairs."""

    def __init__(self, card_tests: dict[str, str] | None = None, handle: str | None = None):
        self.card_tests = card_tests or {}
        self.handle = handle
        self.briefs: list[str] = []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        (workspace.path / "feature.py").write_text("x = 1\n")
        for name, body in self.card_tests.items():
            (workspace.path / "tests" / f"test_{name}.py").write_text(body.format(n=name))
        return AgentRunResult(ok=True, cost_usd=0.01, actions=["Edit: feature.py"],
                              resume_handle=self.handle)

    def repair(self, *, sandbox, workspace, context, failure_log, **_) -> AgentRunResult:
        self.briefs.append(failure_log)
        return AgentRunResult(ok=True, cost_usd=0.01)


def _ticket(n: str, criteria: str = "feature.py defines x") -> Ticket:
    return Ticket(id=f"#{n}", title="feature", objective="add x", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text=criteria)])


# ── A. real conditions: the platform actions and how each fails ──────────────────────────────────

_GATE = f"{sys.executable} -m pytest -q -p no:cacheprovider tests"


def test_a_forge_that_cannot_open_the_pull_request_holds_the_job_as_for_any_card(
        repo, tmp_path):
    """The one platform action after the comparison: open a PR with a body. Its failure is the
    forge's, in its own words, and parks the job as for any card — no repair was spent on the
    base-red test before it, and nothing merged. It was raised to the worker, which parked it; a
    hold made here keeps what was red on the base for the Resume that opens the PR (#952)."""
    _base_with(repo, {"a": _RED})

    class _Refusing(spine.FakeForge):
        def open_pr(self, **_):
            raise RuntimeError("the forge refused the pull request")

    tracker = spine.FakeTracker(_ticket("2014"), assignees=["someone"])
    agent = _Agent()
    runner = spine._runner(repo, tracker, Manifest(validate={"test": _GATE},
                                                   repair_max_attempts=2), tmp_path,
                           agent=agent, forge=_Refusing())

    result = runner.run("#2014")

    assert result.state is JobState.ON_HOLD and not result.pr_url
    assert "RuntimeError: the forge refused the pull request" in result.note.splitlines()[0]
    assert result.finished.result.base_red == ["tests/test_a.py::test_a"]
    assert agent.briefs == [] and not runner.forge.merged

# each compares a red gate with the base, in a checkout two workers would share (tests/conftest.py)
pytestmark = pytest.mark.usefixtures("a_temp_directory_of_its_own")
