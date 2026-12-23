"""A stop reaches every activity that does a job's work, and the task on a remote box (#452).

#44 made `run_job` hear a stop. A CI repair, an adjust pass, a re-review and both promotion phases
ran the same way and heard nothing, so a stopped job went on to push, comment and release; and the
task of a job on a remote box outlived the stop of its job.

THE REAL ACTIVITIES, cancelled with the details the engine sends. Below them: real git with a bare
origin and the real worktree box for a local pass, and a launcher that holds its task until it is
stopped for a remote one. Nothing here waits for a clock.
"""

from __future__ import annotations

import ast
import asyncio
import contextvars
import inspect
import os
import shlex
import signal
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from temporalio.activity import ActivityCancellationDetails
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.forge.base import Reran
from beeverforge.adapters.sandbox.registry import BOXES
from beeverforge.adapters.sandbox.stopping import JobStopped, Stop
from beeverforge.contracts import AgentRunResult, JobState, Manifest, RunResult
from beeverforge.observability import InMemoryEventSink
from beeverforge.orchestrator import JobRunner
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import (
    AdjustInput,
    CiRepairInput,
    ConflictPassInput,
    PromoteInput,
    ReleaseInput,
    ReviewPassInput,
    RunJobInput,
)
from tests import test_a_stopped_job_ends_its_agent_and_publishes_nothing as stopped
from tests import test_walking_skeleton as skeleton
from tests.test_the_cloud_is_a_directory_delete import (  # noqa: F401 — fixtures
    nomad,
    project,
)
from tests.the_tree_read_once import parsed

repo = skeleton.repo
origin_and_repo = stopped.origin_and_repo

PR = "https://forge/pr/1"
BRANCH = "beeverforge/1"
BODY = "Closes #1\n\n## Review — approved (score 90)\n\nfine\n\nCost: $1.00\n"
#: a person's stop terminated the workflow
STOPPED = ActivityCancellationDetails(not_found=True)
TIMED_OUT = ActivityCancellationDetails(not_found=True, timed_out=True)


# ── a pass on a local box ────────────────────────────────────────────────────────────────────────

class _Forge(skeleton.FakeForge):
    """The walking skeleton's forge with the pull request open, saying each write in order."""

    def __init__(self, hooks, writes: list[str], *, refuses_the_disarm: bool = False) -> None:
        super().__init__()
        self.opened = {"body": BODY}
        self.hooks, self.writes, self.refuses = hooks, writes, refuses_the_disarm

    def disable_auto_merge(self, *, pr: str) -> None:
        if self.refuses:
            raise RuntimeError("the forge refused")
        self.writes.append("disarm")
        self.hooks.fire("disarm")

    def request_reviewers(self, *, pr: str, reviewers: list[str]) -> None:
        self.writes.append("reviewers")

    def review_pr(self, *, pr: str, event: str, body: str) -> None:
        self.writes.append("comment")

    def set_pr_body(self, *, pr: str, body: str, repo: str = "") -> bool:
        self.writes.append("body")
        return super().set_pr_body(pr=pr, body=body)


class _Box(stopped._Box):
    def publish_branch(self, *, workspace, remote_url=None) -> None:
        super().publish_branch(workspace=workspace, remote_url=remote_url)
        self.writes.append("push")


class _RecordingBox(_Box):
    """The worktree box, recording every command, push and the workspace's state before cleanup."""

    def __init__(self, *, root: Path, hooks) -> None:
        super().__init__(root=root, hooks=hooks)
        self.commands: list[str] = []
        self.pushes: list[str] = []
        self.status = ""
        self.head = ""

    def run(self, *, workspace, command, timeout, on_output=None):
        self.commands.append(command)
        return super().run(workspace=workspace, command=command, timeout=timeout,
                           on_output=on_output)

    def publish_branch(self, *, workspace, remote_url=None) -> None:
        self.pushes.append(workspace.branch)
        super().publish_branch(workspace=workspace, remote_url=remote_url)

    def cleanup(self, *, workspace) -> None:
        self.head = subprocess.run(
            ["git", "-C", str(workspace.path), "rev-parse", "HEAD"],
            capture_output=True, text=True).stdout.strip()
        self.status = subprocess.run(
            ["git", "-C", str(workspace.path), "status", "--porcelain"],
            capture_output=True, text=True).stdout
        super().cleanup(workspace=workspace)


