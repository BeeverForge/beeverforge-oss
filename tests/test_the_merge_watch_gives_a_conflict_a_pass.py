"""A pull request that conflicts after it opened gets the merge step's pass before a person (#1303).

WHAT A DEPLOYMENT SAW. A card's pull request conflicted three minutes after its sibling merged. The
merge watch parked it on a question, and it merged seven hours later, after a person rebased it. The
merge step had a pass for the same conflict; the watch had none.

TWO HALVES. The job runner's pass on an open pull request (`JobRunner.settle_a_conflict`), on real
git and the real worktree box: the first attempt opens the pull request, the base moves, the pass
runs in a runner of its own, as it does in a deployment. And the watch that asks for it, on the real
`JobWorkflow` in a time-skipping engine.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

import asyncio
from datetime import timedelta
from types import SimpleNamespace

import pytest
import test_a_person_gated_pull_request_hears_an_adjust as people
import test_the_merge_gate_is_heard_on_every_path as gate
from gate_answers import answer_merge_gate
from temporalio import activity
from temporalio import workflow as tw
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.adapters.sandbox.base import AgentStillRunning
from beeverforge.contracts import JobState, RunResult
from beeverforge.orchestrator.machine import JobRunner
from beeverforge.runtime.temporal.io import (
    CiRepairInput,
    ConflictPassInput,
    MergeCheckInput,
    PrDescriptionInput,
    ReviewPassInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import (
    _A_CONFLICT_GETS_A_PASS,
    _A_CONFLICT_IS_SETTLED_BY_A_PASS,
    JobWorkflow,
)
from tests import test_walking_skeleton as skeleton
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    BOTH,
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    _base_moves,
    _branch_tip,
    _git,
    _held,
    git_bed,
    leaves_markers,
    resolves,
    the_job,
    world,
)
from tests.test_what_a_pass_writes_at_the_merge_is_read_before_it_merges import (
    Reader,
    _verdict,
)

pytestmark = pytest.mark.owns_its_engine

PR = "https://forge/pr/1"
BY_A_PERSON = "A person added this line to the description."


def _suppresses(ws) -> None:
    (ws.path / "quiet.py").write_text("import os  # noqa: F401\n")


# ── the pass, on real git ──────────────────────────────────────────────────────────────────────

class Armed(skeleton.FakeForge):
    """A forge whose merge is armed and waits for checks, and that records what it was asked."""

    def __init__(self) -> None:
        super().__init__(arm_only=True)
        self.asked: list[str] = []
        self.refuses = ""

    def open_pr(self, **asked):
        url = super().open_pr(**asked)
        self.opened["body"] = f"{BY_A_PERSON}\n\n{self.opened['body']}"
        return url

    def merge_pr(self, *, pr):
        self.asked.append("merge")
        super().merge_pr(pr=pr)

    def disable_auto_merge(self, *, pr):
        self.asked.append("withdraw")
        if self.refuses:
            raise RuntimeError(self.refuses)


@pytest.fixture
def opened(tmp_path, world):
    """`opened(moved, *repairs, auto=, verdict=, …)`: the card's pull request open on the forge, the
    base then moved by `moved`, and the pass run on it: `(result, box, forge, builder, origin)`."""
    def run(moved, *repairs, auto=True, verdict=None, refuses="", builder=Builder, **manifest):
        if not auto:
            manifest["merge_policy"] = "human"
        first, _, forge, _, origin = the_job(tmp_path, world, base_files=None, builder=builder(),
                                             **manifest)
        first.forge = forge = Armed()
        first.reviewer = Reader(_verdict())
        one = first.run("#41")
        assert one.state is JobState.PR_OPEN and one.auto_merge is auto, one.note
        forge.asked.clear()
        forge.refuses = refuses
        if moved:
            _base_moves(origin, tmp_path, moved)

        again = builder(repairs)
        runner, box, _, _, _ = the_job(tmp_path, world, base_files=None, builder=again, **manifest)
        runner.forge, runner.reviewer = forge, Reader(verdict or _verdict())
        result = runner.settle_a_conflict("#41", PR, auto=auto,
                                          decided_from=one.decision_inputs())
        return result, box, forge, again, origin
    return run


def test_a_conflict_is_settled_read_again_and_its_merge_asked_for_again(opened):
    result, box, forge, builder, origin = opened({"shared.py": THE_BASES}, resolves)

    assert result.state is JobState.PR_OPEN and result.auto_merge, result.note
    assert result.code_changed is True and result.review.decision == "approved"
    tip = _branch_tip(origin)
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH.strip()
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    # the armed merge was withdrawn before the push, and asked for again after the new review
    assert forge.asked == ["withdraw", "merge"] and len(builder.briefs) == 1
    # its description keeps what the first attempt wrote, and gains the pass's line and its cost
    body = forge.opened["body"]
    assert "conflict repair" in body.lower() and body.count("Cost:") == 1
    assert BY_A_PERSON in body, "the description was written again from what the pass knows"


def test_where_a_person_merges_the_pass_leaves_the_merge_to_them(opened):
    result, _, forge, _, _ = opened({"shared.py": THE_BASES}, resolves, auto=False)

    assert result.state is JobState.PR_OPEN and result.auto_merge is False
    assert result.code_changed is True and result.review is not None
    assert "merge" not in forge.asked


@pytest.mark.parametrize("auto", [True, False])
def test_a_conflict_the_pass_leaves_pushes_nothing_and_a_resume_goes_back_to_the_watch(
        opened, auto):
    result, box, forge, _, origin = opened({"shared.py": THE_BASES}, leaves_markers, auto=auto)

    assert _held(result) and "conflict markers still in: `shared.py`" in result.note
    assert result.merge_refused is True and result.code_changed is False
    assert box.pushed_tips == [] and forge.asked == []


def _cannot_be_ended(ws, box):
    (ws.path / "shared.py").write_text("ALPHA = 'half of it'\n")
    raise AgentStillRunning("the agent's pass is over, and something it started could not be ended")


def test_a_pass_whose_agent_cannot_be_ended_pushes_nothing_and_goes_back_to_the_watch(opened):
    result, box, forge, _, _ = opened({"shared.py": THE_BASES}, _cannot_be_ended)

    assert _held(result) and "could not be ended" in result.note, result.note
    assert result.pr_url == PR and result.merge_refused is True and result.code_changed is False
    assert box.pushed_tips == [] and forge.asked == []


@pytest.mark.parametrize("moved", [{"shared.py": THE_BASES}, {"poison.txt": "BAD\n"}],
                         ids=["a conflict", "a rebase that validated red"])
def test_at_the_jobs_own_merge_such_a_pass_leaves_the_pull_request_as_it_was_read(
        tmp_path, world, moved):
    runner, box, forge, _, origin = the_job(
        tmp_path, world, base_files=moved, builder=Builder([_cannot_be_ended]),
        validate={"test": skeleton.of_the_card("! test -f poison.txt")})
    result = runner.run("#41")

    assert _held(result) and "could not be ended" in result.note and not forge.merged, result.note
    assert result.pr_url == PR and "stays as it was last pushed" in result.note
    assert box.pushed_tips == [_branch_tip(origin)], "what the pass left half done was pushed"


def test_nothing_is_pushed_under_a_merge_that_could_not_be_withdrawn(opened):
    result, box, forge, _, _ = opened({"shared.py": THE_BASES}, resolves,
                                      refuses="the forge is away")

    assert _held(result) and "could not be withdrawn (the forge is away)" in result.note
    assert box.pushed_tips == [] and result.merge_refused and result.code_changed is False


def test_what_the_guards_refuse_holds_with_the_merge_withdrawn(opened):
    def also(ws, box):
        resolves(ws, box)
        _suppresses(ws)

    result, _, forge, _, _ = opened({"shared.py": THE_BASES}, also)

    assert _held(result) and "gate-suppression(s) [noqa]" in result.note
    assert forge.asked == ["withdraw"] and result.code_changed and result.merge_refused


def test_a_pull_request_with_no_conflict_is_left_as_it_is(opened):
    """The forge says `dirty` of more than conflicts; then the question is a person's, as before."""
    result, box, forge, builder, _ = opened(None)

    assert result.state is JobState.PR_OPEN and result.code_changed is False
    assert box.pushed_tips == [] and forge.asked == [] and builder.briefs == []


