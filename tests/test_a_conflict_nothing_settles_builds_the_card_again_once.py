"""A conflict the merge step's pass did not settle starts the card over, once, before a person (#1303).

The branch is kept aside and the card runs once more from the base as it is now, which has nothing
to conflict with. The runner's half is on real git and the real worktree box; the job's half is the
real `JobWorkflow` in a time-skipping engine.
"""
# ruff: noqa: F811 — fixtures imported by name

from __future__ import annotations

from datetime import timedelta

import pytest
import test_a_person_gated_pull_request_hears_an_adjust as people
import test_the_merge_gate_is_heard_on_every_path as gate
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Replayer, Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.runtime.temporal.io import (
    ConflictPassInput,
    PreflightInput,
    PreflightVerdict,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests import test_walking_skeleton as skeleton
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    THE_BASES,
    THE_CARDS,
    Builder,
    _a_git_that_knows_nobody,
    _branch_tip,
    _git,
    _held,
    git_bed,
    leaves_markers,
    resolves,
    the_job,
    world,
)
from tests.test_the_merge_watch_gives_a_conflict_a_pass import _the_end
from tests.test_what_a_pass_writes_at_the_merge_is_read_before_it_merges import Reader, _verdict

pytestmark = pytest.mark.owns_its_engine

# ── the runner's half ──────────────────────────────────────────────────────────────────────────


class Open(skeleton.FakeForge):
    """The pull request the first build opened is found by its branch."""

    refuses = ""
    remote = None

    def push_remote(self):
        return self.remote

    def pr_for_head(self, head, *, repo=""):
        return "https://forge/pr/1" if self.opened else ""

    def disable_auto_merge(self, *, pr):
        if self.refuses:
            raise RuntimeError(self.refuses)
        super().disable_auto_merge(pr=pr)


@pytest.fixture
def first(tmp_path, world):
    """`first(how, **run)`: the first build, whose pass at the merge does `how`, and
    `(result, forge, tracker, origin)`."""
    def run(how, *, base_files=None, verdicts=(), run=None, turns=5, **manifest):
        runner, _, _, tracker, origin = the_job(
            tmp_path, world, base_files=base_files or {"shared.py": THE_BASES},
            builder=Builder([how], turns=turns), **manifest)
        runner.forge = forge = Open()
        if verdicts:
            runner.reviewer = Reader(*verdicts)
        return runner.run("#41", **({"may_start_over": True} if run is None else run)), forge, tracker, origin
    return run


POISONED = {"base_files": {"poison.txt": "BAD\n"}, "validate": {"test": "! test -f poison.txt"}}


@pytest.mark.parametrize(("how", "with_"), [
    (leaves_markers, {}),
    (lambda ws, box: None, POISONED),
    (resolves, {"verdicts": (_verdict(), _verdict("rejected")), "review_mode": "blocking"}),
    (lambda ws, box: None, {**POISONED, "repair_max_attempts": 0}),
], ids=["conflict left", "gates still red", "the new review rejects it", "no repair left to spend"])
def test_what_the_passes_do_not_settle_starts_the_card_over_and_calls_nobody(first, how, with_):
    result, forge, tracker, _ = first(how, **with_)

    assert _held(result) and result.starts_over and not forge.merged, result.note
    assert not any("on hold" in c for c in tracker.comments), tracker.comments


@pytest.mark.parametrize(("how", "with_"), [
    (leaves_markers, {"run": {}}),
    (leaves_markers, {"turns": 48, "effort_budget_turns": 50}),     # spent by the pass
    (resolves, {"verdicts": (_verdict(), RuntimeError("the reviewer is away"))}),
], ids=["a job that does not start over", "no budget for a build", "a review that did not run"])
def test_a_person_is_called_where_a_second_build_would_not_settle_it(first, how, with_):
    result, _, tracker, _ = first(how, **with_)

    assert _held(result) and result.starts_over is False
    assert any("on hold" in c for c in tracker.comments), tracker.comments


@pytest.fixture
def again(tmp_path, world, first):
    """The card started over after a conflict nothing settled: `(result, forge, tracker, origin,
    the tip the first build left)`."""
    def run(*, before=lambda forge, origin: None, remote=None):
        _, forge, tracker, origin = first(leaves_markers)
        tip = _branch_tip(origin)
        before(forge, origin)
        # a hosted one: the box reads the base as it is there
        forge.remote = str(origin) if remote is None else remote
        runner, _, _, _, _ = the_job(tmp_path, world, base_files=None, builder=Builder())
        runner.forge, runner.tracker = forge, tracker
        return runner.run("#41", starts_over=True), forge, tracker, origin, tip
    return run


def test_the_merge_is_withdrawn_when_the_second_build_is_asked_for(first):
    result, forge, _, _ = first(leaves_markers)

    assert _held(result) and result.starts_over and forge.auto_merge_disabled


