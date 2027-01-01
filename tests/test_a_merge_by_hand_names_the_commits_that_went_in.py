"""A pull request that waited for a person and was merged by hand says which commit went in, which
one the review read and which one the factory's checks ran on, and says in plain words when they
differ; who merged, and that it was by hand outside the job, is an event of the card.

Seen on two deployments: a person pushed onto such a pull request and merged it, and the record
held only `merged` and `done`. Runs the REAL `JobWorkflow` on the time-skipping engine with mocked
activities (the forge, the tracker), as the sibling test of a person's push does.
"""

# ruff: noqa: F811 — fixtures, imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest
import test_a_new_head_at_the_gate_is_read_and_decided as head
import test_a_person_pushing_onto_a_waiting_card_is_seen as pushed
import test_after_a_pass_the_merge_is_a_persons_and_they_are_told_once as after
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.worker import Replayer

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.manifest import Manifest
from beeverforge.contracts.run import ValidationResult
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.runtime.temporal.io import MergeCheckInput
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead.voice import NARRATION
from tests.test_a_failing_setup_is_not_silent import _ticket

pytestmark = pytest.mark.owns_its_engine

env = pushed.env
READ, CHECKED, WENT = pushed.READ_AT, "c" * 40, "d" * 40
_WENT: list = [WENT]
_WHO: list = [{"who": "Rui Costa", "by_the_factory": False}]


@activity.defn(name="the_commit_it_is_at")
async def the_forge_says_what_went_in(inp: MergeCheckInput) -> str:
    said = _WENT[0]
    if isinstance(said, Exception):
        raise said
    return said


@activity.defn(name="pr_ended_by")
async def the_forge_says_who(inp: MergeCheckInput) -> dict:
    return _WHO[0]


_MINE = {"the_commit_it_is_at", "pr_ended_by"}
MOCKS = [*(m for m in pushed.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _MINE),
         the_forge_says_what_went_in, the_forge_says_who]


@pytest.fixture(autouse=True)
def _a_card_a_person_decides():
    head._fresh.__wrapped__()
    after._ours.__wrapped__()
    pushed._ASKED.clear(), pushed._SAYS.clear()
    pushed._ANSWER[0], pushed._NOT_TOLD[0] = None, 0
    gate._CI[0], gate._MSTATE[0], head._AUTO[0] = pushed.GREEN, "blocked", False
    gate._SETTLED.clear()
    _WENT[0], _WHO[0] = WENT, {"who": "Rui Costa", "by_the_factory": False}
    after._FIRST.update(validated_head=CHECKED, read_at=READ)


async def _merged_by_hand(env) -> tuple:
    async with after._worker(env, MOCKS):
        h = await after._start_with(env)
        await after._the_clock_runs(env, lambda: pushed._ASKED)
        await pushed._rounds(env, 3)
        gate._MERGED.append(after.PR)             # somebody completes it on the forge
        done = await head._merged(h)
    return h, done


def _note() -> str:
    return "\n".join(note for state, note in gate._SETTLED if state in ("merged", "done"))


def _event(said: str) -> list:
    return [s for s in pushed._SAYS if s.said == said]


async def test_a_hand_merge_after_a_persons_push_names_three_commits_and_who_merged(env):
    pushed._ANSWER[0] = pushed.PERSON
    h, done = await _merged_by_hand(env)

    assert done.state == JobState.MERGED and done.merged_by == "Rui Costa"
    note = _note()
    assert WENT[:10] in note and READ[:10] in note and CHECKED[:10] in note
    assert "was not the one that was reviewed" in note, note
    # the event of the card: who, and that it was by hand outside the job
    [event] = _event("merge.by-hand")
    assert event.why == "Rui Costa"
    said = NARRATION["merge.by-hand"]["en"].format(why=event.why)
    assert "by hand" in said and "outside this job" in said and "Rui Costa" in said
    await Replayer(workflows=[JobWorkflow], data_converter=pydantic_data_converter
                   ).replay_workflow(await h.fetch_history())


async def test_a_card_nobody_pushed_to_says_the_commit_that_went_in_is_the_one_reviewed(env):
    _WENT[0] = READ
    _h, done = await _merged_by_hand(env)

    note = _note()
    assert done.state == JobState.MERGED
    assert "is the one that was reviewed" in note and "was not the one" not in note, note
    assert READ[:10] in note and CHECKED[:10] in note
    assert [s.said for s in pushed._SAYS] == ["merge.by-hand"]     # nothing about a push, no line


async def test_a_commit_that_cannot_be_read_back_writes_the_note_without_it(env, caplog):
    _WENT[0] = RuntimeError("the forge did not answer")
    with caplog.at_level("WARNING"):
        _h, done = await _merged_by_hand(env)

    note = _note()
    assert done.state == JobState.MERGED and "merged by hand" in note
    assert "could not be read back" in note and WENT[:10] not in note, note
    assert READ[:10] in note and CHECKED[:10] in note
    assert [s.said for s in _event("merge.by-hand")] == ["merge.by-hand"]


async def test_a_merge_the_factory_makes_itself_keeps_its_wording_and_writes_no_event(env):
    head._AUTO[0], gate._MSTATE[0] = True, "clean"
    after._FIRST["read_commit"] = READ
    _WHO[0] = {"who": "the-app[bot]", "by_the_factory": True}
    async with after._worker(env, MOCKS):
        done = await head._merged(await after._start_with(env))

    assert done.state == JobState.MERGED and gate._MERGED
    assert "was reviewed" not in _note() and "merged by hand" not in _note()
    assert pushed._SAYS == []


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("key", ["merge.by-hand", "merge.commits", "merge.commits.same",
                                 "merge.commits.other", "merge.commits.checks-other",
                                 "merge.commits.unread", "pr.validations.of"])
def test_the_words_are_in_every_language(key, language):
    assert NARRATION[key][language].strip()


def test_the_validations_of_the_pull_request_name_the_commit_the_checks_ran_on():
    ran = [ValidationResult(name="test", command="pytest", exit_code=0, passed=True,
                            seconds=1.0, limit_seconds=60)]
    host = SimpleNamespace(_say=lambda key, **kw: key, manifest=Manifest(), forge=object())

    def body(validated_head: str) -> str:
        return JobRunner._pr_body(host, _ticket(), RunResult(
            ticket_id="#1", state=JobState.PR_OPEN, validations=ran, validated_head=validated_head))

    rows = body(CHECKED).split("## Validations")[1].splitlines()
    assert any(CHECKED[:12] in row for row in rows), rows
    assert "The checks below ran on" not in body("")
