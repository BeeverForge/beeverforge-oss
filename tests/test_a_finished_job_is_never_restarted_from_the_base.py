# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beeverforge import namespace
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    Finding,
    Manifest,
    ReviewResult,
    RunResult,
    Ticket,
)
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator import JobRunner
from beeverforge.runtime.temporal.io import RunJobInput
from tests.test_walking_skeleton import FakeTracker

TICKET = Ticket(id="#7", title="add the export", objective="export the orders as CSV",
                repo="shop", acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])


BRANCH = namespace.job_branch(TICKET.id)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A person's repository, and the forge: on the local row they are the same directory."""
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-b", "main")
    _git(r, "config", "user.email", "t@t.dev")
    _git(r, "config", "user.name", "t")
    (r / "README.md").write_text("# shop\n")
    _git(r, "add", "-A")
    _git(r, "commit", "-m", "init")
    return r


class _Agent:
    """Writes the ticket's file, a different line on every pass, so two passes leave two commits.

    It also says what each pass FOUND in its checkout, which is how the resume proof tells work
    continued from work rebuilt. `stop_first` makes the first pass stop part-way, the way a harness
    whose connection dropped does, leaving what it had written."""

    def __init__(self, stop_first: str = "") -> None:
        self.stop_first = stop_first
        self.passes: list[dict] = []

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        path = workspace.path / "feature.py"
        found = path.read_text() if path.exists() else ""
        self.passes.append({"found": found, "handle": context.resume_handle})
        n = len(self.passes)
        if n == 1 and self.stop_first:
            path.write_text("PARTIAL = 1\n")
            return AgentRunResult(ok=False, summary=self.stop_first, cost_usd=0.01)
        path.write_text(f"{found}VALUE = {n}\n")
        return AgentRunResult(ok=True, summary=f"pass {n}", cost_usd=0.01,
                              actions=["Edit: feature.py"])

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True)


class _Reviewer:
    """85 and then 80, as on the deployment — two readings of two different commits."""

    def __init__(self) -> None:
        self.scores = [85, 80]

    def review(self, *, sandbox, workspace, review_input) -> ReviewResult:
        score = self.scores.pop(0) if len(self.scores) > 1 else self.scores[0]
        return ReviewResult(decision="approved_with_findings", score=score,
                            findings=[Finding(severity="low", description="a nit")],
                            summary="does what the card asks")


class _Job:
    """Everything one ticket's runs share: the repository, the forge's database, the journal, and
    the agent and reviewer whose passes are counted. A RUNNER is built per run, as the activity
    builds one per call — nothing an attempt remembers in memory reaches the next."""

    def __init__(self, repo: Path, tmp_path: Path, *, agent: _Agent | None = None,
                 manifest: Manifest | None = None, forge=None) -> None:
        self.repo, self.tmp = repo, tmp_path
        self.forge = forge or LocalForge("shop", str(repo), db_path=tmp_path / "board.db")
        self.tracker = FakeTracker(TICKET)
        self.agent = agent or _Agent()
        self.reviewer = _Reviewer()
        self.journal = InMemoryEventSink()
        self.manifest = manifest or Manifest(validate={"test": "true", "security": "true"})
        self.runs: list[RunJobInput] = []
        #: where the job branch pointed when the first attempt ended, however it ended
        self.first_head = ""

    def runner(self) -> JobRunner:
        return JobRunner(tracker=self.tracker, forge=self.forge, agent=self.agent,
                         sandbox=WorktreeSandbox(root=self.tmp / "wt"), manifest=self.manifest,
                         repo_path=self.repo, reviewer=self.reviewer, events=self.journal)

    def run(self, handle: str | None = None) -> RunResult:
        return self.runner().run(TICKET.id, resume_handle=handle)

    def head(self) -> str:
        return _git(self.repo, "rev-parse", BRANCH)
