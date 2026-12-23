# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from pathlib import Path

import test_walking_skeleton as spine

from beeverforge.contracts import AgentRunResult

#: the real-git harness: a bare origin, a repo with one commit pushed to `main`. Borrowed rather
#: than re-built, so this card's guards run against the same checkout shape the spine proves.
repo = spine.repo


class _IdleAgent:
    """The pass that ran, cost money, and left the tree exactly as it found it."""

    def execute(self, *, sandbox, workspace, context) -> AgentRunResult:
        return AgentRunResult(ok=True)

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        return AgentRunResult(ok=True, summary="nothing to do here", cost_usd=0.02)


def _pr_branch(repo: Path, name: str) -> None:
    """An open pull request's branch, already pushed, with no local copy left — the shape
    `repair_ci` checks out."""
    spine._git(["checkout", "-b", name], repo)
    (repo / "broken.py").write_text("x\n")
    spine._git(["add", "-A"], repo)
    spine._git(["commit", "-m", "wip"], repo)
    spine._git(["push", "-u", "origin", name], repo)
    spine._git(["checkout", "main"], repo)
    spine._git(["branch", "-D", name], repo)
