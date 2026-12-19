"""A stop ends the job's processes inside its container before the job keeps its work (#506).

The kill on the host reaches the `docker exec` client and the daemon keeps the process, so an
attempt that ran past its time limit committed its work while its agent still wrote to it, and left
a lock no one could prove free. The container is the job's alone: everything in it is ended.

The rows on a real daemon start their own container, as `ContainerSandbox._start` does, and remove
it. `alpine:3` has no git, which `prepare` needs and nothing here does.
"""

from __future__ import annotations

import subprocess
import threading
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.sandbox import container
from beeverforge.adapters.sandbox.base import Workspace
from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.contracts import Manifest
from beeverforge.observability import NullEventSink
from beeverforge.orchestrator import JobRunner
from tests.one_live_preview import _docker_and_compose, require_images

WS = Workspace(path=Path("/workspace"), branch="beeverforge/1", base_branch="main")


# ── the keeping window waits for it ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ended", [True, False])
def test_the_window_opens_once_the_inside_is_ended_and_says_whether_it_was(ended):
    stop = Stop()
    asked: list[bool] = []
    stop.inside = lambda: asked.append(stop.keeping_now) or ended
    stop.request("ran past its limit", keep=True)
    assert asked == [], "asked while requesting, on the loop the worker's heartbeats beat on"

    with stop.keeping() as keep:
        assert keep and asked == [False], "the window opened before what runs inside was ended"
        assert stop.kill_clean is ended


def test_a_persons_stop_asks_nothing_inside_and_one_that_arrives_meanwhile_keeps_nothing():
    ended, late = Stop(), Stop()
    ended.inside = lambda: pytest.fail("the container is about to be removed: nothing to wait for")
    ended.request("a person stopped it")
    with ended.keeping() as keep:
        assert not keep

    late.inside = lambda: late.request("a person stopped it") or True
    late.request("ran past its limit", keep=True)
    with late.keeping() as keep:
        assert not keep and not late.keeping_now


# ── the container box ────────────────────────────────────────────────────────────────────────────

def test_a_box_that_ran_a_command_ends_everything_inside_and_answers_for_it(monkeypatch):
    box = container.ContainerSandbox(image="irrelevant", project="p")
    box._container, box.stop = "no-such-container", Stop()
    answers = {"exec": (1, "still there after 50 kills: 7"), "inspect": (0, "true\n")}
    asked: list[tuple[str, ...]] = []
    real = subprocess.Popen
    monkeypatch.setattr(box, "_docker", lambda *a: asked.append(a) or answers[a[0]])
    monkeypatch.setattr(container.subprocess, "Popen",
                        lambda _argv, **kw: real("true", shell=True, **kw))
    box.run(workspace=WS, command="true", timeout=60)
    box.stop.request("ran past its limit", keep=True)

    with box.stop.keeping() as keep:
        assert keep and not box.stop.kill_clean, "a process left inside was not said"
    assert container._END_THE_JOB in asked[0]


@pytest.fixture
def a_box():
    """A box over a container of this test's own, whose process 1 runs what it is given."""
    require_images("alpine:3")
    names: list[str] = []

    def start(*first: str) -> container.ContainerSandbox:
        names.append(f"beeverforge-stop-{uuid.uuid4().hex[:8]}")
        subprocess.run(["docker", "run", "-d", "--init", "--name", names[-1], "-w", "/workspace",
                        "--entrypoint", first[0], "alpine:3", *first[1:]], check=True,
                       capture_output=True)
        box = container.ContainerSandbox(image="alpine:3", project="stop")
        box._container, box.stop = names[-1], Stop()
        return box

    yield start
    for name in names:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)


def _sleeping(box) -> str:
    """The `sleep 600`s running in the container, as `ps` there lists them."""
    out = subprocess.run(["docker", "exec", box._container, "ps", "-o", "pid,stat,args"],
                         check=True, capture_output=True, text=True).stdout
    return "\n".join(ln for ln in out.splitlines() if "sleep 600" in ln and " Z" not in ln)


def _an_agent_at_work(box) -> threading.Thread:
    """A pass in flight, with a service `setup:` left, a child in a session of its own and one that
    dropped the job's mark; returned once all of them run."""
    ready = threading.Event()
    box.run(workspace=WS, command="sleep 600 >/dev/null 2>&1 &", timeout=60)
    command = ("setsid sleep 600 >/dev/null 2>&1 & env -i sleep 600 >/dev/null 2>&1 & "
               "while [ $(ps | grep -c '[s]leep 600') -lt 3 ]; do sleep 0.05; done; "
               "echo ready; sleep 600")
    going = threading.Thread(target=box.run, daemon=True, kwargs=dict(
        workspace=WS, command=command, timeout=300, on_output=lambda _line: ready.set()))
    going.start()
    assert ready.wait(60), "the pass never started"
    return going


@pytest.mark.slow
@pytest.mark.skipif(not _docker_and_compose(), reason="needs a Docker daemon")
@pytest.mark.xdist_group("docker")
def test_a_timed_out_pass_is_over_inside_its_container_before_its_work_is_kept(a_box, monkeypatch):
    """Through the runner's own keep: what runs in the container is read at the moment it would
    commit."""
    require_images("alpine:3")
    box = a_box("sleep", "infinity")
    runner = JobRunner(tracker=SimpleNamespace(), forge=SimpleNamespace(), agent=None, sandbox=box,
                       manifest=Manifest(validate={"test": "true"}), repo_path=Path("/nowhere"),
                       events=NullEventSink())
    runner.hears(box.stop)
    at_the_commit: list[str] = []
    monkeypatch.setattr(runner, "_preserve_for_hold",
                        lambda *a: at_the_commit.append(_sleeping(box)))
    runner._preserve_outcome = ""
    going = _an_agent_at_work(box)
    assert len(_sleeping(box).splitlines()) >= 4, _sleeping(box)

    box.stop.request("ran past its limit", keep=True)
    going.join(60)
    assert not going.is_alive(), "the pass went on after the stop"
    runner._keep_what_the_attempt_wrote(SimpleNamespace(id="#1"), WS)

    assert at_the_commit == [""], "the work was kept beside a process of the job"
    assert box.stop.kill_clean


@pytest.mark.slow
@pytest.mark.skipif(not _docker_and_compose(), reason="needs a Docker daemon")
@pytest.mark.xdist_group("docker")
def test_nothing_is_ended_where_process_1_is_not_the_boxs_own(a_box):
    """In another process namespace, the host's own for one, the rest would not be the job's."""
    require_images("alpine:3")
    box = a_box("tail", "-f", "/dev/null")
    box.run(workspace=WS, command="sleep 600 >/dev/null 2>&1 &", timeout=60)
    box.stop.request("ran past its limit", keep=True)
    with box.stop.keeping() as keep:
        assert keep and not box.stop.kill_clean
    assert _sleeping(box), "processes that may not be the job's were ended"
