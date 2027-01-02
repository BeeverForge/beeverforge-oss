# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult
from beeverforge.runtime import boxed_job
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import CiRepairInput
from tests.test_walking_skeleton import (
    FakeForge,
    FakeTracker,
    _git,
    _runner,
    _sizing_ticket_id,
)

LOG = "FAILED tests/test_export.py::test_it - AssertionError: 3 != 4"


PR = "https://forge/pr/1"


class _Agent:
    """Records the brief it was handed, and fixes something so the pass has a diff to push."""

    def __init__(self):
        self.briefs: list[str] = []

    def repair(self, *, sandbox, workspace, context, failure_log):
        self.briefs.append(failure_log)
        (workspace.path / "ci_fix.py").write_text("FIXED = True\n")
        return AgentRunResult(ok=True, summary="fixed", cost_usd=0.01, actions=[])


def _an_open_pull_request(repo: Path) -> None:  # noqa: F811 — the fixture's value, by its name
    _git(["checkout", "-b", "beeverforge/9"], repo)
    (repo / "broken.py").write_text("x\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "wip"], repo)
    _git(["push", "-u", "origin", "beeverforge/9"], repo)
    _git(["checkout", "main"], repo)
    _git(["branch", "-D", "beeverforge/9"], repo)


def _machine(repo: Path, tmp_path: Path, *, forge_name: str | None):  # noqa: F811
    forge = FakeForge()
    if forge_name is not None:
        forge.display_name = forge_name
    agent, tracker = _Agent(), FakeTracker(_sizing_ticket_id("#9"))
    runner = _runner(repo, tracker, Manifest(validate={"test": "true"}), tmp_path,
                     agent=agent, forge=forge)
    return runner, agent, tracker


class _Forge:
    checks_are_typed = True

    def __init__(self, rows, log=""):
        self.rows, self.log, self.reads = rows, log, 0

    def pr_checks(self, *, pr):
        self.reads += 1
        return self.rows

    def failed_ci_logs(self, *, pr):
        return self.log


RED_BUILD = [{"name": "build", "bucket": "fail", "blocking": True, "kind": "code"}]


@pytest.fixture
def in_the_box(monkeypatch, tmp_path):
    """`run_ci_repair` with its three seams replaced: the project, its forge, the runner."""
    ran: list[dict] = []

    def use(forge, *, env: dict[str, str]):
        monkeypatch.setattr(boxed_job, "_register", lambda cfg, workdir, token: object())
        monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                            lambda project, **kw: forge)
        monkeypatch.setattr("beeverforge.observability.registry.journal_for",
                            lambda *a, **kw: None)
        monkeypatch.setattr("beeverforge.paths.events_file", lambda *a: tmp_path / "events")

        def runner(*a, **kw):
            def repair_ci(issue, ci_log, pr_url="", human=False, **given):
                ran.append({"log": ci_log, "human": human, "pr": pr_url, **given})
                return RunResult(ticket_id=issue, state=JobState.PR_OPEN, pr_url=pr_url)
            return SimpleNamespace(repair_ci=repair_ci)

        monkeypatch.setattr("beeverforge.factory.build_runner", runner)
        for key in ("BEEVERFORGE_PR", "BEEVERFORGE_ADJUST_TEXT", "BEEVERFORGE_ADJUST_THREADS"):
            monkeypatch.delenv(key, raising=False)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        return ran

    return use


CFG = SimpleNamespace(issue="12", review=False, said_since=[])


@pytest.fixture
def on_the_worker(monkeypatch):
    ran: list[dict] = []
    project = SimpleNamespace(name="p")
    monkeypatch.setattr(acts, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(acts, "_ref_repo", lambda _p, _i: ("acme/x", ""))
    monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(acts, "_resolved_image", lambda _p, sandbox: "")
    monkeypatch.setattr(acts, "installed_box_traits", lambda _s: SimpleNamespace(remote=False))

    def runner(*a, **kw):
        def repair_ci(issue, ci_log, pr_url="", human=False):
            ran.append({"log": ci_log, "human": human})
            return RunResult(ticket_id=issue, state=JobState.PR_OPEN, pr_url=pr_url)
        return SimpleNamespace(repair_ci=repair_ci)

    monkeypatch.setattr(acts, "build_runner", runner)
    monkeypatch.setattr(acts, "_forge_for", lambda _p: _Forge(RED_BUILD, LOG))
    return ran


INPUT = CiRepairInput(project="p", issue="12", pr_url=PR, sandbox="worktree")
