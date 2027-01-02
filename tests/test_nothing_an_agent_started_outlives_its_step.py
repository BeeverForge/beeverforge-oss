"""What an agent's pass started is gone before the job's next step (#455).

The box ended only the shell it had started. A harness that returned could leave a process writing
to the job's checkout, and one the box's wall stopped went on running whole, while the job
committed, validated and pushed the same tree. Now a pass ends with everything it started, through
its process group and the mark its processes carry, and a job whose agent cannot be ended parks.

The processes here are real. A child that has to be where its case needs it says so in a file
before its parent returns, so nothing waits on a clock. What reads `/proc` runs on Linux only.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
import test_walking_skeleton as skeleton

from beeverforge import cli, factory
from beeverforge.adapters.agent.claude_code import ClaudeCodeAdapter
from beeverforge.adapters.agent.codex import CodexAdapter
from beeverforge.adapters.agent.kimi import KimiAdapter
from beeverforge.adapters.agent.opencode import OpenCodeAdapter
from beeverforge.adapters.reviewer.base import ReviewInput
from beeverforge.adapters.reviewer.claude_code import ClaudeCodeReviewer
from beeverforge.adapters.sandbox import WorktreeSandbox, container, stopping
from beeverforge.adapters.sandbox.base import AgentStillRunning, Workspace, run_the_pass
from beeverforge.adapters.sandbox.stopping import COMMAND_VAR, Stop
from beeverforge.adapters.sandbox.timeouts import TIMEOUT_EXIT
from beeverforge.contracts import AcceptanceCriterion, JobState, Manifest, Ticket
from beeverforge.observability import NullEventSink
from beeverforge.orchestrator import JobRunner
from beeverforge.registry import Project
from beeverforge.runtime import boxed_job
from beeverforge.techlead.classify import ENVIRONMENT
from tests.one_live_preview import _docker_and_compose, require_images

_LINUX = sys.platform.startswith("linux") and Path("/proc/self/environ").exists()
repo = skeleton.repo

#: How a process leaves its parent behind: in the same group, in a group of its own, in a session
#: of its own. Only the mark in its environment reaches the last two, which needs `/proc`; the
#: first has no mark, so only its group does.
_NEEDS_PROC = pytest.mark.skipif(not _LINUX, reason="a mark is read from /proc")
LEAVES = [pytest.param(f"env -u {COMMAND_VAR} ", id="in_its_group"),
          pytest.param("set -m; ", id="in_a_group_of_its_own", marks=_NEEDS_PROC),
          pytest.param("setsid ", id="in_a_session_of_its_own", marks=_NEEDS_PROC)]


def _leaving(pid_file: Path, how: str = "", then: str = "") -> str:
    """A shell command that starts a process for ten minutes, returns once that process has
    written its pid, and does `then`."""
    child = f"sh -c 'echo $$ > {pid_file}.new; mv {pid_file}.new {pid_file}; exec sleep 600'"
    return (f"{how}{child} >/dev/null 2>&1 & "
            f"while [ ! -s {pid_file} ]; do sleep 0.05; done; {then or 'true'}")


def _runs(pid: int) -> bool:
    """`pid` is a running process, a zombie not being one."""
    said = subprocess.run(["ps", "-o", "state=", "-p", str(pid)], capture_output=True, text=True)
    return said.returncode == 0 and said.stdout.strip()[:1] not in ("", "Z", "X")


@pytest.fixture
def left(tmp_path):
    """Where a child left behind writes its pid; whatever is still there is ended after the test."""
    pid_file = tmp_path / "left.pid"
    yield pid_file
    if pid_file.exists():
        try:
            os.kill(int(pid_file.read_text()), signal.SIGKILL)
        except ProcessLookupError:
            pass


class _Box(WorktreeSandbox):
    """The worktree box, whose harness is the script a test wrote."""

    script = "true"

    def harness_path(self, name: str) -> str:
        return self.script


def _box(tmp_path: Path, *, stop: bool = True) -> tuple[_Box, Workspace]:
    box = _Box(root=tmp_path / "wt")
    box.stop = Stop() if stop else None
    path = tmp_path / "wt" / "beeverforge-1"
    path.mkdir(parents=True)
    return box, Workspace(path=path, branch="beeverforge/1", base_branch="main")


def _script(tmp_path: Path, body: str) -> str:
    path = tmp_path / f"harness-{uuid.uuid4().hex[:6]}"
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)
    return str(path)


# ── one pass, in the worktree box ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("how", LEAVES)
def test_a_pass_that_returned_leaves_nothing_running(tmp_path, left, how):
    box, ws = _box(tmp_path)
    code, _ = run_the_pass(box, workspace=ws, command=_leaving(left, how, "exit 3"), timeout=60)

    assert code == 3, "ending what the pass left changed what it answered"
    assert not _runs(int(left.read_text())), "a process the pass started outlived it"
    assert not box.stop.requested
    # A group is let go of once it is empty. A child that is dead stays in its group until process 1
    # reaps it, which in a busy box is later than this line: what is still held runs nothing.
    assert not any(stopping._group_running(group) for group in box.stop._groups)


def test_a_group_that_was_ended_is_let_go_of():
    """Its id may be somebody else's from then on."""
    stop = Stop()
    proc = subprocess.Popen(["sleep", "600"], start_new_session=True)
    stop.adopt(proc)

    assert stop.end(proc, f"{COMMAND_VAR}={uuid.uuid4().hex}") and stop._groups == set()


