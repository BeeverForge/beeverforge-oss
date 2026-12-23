"""A person asked about a conflict is asked one sentence, with two answers that need no git (#1303).

The sentence names both cards and the files, in the project's language, on the card, in the channel
and on the panel; its answers are the factory's to carry out; and the Tech Lead's note recommends
one of them, never a bare `resume`, which no surface takes as an answer there. The runner's half is
on real git, the job's half on the real `JobWorkflow`.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import json
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_person_gated_pull_request_hears_an_adjust as people
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge import actions
from beeverforge.contracts import AgentRunResult, ConflictRecord, JobState, RunResult
from beeverforge.runtime.temporal.io import (
    ConflictPassInput,
    CoordinatorSayInput,
    HoldSyncInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from beeverforge.techlead import conflict_question
from beeverforge.util import scratch
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    git_bed,
    leaves_markers,
    the_job,
    world,
)
from tests.test_the_action_layer import _parked_floor
from tests.test_the_merge_watch_gives_a_conflict_a_pass import (
    _stopped,
    _the_end,
    begins_before_the_watchs_own_pass,
)

pytestmark = pytest.mark.owns_its_engine

MET = ConflictRecord(files=["shared.py"], cards=["#12"], steps=["pass"], ended="pass")
ASKED = {
    "en": "#41 and #12 changed the same lines of `shared.py`, and the factory could not put the "
          "two together by itself: should it try again, or skip this card?",
    "pt-BR": "#41 e #12 mexeram nas mesmas linhas de `shared.py`, e a fábrica não conseguiu juntar "
             "os dois sozinha: ela tenta de novo, ou pula este card?",
}


# ── 1. the hold the merge step makes ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_the_card_and_the_panel_are_asked_one_sentence_with_both_cards_and_the_files(
        tmp_path, world, language):
    runner, box, _, tracker, _ = the_job(
        tmp_path, world, base_files={"shared.py": THE_BASES}, builder=Builder([leaves_markers]))
    box.message, runner.project = "#12: A limit", SimpleNamespace(language=language)

    result = runner.run("#41")

    assert result.decision.question == ASKED[language]
    assert [o.key for o in result.decision.options] == ["retry", "skip"]
    assert "a builder pass was made" in result.decision.context
    [comment] = [c for c in tracker.comments if ASKED[language] in c]
    asked, _, tried = comment.partition("PR https://forge/pr/1 ")
    assert conflict_question.answers(language) in asked and "rebase" not in asked
    assert "Files that conflicted: `shared.py`" in tried


def test_checks_red_on_the_new_base_are_asked_about_in_the_same_way(tmp_path, world):
    runner, _, _, tracker, _ = the_job(
        tmp_path, world, base_files={"poison.txt": "BAD\n"}, builder=Builder([lambda ws, box: None]),
        validate={"test": "! test -f poison.txt"})

    result = runner.run("#41")

    assert "no longer passes its checks with what was merged" in result.decision.question
    assert [o.key for o in result.decision.options] == ["retry", "skip"]
    assert any(result.decision.question in c for c in tracker.comments)


def test_what_could_not_be_read_is_still_one_sentence():
    said = conflict_question.question("#41", ConflictRecord(), "en")
    assert "what was merged since" in said and "files that could not be listed" in said
    many = ConflictRecord(files=[f"{n}.py" for n in range(6)], cards=["#1"])
    assert "`3.py` and 2 more" in conflict_question.question("#41", many, "en")


# ── 2. the job that waits for the answer ───────────────────────────────────────────────────────

@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_RUNS: list[RunJobInput] = []
_PASSES: list[ConflictPassInput] = []
_SAID: list[str] = []
_DIAGNOSED: list[HoldSyncInput] = []
#: whether the first run ends on the question, or with a pull request to watch
_HELD = [True]
#: whether a re-run's open pull request comes back as the machine's (True) or a person's (False,
#: as `_already_delivered` hands it back)
_RERUN_AUTO = [True]
#: whether the watch keeps reading the pull request as open whatever its state says
_WATCH_STAYS_OPEN = [False]


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    held = _HELD[0] and len(_RUNS) == 1
    return RunResult(
        ticket_id="#41", pr_url=people.PR, branch="beeverforge/41",
        auto_merge=not held and _RERUN_AUTO[0],
        no_decision=not held,
        state=JobState.ON_HOLD if held else JobState.PR_OPEN,
        **({"note": "PR u conflicts with main and cannot be auto-rebased",
            "decision": conflict_question.asked("#41", MET, "en")} if held else {}))


@activity.defn(name="settle_conflict")
async def mock_settle(inp: ConflictPassInput) -> RunResult:
    _PASSES.append(inp)
    if len(_PASSES) == 3:
        gate._MSTATE[0] = "clean"
    return RunResult(ticket_id="#41", state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=True, auto_merge=True, conflicts=[MET])


@activity.defn(name="check_pr_status")
async def mock_status(inp) -> str:
    tried_again = len(_RUNS) > 1 or len(_PASSES) > 2
    if _WATCH_STAYS_OPEN[0]:
        return "open"
    return "merged" if gate._MSTATE[0] == "clean" and tried_again else "open"


@activity.defn(name="notify_coordinator_say")
async def mock_say(inp: CoordinatorSayInput) -> None:
    _SAID.append(inp.text)


@activity.defn(name="diagnose_impediment")
async def mock_diagnose(inp: HoldSyncInput) -> bool:
    _DIAGNOSED.append(inp)
    return True


_OURS = [mock_run_job, mock_settle, mock_status, mock_say, mock_diagnose]


def _named(one) -> str:
    return getattr(one, "__temporal_activity_definition").name


MOCKS = [*(m for m in people.MOCKS if _named(m) not in {_named(o) for o in _OURS}), *_OURS]


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    begins_before_the_watchs_own_pass(monkeypatch)
    people._fresh.__wrapped__()
    gate._CI[0], gate._MSTATE[0], _HELD[0] = people.QUIET, "dirty", True
    _RERUN_AUTO[0] = True
    _WATCH_STAYS_OPEN[0] = False
    _RUNS.clear(), _PASSES.clear(), _SAID.clear(), _DIAGNOSED.clear()


def _worker(env):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _answers(h, key: str) -> None:
    """As a surface does: the option's key, under `resume`."""
    await h.signal(JobWorkflow.act_on_impediment, args=["resume", key])


