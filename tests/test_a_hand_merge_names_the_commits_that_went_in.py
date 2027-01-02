# ruff: noqa: F811 — fixtures, imported by name
"""A pull request merged by hand after a person's push says which commit went in, which the review
read and which the checks ran on, and in plain words when they differ; the body of the pull request
says which commit its checks ran on.

Runs the REAL `JobWorkflow` on Temporal's time-skipping server, on the harness of
`test_a_merge_made_by_hand_at_the_gate_names_who`, with the forge's read-back of the commit faked.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
import test_a_merge_made_by_hand_at_the_gate_names_who as hand
import test_walking_skeleton as spine
from temporalio import activity
from test_a_merge_made_by_hand_at_the_gate_names_who import (  # noqa: F401
    _fresh,
    env,
)

from beeverforge.contracts import JobState, Manifest, RunResult, ValidationResult
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.runtime.temporal.io import MergeCheckInput, RunJobInput
from beeverforge.techlead import voice as tl_voice

pytestmark = pytest.mark.owns_its_engine

READ, RAN, PUSHED = "a" * 40, "b" * 40, "c" * 40
WENT: dict = {}


@activity.defn(name="run_job")
async def opens(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=hand.PR,
                     read_commit=READ, validated_head=WENT.get("ran", RAN),
                     auto_merge=bool(hand.FORGE["auto"]))


@activity.defn(name="the_commit_it_is_at")
async def went_in(inp: MergeCheckInput) -> str:
    if WENT.get("fails"):
        raise RuntimeError("the forge did not answer")
    return WENT["at"]


@pytest.fixture(autouse=True)
def _went():
    WENT.clear()
    kept = list(hand.QUIET)
    hand.QUIET[0] = opens
    hand.QUIET.append(went_in)
    yield
    hand.QUIET[:] = kept


async def test_a_merge_of_a_commit_nobody_read_names_the_three_and_the_card_event_says_by_hand(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT["at"] = PUSHED

    result = await hand._run(env)

    assert result.merged_by == "Rui Costa" and result.merged_by_hand
    for commit in (PUSHED, READ, RAN):
        assert commit[:10] in result.note, result.note
    assert "not the one the review read" in result.note, result.note
    assert "Rui Costa" in result.note and "outside this job" in result.note
    assert [(t.merged_by, t.merged_by_hand) for t in hand.TOLD] == [("Rui Costa", True)]
    assert "outside this job" in hand.TOLD[0].note and PUSHED[:10] in hand.TOLD[0].note


async def test_a_merge_of_the_commit_that_was_read_says_so_and_writes_nothing_more(env):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at=READ, ran=READ)

    result = await hand._run(env)

    assert tl_voice.say(tl_voice.NARRATION, "merge.by-hand.not-as-read", "en") not in result.note
    assert "not the one the review read" not in result.note
    assert f"{READ[:10]}, is the one the review read" in result.note, result.note


@pytest.mark.parametrize("fails", [True, False], ids=["read-fails", "forge-says-nothing"])
async def test_a_failed_read_back_writes_the_note_without_the_commit_and_the_job_goes_on(env,
                                                                                        fails):
    hand.FORGE.update(by="Rui Costa", mine=False)
    WENT.update(at="", fails=fails)

    result = await hand._run(env)

    assert result.state == JobState.MERGED and result.merged_by_hand
    assert "Rui Costa" in result.note and "commit that went in" not in result.note, result.note


async def test_the_jobs_own_merge_keeps_its_wording_and_asks_nothing(env):
    hand.FORGE.update(auto=True, by="Rui Costa", mine=False)
    WENT["at"] = PUSHED

    result = await hand._run(env)

    assert not result.merged_by_hand and "commit that went in" not in (result.note or "")
    assert all(not t.merged_by_hand and not t.note for t in hand.TOLD)


def test_the_pull_request_says_which_commit_its_checks_ran_on():
    result = RunResult(
        ticket_id="#9", state="validating", branch="beeverforge/9", validated_head=RAN,
        validations=[ValidationResult(name="test", command="true", exit_code=0, passed=True)])
    holder = SimpleNamespace(manifest=Manifest(validate={"test": "true"}), _profile=None)

    body = JobRunner._pr_body(holder, spine._sizing_ticket_id("#9"), result)

    assert body.split("## Validations")[1].lstrip().startswith(f"Checks ran on commit `{RAN[:10]}`")