@pytest.mark.parametrize("how", LEAVES)
def test_a_command_the_wall_stopped_is_stopped_whole(tmp_path, left, how):
    """ANY command's wall, a gate's included: the shell was killed and what it ran went on."""
    box, ws = _box(tmp_path)
    code, _ = box.run(workspace=ws, command=_leaving(left, how, "sleep 600"), timeout=3)

    assert code == TIMEOUT_EXIT and left.exists(), "the case did not start before its wall"
    assert not _runs(int(left.read_text())), "what the walled command started went on running"


def test_what_setup_started_is_still_there_after_a_pass(tmp_path, left):
    """The gates run against it: a pass ends what IT started and nothing else of the job's."""
    box, ws = _box(tmp_path)
    box.run(workspace=ws, command=_leaving(left), timeout=60)
    run_the_pass(box, workspace=ws, command="true", timeout=60)

    assert _runs(int(left.read_text())), "a pass ended the service setup had started"
    box.stop.request("the job is over")
    assert not _runs(int(left.read_text()))


def test_a_box_with_no_stop_ends_nothing_and_answers_as_it_did(tmp_path, left):
    """A judging role's box runs in the worker's own group, which nothing may kill."""
    box, ws = _box(tmp_path, stop=False)
    assert run_the_pass(box, workspace=ws, command=_leaving(left, then="echo hi"),
                        timeout=60) == (0, "hi\n")
    assert _runs(int(left.read_text()))


def test_an_interrupted_wait_ends_the_command(tmp_path, left):
    """Ctrl-C in the terminal of an attended run: the pass is in a group of its own, which the
    terminal's signal does not reach."""
    box, ws = _box(tmp_path)
    with pytest.raises(KeyboardInterrupt):
        box.run(workspace=ws, command=_leaving(left, then="echo there; sleep 600"), timeout=60,
                on_output=lambda _line: os.kill(os.getpid(), signal.SIGINT))
    assert not _runs(int(left.read_text()))


def test_a_process_that_cannot_be_ended_is_an_error_and_not_an_answer(tmp_path, monkeypatch):
    box, ws = _box(tmp_path)
    monkeypatch.setattr(stopping, "_kill_marked", lambda needle: False)
    with pytest.raises(AgentStillRunning, match="could not confirm"):
        run_the_pass(box, workspace=ws, command="true", timeout=60)


def _review(box, ws):
    ticket = Ticket(id="#1", title="t", objective="o", repo="o/app", acceptance_criteria=[])
    ClaudeCodeReviewer().review(sandbox=box, workspace=ws,
                                review_input=ReviewInput(ticket=ticket, diff="", validations=[]))


def _asked(adapter):
    return lambda box, ws: adapter().ask(sandbox=box, workspace=ws, prompt="one word",
                                         phase="prove")


@pytest.mark.parametrize("one_pass", [
    pytest.param(_asked(ClaudeCodeAdapter), id="claude_code"),
    pytest.param(_asked(CodexAdapter), id="codex"),
    pytest.param(_asked(KimiAdapter), id="kimi"),
    pytest.param(_asked(OpenCodeAdapter), id="opencode"),
    pytest.param(_review, id="the_reviewer"),
])
def test_every_harness_ends_its_pass_whole(tmp_path, left, one_pass):
    box, ws = _box(tmp_path)
    box.script = _script(tmp_path, _leaving(left))
    one_pass(box, ws)
    assert not _runs(int(left.read_text())), "the harness's pass left a process running"


# ── the job ──────────────────────────────────────────────────────────────────────────────────────

