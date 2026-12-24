"""A pass made at the merge is published and arms nothing: the merge is then a person's.

WHAT HAPPENED. When the base moved under a card, the walk that had just opened its pull request
made one builder pass (to resolve a conflict, or to repair a rebase that validated red), ran the
gates, pushed and armed the merge, in that order. The guards and the review of that walk were of the
tree BEFORE the pass, so whatever the pass wrote went to the base with nobody having read it: a
suppression, a loosened check, a deleted test, or simply the wrong side of a conflict.

THE RULE PINNED HERE, through the real `JobRunner._auto_merge`, the real worktree box and real git
(the harness of `test_a_conflict_gets_a_builder_pass_before_anybody_is_called`):

  * a walk that made a pass publishes it and asks the forge for NO merge: the result is an open
    pull request, `auto_merge` False, `pushed_after_review` says why, and the card says the
    factory does not merge it;
  * a walk that made no pass arms as it always did, and says nothing was pushed after its review;
  * a pass the usage limit stopped publishes nothing, whether or not the tree could be put back;
  * an attempt that runs past its time limit in the middle of a pass keeps nothing of it.

A repair or an adjust on an open pull request never says a merge is armed either
(`test_a_push_to_an_armed_pull_request_withdraws_the_merge_first`).

What the job then does with such a card (it merges nothing by itself, and tells the people once)
is the watch's (`test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once`).
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.contracts import AgentRunResult, JobState
from beeverforge.contracts.run import A_PASS_AT_THE_MERGE
from beeverforge.orchestrator import merge_conflict
from tests import test_a_conflict_gets_a_builder_pass_before_anybody_is_called as at_the_merge
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    _a_git_that_knows_nobody,
    git_bed,
    world,
)

CONFLICT = {"shared.py": at_the_merge.THE_BASES}


def _job(tmp_path, world, builder, *, red=False):  # noqa: F811
    return at_the_merge.the_job(
        tmp_path, world, builder=builder,
        base_files=at_the_merge.POISONED if red else CONFLICT,
        validate=at_the_merge.NO_POISON if red else None)


@pytest.mark.parametrize("road", ["a conflict the pass resolves", "a rebase the pass repairs"])
def test_a_walk_that_made_a_pass_publishes_it_and_asks_for_no_merge(tmp_path, world, road):  # noqa: F811
    red = road == "a rebase the pass repairs"
    builder = at_the_merge.Builder([at_the_merge.mends_the_gate if red else at_the_merge.resolves])
    runner, box, forge, tracker, origin = _job(tmp_path, world, builder, red=red)

    result = runner.run("#41")

    assert result.state is JobState.PR_OPEN, result.note
    assert forge.merge_calls == 0 and not forge.merged, "a walk that made a pass asked for a merge"
    assert result.auto_merge is False and result.pushed_after_review == A_PASS_AT_THE_MERGE
    # what the pass wrote is on the pull request: the second push, at the head the pass left
    assert len(box.pushed_tips) == 2 and at_the_merge._branch_tip(origin) == box.pushed_tips[1]
    assert box.pushed_tips[1] == result.agent_passes[-1].head
    # the card says the factory does not merge it, and the pull request lists the pass under
    # what the agent did
    assert any("The factory does not merge this card by itself" in c
               for c in tracker.comments), tracker.comments
    assert result.agent_passes[-1].kind in forge.opened["body"]


def test_a_walk_that_made_no_pass_arms_as_it_always_did(tmp_path, world):  # noqa: F811
    runner, box, forge, _, _ = at_the_merge.the_job(
        tmp_path, world, base_files={"other.py": "OTHER = 1\n"}, builder=at_the_merge.Builder())

    result = runner.run("#41")

    assert forge.merge_calls == 1 and forge.merged
    assert result.pushed_after_review == "" and result.agent_passes == []


class _TheLimit(at_the_merge.Builder):
    """The pass writes half of what it meant to, and the usage limit stops it."""

    def repair(self, *, sandbox, workspace, context, failure_log):
        (workspace.path / "half.py").write_text("HALF = 1  # noqa\n")
        return AgentRunResult(ok=False, summary="stopped", pause_reason="rate_limit")


@pytest.mark.parametrize("road", ["conflict", "rebase"])
@pytest.mark.parametrize("put_back", ["the tree is put back", "the tree cannot be put back"])
def test_a_pass_the_limit_stopped_publishes_nothing(tmp_path, world, monkeypatch, road, put_back):  # noqa: F811
    if put_back == "the tree cannot be put back":
        monkeypatch.setattr(merge_conflict, "put_back", lambda *a, **k: False)
    runner, box, forge, _, origin = _job(tmp_path, world, _TheLimit(), red=road == "rebase")

    result = runner.run("#41")

    assert result.state is JobState.PAUSED
    assert len(box.pushed_tips) == 1, "the pause pushed what the pass left"
    assert at_the_merge._branch_tip(origin) == box.pushed_tips[0] == box.tip_before_the_merge
    assert forge.merge_calls == 0


def test_an_attempt_past_its_time_limit_in_the_middle_of_a_pass_keeps_nothing(tmp_path, world):  # noqa: F811
    stop = Stop()

    def half_and_out_of_time(ws, box):
        (ws.path / "half.py").write_text("HALF = 1\n")
        stop.request("the attempt ran past its time limit", keep=True)

    runner, box, forge, _, origin = _job(
        tmp_path, world, at_the_merge.Builder([half_and_out_of_time]))
    runner.stop = stop

    with pytest.raises(JobStopped):
        runner.run("#41")

    assert len(box.pushed_tips) == 1, "the timed-out attempt pushed half a merge"
    assert at_the_merge._branch_tip(origin) == box.tip_before_the_merge
    assert forge.merge_calls == 0
