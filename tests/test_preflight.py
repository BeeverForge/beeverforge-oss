# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import subprocess
from pathlib import Path


def _git(args, cwd):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True)


def _make_origin(tmp_path: Path) -> Path:
    origin = tmp_path / "origin"
    origin.mkdir()
    _git(["init", "-b", "main"], origin)
    _git(["config", "user.email", "t@t"], origin)
    _git(["config", "user.name", "t"], origin)
    (origin / "app.py").write_text("x = 1\n")
    _git(["add", "-A"], origin)
    _git(["commit", "-m", "init"], origin)
    return origin


class _PreflightTracker:
    def __init__(self, ticket):
        self._ticket = ticket
        self.comments = []

    def get_ticket(self, ref):
        return self._ticket

    def comment(self, ref, body):
        self.comments.append((ref, body))

    def update_body(self, ref, body):
        self._ticket = self._ticket.model_copy(update={"raw": body})


class _FakeSizerAdapter:
    """Stands in for a HARNESS. The sizer is no longer a hand-written method per adapter — every
    judging role runs through the single read-only `ask()` primitive (agent/roles.py), so a fake
    harness implements one method and serves them all."""

    def __init__(self, verdict_json):
        self._verdict_json = verdict_json

    def ask(self, *, sandbox, workspace, prompt, phase="ask"):
        from beeverforge.contracts import AgentRunResult
        return AgentRunResult(ok=True, summary=f"```json\n{self._verdict_json}\n```")