class _Pass:
    """The builder of a repair and the reviewer of a re-review: it writes a file, then blocks in
    its box until it is ended when it was given a `fifo`, and reports success either way. Sent to a
    merge with a conflict, it settles `feature.py` too."""

    def __init__(self, hooks, fifo: Path | None, wrote: str) -> None:
        self.hooks, self.fifo, self.wrote, self.rc = hooks, fifo, wrote, None

    def _work(self, sandbox, workspace) -> None:
        if self.wrote:
            (Path(workspace.path) / "fix.py").write_text(self.wrote)
            if "<<<<<<<" in (text := Path(workspace.path) / "feature.py").read_text():
                text.write_text("VALUE = 49\n")
                subprocess.run(["git", "-C", str(workspace.path), "add", "feature.py"], check=True)
        if self.fifo is not None:
            self.rc, _ = sandbox.run(workspace=workspace, timeout=60,
                                     command=f"sleep 600 & echo $! > {self.fifo}; wait")
        self.hooks.fire("pass")

    def repair(self, *, sandbox, workspace, context, failure_log) -> AgentRunResult:
        self._work(sandbox, workspace)
        return AgentRunResult(ok=True, summary="fixed", cost_usd=0.5)

    def review(self, *, sandbox, workspace, review_input):
        self.wrote = ""  # a reviewer writes nothing
        self._work(sandbox, workspace)
        return skeleton.FakeReviewer().review(sandbox=sandbox, workspace=workspace,
                                              review_input=review_input)


class _Ask:
    """Where the stop arrives, when only the engine knows of it yet: `stop.ask` answers from then
    on, and no command is killed, so the walk goes on to its next step."""

    def __init__(self, at: str = "") -> None:
        self.at, self.arrived = at, False

    def fire(self, event: str) -> None:
        self.arrived = self.arrived or event == self.at

    def __call__(self) -> str | None:
        return "its workflow was terminated" if self.arrived else None


@pytest.fixture
def a_pass(origin_and_repo, tmp_path, monkeypatch):  # noqa: F811 — the fixture
    """A runner over the job's open pull request, and the activities wired to it."""
    origin, repo_path = origin_and_repo

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(repo_path), *args], check=True, capture_output=True)

    git("checkout", "-q", "-b", BRANCH)
    (repo_path / "feature.py").write_text("VALUE = 42\n")
    git("add", "-A")
    git("commit", "-qm", "the change under review")
    git("push", "-q", "origin", BRANCH)
    git("checkout", "-q", "main")
    git("branch", "-q", "-D", BRANCH)

    def make(*, at: str = "", blocks: bool = False, wrote: str = "FIXED = 1\n",
             review: bool = False, refuses_the_disarm: bool = False,
             conflicts: bool = False) -> SimpleNamespace:
        if conflicts:  # another card merged a `feature.py` of its own
            (repo_path / "feature.py").write_text("VALUE = 7\n")
            git("add", "-A")
            git("commit", "-qm", "another card")
            git("push", "-q", "origin", "main")
        hooks, writes, fifo = _Ask(at), [], tmp_path / "pid.fifo"
        if blocks:
            os.mkfifo(fifo)
        forge = _Forge(hooks, writes, refuses_the_disarm=refuses_the_disarm)
        box = _Box(root=tmp_path / "wt", hooks=hooks)
        box.writes = writes
        worker = _Pass(hooks, fifo if blocks else None, wrote)
        tracker = skeleton.FakeTracker(stopped._ticket())
        runner = JobRunner(
            tracker=tracker, forge=forge, agent=worker, sandbox=box, repo_path=repo_path,
            manifest=Manifest(validate={"test": "true"}, reviewers=["someone"]),
            reviewer=worker if review else None, events=InMemoryEventSink())
        view = SimpleNamespace(name="p", forge=None, tracker=SimpleNamespace(repo="o/app"))
        monkeypatch.setattr(acts, "ProjectRegistry",
                            lambda: SimpleNamespace(get=lambda _n: view))
        monkeypatch.setattr(acts, "_ref_repo", lambda _p, _i: ("o/app", ""))
        monkeypatch.setattr(acts, "_runner_view", lambda _p, _i: (view, ""))
        monkeypatch.setattr(acts, "_resolved_image", lambda _p, sandbox: "")
        monkeypatch.setattr(acts, "_forge_for", lambda _p: forge)
        monkeypatch.setattr(acts, "_the_checks_went_red", lambda _inp: None)
        monkeypatch.setattr(acts, "_nothing_to_repair", lambda _p, _i: (None, "FAILED test_x"))
        monkeypatch.setattr(acts, "build_runner", lambda *a, **k: runner)

        def tip() -> str:
            return subprocess.run(["git", "-C", str(origin), "ls-tree", "--name-only", BRANCH],
                                  check=True, capture_output=True, text=True).stdout

        return SimpleNamespace(runner=runner, forge=forge, tracker=tracker, worker=worker,
                               writes=writes, hooks=hooks, fifo=fifo, box=box, on_the_branch=tip)

    return make


_LOCAL = dict(project="p", issue="#1", pr_url=PR, sandbox="worktree")
PASSES = {
    "ci-repair": (acts.repair_ci, CiRepairInput(**_LOCAL, attempt=2)),
    "adjust": (acts.adjust_pr, AdjustInput(**_LOCAL, instruction="rename it")),
    "re-review": (acts.review_pr, ReviewPassInput(**_LOCAL)),
    "conflict": (acts.settle_conflict, ConflictPassInput(**_LOCAL, auto=True)),
}


