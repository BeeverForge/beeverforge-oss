"""A pull request that waits for a person, and conflicts with what went in meanwhile, gets one
builder pass before anybody is asked (ADR-0065).

Where a card is built, a conflict with the base already got one pass. A pull request that WAITS got
none: the watch read "dirty" and asked a person to resolve it by hand. Since a card that waits no
longer holds the lane, other cards land while it waits, and the two changes of the same lines are
met here.

Held here: in the box, over real git, that the latest base is merged into the branch with both sides
kept, the gates run and only a whole merge is pushed; and in the job, that the pass is sent once, on
the project's budget, and that what it leaves goes to a person with what was tried.
"""
# ruff: noqa: F811 — `world`, `git_bed` and the git that knows nobody are fixtures, imported by name

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from temporalio import activity
from temporalio.contrib.pydantic import pydantic_data_converter
from temporalio.exceptions import ApplicationError
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from beeverforge.contracts import JobState, RunResult
from beeverforge.contracts.checks import WAIT, CiDecision
from beeverforge.contracts.run import A_PASS_AT_THE_MERGE
from beeverforge.runtime.temporal.io import (
    THE_BASE_MOVED,
    AdjustInput,
    JobParams,
    ReReviewSaidInput,
    RunJobInput,
)
from beeverforge.runtime.temporal.workflow import JobWorkflow
from tests.test_a_conflict_gets_a_builder_pass_before_anybody_is_called import (  # noqa: F401
    BOTH,
    MARKED,
    THE_BASES,
    Builder,
    _a_git_that_knows_nobody,
    _base_moves,
    _branch_tip,
    _git,
    git_bed,
    leaves_markers,
    resolves,
    the_job,
    world,
)

PR = "https://forge/pr/1"

# ── the box ─────────────────────────────────────────────────────────────────────────────────────


def _waiting(tmp_path, world, builder, **more):
    """A card built with the base still, its pull request open and waiting, and the base moved
    since."""
    runner, box, forge, _tracker, origin = the_job(
        tmp_path, world, base_files=None, builder=builder, **more)
    runner.manifest.merge_policy = "human"
    assert runner.run("#41").state is JobState.PR_OPEN
    return runner, box, forge, origin


def test_the_base_is_merged_into_the_branch_with_both_sides_kept(tmp_path, world):
    builder = Builder([resolves])
    runner, box, _forge, origin = _waiting(tmp_path, world, builder)
    was = _branch_tip(origin)
    _base_moves(origin, tmp_path, {"shared.py": THE_BASES})

    done = runner.repair_ci("#41", "bring the base in", pr_url=PR, human=True, conflict=True)

    tip = _branch_tip(origin)
    assert done.state is JobState.PR_OPEN and done.code_changed is True, done.note
    assert _git("show", f"{tip}:shared.py", cwd=origin) == BOTH.strip()
    assert _git("rev-parse", f"{tip}^1", cwd=origin) == was
    assert _git("rev-parse", f"{tip}^2", cwd=origin) == _git("rev-parse", "main", cwd=origin)
    assert "shared.py" in builder.briefs[-1] and "never drop the base's change" in builder.briefs[-1]


def test_a_base_that_moved_elsewhere_comes_in_with_no_pass_paid_for(tmp_path, world):
    builder = Builder()
    runner, _box, _forge, origin = _waiting(tmp_path, world, builder)
    _base_moves(origin, tmp_path, {"other.py": "X = 1\n"})

    done = runner.repair_ci("#41", "bring the base in", pr_url=PR, human=True, conflict=True)

    assert done.state is JobState.PR_OPEN and builder.briefs == []
    assert "other.py" in _git("ls-tree", "--name-only", _branch_tip(origin), cwd=origin)


@pytest.mark.parametrize("how", [leaves_markers, lambda ws, box: None],
                         ids=["markers left", "the pass did nothing"])
