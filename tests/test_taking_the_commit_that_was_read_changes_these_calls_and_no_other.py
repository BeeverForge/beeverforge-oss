"""What taking the commit that was read changes in what the forge, the box and the model are asked,
against the lists recorded for the same card where the merge is armed
(`test_a_card_no_pass_touched_asks_the_forge_and_the_box_what_it_always_did`, whose file and lists
are used as they stand). That file holds that nothing changed where it is armed; this one, that
where the commit is taken these calls did and no other.
"""
# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

import json
from collections import Counter

import pytest
import test_a_card_no_pass_touched_asks_the_forge_and_the_box_what_it_always_did as was
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.worker import Worker
from test_a_new_head_at_the_gate_is_read_and_decided import _fresh, env  # noqa: F401

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import JobState, Manifest, RunResult
from beeverforge.contracts.checks import CiDecision
from beeverforge.runtime.temporal.io import MergeCheckInput, RunJobInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_walking_skeleton import (  # noqa: F401
    FakeTracker,
    _runner,
    _sizing_ticket_id,
    repo,
)


@pytest.mark.parametrize("policy, moves, heads", [
    ("auto", False, 2), ("auto", True, 3)])
def test_taking_the_commit_that_was_read_changes_these_calls_of_the_walk_and_no_other(
        repo, tmp_path, policy, moves, heads):
    """A watched `merge_policy: auto` card on a base that requires a build, against the list of the
    same card that arms its merge:
    the forge is not asked for the merge nor whether it landed, the box names its commit (before
    the review, before the rebase, after a rebase that moved it), and the model is asked the same."""
    forge, model = was.RecordingForge(), was.Model(repo, tmp_path, moves)
    runner = _runner(repo, FakeTracker(_sizing_ticket_id("#30")),
                     Manifest(merge_policy=policy,
                              validate={"test": "true", "security": "true"}),
                     tmp_path, agent=model, reviewer=model, forge=forge,
                     sandbox=WorktreeSandbox(root=tmp_path / "wt"))
    box = was._recorded(runner.sandbox, tmp_path)
    runner.a_watch_follows = True
    forge.complete_named = lambda **kw: None
    forge.merge_gates = lambda base: [{"name": "build", "blocking": True, "kind": "code"}]

    result = runner.run("#30")

    assert result.state is JobState.PR_OPEN and result.read_commit, result.note
    before = json.loads(was.RECORDED.read_text())[
        f"the first walk | {policy} | {'moved' if moves else 'still'} | not counted"]
    assert json.loads(was._scrubbed(json.dumps(forge.calls), tmp_path)) == [
        c for c in before["forge"] if c[0] not in ("merge_pr", "pr_merged")
        and c[1].get("name") not in ("arms_a_named_head", "pins_its_merge_at_once")]
    assert json.loads(json.dumps(model.calls)) == before["model"]

    def named(calls) -> list:
        return [c for c in calls if c[:2] == ["run", "git rev-parse HEAD"]]
    assert len(named(box)) - len(named(before["box"])) == heads
    assert [c for c in json.loads(json.dumps(box)) if c not in named(box)] == [
        c for c in before["box"] if c not in named(before["box"])]


_COMPLETES: list[MergeCheckInput] = []


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    return (await was.mock_run_job(inp)).model_copy(update={"read_commit": was.HEAD})


@activity.defn(name="complete_the_commit")
async def mock_complete(inp: MergeCheckInput) -> str:
    _COMPLETES.append(inp)
    gate._MERGED.append(inp.pr_url)
    return ""


@activity.defn(name="the_commit_it_is_at")
async def mock_at(inp: MergeCheckInput) -> str:
    return was.HEAD


MOCKS = [*(m for m in was.MOCKS
           if getattr(m, "__temporal_activity_definition").name != "run_job"),
         mock_run_job, mock_complete, mock_at]


@pytest.mark.owns_its_engine
async def test_taking_the_commit_that_was_read_changes_these_calls_of_the_watch_and_no_other(env):
    """Against the recorded list of the armed card its watch completes. One request in place of the
    self-merge, one more look at whether it landed, and the commit that went in read back."""
    was._ASKED.clear(), was._HEALS.clear(), _COMPLETES.clear()
    head._AUTO[0], gate._MSTATE[0] = True, "clean"
    gate._CI[0] = CiDecision(verdict="success", verified_on_the_forge=True)
    async with Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS):
        h = await gate._start(env.client)
        done = await head._merged(h)

    assert done.state is JobState.MERGED and was._ASKED == [] and was._HEALS == []
    assert [c.head for c in _COMPLETES] == [was.HEAD]
    before = Counter(c[0] for c in json.loads(was.RECORDED.read_text())[
        "the watch | armed, and the watch completes it"] if c[0] != "marker")
    now = Counter(c[0] for c in await was._what_it_scheduled(h) if c[0] != "marker")
    assert now - before == {"complete_the_commit": 1, "check_pr_status": 1, "the_commit_it_is_at": 1}
    assert before - now == {"force_merge_pr": 1}
