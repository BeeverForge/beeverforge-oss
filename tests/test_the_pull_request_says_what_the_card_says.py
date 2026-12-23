# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from pathlib import Path

import test_walking_skeleton as spine

from beeverforge.contracts import Finding, ReviewResult

repo = spine.repo


REJECTED = ReviewResult(
    decision="rejected", score=58, summary="Two acceptance criteria are not met.",
    findings=[Finding(severity="high", description="the second track discards the error",
                      file="src/tracks.py")])


def _pr_branch(repo: Path, name: str = "beeverforge/9") -> None:
    spine._git(["checkout", "-b", name], repo)
    (repo / "work.py").write_text("x = 1\n")
    spine._git(["add", "-A"], repo)
    spine._git(["commit", "-m", "wip"], repo)
    spine._git(["push", "-u", "origin", name], repo)
    spine._git(["checkout", "main"], repo)
    spine._git(["branch", "-D", name], repo)