async def _cut_by(details, made, which: str) -> None:
    """Run the activity until its pass blocks, then cancel it as the engine would."""
    activity, inp = PASSES[which]
    env = ActivityEnvironment()
    job = asyncio.create_task(env.run(activity, inp))
    reading = asyncio.ensure_future(asyncio.to_thread(made.fifo.read_text))
    await asyncio.wait({reading, job}, return_when=asyncio.FIRST_COMPLETED)
    if not reading.done():
        with open(made.fifo, "w"):
            pass
        await reading
        pytest.fail(f"the activity ended before its pass ran: {job.result()!r}")
    pid = int(reading.result().strip())
    made.before = (list(made.tracker.states), list(made.tracker.comments))
    try:
        env.cancel(details)
        with pytest.raises(asyncio.CancelledError):
            await job
    finally:
        stopped._kill_quietly(pid)


@pytest.mark.parametrize("which", PASSES)
async def test_a_stop_during_a_pass_ends_it_and_publishes_nothing(a_pass, which):
    made = a_pass(blocks=True, review=which == "re-review", conflicts=which == "conflict")

    await _cut_by(STOPPED, made, which)

    assert made.worker.rc == -signal.SIGKILL, "the pass went on after the stop"
    assert made.writes == [], "a stopped job wrote to the forge"
    assert (made.tracker.states, made.tracker.comments) == made.before
    assert "fix.py" not in made.on_the_branch()
    assert made.box.cleanups == 1


# ── …and one that ran past its time limit (the issue's comment) ─────────────────────────────────

async def test_a_timed_out_ci_repair_keeps_its_work_with_the_merge_withdrawn_first(a_pass):
    made = a_pass(blocks=True)

    await _cut_by(TIMED_OUT, made, "ci-repair")

    assert made.worker.rc == -signal.SIGKILL
    assert "fix.py" in made.on_the_branch(), "what the timed-out repair wrote was lost"
    assert made.writes == ["disarm", "push", "body"]
    assert "out of date" in made.forge.opened["body"], "the verdict reads as if about this head"
    said = made.tracker.comments[-1]
    assert "ran past its time limit" in said and "automatic merge was withdrawn" in said


@pytest.mark.parametrize("which,refuses,why", [
    ("ci-repair", True, "could not be withdrawn"),
    ("adjust", False, "gates did not run"),
])
async def test_unfinished_work_that_may_not_reach_the_pull_request_is_said(a_pass, which, refuses,
                                                                           why):
    made = a_pass(blocks=True, refuses_the_disarm=refuses)

    await _cut_by(TIMED_OUT, made, which)

    assert made.writes == [] and "fix.py" not in made.on_the_branch()
    said = made.tracker.comments[-1]
    assert why in said and f"local branch `{BRANCH}`" in said, said
    assert "push it to the forge by hand before resuming" in said, said
    assert "fix.py" in subprocess.run(
        ["git", "-C", str(made.runner.repo_path), "ls-tree", "--name-only", BRANCH], check=True,
        capture_output=True, text=True).stdout, "the card names a branch without the work"


@pytest.mark.parametrize("which,refuses,why", [
    ("ci-repair", True, "could not be withdrawn"),
    ("adjust", False, "gates did not run"),
])
async def test_unfinished_work_a_box_discards_is_said_lost(a_pass, monkeypatch, which, refuses,
                                                           why):
    made = a_pass(blocks=True, refuses_the_disarm=refuses)
    monkeypatch.setattr(made.box, "kept_after_cleanup", lambda *, workspace: None)

    await _cut_by(TIMED_OUT, made, which)

    assert made.writes == [] and "fix.py" not in made.on_the_branch()
    said = made.tracker.comments[-1]
    assert why in said and "discarded with the workspace" in said, said
    assert f"local branch `{BRANCH}`" not in said, "the card names a branch the box discarded"


async def test_a_timed_out_repair_that_wrote_nothing_leaves_the_pull_request_as_it_was(a_pass):
    made = a_pass(blocks=True, wrote="")

    await _cut_by(TIMED_OUT, made, "ci-repair")

    assert made.writes == [] and made.tracker.comments == made.before[1]


# ── each step, when the stop arrives during the one before it ───────────────────────────────────

def _heard_at(made) -> None:
    stop = Stop()
    stop.ask = made.hooks
    made.runner.hears(stop)


def test_a_repair_stopped_during_its_pass_is_not_pushed(a_pass):
    made = a_pass(at="pass")
    _heard_at(made)
    with pytest.raises(JobStopped, match="publish_branch"):
        made.runner.repair_ci("#1", "FAILED test_x", pr_url=PR)
    assert made.writes == []


@pytest.mark.parametrize(("at", "before", "wrote"), [
    ("pass", "validating", []), ("disarm", "publish_branch", ["disarm"]),
    ("publish_branch", "", ["disarm", "push"])])
