# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import test_the_pull_request_says_what_the_card_says as card_says
import test_walking_skeleton as spine

from beeverforge.contracts import AgentRunResult, Manifest, RunResult, ValidationResult
from beeverforge.contracts import run as run_contract
from beeverforge.orchestrator.machine import _COST_LINE, JobRunner

repo = spine.repo


HEADING = getattr(run_contract, "AGENT_ACCOUNT_HEADING", "## What the agent says it did")


EXECUTOR = "EXEC-SENTINEL: rewrote the parser\n\nRoot cause: the last byte was dropped."


PR = "https://forge/pr/1"


def _opened_body() -> str:
    """The body as the WRITER composes it when the pull request is opened."""
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9",
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)],
        review=card_says.REJECTED, total_cost_usd=0.05,
        agent_account=EXECUTOR, agent_account_chars=len(EXECUTOR))
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None)
    return JobRunner._pr_body(holder, spine._sizing_ticket_id("#9"), result)


class _Says:
    """A pass that rewrites the pull request and ends with `words`, a different file every pass."""

    def __init__(self, *words: str) -> None:
        self.words, self.passes = list(words), 0

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=True)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self.passes += 1
        (workspace.path / f"pass{self.passes}.py").write_text(f"PASS = {self.passes}\n")
        said = self.words[min(self.passes, len(self.words)) - 1]
        if said.startswith("WRITE "):  # the pass that makes the gate green
            (workspace.path / said.split()[1]).write_text("ok\n")
        if said.startswith("CLEAN "):  # the pass that makes a suppressed line testable
            (workspace.path / said.split()[1]).write_text("VALUE = 1\n")
        return AgentRunResult(ok=True, summary=said, cost_usd=0.01)


def _runner(repo: Path, tmp_path: Path, agent, *, validate=None, reviewer=None, body=None,
            forge=None):
    forge = forge or spine.FakeForge()
    forge.opened = {"body": body if body is not None else _opened_body()}
    runner = spine._runner(repo, spine.FakeTracker(spine._sizing_ticket_id("#9")),
                           Manifest(validate=validate or {"test": "true"}), tmp_path,
                           agent=agent, reviewer=reviewer, forge=forge)
    return runner, forge


def _rows(body: str) -> list[str]:
    rows = body.splitlines()
    assert HEADING in rows, "the pull request carries no account of what the agent did"
    start = rows.index(HEADING)
    end = next((i for i in range(len(rows) - 1, start, -1) if rows[i].startswith(_COST_LINE)),
               len(rows))
    return rows[start:end]


def _pass_rows(body: str) -> list[str]:
    return [r for r in _rows(body) if r.startswith("> - ")]
