"""A merge that waits for a person says in its standing note what holds it, so the note, the card
and the Tech Lead name the same reason. Runs the real `JobWorkflow` on the time-skipping engine."""
# ruff: noqa: F811 — the engine and the world are fixtures, imported by name

from __future__ import annotations

import pytest
from test_a_service_that_did_not_answer_is_tried_again_by_the_factory import (  # noqa: F401
    PR,
    S,
    _gate_open,
    _start,
    _worker,
    env,
    repo,
    services,
    world,
)

from beeverforge.contracts import JobState, RunResult, ValidationResult
from beeverforge.contracts.run import MergeHold
from beeverforge.review import holds
from beeverforge.runtime.temporal.workflow import JobWorkflow

pytestmark = pytest.mark.owns_its_engine


async def test_the_note_of_a_held_merge_names_what_holds_it(env):
    held = MergeHold(kind="not-met", what=["2"], n=1, total=3)
    S.fails = lambda inp: RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=PR,
                                    held_by=held, validations=[ValidationResult(
                                        name="test", command="true", exit_code=0, passed=True)])
    async with _worker(env):
        h = await _start(env)
        await _gate_open(h)
        note = (await h.query(JobWorkflow.awaiting_merge))["note"]
        await h.terminate()
    assert holds.said(held, "en") in note