def test_a_conflict_pass_merges_nothing_after_the_stop(a_pass, monkeypatch, at, before, wrote):
    """Nothing is pushed once the stop is there, and a head pushed just before it is not merged:
    the automatic merge was withdrawn first, and is not asked for again."""
    made = a_pass(at=at, conflicts=True, review=True)
    made.worker.review = lambda **kw: skeleton.FakeReviewer().review(**kw)
    merged: list[str] = []
    monkeypatch.setattr(made.forge, "merge_pr", lambda **kw: merged.append(kw["pr"]))
    _heard_at(made)
    with pytest.raises(JobStopped, match=before):
        made.runner.settle_a_conflict("#1", PR, auto=True, decided_from={"validations": []})
    assert made.writes == wrote and merged == []


@pytest.mark.parametrize("at", ["publish_branch", "disarm"])
def test_the_merge_is_withdrawn_whenever_the_stop_arrives_and_nobody_is_asked(a_pass, at):
    """A repair that silenced a gate, already pushed under an armed merge: the stop must not leave
    it there to land on green."""
    made = a_pass(at=at, wrote="import os  # noqa: F401\n")
    _heard_at(made)
    with pytest.raises(JobStopped, match="request_reviewers"):
        made.runner.repair_ci("#1", "FAILED test_x", pr_url=PR)
    assert made.writes == ["push", "disarm"]


def test_a_stop_during_the_withdrawal_for_a_red_base_asks_nobody(a_pass, monkeypatch):
    made = a_pass(at="disarm")
    _heard_at(made)
    monkeypatch.setattr(made.runner, "_the_adjusted_change_passes_its_gates",
                        lambda *a: ([], None, [], ("tests/test_x.py::test_it",)))
    with pytest.raises(JobStopped, match="request_reviewers"):
        made.runner.repair_ci("#1", "rename it", pr_url=PR, human=True)
    assert "disarm" in made.writes and "reviewers" not in made.writes


def test_a_verdict_read_before_the_stop_is_not_written_after_it(a_pass):
    made = a_pass(at="pass", review=True)
    _heard_at(made)
    with pytest.raises(JobStopped, match="body"):
        made.runner.review_pr("#1", pr_url=PR)
    assert made.writes == [] and made.forge.opened["body"] == BODY


def _mutating_git(command: str) -> bool:
    """Whether `command` runs `git add`, `git commit` or `git push` (not `worktree add`)."""
    for part in command.replace("&&", ";").replace("||", ";").split(";"):
        words = shlex.split(part)
        for i, word in enumerate(words):
            if word != "git":
                continue
            rest = words[i + 1:]
            while rest and rest[0].startswith("-"):
                flag = rest.pop(0)
                if flag in ("-C", "-c", "--git-dir", "--work-tree") and rest:
                    rest.pop(0)
            if rest[:1] == ["worktree"]:
                rest = rest[1:]
            if rest[:1] and rest[0] in ("add", "commit", "push", "reset", "stash"):
                return True
    return False


def test_a_re_review_writes_nothing_to_the_branch_and_only_the_verdict_to_the_forge(a_pass,
                                                                                     tmp_path):
    """#452/#872: `review_pr` reads the tip and writes one thing on the forge — the verdict."""
    made = a_pass(review=True)
    origin = made.runner.repo_path.parent / "origin.git"

    def git(*args: str) -> str:
        return subprocess.run(["git", *args], check=True, capture_output=True,
                              text=True).stdout.strip()

    branch_before = git("--git-dir", str(origin), "rev-parse", f"refs/heads/{BRANCH}")
    commits_before = git("--git-dir", str(origin), "rev-list", "--count",
                         f"refs/heads/{BRANCH}")
    box = _RecordingBox(root=tmp_path / "recording", hooks=made.hooks)
    box.writes = made.writes
    made.runner.sandbox = box

    got = made.runner.review_pr("#1", pr_url=PR)

    assert got.state is JobState.PR_OPEN and got.review is not None
    assert box.pushes == [], f"the re-review pushed the branch: {box.pushes}"
    assert not any(_mutating_git(command) for command in box.commands), (
        f"the re-review ran a commit or staging command: {box.commands}")
    assert box.status == "", f"the re-review left work staged or written: {box.status!r}"
    assert box.head == branch_before
    assert git("--git-dir", str(origin), "rev-parse", f"refs/heads/{BRANCH}") == branch_before
    assert git("--git-dir", str(origin), "rev-list", "--count",
               f"refs/heads/{BRANCH}") == commits_before
    assert made.writes == ["body"], "the re-review wrote more on the forge than the verdict"
    body = made.forge.opened["body"]
    assert body != BODY and "looks correct against the criteria" in body


def _in_a_stopped_activity(call):
    """`call`, on a thread whose activity's job the engine says was stopped."""
    def run():
        stop = Stop()
        stop.ask = lambda: "its workflow was terminated"
        acts._THE_STOP.set(stop)
        return call()

    return contextvars.copy_context().run(run)