@pytest.mark.parametrize(("status", "state"), [
    ("merged", JobState.DONE), ("closed", JobState.SKIPPED)])
def test_a_pull_request_that_ended_before_the_pass_is_no_refused_merge(
        opened, monkeypatch, status, state):
    """The watch is told nothing was refused and to read the pull request again (`code_changed`
    unsaid), and nothing is written on a pull request that is over."""
    said, ended, moves = [], [], _base_moves

    def ends_once_the_base_moved(*where):
        ended.append(status)
        said.clear()        # what the first attempt wrote while the pull request was open
        moves(*where)

    monkeypatch.setitem(opened.__globals__, "_base_moves", ends_once_the_base_moved)
    monkeypatch.setattr(Armed, "pr_status", lambda self, *, pr: ended[-1] if ended else "open")
    monkeypatch.setattr(JobRunner, "_republish_review", lambda self, pr: said.append(pr))

    result, box, forge, builder, _ = opened({"shared.py": THE_BASES}, resolves)

    assert result.state is state, result.note
    assert not result.merge_refused and result.code_changed is None
    assert said == [] and box.pushed_tips == [] and forge.asked == [] and builder.briefs == []


class Tester(Builder):
    """Its change brings a test of its own."""

    def execute(self, *, sandbox, workspace, context):
        (workspace.path / "test_card.py").write_text("def test_card(): pass\n")
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)


