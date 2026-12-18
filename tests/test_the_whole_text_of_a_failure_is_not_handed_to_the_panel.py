"""The whole text of a job's failure is for whoever diagnoses it, never for a page (#1283).

A job that failed past its retries parks with everything the failing tool printed, so the reason at
its end survives. What a tool prints can quote a credential. The job list hands a parked job's
answer to the panel as the card's `action`; the Tech Lead's round asks the job itself, and scrubs
what it reads before a model sees it.
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from beeverforge.runtime.temporal import view
from beeverforge.runtime.temporal.workflow import JobWorkflow

PARK = {"kind": "impediment", "state": "on_hold", "note": "git refused to commit the job's work",
        "attempts_spent": 2, "failure": "fatal: could not read from https://bot:s3cret@host/x"}


def _read(monkeypatch, park):
    async def running(client, wf):
        return view.WorkflowExecutionStatus.RUNNING

    async def query(asked):
        return park if asked is JobWorkflow.awaiting_action else None

    monkeypatch.setattr(view, "_true_status", running)
    client = SimpleNamespace(
        get_workflow_handle=lambda ident, run_id=None: SimpleNamespace(query=query))
    return asyncio.run(view._domain_state(client, SimpleNamespace(id="job", run_id="1")))


def test_a_parked_job_s_row_carries_its_note_and_not_the_whole_failure(monkeypatch):
    state, action, live = _read(monkeypatch, PARK)
    assert (state, live) == ("on_hold", True)
    assert action == {k: v for k, v in PARK.items() if k != "failure"}
    assert "s3cret" not in str(action)
    assert PARK["failure"], "the job's own answer is left as it was"


def test_a_park_that_carries_no_failure_is_handed_on_as_it_is(monkeypatch):
    park = {"kind": "impediment", "state": "needs_refinement", "note": "which limit?"}
    assert _read(monkeypatch, park)[1] is park
