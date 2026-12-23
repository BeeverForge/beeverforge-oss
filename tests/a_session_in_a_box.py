"""A small pytest project, and an agent that types one command into the box of its session.

NOT A TEST FILE, so no shard owns it (CONTRIBUTING.md, "The shard table"): the files about what an
agent's own test runs may do (#639, #1125) all drive the real runner over this project, with the
real pytest and the real pytest-xdist. Each process of a run that starts leaves a file in `seen`.
"""

from __future__ import annotations

import shlex
import sys
from pathlib import Path

import pytest

from beeverforge.adapters.agent.registry import HARNESSES
from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import (
    AcceptanceCriterion,
    AgentRunResult,
    JobState,
    Manifest,
    Ticket,
)
from beeverforge.orchestrator.context import build_context
from tests.test_walking_skeleton import (
    FakeTracker,
    _git,
    _runner,
    of_the_card,
    repo,  # noqa: F401 — the fixture: a real repository with a bare origin to push to
)

PYTEST = f"{sys.executable} -m pytest -p no:cacheprovider"
#: What the agent types: the same, over the tests it names (here, all four of the small project).
FOCUSED = f"{PYTEST} -k test_it"
ONE_WORKER = Manifest(validate={"test": "pytest -q -n 1"})
HEADING = "## Running this project's tests in this session"
TICKET = Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])

#: Each worker that starts leaves a file named for it, beside the checkout and out of the change.
CONFTEST = '''
import os, pathlib
def pytest_configure(config):
    name = getattr(config, "workerinput", {}).get("workerid", "main")
    pathlib.Path(os.environ["SEEN"], name).write_text(os.environ.get("PYTEST_PLUGINS", "none"))
'''


def section(prompt: str) -> str:
    """The brief's section about tests, or "" when it has none. The role names the heading inside a
    sentence; the section is where it stands on a line of its own."""
    _, found, rest = prompt.partition(f"\n{HEADING}\n")
    return rest.split("\n## ")[0] if found else ""


class _Handed(WorktreeSandbox):
    """A real box that keeps each prompt it carries to a harness, and starts none: staged in a
    file, or, for a CLI that reads no file (kimi), an argument of its command."""

    def __init__(self, root: Path) -> None:
        super().__init__(root=root)
        self.prompts: list[str] = []

    def stage_input(self, *, workspace, text: str):
        self.prompts.append(text)
        return super().stage_input(workspace=workspace, text=text)

    def harness_path(self, name: str) -> str:
        return f"/the-box/{name}"

    def run(self, *, workspace, command: str, timeout: int, on_output=None):
        if "/the-box/" in command:
            if not self.prompts:
                self.prompts.append(max(shlex.split(command), key=len))
            return 0, ""
        return super().run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_output)


def prompt_handed(kind: str, door: str, manifest: Manifest, repo: Path,  # noqa: F811
                  tmp_path: Path) -> str:
    """The whole prompt the shipped row `kind` hands its CLI at `door`, for a card of a project with
    this manifest: the role and the brief, as the row builds them."""
    box = _Handed(tmp_path / "wt")
    ws = box.prepare(repo_path=repo, base_branch="main", branch="b")
    words = {"failure_log": "1 failed"} if door == "repair" else {}
    getattr(HARNESSES[kind](role="executor"), door)(
        sandbox=box, workspace=ws, context=build_context(manifest, repo, TICKET), **words)
    return "\n".join(box.prompts)


@pytest.fixture
def project(repo, tmp_path, monkeypatch) -> Path:  # noqa: F811
    """A small pytest project on `main`, and the folder where each of its processes signs in."""
    (repo / "conftest.py").write_text(CONFTEST)
    for n in range(4):
        (repo / f"test_{n}.py").write_text("def test_it():\n    assert True\n")
    _git(["add", "-A"], repo)
    _git(["commit", "-m", "tests"], repo)
    _git(["push", "origin", "main"], repo)
    seen = tmp_path / "seen"
    seen.mkdir()
    monkeypatch.setenv("SEEN", str(seen))
    monkeypatch.setenv("PYTEST_XDIST_AUTO_NUM_WORKERS", "6")
    for outer in ("PYTEST_ADDOPTS", "PYTEST_PLUGINS", "PYTHONPATH", "PYTEST_XDIST_WORKER",
                  "BEEVERFORGE_TEST_RUN"):
        monkeypatch.delenv(outer, raising=False)  # this file may itself run under a pytest of ours
    return repo


class Types:
    """An agent whose whole work is one command typed into its shell, at the door asked for."""

    def __init__(self, command: str, seen: Path, door: str = "execute") -> None:
        self._command, self._seen, self._door = command, seen, door
        self.workers: list[str] = []
        self.rc, self.out = None, ""

    def _pass(self, door, sandbox, workspace, ok=True):
        (workspace.path / "feature.py").write_text(f"DOOR = {door!r}\n")
        if door == self._door:
            self.rc, self.out = sandbox.run(workspace=workspace, command=self._command,
                                            timeout=120)
            self.workers = sorted(p.name for p in self._seen.iterdir() if p.name != "main")
            for left in self._seen.iterdir():
                left.unlink()
        return AgentRunResult(ok=ok, summary="worked", resume_handle=None if ok else "s1")

    def execute(self, *, sandbox, workspace, context):
        return self._pass("execute", sandbox, workspace,
                          ok=self._door not in ("continue_execute", "recover"))

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "fixed.txt").write_text("fixed\n")
        return self._pass("repair", sandbox, workspace)

    def continue_execute(self, *, sandbox, workspace, context, brief, handle):
        return self._pass("continue_execute", sandbox, workspace, ok=self._door != "recover")

    def recover(self, *, sandbox, workspace, context, brief):
        return self._pass("recover", sandbox, workspace)


class TypesAndTakesInstruction(Types):
    """The same agent on the port as the shipped rows have it: the caller's close is an argument
    of its own, which the runner hands over by another call."""

    def repair(self, *, sandbox, workspace, context, failure_log, instruction=""):
        return super().repair(sandbox=sandbox, workspace=workspace, context=context,
                              failure_log=failure_log)

    def continue_execute(self, *, sandbox, workspace, context, brief, handle, instruction=""):
        return super().continue_execute(sandbox=sandbox, workspace=workspace, context=context,
                                        brief=brief, handle=handle)

    def recover(self, *, sandbox, workspace, context, brief, instruction=""):
        return super().recover(sandbox=sandbox, workspace=workspace, context=context, brief=brief)


def job_where_the_agent_types(project, tmp_path, command: str, *, gate: str = f"{PYTEST} -q -n 1",
         door: str = "execute", sandbox=None, agent: type[Types] = Types,
         planner_stage: bool = False) -> Types:
    """The real runner, with `gate` as the project's test gate, and an agent that types `command`."""
    gates = {"test": gate}
    if door == "repair":
        gates["fixed"] = of_the_card("test -f fixed.txt")
    agent = agent(command, tmp_path / "seen", door)
    manifest = Manifest(validate=gates, planner_stage=planner_stage)
    result = _runner(project, FakeTracker(TICKET), manifest, tmp_path,
                     agent=agent, sandbox=sandbox).run("#1")
    assert result.state is JobState.PR_OPEN, result
    assert agent.rc is not None, f"the job never came to `{door}`"
    return agent