LISTS_TESTS = {"test_inventory": "git ls-files 'test_*.py' | sed 's/$/::test/'; true"}


@pytest.mark.parametrize(("dropped", "held", "verdict"), [
    (True, True, None), (False, False, None),
    # a reading made after the limit would not bring them back, so it is not waited for
    (True, True, _verdict(pause_reason="rate_limit")),
], ids=["dropped", "kept", "dropped, and the review paused"])
def test_the_cards_own_tests_are_still_there_after_the_pass(opened, dropped, held, verdict):
    def also(ws, box):
        resolves(ws, box)
        if dropped:
            (ws.path / "test_card.py").unlink()

    result, _, _, _, _ = opened({"shared.py": THE_BASES, "test_base.py": "def test_b(): pass\n"},
                                also, builder=Tester, verdict=verdict, **LISTS_TESTS)

    assert _held(result) is held, result.note
    assert ("tests this card added are gone: test_card.py::test" in (result.note or "")) is held


# ── the doors a deployment reaches it through ──────────────────────────────────────────────────

def test_a_box_runs_the_conflict_pass_and_not_the_repair_whose_flag_it_also_carries(monkeypatch):
    from beeverforge.runtime import boxed_job

    ran: list[str] = []
    said = RunResult(ticket_id="#41", state=JobState.PR_OPEN)
    monkeypatch.setattr(boxed_job, "run_conflict_pass", lambda *a, **k: ran.append("c") or said)
    monkeypatch.setattr(boxed_job, "run_ci_repair", lambda *a, **k: ran.append("r") or said)
    monkeypatch.setattr(boxed_job, "_emit", lambda result: None)
    monkeypatch.setattr(boxed_job, "_project_for", lambda cfg, repo_dir: None)
    monkeypatch.setattr(boxed_job, "forge_credential_of", lambda project: None)
    for name, value in {
            "BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "41", "BEEVERFORGE_REPO": "acme/app",
            "BEEVERFORGE_CI_REPAIR": "1", "BEEVERFORGE_CONFLICT": "auto"}.items():
        monkeypatch.setenv(name, value)

    boxed_job.main()

    assert ran == ["c"]