def _job(repo: Path, tmp_path: Path, script: str, *, gate: str = "true", reviewer=None):
    box = _Box(root=tmp_path / "trees")
    box.script = script
    runner = JobRunner(
        tracker=skeleton.FakeTracker(Ticket(
            id="#1", title="add feature", objective="add a feature", repo="o/app",
            acceptance_criteria=[AcceptanceCriterion(text="feature.py exists")])),
        forge=skeleton.FakeForge(), agent=CodexAdapter(), sandbox=box,
        manifest=Manifest(validate={"test": gate}, recovery_max_attempts=0),
        repo_path=repo, reviewer=reviewer, events=NullEventSink())
    runner.hears(Stop())
    return runner


def _on_origin(tmp_path: Path) -> str:
    return subprocess.run(["git", "log", "--all", "--name-only", "--format="], check=True,
                          cwd=tmp_path / "origin.git", capture_output=True, text=True).stdout


def test_no_gate_runs_beside_an_earlier_steps_agent(repo, tmp_path, left):
    """The gate itself asks: it is red when the builder's process is still there."""
    script = _script(tmp_path, "echo 'VALUE = 42' > feature.py; " + _leaving(left))
    gate = f"! ps -o state= -p $(cat {left}) | grep -qv Z"
    result = _job(repo, tmp_path, script, gate=gate).run("#1")

    assert result.state is JobState.PR_OPEN, result.note


@pytest.fixture
def unendable(monkeypatch):
    """A process SIGKILL does not end, as one in an uninterruptible read is not."""
    return lambda: monkeypatch.setattr(stopping.Started, "end", lambda self: False)


def test_a_job_whose_agent_cannot_be_ended_parks_and_says_so(repo, tmp_path, unendable):
    unendable()
    ran = tmp_path / "the-gate-ran"
    runner = _job(repo, tmp_path, _script(tmp_path, "echo 'VALUE = 42' > feature.py"),
                  gate=f"touch {ran}")
    result = runner.run("#1")

    assert result.state is JobState.ON_HOLD and not ran.exists(), result.note
    assert "could not confirm" in result.note and "`beeverforge/1`" in result.note, result.note
    assert result.hold_cause == ENVIRONMENT
    assert runner.forge.opened is None
    assert "feature.py" in _on_origin(tmp_path) and result.resume_handle, "the work was lost"


@pytest.mark.parametrize("confirmed", [True, False])
def test_the_work_a_park_keeps_is_committed_once_the_job_runs_nothing(
        repo, tmp_path, left, unendable, monkeypatch, confirmed):
    """The agent the box could not end is still there when the job parks: everything the job runs
    is ended before the commit, and the lock of a git that was cut off cleared. A park that cannot
    confirm it says what its commit can hold."""
    unendable()
    locked = ": > $(git rev-parse --git-path index.lock); " if confirmed else ""
    runner = _job(repo, tmp_path, _script(
        tmp_path, f"echo 'VALUE = 42' > feature.py; {locked}" + _leaving(left)))
    if not confirmed:
        monkeypatch.setattr(stopping, "_kill_marked", lambda needle: False)
    at_the_commit: list[bool] = []
    real = runner._preserve_for_hold
    monkeypatch.setattr(runner, "_preserve_for_hold", lambda *a: (
        at_the_commit.append(_runs(int(left.read_text()))), real(*a))[1])
    result = runner.run("#1")

    assert at_the_commit == [False], "the work was committed beside the agent"
    assert result.state is JobState.ON_HOLD and "feature.py" in _on_origin(tmp_path), result.note
    assert ("was then ended" in result.note) is confirmed, result.note
    assert ("can be half written" in result.note) is not confirmed, result.note


@pytest.mark.parametrize("a_pass", [
    pytest.param(lambda r: r.repair_ci("#1", "CI failed: test_x", pr_url="https://forge/pr/1"),
                 id="repair_ci"),
    pytest.param(lambda r: r.review_pr("#1", pr_url="https://forge/pr/1"), id="review_pr"),
])
def test_a_pass_over_an_open_pull_request_parks_the_same_way(repo, tmp_path, unendable, a_pass):
    opened = _job(repo, tmp_path, _script(tmp_path, "echo 'VALUE = 42' > feature.py")).run("#1")
    assert opened.state is JobState.PR_OPEN, opened.note
    unendable()
    runner = _job(repo, tmp_path, _script(tmp_path, "echo broken > late.py"),
                  reviewer=ClaudeCodeReviewer())
    result = a_pass(runner)

    assert result.state is JobState.ON_HOLD and "could not confirm" in result.note, result
    assert result.pr_url == "https://forge/pr/1" and result.merge_refused
    assert result.code_changed is False
    assert "late.py" not in _on_origin(tmp_path), "a pass that was not over was pushed"