@pytest.mark.asyncio
async def test_an_activity_cancelled_while_its_thread_waits_takes_no_step_after_it():
    """The cancellation can reach the worker before the heartbeat loop's handler runs, so the
    stop is not requested yet; the working thread asks the activity itself and takes no step."""
    entered, go, done = threading.Event(), threading.Event(), threading.Event()
    refused: list[bool] = []

    async def work():
        acts._THE_STOP.set(Stop())

        def step():
            entered.set()
            try:
                assert go.wait(5), "the case never released the thread"
                try:
                    acts._unless_stopped("apply what the remote box handed back")
                except JobStopped:
                    refused.append(True)
                else:
                    refused.append(False)
            finally:
                done.set()

        await asyncio.to_thread(step)

    env = ActivityEnvironment()
    running = asyncio.create_task(env.run(work))
    assert await asyncio.to_thread(entered.wait, 5), "the thread never reached its step"
    env.cancel(TIMED_OUT)
    go.set()
    with pytest.raises(asyncio.CancelledError):
        await running
    assert await asyncio.to_thread(done.wait, 5), "the thread never left its step"
    assert refused == [True], "an attempt that was cancelled took the step anyway"


def test_the_steps_an_activity_takes_on_the_forge_itself_hear_the_stop():
    did: list[str] = []
    forge = SimpleNamespace(
        review_pr=lambda **k: did.append("comment"),
        rerun_failed=lambda **k: did.append("re-run") or Reran(["build"]),
        pr_diff=lambda **k: "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1 +1 @@\n-a\n+b\n")
    first = CiRepairInput(**_LOCAL, attempt=1)
    unchanged = RunResult(ticket_id="#1", state=JobState.PR_OPEN, code_changed=False)
    steps = {
        "comment": lambda: acts._say_on_the_pull_request(forge, PR, "pass 1 carries…"),
        "before the pass": lambda: acts._rerun_what_the_change_does_not_touch(
            None, first, "o/app", "FAILED elsewhere"),
        "after the pass": lambda: acts._rerun_after_a_pass_that_changed_nothing(
            lambda: forge, first, unchanged, human=False),
    }
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(acts, "_forge_for", lambda _p: forge)
        for name, step in steps.items():
            did.clear()
            step()
            assert did, f"{name}: the case proves nothing, the step writes nothing anyway"
            did.clear()
            with pytest.raises(JobStopped):
                _in_a_stopped_activity(step)
            assert did == [], f"{name}: taken after the stop"


# ── a job on a remote box ────────────────────────────────────────────────────────────────────────

_REMOTE = dict(project="demo", issue="1", sandbox="nomad")
REMOTE = {
    "run": (acts.run_job, RunJobInput(**_REMOTE)),
    "ci-repair": (acts.repair_ci, CiRepairInput(**_REMOTE, pr_url=PR, attempt=2)),
    "adjust": (acts.adjust_pr, AdjustInput(**_REMOTE, pr_url=PR, instruction="rename it")),
    "re-review": (acts.review_pr, ReviewPassInput(**_REMOTE, pr_url=PR)),
    "conflict": (acts.settle_conflict, ConflictPassInput(**_REMOTE, pr_url=PR)),
    "staging": (acts.promote_staging, PromoteInput(**_REMOTE)),
    "release": (acts.release_prod, ReleaseInput(**_REMOTE, version="1.0.0", approver="a")),
}


@pytest.fixture
def a_task(nomad, project, monkeypatch):  # noqa: F811 — the fixtures
    """The remote runner, its task running until `over` is set, which its `stop` does."""
    nomad.up, nomad.over, nomad.applied = threading.Event(), threading.Event(), []
    launch, stop = nomad.launch, nomad.stop

    def launches(box, **kw):
        result = launch(box, **kw)
        nomad.up.set()
        assert nomad.over.wait(60), "the task was never ended"
        return result

    def stops(box):
        nomad.over.set()
        return stop(box)

    nomad.launch, nomad.stop = launches, stops
    monkeypatch.setattr(acts, "_watch_for", lambda _inp: None)
    monkeypatch.setattr(acts, "_a_job_started", lambda _p, _i: [])
    monkeypatch.setattr(acts, "_said_since", lambda *a: [])
    monkeypatch.setattr(acts, "_tracker_for_the_card", lambda *a: None)
    monkeypatch.setattr(acts, "_the_checks_went_red", lambda _inp: None)
    monkeypatch.setattr(acts, "_nothing_to_repair", lambda _p, _i: (None, "FAILED test_x"))
    monkeypatch.setattr(acts, "_forge_for", lambda _p: SimpleNamespace())
    monkeypatch.setattr(acts, "_the_worker_applies",
                        lambda _p, _i, _e, result: nomad.applied.append(result) or result)
    yield nomad
    nomad.over.set()


async def _cancelled(a_task, which: str, details, *, then=lambda: None) -> None:
    activity, inp = REMOTE[which]
    env = ActivityEnvironment()
    job = asyncio.create_task(env.run(activity, inp))
    up = asyncio.ensure_future(asyncio.to_thread(a_task.up.wait, 60))
    await asyncio.wait({up, job}, return_when=asyncio.FIRST_COMPLETED)
    assert a_task.up.is_set(), f"the activity ended before it launched: {job.result()!r}"
    env.cancel(details)
    then()
    with pytest.raises(asyncio.CancelledError):
        await job