@pytest.mark.parametrize("auto", [True, False])
def test_a_remote_box_is_told_which_pass_it_is_and_who_merges(monkeypatch, auto):
    from beeverforge.runtime.temporal import activities

    asked: dict = {}
    project = SimpleNamespace(
        name="p", tracker=SimpleNamespace(options={}, kind="github"), forge=None)
    monkeypatch.setattr(activities, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: project))
    monkeypatch.setattr(activities, "installed_box_traits",
                        lambda kind: SimpleNamespace(remote=True))
    monkeypatch.setattr(activities, "_ref_repo", lambda project, issue: ("acme/app", None))
    monkeypatch.setattr(activities, "box_options", lambda project, axis, *, references: {})
    monkeypatch.setattr(activities, "_remote_launch",
                        lambda project, kind, box, *, extra_env, variant, **more: asked.update(
                            extra_env, variant=variant, review=box({}).review))

    activities._run_conflict_pass(ConflictPassInput(
        project="p", issue="41", pr_url=PR, auto=auto, review=False, decided_from={"a": 1},
        unread=auto))

    assert asked == {"variant": "-conflict", "review": False, "BEEVERFORGE_PR": PR,
                     "BEEVERFORGE_CI_REPAIR": "1",
                     "BEEVERFORGE_CONFLICT": "auto" if auto else "person",
                     **({"BEEVERFORGE_UNREAD": "1"} if auto else {}),
                     "BEEVERFORGE_DECIDED_FROM": '{"a":1}'}


# ── the watch that asks for it, on the engine ──────────────────────────────────────────────────

@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_PASSES: list[ConflictPassInput] = []
_READ: list[ReviewPassInput] = []
_DESCRIBED: list[str] = []
#: set by a test to keep the pass running
_HOLD: list[asyncio.Event] = []
#: how many times the next `run_job` ends with its worker shut down
_LOST_RUNS = [0]
#: what else happens when a pass ends
_THEN: list = []
#: whether the policy merges on a reading the watch asked for
_ADMITS = [False]
#: What each pass answers, in turn (the last one again), and the pull request's state after it.
_SAYS: list[tuple[dict, str]] = []

SETTLED = {"state": JobState.PR_OPEN, "code_changed": True, "auto_merge": True,
           "review": _verdict(summary="read after the pass")}
UNSETTLED = {"state": JobState.ON_HOLD, "merge_refused": True, "code_changed": False,
             "note": "PR conflicts with main"}
REFUSED_PUSHED = {"state": JobState.ON_HOLD, "merge_refused": True, "code_changed": True,
                  "note": "the pass wrote code this job may not merge by itself — needs human "
                          "review"}
NOTHING_TO_SETTLE = {"state": JobState.PR_OPEN, "code_changed": False}
LIMITED = {"state": JobState.PAUSED, "note": "rate limited", "code_changed": False}
#: …and three that leave a head no review has read
PUSHED_THEN_LIMITED = {**LIMITED, "code_changed": True}
LEFT_TO_A_PERSON = {**SETTLED, "auto_merge": False}
BROKE: dict = {}
LOST_ITS_WORKER: dict = {"lost": True}


def _the_worker_is_shut_down() -> ApplicationError:
    """What the engine is told of an activity whose worker went (#1125)."""
    return ApplicationError("Worker is shutting down", type="WorkerShutdown", non_retryable=True)