# ── who gets a stop, and the attended driver ─────────────────────────────────────────────────────

def test_a_composed_runner_and_its_box_are_told_of_the_stop(tmp_path):
    from test_a_forge_token_a_store_rotates_is_read_again import _project

    stop = Stop()
    runner = factory.build_runner(_project(tmp_path), "#1", sandbox="worktree", image="",
                                  review=False, stop=stop)
    assert runner.stop is stop and runner.sandbox.stop is stop


CFG = boxed_job.BoxConfig(project="acme", issue="1", repo="acme/widgets")


@pytest.mark.parametrize("drive", [
    pytest.param(lambda d: cli._drive_one(Project(name="acme", repo_path="/nowhere"), "1",
                                          sandbox="worktree", image=""), id="attended"),
    pytest.param(lambda d: boxed_job.run_boxed(CFG, workdir=d, token=None), id="boxed_run"),
    pytest.param(lambda d: boxed_job.run_ci_repair(CFG, workdir=d, token=None, human=True),
                 id="boxed_repair"),
    pytest.param(lambda d: boxed_job.run_review_pass(CFG, workdir=d, token=None),
                 id="boxed_review"),
])
def test_each_driver_that_is_not_the_worker_hands_a_stop(monkeypatch, tmp_path, drive):
    """The worker's activities hand the one their heartbeat requests; these have nobody to ask
    for a stop, and their box still has to end what a pass leaves."""
    class _Composed(Exception):
        pass

    def composed(*_a, stop=None, **_kw):
        raise _Composed(type(stop))

    monkeypatch.setattr(cli, "build_runner", composed)
    monkeypatch.setattr(factory, "build_runner", composed)
    monkeypatch.setattr(boxed_job, "_clone", lambda cfg, repo_dir, token: repo_dir.mkdir())
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_ADJUST_TEXT", "move the button")
    with pytest.raises(_Composed) as told:
        drive(tmp_path)
    assert told.value.args == (Stop,)


@pytest.mark.parametrize("sent", [signal.SIGTERM, signal.SIGHUP])
def test_a_killed_attended_run_leaves_through_its_endings(monkeypatch, sent):
    """Its agent is in a group of its own, which neither signal reaches: they are raised where the
    run waits, so the box ends the pass."""
    class _Runner:
        tracker = None

        def run(self, issue, **kw):
            os.kill(os.getpid(), sent)
            raise AssertionError("the signal did not reach the run")

    before = signal.getsignal(sent)
    monkeypatch.setattr(cli, "build_runner", lambda *a, **kw: _Runner())
    monkeypatch.setattr("beeverforge.lifecycle.started.record_start", lambda *a, **kw: None)
    monkeypatch.setattr("beeverforge.runtime.endings.instruction_for", lambda *a, **kw: None)
    signal.signal(sent, lambda *_: None)   # without the fix the test fails instead of dying
    try:
        with pytest.raises(KeyboardInterrupt):
            cli._drive_one(Project(name="acme", repo_path="/nowhere"), "1", sandbox="worktree",
                           image="")
    finally:
        signal.signal(sent, before)


def test_an_interrupted_attended_run_ends_what_its_setup_left(monkeypatch, tmp_path, left):
    """Between two passes nothing waits on a command: what `setup:` left running is in a group of
    its own, which a closed terminal does not reach."""
    class _Runner:
        tracker = None

        def __init__(self, stop):
            self.box, self.ws = _box(tmp_path, stop=False)
            self.box.stop = stop

        def run(self, issue, **kw):
            self.box.run(workspace=self.ws, command=_leaving(left), timeout=60)
            os.kill(os.getpid(), signal.SIGTERM)
            raise AssertionError("the signal did not reach the run")

    monkeypatch.setattr(cli, "build_runner", lambda *a, stop, **kw: _Runner(stop))
    monkeypatch.setattr("beeverforge.lifecycle.started.record_start", lambda *a, **kw: None)
    monkeypatch.setattr("beeverforge.runtime.endings.instruction_for", lambda *a, **kw: None)
    with pytest.raises(KeyboardInterrupt):
        cli._drive_one(Project(name="acme", repo_path="/nowhere"), "1", sandbox="worktree",
                       image="")
    assert not _runs(int(left.read_text())), "a service outlived the interrupted run"


# ── the container box ────────────────────────────────────────────────────────────────────────────