def test_what_the_pass_leaves_in_conflict_is_never_pushed(tmp_path, world, how):
    runner, box, _forge, origin = _waiting(tmp_path, world, Builder([how]))
    was = _branch_tip(origin)
    _base_moves(origin, tmp_path, {"shared.py": THE_BASES})

    done = runner.repair_ci("#41", "bring the base in", pr_url=PR, human=True, conflict=True)

    assert done.state is JobState.ON_HOLD and done.code_changed is False
    assert "did not resolve it" in done.note and "shared.py" in done.note, done.note
    assert _branch_tip(origin) == was
    assert box.at_the_end == {"status": "", "head": was, "merging": ""}


def test_a_branch_that_already_holds_the_base_is_not_given_a_pass(tmp_path, world):
    builder = Builder()
    runner, _box, _forge, _origin = _waiting(tmp_path, world, builder)

    done = runner.repair_ci("#41", "bring the base in", pr_url=PR, human=True, conflict=True)

    assert done.state is JobState.ON_HOLD and "already holds the latest `main`" in done.note
    assert builder.briefs == []


# ── the way there, on a box of this machine and on a remote one ─────────────────────────────────

@pytest.mark.parametrize("source, conflict", [(THE_BASE_MOVED, True), ("", False)])
def test_the_pass_reaches_the_box_as_the_one_it_is(monkeypatch, source, conflict):
    from types import SimpleNamespace

    from beeverforge.runtime import boxed_job
    from beeverforge.runtime.temporal import activities as act

    passed: dict = {}
    runner = SimpleNamespace(repair_ci=lambda *a, **kw: passed.update(kw) or RunResult(
        ticket_id="12", state=JobState.PR_OPEN, code_changed=True))
    project = SimpleNamespace(name="p", tracker=SimpleNamespace(kind="local", options={}),
                              forge=None, review=False)
    monkeypatch.setattr(act, "ProjectRegistry", lambda: SimpleNamespace(get=lambda _n: project))
    monkeypatch.setattr(act, "_ref_repo", lambda _p, _i: ("acme/x", "12"))
    monkeypatch.setattr(act, "_runner_view", lambda _p, _i: (project, ""))
    monkeypatch.setattr(act, "_resolved_image", lambda *_a, **_kw: "an-image")
    monkeypatch.setattr(act, "build_runner", lambda *_a, **_kw: runner)
    monkeypatch.setattr(act, "_forge_for", lambda _p: None)
    asked = AdjustInput(project="p", issue="12", pr_url=PR, sandbox="worktree",
                        instruction="bring the base in", source=source)
    act._run_adjust(asked)
    assert passed.get("conflict", False) is conflict and passed["human"] is True

    launched: dict = {}
    monkeypatch.setattr(act, "installed_box_traits", lambda _s: SimpleNamespace(remote=True))
    monkeypatch.setattr("beeverforge.observability.registry.journal_for", lambda *_a, **_k: None)
    monkeypatch.setattr("beeverforge.paths.events_file", lambda *_a, **_k: "events.jsonl")
    monkeypatch.setattr(act, "_remote_launch", lambda *_a, **kw: launched.update(kw) or RunResult(
        ticket_id="12", state=JobState.PR_OPEN, code_changed=True))
    act._run_adjust(asked.model_copy(update={"sandbox": "fargate"}))
    assert (launched["extra_env"].get("BEEVERFORGE_CONFLICT") == "1") is conflict

    passed.clear()
    for name, value in launched["extra_env"].items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setattr(boxed_job, "_register", lambda *_a, **_kw: project)
    monkeypatch.setattr("beeverforge.factory.build_runner", lambda *_a, **_kw: runner)
    boxed_job.run_ci_repair(SimpleNamespace(issue="12", review=False, change=0, said_since=[]),
                            workdir=None, token=None, human=True)
    assert passed.get("conflict", False) is conflict


# ── the job ─────────────────────────────────────────────────────────────────────────────────────