@pytest.mark.parametrize("which", REMOTE)
async def test_a_stop_ends_the_jobs_task_on_its_remote_box(a_task, which):
    await _cancelled(a_task, which, STOPPED)

    assert [(b.project, b.issue) for b in a_task.stopped] == [("demo", "1")]
    assert a_task.applied == [], "what a stopped task handed back reached the card"


@pytest.mark.parametrize("details", [
    ActivityCancellationDetails(worker_shutdown=True), TIMED_OUT], ids=["deploy", "timeout"])
async def test_a_task_whose_job_goes_on_is_left_running(a_task, details):
    """The engine's next attempt takes it up again, on a box whose launcher re-attaches."""
    await _cancelled(a_task, "run", details, then=a_task.over.set)

    assert a_task.stopped == []
    assert a_task.applied == [], "an attempt that is over applied what the next one will"


async def test_a_task_that_could_not_be_ended_is_said(a_task, caplog):
    def refuses(_box):
        a_task.over.set()
        raise RuntimeError("the cluster did not answer")

    a_task.stop = refuses
    await _cancelled(a_task, "staging", STOPPED)

    assert "BEEVERFORGE_REMOTE_STOP_FAILED" in caplog.text
    assert "the cluster did not answer" in caplog.text


def test_a_job_already_stopped_launches_nothing(a_task):
    with pytest.raises(JobStopped, match="launch"):
        _in_a_stopped_activity(lambda: acts._run_promotion("demo", "1", "release", {}, "run-1",
                                                           sandbox="nomad"))
    assert a_task.launched == []


LOCAL_KINDS = tuple(sorted(kind for kind, row in BOXES.items() if not row[0].remote))


def _the_worker_promotes(monkeypatch, *, promote=lambda ref: "handed back"):
    """A promotion on a LOCAL box runs on the worker (#1438): what it builds and runs is recorded
    here, so a stop is held against the steps it takes and not against a forge."""
    from beeverforge import factory

    built, ran = [], []
    runner = SimpleNamespace(promote=lambda ref: ran.append(ref) or promote(ref), sleep=None)
    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: SimpleNamespace(name=name)))
    monkeypatch.setattr(acts, "_runner_view", lambda a_project, ref: (a_project, "demo"))
    monkeypatch.setattr(acts, "_ref_repo", lambda a_project, ref: ("demo", "1"))
    monkeypatch.setattr(factory, "build_promotion_runner",
                        lambda *a, **k: built.append((a, k)) or runner)
    return SimpleNamespace(built=built, ran=ran, runner=runner)


def _a_stop_the_engine_confirms_when(asked):
    stop = Stop()
    stop.ask = lambda: "its workflow was terminated" if asked() else None
    return stop


@pytest.mark.parametrize("phase", ["staging", "release"])
@pytest.mark.parametrize("kind", LOCAL_KINDS)
def test_a_job_already_stopped_promotes_nothing_on_a_local_kind(kind, phase, monkeypatch):
    promotion = _the_worker_promotes(monkeypatch)

    with pytest.raises(JobStopped, match="promote on this machine"):
        _in_a_stopped_activity(
            lambda: acts._run_promotion("demo", "1", phase, {}, "run-1", sandbox=kind))

    assert promotion.built == [] and promotion.ran == []


@pytest.mark.parametrize("kind", LOCAL_KINDS)
def test_a_promotion_on_a_local_kind_waits_through_the_sleep_that_hears_a_stop(kind, monkeypatch):
    promotion = _the_worker_promotes(monkeypatch)

    got = acts._run_promotion("demo", "1", "staging", {}, "run-1", sandbox=kind)

    assert got == "handed back" and promotion.ran == ["#1"]
    assert promotion.runner.sleep is acts._sleeps_hearing_the_stop


def test_a_stop_that_arrives_during_the_promotion_voids_what_it_handed_back(monkeypatch):
    """Nothing here is ended from outside, so the result is not applied once the job is over."""
    promotion = _the_worker_promotes(monkeypatch)
    stop = _a_stop_the_engine_confirms_when(lambda: bool(promotion.ran))

    def run():
        acts._THE_STOP.set(stop)
        return acts._run_promotion("demo", "1", "staging", {}, "run-1", sandbox="worktree")

    with pytest.raises(JobStopped, match="apply what the promotion handed back"):
        contextvars.copy_context().run(run)
    assert promotion.ran == ["#1"], "the promotion did not run before the stop was heard"


def _a_clock_that_only_sleeping_moves(monkeypatch) -> list[float]:
    """`acts.time` alone is replaced (the sandbox's own clock is not), so a wait of minutes is a
    list of the slices it was cut into."""
    now, slept = [1000.0], []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(acts, "time", SimpleNamespace(monotonic=lambda: now[0], sleep=sleep))
    return slept