@activity.defn(name="settle_conflict")
async def mock_settle(inp: ConflictPassInput) -> RunResult:
    _PASSES.append(inp)
    said, gate._MSTATE[0] = _SAYS[min(len(_PASSES), len(_SAYS)) - 1]
    if _HOLD:
        await _HOLD[0].wait()
    for then in _THEN:
        then()
    if said is BROKE:
        raise ApplicationError("the box is gone", non_retryable=True)
    if said is LOST_ITS_WORKER:
        raise _the_worker_is_shut_down()
    return RunResult(ticket_id=inp.issue, pr_url=inp.pr_url, **{
        **said, "auto_merge": inp.auto and said.get("auto_merge", False)})


@activity.defn(name="review_pr")
async def mock_review(inp: ReviewPassInput) -> RunResult:
    _READ.append(inp)
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=inp.pr_url,
                     code_changed=False, review=_verdict(), auto_merge=_ADMITS[0])


@activity.defn(name="say_the_re_review")
async def mock_said(inp) -> bool:
    return True


@activity.defn(name="refresh_pr_description")
async def mock_describe(inp: PrDescriptionInput) -> bool:
    _DESCRIBED.append(inp.review.summary if inp.review else "")
    return True


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    people._RUNS.append(inp)
    if _LOST_RUNS[0]:
        _LOST_RUNS[0] -= 1
        raise _the_worker_is_shut_down()
    return RunResult(ticket_id=inp.issue, state=JobState.PR_OPEN, pr_url=people.PR,
                     branch="beeverforge/12", auto_merge=gate._AUTO[0])


@activity.defn(name="check_pr_status")
async def mock_status(inp: MergeCheckInput) -> str:
    return "merged" if gate._MERGED else "open"


@activity.defn(name="force_merge_pr")
async def mock_merges_what_is_clean(inp: MergeCheckInput) -> bool:
    """The watch's own merge of a pull request it finds clean (`merge-self-heal-clean`)."""
    gate._MERGED.append("the watch")
    return True


@activity.defn(name="repair_ci")
async def mock_repair_loses_its_worker(inp: CiRepairInput) -> RunResult:
    gate._CI[0] = people.QUIET
    raise _the_worker_is_shut_down()


