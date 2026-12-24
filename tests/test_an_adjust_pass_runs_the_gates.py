# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
from pathlib import Path

from tests.test_walking_skeleton import _git


def _an_open_pull_request(repo: Path) -> str:  # noqa: F811 — the fixture's value, by its name
    _git(["checkout", "-b", "beeverforge/9"], repo)
    (repo / "feature.py").write_text("x = 1\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "the first pass"], repo)
    _git(["push", "-u", "origin", "beeverforge/9"], repo)
    _git(["checkout", "main"], repo)
    _git(["branch", "-D", "beeverforge/9"], repo)
    return _on_the_forge(repo)


def _on_the_forge(repo: Path) -> str:  # noqa: F811
    """The pull request's head as the forge holds it: the bare origin's branch."""
    return subprocess.run(
        ["git", "--git-dir", str(repo.parent / "origin.git"), "rev-parse", "beeverforge/9"],
        check=True, capture_output=True, text=True).stdout.strip()