def test_a_wait_for_a_pending_deploy_is_cut_into_slices_a_stop_is_heard_between(monkeypatch):
    slept = _a_clock_that_only_sleeping_moves(monkeypatch)
    listen = acts._STOP_LISTENED_FOR_EVERY

    acts._sleeps_hearing_the_stop(listen * 2 + 5)
    acts._sleeps_hearing_the_stop(0)

    assert slept == [listen, listen, 5]


def test_a_stop_ends_a_wait_for_a_pending_deploy_at_the_next_slice(monkeypatch):
    slept = _a_clock_that_only_sleeping_moves(monkeypatch)
    stop = _a_stop_the_engine_confirms_when(lambda: len(slept) >= 2)

    def run():
        acts._THE_STOP.set(stop)
        acts._sleeps_hearing_the_stop(20 * 60)

    with pytest.raises(JobStopped, match="wait for the stage"):
        contextvars.copy_context().run(run)

    assert slept == [acts._STOP_LISTENED_FOR_EVERY] * 2, "the wait outlived the stop"


class _RunsByID:
    """An engine client answering `describe` by `(workflow_id, run_id)`: a named run answers its
    own status, and `run_id=None` answers the workflow's newest run."""

    def __init__(self, runs: dict[tuple[str, str], object], newest: object) -> None:
        self.runs, self.newest, self.asked = runs, newest, []

    def get_workflow_handle(self, workflow_id, run_id=None):
        self.asked.append((workflow_id, run_id))
        status = self.runs.get((workflow_id, run_id), self.newest)

        class _Handle:
            async def describe(self):
                return SimpleNamespace(status=status)

        return _Handle()


_ENGINE_WF = "beeverforge-demo-1"
_STOPPED_RUN, _NEW_RUN = "run-stopped", "run-new"
_STOPPED_ANSWER = "its workflow was terminated in the engine (a stop)"


async def test_the_engine_is_asked_about_the_stopped_attempts_own_run_not_a_later_one():
    from temporalio.client import WorkflowExecutionStatus

    client = _RunsByID({(_ENGINE_WF, _STOPPED_RUN): WorkflowExecutionStatus.TERMINATED,
                        (_ENGINE_WF, _NEW_RUN): WorkflowExecutionStatus.RUNNING},
                       WorkflowExecutionStatus.RUNNING)
    env = ActivityEnvironment(client=client)
    env.info = replace(env.info, workflow_id=_ENGINE_WF, workflow_run_id=_STOPPED_RUN)

    async def asked():
        ask = acts._the_engine_asked(asyncio.get_running_loop())
        return await asyncio.to_thread(ask)

    answer = await env.run(asked)

    assert answer == _STOPPED_ANSWER
    assert client.asked == [(_ENGINE_WF, _STOPPED_RUN)], (
        "the engine was asked about a later run of the same workflow id")


class _EarlierAttempt:
    """An attempt at work on a real thread, which ends when told to and keeps what its stop says."""

    def __init__(self, inp, ask) -> None:
        self.stop = Stop()
        self.stop.ask = ask
        self.up = threading.Event()
        self.kept: bool | None = None
        self.thread = threading.Thread(target=acts._at_work(inp, self.stop, self._work),
                                       daemon=True)
        self.thread.start()
        assert self.up.wait(30)

    def _work(self) -> None:
        self.up.set()
        self.stop._event.wait(30)
        with self.stop.keeping() as keep:
            self.kept = keep

    def over(self) -> None:
        self.stop.request("the test is over")
        self.thread.join(30)


async def test_the_earlier_attempt_ends_when_its_own_run_was_terminated_and_a_later_run_runs():
    from temporalio.client import WorkflowExecutionStatus

    from beeverforge.runtime.temporal.io import RunJobInput

    client = _RunsByID({(_ENGINE_WF, _STOPPED_RUN): WorkflowExecutionStatus.TERMINATED,
                        (_ENGINE_WF, _NEW_RUN): WorkflowExecutionStatus.RUNNING},
                       WorkflowExecutionStatus.RUNNING)
    stopped_env = ActivityEnvironment(client=client)
    stopped_env.info = replace(stopped_env.info, workflow_id=_ENGINE_WF,
                               workflow_run_id=_STOPPED_RUN)

    async def stopped_ask():
        return acts._the_engine_asked(asyncio.get_running_loop())

    ask = await stopped_env.run(stopped_ask)
    inp = RunJobInput(project="p", issue="#1", sandbox="worktree")
    before = _EarlierAttempt(inp, ask)
    new_env = ActivityEnvironment()
    new_env.info = replace(new_env.info, workflow_id=_ENGINE_WF, workflow_run_id=_NEW_RUN)
    try:
        await new_env.run(acts._the_earlier_attempt_ends, inp, "the new attempt")
        assert before.kept is False, "a stopped attempt's work was kept"
        assert before.stop.why == _STOPPED_ANSWER
        assert client.asked == [(_ENGINE_WF, _STOPPED_RUN)], (
            "the earlier attempt asked about a later run of the same workflow id")
    finally:
        before.over()
    assert acts._AT_WORK == {}