def test_the_second_build_starts_from_the_current_base_and_the_first_is_kept_aside(again):
    result, forge, tracker, origin, tip = again()

    assert result.state is JobState.DONE and forge.merged, result.note
    built = _branch_tip(origin)
    assert _git("rev-parse", f"{built}^", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    assert _git("show", f"{built}:shared.py", cwd=origin) == THE_CARDS.strip()
    kept = _git("for-each-ref", "--points-at", tip, "--format=%(refname:short)", cwd=origin)
    assert kept and any(kept in c for c in tracker.comments), (kept, tracker.comments)
    assert forge.auto_merge_disabled, "an armed merge would take what is pushed"


def test_nothing_is_built_under_a_merge_that_could_not_be_withdrawn(again):
    def refuses(forge, origin):
        forge.refuses = "the forge is away"
    result, forge, _, origin, tip = again(before=refuses)

    assert _held(result) and "could not be withdrawn" in result.note
    assert _branch_tip(origin) == tip and not result.starts_over


def test_a_commit_a_person_made_is_not_built_over(again, tmp_path):
    def mends(forge, origin):
        theirs = tmp_path / "theirs"
        _git("clone", "-q", "-b", "beeverforge/41", str(origin), str(theirs), cwd=tmp_path)
        (theirs / "mine.txt").write_text("by hand\n")
        _git("add", "-A", cwd=theirs)
        _git("-c", "user.name=A Person", "-c", "user.email=a@example.invalid", "commit", "-qm",
             "by hand", cwd=theirs)
        _git("push", "-q", "origin", "HEAD", cwd=theirs)
    result, forge, _, origin, _ = again(before=mends)

    assert _held(result) and "holds a commit a person made" in result.note
    assert _git("show", f"{_branch_tip(origin)}:mine.txt", cwd=origin) == "by hand"


def test_a_branch_that_cannot_be_read_is_taken_as_a_persons_and_calls_a_person(again, tmp_path):
    result, forge, tracker, origin, tip = again(remote=str(tmp_path / "nowhere.git"))

    assert _held(result) and "could not be read whether" in result.note, result.note
    assert not result.starts_over and _branch_tip(origin) == tip
    assert any("on hold" in c for c in tracker.comments), tracker.comments


def test_a_conflict_pass_with_no_decision_behind_it_merges_nothing(tmp_path, world):
    runner, _, _, tracker, origin = the_job(
        tmp_path, world, base_files=None, builder=Builder(), merge_policy="auto")
    runner.forge = forge = Open(arm_only=True)
    one = runner.run("#41")
    assert one.state is JobState.PR_OPEN and one.auto_merge and not forge.merged, one.note
    forge.remote = str(origin)      # the branch lives on the forge, as in a deployment
    again, _, _, _, _ = the_job(tmp_path, world, base_files=None, builder=Builder())
    again.forge, again.tracker = forge, tracker
    bare = RunResult(ticket_id="#41", state=JobState.PR_OPEN, pr_url="https://forge/pr/1",
                     no_decision=True)

    result = again.settle_a_conflict("#41", "https://forge/pr/1", auto=True,
                                     decided_from=bare.decision_inputs())

    assert bare.decision_inputs() == {}
    assert result.state is JobState.PR_OPEN, result.note
    assert result.auto_merge is False and not forge.merged


# ── the job's half ─────────────────────────────────────────────────────────────────────────────

@pytest.fixture
async def env():
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


_RUNS: list[RunJobInput] = []
_PASSES: list[ConflictPassInput] = []
_PREFLIGHTS: list[str] = []
#: what the pre-flight answers, in turn (the last one again), and whether each run starts over
_VERDICTS: list[PreflightVerdict] = []
_HOLDS: list[bool] = []
STARTS_OVER = {"state": JobState.ON_HOLD, "starts_over": True, "note": "PR conflicts with main"}


@activity.defn(name="run_job")
async def mock_run_job(inp: RunJobInput) -> RunResult:
    _RUNS.append(inp)
    holds = _HOLDS[min(len(_RUNS), len(_HOLDS)) - 1]
    said = {**STARTS_OVER, "starts_over": inp.may_start_over} if holds else {
        "state": JobState.PR_OPEN, "auto_merge": True}
    return RunResult(ticket_id=inp.issue, pr_url=people.PR, branch="beeverforge/12", **said)


@activity.defn(name="preflight_check")
async def mock_preflight(inp: PreflightInput) -> PreflightVerdict:
    _PREFLIGHTS.append(inp.issue)
    return _VERDICTS[min(len(_PREFLIGHTS), len(_VERDICTS)) - 1]


@activity.defn(name="settle_conflict")
async def mock_settle(inp: ConflictPassInput) -> RunResult:
    _PASSES.append(inp)
    return RunResult(ticket_id=inp.issue, pr_url=inp.pr_url, merge_refused=True,
                     code_changed=False, **{**STARTS_OVER, "starts_over": inp.may_start_over})


@activity.defn(name="check_pr_status")
async def mock_status(inp) -> str:
    return "merged" if len(_RUNS) > 1 and not _HOLDS[-1] else "open"


_OURS = {"run_job", "check_pr_status"}
MOCKS = [*(m for m in people.MOCKS
           if getattr(m, "__temporal_activity_definition").name not in _OURS),
         mock_run_job, mock_preflight, mock_settle, mock_status]
FIT = PreflightVerdict(verdict="fit")


@pytest.fixture(autouse=True)
def _fresh():
    people._fresh.__wrapped__()
    gate._CI[0], gate._MSTATE[0] = people.QUIET, "dirty"
    _RUNS.clear(), _PASSES.clear(), _PREFLIGHTS.clear(), _VERDICTS.clear(), _HOLDS.clear()
    _VERDICTS.append(FIT)


def _worker(env):
    return Worker(env.client, task_queue=gate.TQ, workflows=[JobWorkflow], activities=MOCKS)


async def _stopped(h, env) -> dict:
    for _ in range(200):
        if parked := await h.query(JobWorkflow.awaiting_action):
            return parked
        await env.sleep(timedelta(seconds=1))
    raise AssertionError("it never parked")


async def test_the_card_runs_once_more_after_the_pre_flight_and_merges(env):
    _HOLDS.extend([True, False])
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [(r.may_start_over, r.starts_over) for r in _RUNS] == [(True, False), (False, True)]
    assert len(_PREFLIGHTS) == 2


async def test_a_conflict_in_the_second_build_too_is_a_persons(env):
    _HOLDS.append(True)
    async with _worker(env):
        h = await gate._start(env.client)
        assert "conflicts with main" in (await _stopped(h, env))["note"]
        assert len(_RUNS) == 2
        await h.terminate()


async def test_a_conflict_the_watch_could_not_settle_starts_the_card_over(env):
    _HOLDS.append(False)
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE), result.note
    assert [p.may_start_over for p in _PASSES] == [True]
    assert [r.starts_over for r in _RUNS] == [False, True]


