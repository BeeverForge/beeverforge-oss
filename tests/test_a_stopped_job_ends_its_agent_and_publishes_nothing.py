# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest

from beeverforge.adapters.sandbox import WorktreeSandbox
from beeverforge.adapters.sandbox.stopping import Stop
from tests import test_walking_skeleton as skeleton


def _kill_quietly(pid: int) -> None:
    try:
        os.kill(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


#: THE WALKING SKELETON'S REPOSITORY: a real one with a bare `origin.git` beside it, which the job
#: pushes to for real. Registered by assignment, so this file builds no repository of its own.
repo = skeleton.repo


@pytest.fixture
def origin_and_repo(repo: Path) -> tuple[Path, Path]:
    return repo.parent / "origin.git", repo


def _ticket():
    from beeverforge.contracts import AcceptanceCriterion, Ticket

    return Ticket(id="#1", title="add feature", objective="add a feature", repo="o/app",
                  acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])


class _Hooks:
    """Where, in the walk, the person's stop arrives: `fire(event)` requests it at `at`."""

    def __init__(self, stop: Stop, at: str) -> None:
        self.stop = stop
        self.at = at

    def fire(self, event: str) -> None:
        if event == self.at:
            self.stop.request("someone stopped it")


class _Box(WorktreeSandbox):
    """The real worktree box, counting what reaches the forge and whether it cleaned up."""

    def __init__(self, *, root: Path, hooks: _Hooks, rebases: bool = False) -> None:
        super().__init__(root=root)
        self.hooks = hooks
        self.rebases = rebases
        self.rebased = False
        self.pushes = 0
        self.cleanups = 0

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        self.pushes += 1
        self.hooks.fire("publish_branch")
        super().publish_branch(workspace=workspace, remote_url=remote_url)

    def diff_paths(self, *, workspace):
        out = super().diff_paths(workspace=workspace)
        self.hooks.fire("diff_paths_after_rebase" if self.rebased else "diff_paths")
        return out

    def rebase_onto_base(self, *, workspace, base, remote_url=None) -> str:
        if self.rebases:  # the base moved while the ticket ran: the change is re-validated
            self.rebased = True
            return "rebased"
        return super().rebase_onto_base(workspace=workspace, base=base, remote_url=remote_url)

    def cleanup(self, *, workspace) -> None:
        self.cleanups += 1
        super().cleanup(workspace=workspace)


def _fakes(hooks: _Hooks, *, arm_only: bool = False):
    class Forge(skeleton.FakeForge):
        def merge_pr(self, **kw) -> None:
            super().merge_pr(**kw)
            hooks.fire("merge_pr")

        def open_pr(self, **kw) -> str:
            pr = super().open_pr(**kw)
            hooks.fire("open_pr")
            return pr

        def review_pr(self, **kw) -> None:
            super().review_pr(**kw)
            hooks.fire("review_pr")

        def request_reviewers(self, **kw) -> None:
            super().request_reviewers(**kw)
            hooks.fire("request_reviewers")

    class Tracker(skeleton.FakeTracker):
        def comment(self, ref: str, body: str) -> None:
            super().comment(ref, body)
            if "ready for review" in body:
                hooks.fire("ready_comment")

    class Reviewer(skeleton.FakeReviewer):
        def review(self, **kw):
            verdict = super().review(**kw)
            hooks.fire("review")
            return verdict

    return Forge(arm_only=arm_only), Tracker(_ticket()), Reviewer()


def _never_pushed(origin: Path) -> bool:
    refs = subprocess.run(["git", "ls-remote", str(origin)], check=True, capture_output=True,
                          text=True).stdout
    return "beeverforge/" not in refs


class _BlockingAgent:
    """A harness that blocks until it is ended: it starts `sleep` in the background, says its
    pid through a fifo, and waits on it. It ignores how its command ended and reports success —
    the worst case, a harness that would let the walk go on to publish."""

    def __init__(self, fifo: Path) -> None:
        self.fifo = fifo
        self.ran: tuple[int, str] | None = None
        self.workspace: Path | None = None

    def execute(self, *, sandbox, workspace, context):
        from beeverforge.contracts import AgentRunResult

        self.workspace = Path(workspace.path)
        (workspace.path / "feature.py").write_text("VALUE = 42\n")
        # THE BOX'S WALL OF 60 s ONLY BOUNDS A BROKEN RUN: the assertion is that the pass did NOT
        # end there, so a kill that never came fails the test instead of hanging it
        self.ran = sandbox.run(workspace=workspace,
                               command=f"sleep 600 & echo $! > {self.fifo}; wait", timeout=60)
        return AgentRunResult(ok=True, summary="done", cost_usd=0.01)

    def repair(self, *, sandbox, workspace, context, failure_log):
        from beeverforge.contracts import AgentRunResult

        return AgentRunResult(ok=True)


class _Described:
    def __init__(self, status) -> None:
        self.status = status


class _Client:
    """The activity's client, answering `describe` with `answer` (a status or an exception)."""

    def __init__(self, answer) -> None:
        self.answer = answer
        self.asked: list[tuple[str, str | None]] = []

    def get_workflow_handle(self, workflow_id, *, run_id=None):
        client = self

        class _Handle:
            async def describe(self):
                client.asked.append((workflow_id, run_id))
                if isinstance(client.answer, BaseException):
                    raise client.answer
                return _Described(client.answer)

        return _Handle()


def _rpc(code):
    from temporalio.service import RPCError

    return RPCError("said the engine", code, b"")