_OURS = {"run_job", "check_pr_status", "force_merge_pr", "repair_ci"}
MOCKS = [*(m for m in people.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_run_job, mock_status, mock_merges_what_is_clean, mock_settle, mock_review,
         mock_said, mock_describe, mock_repair_loses_its_worker]


def _the_rule_of_the_watchs_own_pass(name: str) -> bool:
    return name.startswith(f"{_A_CONFLICT_GETS_A_PASS}-")


def begins_before_the_watchs_own_pass(monkeypatch) -> None:
    """Every job is one that began before the watch asked for a pass of its own kind
    (`JobWorkflow._the_base_is_brought_in`): it keeps the merge step's."""
    real = tw.patched
    monkeypatch.setattr(tw, "patched", lambda name: False
                        if _the_rule_of_the_watchs_own_pass(name) else real(name))


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    begins_before_the_watchs_own_pass(monkeypatch)
    people._fresh.__wrapped__()
    gate._CI[0], gate._MSTATE[0] = people.QUIET, "dirty"
    _PASSES.clear(), _SAYS.clear(), _READ.clear(), _DESCRIBED.clear(), _HOLD.clear()
    _THEN.clear()
    _ADMITS[0] = False
    _LOST_RUNS[0] = 0


async def _the_end(h) -> RunResult:
    """The job's result, or a failure: a watch that never ends asks for its next look for ever."""
    return await asyncio.wait_for(h.result(), timeout=90)


async def _stopped(h, env) -> dict:
    """The job parked, and what it says."""
    for _ in range(200):
        if parked := await h.query(JobWorkflow.awaiting_action):
            return parked
        await env.sleep(timedelta(seconds=1))
    raise AssertionError("it never parked")


def _worker(env):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def test_a_dirty_pull_request_merges_with_no_person(env):
    gate._AUTO[0] = True
    _SAYS.append((SETTLED, "clean"))
    async with _worker(env):
        h = await gate._start(env.client)
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert len(people._RUNS) == 1
    assert [(p.auto, p.attempt, p.pr_url) for p in _PASSES] == [(True, 1, people.PR)]
    assert _PASSES[0].decided_from["ticket_id"] == "12"
    assert _DESCRIBED[-1] == "read after the pass", "described as it was before the pass"


async def test_a_pull_request_merged_before_the_pass_ends_the_job_and_asks_nobody(env):
    """The pass ended with the pull request; the forge goes on saying `dirty` of it. The watch
    reads it again and ends the job: no question, no second pass."""
    gate._AUTO[0] = True
    _SAYS.append(({"state": JobState.DONE, "code_changed": None}, "dirty"))
    _THEN.append(lambda: gate._MERGED.append("a person"))
    async with _worker(env):
        h = await gate._start(env.client)
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert len(_PASSES) == 1 and len(people._RUNS) == 1


async def test_where_a_person_merges_the_watch_still_waits_for_them_after_the_pass(env):
    _SAYS.append((SETTLED, "blocked"))
    async with _worker(env):
        h = await gate._start(env.client)
        await people._at_the_gate(h, env)
        assert [p.auto for p in _PASSES] == [False] and gate._MERGED == []
        await answer_merge_gate(h, "discard", "", "ana")
        await _the_end(h)


@pytest.mark.parametrize(("says", "reads"), [
    (PUSHED_THEN_LIMITED, 1), (LEFT_TO_A_PERSON, 0), (BROKE, 0), (LOST_ITS_WORKER, 0)],
    ids=["paused in the review", "the first decision unreadable", "the pass broke",
         "its worker went"])
async def test_the_watch_merges_no_head_the_pass_did_not_say_it_read(env, says, reads):
    """It merges by itself what it finds clean, and its verdict was of the code before the pass."""
    gate._AUTO[0] = True
    _SAYS.append((says, "clean"))
    async with _worker(env):
        h = await gate._start(env.client)
        await env.sleep(timedelta(hours=3))  # past the limit's own wait
        await people._at_the_gate(h, env)
        assert gate._MERGED == [] and len(_READ) == reads
        await answer_merge_gate(h, "discard", "", "ana")
        await _the_end(h)


async def test_a_head_pushed_before_the_limit_merges_on_the_reading_made_after_it(env):
    gate._AUTO[0], _ADMITS[0] = True, True
    _SAYS.append((PUSHED_THEN_LIMITED, "clean"))
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert len(_PASSES) == 1 and len(_READ) == 1 and gate._MERGED == [people.PR]


async def test_a_conflict_the_pass_leaves_parks_and_a_resume_gives_it_another(env):
    gate._AUTO[0] = True
    _SAYS.extend([(UNSETTLED, "dirty"), (SETTLED, "clean")])
    async with _worker(env):
        h = await gate._start(env.client)
        assert "conflicts with main" in (await _stopped(h, env))["note"]
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert len(people._RUNS) == 1, "the resume built the card again"
    assert [p.attempt for p in _PASSES] == [1, 2]


async def test_a_resume_after_a_pushed_hold_goes_back_to_the_watch_not_the_builder(env):
    gate._AUTO[0] = True
    _SAYS.append((REFUSED_PUSHED, "blocked"))
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert "needs human review" in parked["note"]
        await h.signal(JobWorkflow.act_on_impediment, args=["resume", ""])
        await people._at_the_gate(h, env)
        assert len(people._RUNS) == 1, "the resume built the card again"
        assert len(_PASSES) == 1 and gate._MERGED == []
        await answer_merge_gate(h, "discard", "", "ana")
        await _the_end(h)


@pytest.mark.parametrize(("says", "passes"), [(NOTHING_TO_SETTLE, 1), (SETTLED, 2)],
                         ids=["nothing to settle", "still dirty after two passes"])
async def test_a_person_is_asked_the_question_they_always_were(env, says, passes):
    _SAYS.append((says, "dirty"))
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await people._parked(h, env, step=timedelta(minutes=1))
        assert people._options(parked) == ["resume", "skip"] and len(_PASSES) == passes
        await people._skip(h)


async def test_a_pass_whose_worker_went_is_made_again_and_its_change_merges(env):
    gate._AUTO[0] = True
    _SAYS.extend([(LOST_ITS_WORKER, "dirty"), (SETTLED, "clean")])
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [(p.auto, p.attempt) for p in _PASSES] == [(True, 1), (True, 2)]
    assert gate._MERGED == [people.PR] or gate._MERGED == ["the watch"], gate._MERGED


async def test_a_run_whose_worker_went_is_done_again_and_does_not_park(env):
    gate._AUTO[0] = True
    _LOST_RUNS[0] = 1
    _SAYS.append((SETTLED, "clean"))
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [r.attempt for r in people._RUNS] == [0, 1], (
        "the run the worker lost was not done again on the next worker, as its own attempt")
    assert len(_PASSES) == 1 and bool(gate._MERGED)


async def test_a_job_whose_worker_went_twice_in_a_row_parks_and_names_the_cause(env):
    _LOST_RUNS[0] = 2
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await _stopped(h, env)
        assert "went away twice in a row" in parked["note"]
        assert parked["cause"] == "environment"
        assert [r.attempt for r in people._RUNS] == [0, 1]
        await people._skip(h)


async def test_a_watch_another_worker_goes_on_with_has_the_passes_it_had_left(env):
    """One pass, then a red check whose repair ends with its worker (#1125), then the conflict
    again: one pass more, and not two for each install."""
    def red_after_the_first():
        if len(_PASSES) == 1:
            gate._CI[0] = gate.RED
    _SAYS.append((SETTLED, "dirty"))
    _THEN.append(red_after_the_first)
    async with _worker(env):
        h = await gate._start(env.client)
        parked = await people._parked(h, env, step=timedelta(minutes=1))
        assert people._options(parked) == ["resume", "skip"] and len(_PASSES) == 2
        await people._skip(h)


async def test_a_pass_at_its_usage_limit_is_tried_again_and_is_not_counted(env):
    gate._AUTO[0] = True
    _SAYS.extend([(LIMITED, "dirty"), (LIMITED, "dirty"), (LIMITED, "dirty"), (SETTLED, "clean")])
    async with _worker(env):
        h = await gate._start(env.client)
        result = await _the_end(h)

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    # each launch is a run of its own: a number used twice is answered by the box that paused
    assert [p.attempt for p in _PASSES] == [1, 2, 3, 4]


async def test_a_job_cancelled_during_the_pass_makes_no_other(env):
    _SAYS.append((SETTLED, "dirty"))
    _HOLD.append(asyncio.Event())
    async with _worker(env):
        h = await gate._start(env.client)

        async def passing():
            return len(_PASSES) == 1
        await gate._until("the pass started", passing)
        await h.cancel()

        async def parked():
            return await h.query(JobWorkflow.awaiting_action)
        try:
            await gate._until("the job parked", parked)
        finally:
            _HOLD[0].set()
            await h.terminate()
    assert len(_PASSES) == 1 and gate._MERGED == []


async def test_a_job_parked_on_the_question_before_this_stays_parked_and_answers_as_before(
        env, monkeypatch):
    real = tw.patched
    with monkeypatch.context() as m:
        m.setattr(tw, "patched",
                  lambda name: name != _A_CONFLICT_IS_SETTLED_BY_A_PASS and real(name))
        async with _worker(env):
            h = await gate._start(env.client)
            parked = await people._parked(h, env)
            assert people._options(parked) == ["resume", "skip"]
            await people._skip(h)
        history = await h.fetch_history()
    assert _PASSES == []

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)