async def test_a_card_the_base_made_impossible_goes_back_to_be_refined_and_is_not_built(env):
    _HOLDS.append(True)
    _VERDICTS.append(PreflightVerdict(verdict="unclear", questions=["which limit applies now?"]))
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state is JobState.NEEDS_REFINEMENT and len(_RUNS) == 1
    assert "which limit applies now?" in result.note


@pytest.mark.parametrize(("verdict", "says"), [
    ("not_ready", "not ready to start"), ("waits", "waits for a card not delivered yet"),
    ("undecided", "what it waits for is not decided yet")])
async def test_a_pre_flight_stop_on_the_second_build_ends_skipped_with_the_pull_request_left(
        env, verdict, says):
    _HOLDS.append(True)
    _VERDICTS.append(PreflightVerdict(verdict=verdict, reasons="the base made a card wait"))
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state is JobState.SKIPPED and says in result.note
    assert len(_RUNS) == 1 and len(_PREFLIGHTS) == 2


async def test_a_card_with_an_open_pull_request_is_not_split(env):
    _HOLDS.extend([True, False])
    _VERDICTS.append(PreflightVerdict(verdict="split", children=[{"title": "a half"}]))
    async with _worker(env):
        result = await _the_end(await gate._start(env.client))

    assert result.state in (JobState.MERGED, JobState.DONE) and len(_RUNS) == 2


async def test_a_job_that_began_before_this_replays_and_goes_to_a_person(env, monkeypatch):
    from temporalio import workflow as tw

    from beeverforge.runtime.temporal.workflow import _A_CONFLICT_STARTS_OVER

    real = tw.patched
    _HOLDS.append(True)
    with monkeypatch.context() as m:
        m.setattr(tw, "patched",
                  lambda name: False if name == _A_CONFLICT_STARTS_OVER else real(name))
        async with _worker(env):
            h = await gate._start(env.client)
            await _stopped(h, env)
            assert [r.may_start_over for r in _RUNS] == [False]
            await h.terminate()
        history = await h.fetch_history()

    await Replayer(workflows=[JobWorkflow],
                   data_converter=pydantic_data_converter).replay_workflow(history)


# ── a remote box ───────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("starts_over", "may"), [(False, False), (True, False), (False, True)])
def test_a_remote_box_is_told_and_reads_it(starts_over, may):
    from beeverforge.runtime.boxed_job import config_from_env
    from beeverforge.runtime.temporal.activities import _the_start_over_env

    told = _the_start_over_env(starts_over=starts_over, may_start_over=may)
    cfg = config_from_env({"BEEVERFORGE_PROJECT": "p", "BEEVERFORGE_ISSUE": "41",
                           "BEEVERFORGE_REPO": "acme/app", **told})

    assert (cfg.starts_over, cfg.may_start_over) == (starts_over, may)
    assert len(told) == starts_over + may, "a box is launched as before where nothing starts over"
