# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import re
from pathlib import Path

import test_walking_skeleton as spine

from beeverforge.contracts import AgentRunResult, Manifest
from beeverforge.contracts import run as run_contract
from beeverforge.orchestrator.machine import _COST_LINE

repo = spine.repo


HEADING = getattr(run_contract, "AGENT_ACCOUNT_HEADING", "## What the agent says it did")


class _Says:
    """An executor that writes a file and ends its pass with `summary` / `raw_output`."""

    def __init__(self, summary: str, raw_output: str = "") -> None:
        self.summary, self.raw_output = summary, raw_output

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        return AgentRunResult(ok=True, summary=self.summary, raw_output=self.raw_output,
                              cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True)


def _opened(repo: Path, tmp_path: Path, agent, *, review_mode: str = "advisory",
            reviewer=None, events=None) -> str:
    tracker = spine.FakeTracker(spine._sizing_ticket_id("#3"))
    manifest = Manifest(validate={"test": "true", "security": "true"}, review_mode=review_mode)
    runner = spine._runner(repo, tracker, manifest, tmp_path, agent=agent,
                           reviewer=reviewer if reviewer is not None else spine.FakeReviewer(),
                           events=events)
    runner.run("#3")
    assert runner.forge.opened, "no pull request was opened — this guard is measuring nothing"
    return runner.forge.opened["body"]


def _section(body: str) -> list[str]:
    """The rows from the heading up to (not including) the `Cost:` row."""
    rows = body.splitlines()
    assert HEADING in rows, "the pull request carries no account of what the agent did"
    start = rows.index(HEADING)
    end = next((i for i in range(len(rows) - 1, start, -1) if rows[i].startswith(_COST_LINE)),
               len(rows))
    return rows[start:end]


def _quoted_block(body: str) -> list[str]:
    """The executor's quoted rows: the first run of `>` rows after the heading."""
    rows = _section(body)
    first = next(i for i, row in enumerate(rows) if row.startswith(">"))
    out = []
    for row in rows[first:]:
        if not row.startswith(">"):
            break
        out.append(row)
    return out


def _names_read(html: str) -> list[str]:
    """The `@names` a reader sees: outside every code span and every attribute. A span becomes a
    space, not nothing: GitHub's mention filter reads each text node alone, so `b<code> </code>@o`
    shows a name, and deleting the span joined it into `b@o`, which the look-behind skipped
    (review on b440cf5)."""
    text = re.sub(r'(href|title|src|alt)="[^"]*"', "",
                  re.sub(r"<code>.*?</code>", " ", html, flags=re.S))
    return re.findall(r"(?<![A-Za-z0-9])@[A-Za-z0-9]+", text)
