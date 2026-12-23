# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import types

from beeverforge.runtime.temporal import view as tv


class _Handle:
    """A workflow parked at a human merge gate, with a rejected review, still RUNNING."""

    def __init__(self, *, action=None, merge=None, approval=False, verdict=None, raises=()):
        self.id, self.run_id = "beeverforge-podbeam-107", "run-1"
        self._action, self._merge, self._approval = action, merge, approval
        self._verdict, self._raises = verdict, raises
        self.asked: list[str] = []

    async def describe(self):
        return types.SimpleNamespace(
            status=tv.WorkflowExecutionStatus.RUNNING, id=self.id, run_id=self.run_id,
            start_time=None, close_time=None, memo=None)

    async def query(self, which, *a, **k):
        name = getattr(which, "__name__", str(which))
        self.asked.append(name)
        if name in self._raises:
            raise RuntimeError("the worker is gone")
        return {"awaiting_action": self._action, "awaiting_merge": self._merge,
                "awaiting_approval": self._approval, "verdict": self._verdict}[name]

    async def result(self):  # pragma: no cover — a RUNNING job must never be asked for one
        raise AssertionError("job_detail asked a running workflow for its result")


class _Client:
    def __init__(self, handle):
        self._handle = handle

    def get_workflow_handle(self, wf_id, run_id=None):
        return self._handle


GATE = {"auto": False, "pr_url": "https://forge.example/pr/117", "working": False}


def _async(value):
    async def run():
        return value
    return run()