WORKFLOW = (Path(__file__).resolve().parents[1] / "beeverforge" / "runtime" / "temporal"
            / "workflow.py")
#: The activities that do a job's work and carry its box: all seven hand `_heartbeat_while` a `Stop`
#: and a `box`, and `_end_the_remote_box` ends the job's task when one is cancelled.
_JOB_WORK = frozenset({
    "run_job", "repair_ci", "settle_conflict", "adjust_pr", "review_pr", "promote_staging",
    "release_prod",
})


def _calls(node, name: str) -> list[ast.Call]:
    return [call for call in ast.walk(node) if isinstance(call, ast.Call)
            and getattr(call.func, "id", getattr(call.func, "attr", "")) == name]


def test_a_new_pass_cannot_be_written_without_the_stop():
    """#1303's pass on a conflict was written beside #452 and merged after it, with no stop at any
    of its three doors. Read from the source: each activity whose input names a box hands its loop
    the stop and the box, and each runner built for one, here or inside a remote box, hears it."""
    runtime = Path(acts.__file__).resolve().parents[1]
    tree = parsed(Path(acts.__file__))
    functions = {f.name: f for f in tree.body
                 if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    carry_a_box = {
        name for name, fn in vars(acts).items()
        if hasattr(fn, "__temporal_activity_definition") and name in functions
        and any("sandbox" in getattr(p.annotation, "model_fields", {})
                for p in inspect.signature(fn, eval_str=True).parameters.values())
        and _calls(functions[name], "_heartbeat_while")}
    assert _JOB_WORK == carry_a_box, "an activity that carries a box is not named here"
    for name in sorted(_JOB_WORK):
        for loop in _calls(functions[name], "_heartbeat_while"):
            assert {"stop", "box"} <= {k.arg for k in loop.keywords}, name
    deaf = [name for name, fn in functions.items() if _calls(fn, "build_runner")
            and not _calls(fn, "_hearing_the_stop") and not _calls(fn, "hears")]
    assert deaf == [], "a runner of the worker's that hears no stop"
    built = _calls(parsed(runtime / "boxed_job.py"), "build_runner")
    assert len(built) >= 4
    assert [c.lineno for c in built if "stop" not in {k.arg for k in c.keywords}] == [], (
        "a runner inside a remote box that hears no stop")


def test_the_workflow_cancels_no_jobs_work_activity_while_the_job_goes_on():
    """The workflow's own cancel is the read-only pull-request watch, never a job's activity (#452).

    `_end_the_remote_box` ends the job's task on a remote box when an activity is cancelled with
    `cancel_requested`; if the workflow cancelled one of the seven job-work activities while the job
    went on, that stop would end the task the job still owns. Every `.cancel()` in `workflow.py` is
    read from the source: `_watch_the_ending` cancels only `_see_it_end` (which runs only
    `the_pr_ending`, read-only and no box), and `_or_it_ended` cancels only its `wait_condition`
    task `over`, leaving the activity task `work` un-cancelled."""
    tree = parsed(WORKFLOW)

    def cancels(node) -> list[str]:
        return [ast.unparse(call.func.value) for call in ast.walk(node)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "cancel"]

    workflow = next(cls for cls in ast.walk(tree)
                    if isinstance(cls, ast.ClassDef) and cls.name == "JobWorkflow")
    methods = {node.name: node for node in workflow.body
               if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}
    assert {name: cancels(node) for name, node in methods.items() if cancels(node)} == {
        "_or_it_ended": ["over"],
        "_watch_the_ending": ["self._ending_task"],
    }, "a new cancel in JobWorkflow could send cancel_requested to an activity that carries a box"
    assert len([call for call in ast.walk(tree)
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                and call.func.attr == "cancel"]) == 2, "a cancel outside JobWorkflow was added"

    reads = {ast.unparse(node.targets[0]): ast.unparse(node.value)
             for node in ast.walk(methods["_or_it_ended"])
             if isinstance(node, ast.Assign) and len(node.targets) == 1
             and isinstance(node.targets[0], ast.Name)
             and node.targets[0].id in ("work", "over")}
    assert reads == {
        "work": "asyncio.ensure_future(read)",
        "over": "asyncio.ensure_future(workflow.wait_condition(lambda: bool(self._pr_end)))",
    }, "the wait's read is no longer the task left un-cancelled beside the wait condition"

    task = next(ast.unparse(node.value) for node in ast.walk(methods["_watch_the_ending"])
                if isinstance(node, ast.Assign) and len(node.targets) == 1
                and ast.unparse(node.targets[0]) == "self._ending_task"
                and "create_task" in ast.unparse(node.value))
    assert task.startswith("asyncio.create_task(self._see_it_end("), task

    watched = [ast.unparse(call.args[0]) for call in ast.walk(methods["_see_it_end"])
               if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
               and call.func.attr == "execute_activity"]
    assert watched == ["the_pr_ending"] and not set(watched) & _JOB_WORK, watched