def _sweep(mark: str) -> subprocess.CompletedProcess:
    return subprocess.run(["sh", "-c", container._END_THE_COMMAND, "sh", f"{COMMAND_VAR}={mark}"],
                          capture_output=True, text=True, timeout=60)


@_NEEDS_PROC
def test_the_sweep_inside_the_box_ends_the_marked_and_only_them(tmp_path, left):
    other = tmp_path / "other.pid"
    for mark, pid_file in (("mine", left), ("mine-too", other)):
        subprocess.run(_leaving(pid_file, "setsid "), shell=True, check=True,
                       env={**os.environ, COMMAND_VAR: mark})
    try:
        done = _sweep("mine")
        assert done.returncode == 0, done.stdout
        assert not _runs(int(left.read_text())), "a marked process outlived the sweep"
        assert _runs(int(other.read_text())), "a process of another command was ended"
    finally:
        os.kill(int(other.read_text()), signal.SIGKILL)


@pytest.mark.parametrize("swept,running,left_over", [
    ((0, ""), None, ""),
    ((1, "still there after 50 kills: 7"), "true", "still there after 50 kills: 7"),
    ((1, "container is not running"), "false", ""),
    ((-1, "timed out"), None, "timed out"),
    ((3, "its image has no tr"), "true", "nothing could be looked for in the container (its image"),
], ids=["ended", "still_there", "the_box_is_gone", "the_daemon_does_not_answer", "cannot_look"])
def test_the_container_box_says_what_it_could_not_end(monkeypatch, swept, running, left_over):
    box = container.ContainerSandbox(image="irrelevant", project="p")
    box._container, box.stop = "no-such-container", Stop()
    asked: list[tuple[str, ...]] = []

    def docker(*args):
        asked.append(args)
        if args[0] == "exec":
            return swept
        return (0, f"{running}\n") if running else (-1, "timed out")

    real, argv = subprocess.Popen, []

    def instead_of_docker(cmd, **kw):
        argv.extend(cmd)
        return real("true", shell=True, **kw)

    monkeypatch.setattr(box, "_docker", docker)
    monkeypatch.setattr(container.subprocess, "Popen", instead_of_docker)
    box.run(workspace=Workspace(path=Path("/workspace"), branch="b", base_branch="main"),
            command="true", timeout=60)
    said = box.end_what_it_left()

    mark = f"{COMMAND_VAR}={box._started.mark}"
    assert argv[argv.index(mark) - 1] == "-e", "the command does not carry its mark in the box"
    assert asked[0][-1] == mark, "the sweep looks for another command's mark"
    assert (left_over in said) if left_over else said == "", said


@pytest.mark.slow
@pytest.mark.skipif(not _docker_and_compose(), reason="needs a Docker daemon")
@pytest.mark.xdist_group("docker")
@pytest.mark.parametrize("walled", [False, True], ids=["returned", "walled"])
def test_a_real_container_holds_nothing_of_a_pass_that_is_over(walled):
    """Asked of a real daemon, from inside the box, where killing the `docker exec` client ends
    nothing. What setup started in the same box stays. The container is started here, as `_start`
    does: `alpine:3` has no git, which `prepare` needs and a command does not."""
    require_images("alpine:3")
    name = f"beeverforge-left-{uuid.uuid4().hex[:8]}"
    box = container.ContainerSandbox(image="alpine:3", project="left")
    box._container, box.stop = name, Stop()
    ws = Workspace(path=Path("/workspace"), branch="beeverforge/1", base_branch="main")
    subprocess.run(["docker", "run", "-d", "--init", "--name", name, "-w", "/workspace",
                    "--entrypoint", "sleep", "alpine:3", "600"], check=True, capture_output=True)
    try:
        box.run(workspace=ws, command=_leaving(Path("/tmp/service.pid")), timeout=60)
        if walled:  # any command's wall, a gate's included
            code, out = box.run(workspace=ws, timeout=5, command=_leaving(
                Path("/tmp/agent.pid"), "setsid ", "sleep 600"))
        else:
            code, out = run_the_pass(box, workspace=ws, timeout=60, command=_leaving(
                Path("/tmp/agent.pid"), "setsid "))
        assert code == (TIMEOUT_EXIT if walled else 0), out
        alive = "[ -s /tmp/{0}.pid ] && kill -0 $(cat /tmp/{0}.pid)"
        assert box.run(workspace=ws, command=alive.format("service"), timeout=60)[0] == 0
        assert box.run(workspace=ws, command="test -s /tmp/agent.pid", timeout=60)[0] == 0
        assert box.run(workspace=ws, command=alive.format("agent"), timeout=60)[0] != 0, (
            "the agent's process is still running inside the container")
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