async def test_the_channel_and_the_tech_lead_get_the_question_and_its_answers(env):
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert people._options(parked) == ["retry", "skip"]
        await _answers(h, "skip")
        await _the_end(h)

    [said] = [s for s in _SAID if ASKED["en"] in s]
    assert conflict_question.answers("en") in said and "resume" not in said
    assert [d.asks for d in _DIAGNOSED] == [ASKED["en"]]


async def test_trying_again_runs_the_job_and_hands_the_builder_nothing_of_it(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _stopped(h, env)
        gate._MSTATE[0] = "clean"
        await _answers(h, "retry")
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [r.decision for r in _RUNS] == ["", ""]


async def test_trying_again_on_an_auto_project_gives_the_pull_request_to_the_machine_again(env):
    _RERUN_AUTO[0] = False   # what `_already_delivered` hands back for an open pull request
    async with _worker(env):
        h = await gate._start(env.client)
        await _stopped(h, env)
        await _answers(h, "retry")

        async def passing():
            return list(_PASSES)
        await gate._until("the retry's conflict pass", passing)
        assert [p.auto for p in _PASSES] == [True]
        assert _PASSES[0].decided_from == {}, "a bare pull request is handed over as a decision"
        await h.terminate()


async def test_retrying_on_an_auto_project_does_not_merge_a_bare_pull_request_by_itself(env):
    _RERUN_AUTO[0] = False
    _WATCH_STAYS_OPEN[0] = True
    async with _worker(env):
        h = await gate._start(env.client)
        await _stopped(h, env)
        gate._CI[0], gate._MSTATE[0] = people.QUIET, "clean"
        await _answers(h, "retry")
        await env.sleep(timedelta(minutes=5))

        assert gate._FORCED == [], "the watch merged its own retry with no decision behind it"
        await h.terminate()


async def test_skipping_ends_the_card_as_skipped(env):
    async with _worker(env):
        h = await gate._start(env.client)
        await _stopped(h, env)
        await _answers(h, "skip")
        result = await _the_end(h)

    assert result.state is JobState.SKIPPED and len(_RUNS) == 1


async def test_a_conflict_met_again_after_the_passes_is_the_same_question(env):
    _HELD[0] = False
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await people._parked(h, env, step=timedelta(minutes=1))   # two polls of the watch
        assert parked["decision"]["question"] == ASKED["en"] and len(_PASSES) == 2
        await _answers(h, "retry")
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert len(_PASSES) == 3, "trying again gave the pull request no pass"


# ── 3. the Tech Lead's note ────────────────────────────────────────────────────────────────────

def _diagnosed(monkeypatch, asks: str):
    """The real diagnosis of a Tech Lead that recommends `resume`, and what it was told."""
    from beeverforge.techlead import diagnosis

    told = []

    def says(*, sandbox, workspace, situation):
        told.append(situation)
        return AgentRunResult(ok=True, summary="```json\n" + json.dumps({
            "headline": "#41 needs you", "recommendation": "Put the two together.",
            "suggested_command": "resume #41"}) + "\n```")
    monkeypatch.setattr("beeverforge.adapters.agent.build_techlead",
                        lambda project: SimpleNamespace(diagnose=says))
    monkeypatch.setattr("beeverforge.adapters.sandbox.registry.judging_worktree",
                        lambda project, root: None)
    monkeypatch.setattr(diagnosis, "_checkout",
                        lambda project, ref, branch="": (scratch.make("test-diagnosis"), False))
    tracker = SimpleNamespace(get_ticket=lambda ref: None, comments=lambda ref: [])
    ho = diagnosis.diagnose(SimpleNamespace(name="p", language="pt-BR"), issue="41",
                            note="PR conflicts", tracker=tracker, **({"asks": asks} if asks else {}))
    return ho, told[0]


def test_the_tech_leads_note_recommends_an_answer_and_no_resume(monkeypatch):
    ho, told = _diagnosed(monkeypatch, ASKED["pt-BR"])

    assert ho.suggested_command == ""
    assert ho.recommendation == ("Put the two together. " + conflict_question.answers("pt-BR"))
    assert ASKED["pt-BR"] in told and "Do not recommend `resume`" in told


def test_any_other_parks_note_keeps_its_command(monkeypatch):
    ho, told = _diagnosed(monkeypatch, "")
    assert ho.suggested_command == "resume #41" and "Do not recommend" not in told


async def test_the_note_asked_for_on_demand_is_told_the_question_too(monkeypatch):
    _parked_floor(monkeypatch, [{
        "project": "demo", "issue": "41", "state": "on_hold", "attention": True,
        "action": {"note": "n",
                   "decision": conflict_question.asked("#41", MET, "en").model_dump()}}])
    seen = {}
    monkeypatch.setattr("beeverforge.techlead.diagnosis.diagnose",
                        lambda project, **kw: seen.update(kw) or SimpleNamespace(headline="h"))
    monkeypatch.setattr("beeverforge.contracts.handoff_to_plain", lambda ho, ref="": "said")

    await actions.perform("diagnose", by=actions.SYSTEM, project="demo", issue="41")
    assert seen["asks"] == ASKED["en"]