TQ = "test-a-waiting-conflict"


class Forge:
    def __init__(self) -> None:
        self.dirty, self.resolves, self.box_is_down = True, True, False
        self.passes: list[AdjustInput] = []
        self.said: list[ReReviewSaidInput] = []


F = Forge()


@activity.defn(name="run_job")
async def runs(inp: RunJobInput) -> RunResult:
    return RunResult(ticket_id="12", state=JobState.PR_OPEN, pr_url=PR)


@activity.defn(name="check_pr_status")
async def status(inp) -> str:
    return "open"


@activity.defn(name="read_ci_checks")
async def checks(inp) -> CiDecision:
    return CiDecision(verdict="success", action=WAIT)


@activity.defn(name="pr_mergeable_state")
async def mergeable(inp) -> str:
    return "dirty" if F.dirty else "blocked"


@activity.defn(name="adjust_pr")
async def adjusts(inp: AdjustInput) -> RunResult:
    F.passes.append(inp)
    if F.box_is_down:
        raise ApplicationError("the box did not start", non_retryable=True)
    F.dirty = not F.resolves
    if F.resolves:
        return RunResult(ticket_id="12", state=JobState.PR_OPEN, pr_url=PR, code_changed=True)
    return RunResult(ticket_id="12", state=JobState.ON_HOLD, pr_url=PR, code_changed=False,
                     merge_refused=True, note="conflict markers still in: `shared.py`")


@activity.defn(name="say_the_re_review")
async def says(inp: ReReviewSaidInput) -> None:
    F.said.append(inp)


@pytest.fixture
async def env():
    F.__init__()
    e = await WorkflowEnvironment.start_time_skipping(data_converter=pydantic_data_converter)
    try:
        yield e
    finally:
        await e.shutdown()


async def _an_hour_of(env, **params) -> tuple[dict | None, dict | None]:
    async with Worker(env.client, task_queue=TQ, workflows=[JobWorkflow],
                      activities=[runs, status, checks, mergeable, adjusts, says]):
        h = await env.client.start_workflow(
            JobWorkflow.run, JobParams(project="p", issue="12", review=False, **params),
            id=f"beeverforge-p-{uuid.uuid4().hex[:8]}", task_queue=TQ)
        await env.sleep(timedelta(hours=1))
        seen = await h.query("awaiting_merge"), await h.query("awaiting_action")
        await h.terminate()
    return seen


@pytest.mark.owns_its_engine
async def test_the_pass_is_sent_once_and_the_gate_is_a_persons_again(env):
    gate, asked = await _an_hour_of(env)
    assert [p.source for p in F.passes] == [THE_BASE_MOVED]
    assert asked is None and gate and not gate["auto"] and not gate.get("working"), gate
    # …and the card is told it was brought up to date, not that its review found something unmet
    assert [s.after_a_pass for s in F.said] == [A_PASS_AT_THE_MERGE], F.said


@pytest.mark.owns_its_engine
async def test_what_it_leaves_is_a_persons_with_what_was_tried(env):
    F.resolves = False
    _gate, asked = await _an_hour_of(env)
    assert len(F.passes) == 1, "a conflict the pass left was paid for again"
    assert "conflict markers still in" in asked["decision"]["context"], asked["decision"]


@pytest.mark.owns_its_engine
async def test_a_pass_that_could_not_be_made_asks_the_person_and_stops_nothing(env):
    F.box_is_down = True
    _gate, asked = await _an_hour_of(env)
    assert len(F.passes) == 1 and asked["decision"]["stage"] == "merge", asked
    assert "the box did not start" in asked["decision"]["context"], asked["decision"]


@pytest.mark.owns_its_engine
async def test_a_project_with_no_pass_left_is_asked_at_once(env):
    _gate, asked = await _an_hour_of(env, adjust_passes=0)
    assert F.passes == [] and asked["decision"], asked
