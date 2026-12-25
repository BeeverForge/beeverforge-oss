"""A card's box is held by one process at a time (#1297): a second worker process on the same state
volume waits for it and then refuses, instead of removing the box the first one works in. The same
volume holds the toolbox, whose staging directories a boot removes only when nobody fills them.

The other process is a real one. No wait here is for a clock but the lock's own short looks.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from beeverforge.adapters.sandbox.stopping import Stop
from beeverforge.runtime import toolbox
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import RunJobInput
from tests.test_the_toolbox import baked  # noqa: F401 — the fixture

RUN = RunJobInput(project="p", issue="#1", sandbox="worktree")

_HOLDER = """
import sys
from beeverforge.locks import lock_for
lock_for(sys.argv[1]).acquire(timeout=0)
print("held", flush=True)
sys.stdin.readline()
"""


class _Process:
    """Another process, holding the lock at `path` until it is let go or killed."""

    def __init__(self, path) -> None:
        root = str(Path(__file__).parents[1])
        self.run = subprocess.Popen(
            [sys.executable, "-c", _HOLDER, str(path)], text=True, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, env={**os.environ, "PYTHONPATH": root})
        said = self.run.stdout.readline()
        if said != "held\n":
            self.run.communicate(timeout=60)
        assert said == "held\n"

    def let_go(self) -> None:
        self.run.communicate("\n", timeout=60)

    def kill(self) -> None:
        self.run.kill()
        self.run.wait(60)


@pytest.fixture
def holding():
    made: list[_Process] = []
    yield lambda path: made.append(_Process(path)) or made[-1]
    for one in made:
        if one.run.poll() is None:
            one.kill()


@pytest.fixture(autouse=True)
def _state(monkeypatch, tmp_path):
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))


def _the_lock_of(inp) -> str:
    return acts._CardBox(*acts._the_job_of(inp))._lock.path


async def _attempt(inp, *, on_look=None) -> list[str]:
    """One attempt, and what its work did. Its work is where a box is removed and built."""
    done: list[str] = []
    looks: list[str] = []

    def beat(*said) -> None:
        if "waiting for the earlier attempt" in said[0]:
            looks.append(said[0])
            if len(looks) == 3 and on_look:
                on_look()

    async def begin():
        await acts._heartbeat_while(lambda: done.append("worked"), "p#1", stop=Stop(), box=inp)

    env = ActivityEnvironment()
    env.on_heartbeat = beat
    await env.run(begin)
    return done


async def test_a_box_another_process_holds_is_waited_for_and_then_refused(holding, monkeypatch):
    monkeypatch.setattr(acts, "_LOOKS_FOR_THE_EARLIER", 4)
    monkeypatch.setattr(acts, "_A_LOOK", 0.01)
    other = holding(_the_lock_of(RUN))
    ran: list[int] = []

    async def begin():
        await acts._heartbeat_while(lambda: ran.append(1), "p#1", stop=Stop(), box=RUN)

    with pytest.raises(ApplicationError, match="in another worker process") as refused:
        await ActivityEnvironment().run(begin)

    assert ran == [], "the work, which removes a box of its name, started"
    assert refused.value.non_retryable and refused.value.type == "EarlierAttemptAtWork"
    other.let_go()
    assert await _attempt(RUN) == ["worked"], "a Resume after it let go was refused too"


@pytest.mark.parametrize("how", ["let_go", "kill"], ids=["it lets go", "it is killed"])
async def test_the_attempt_goes_on_once_the_other_process_is_done(holding, monkeypatch, how):
    monkeypatch.setattr(acts, "_LOOKS_FOR_THE_EARLIER", 6000)
    monkeypatch.setattr(acts, "_A_LOOK", 0.01)
    other = holding(_the_lock_of(RUN))
    ended: list[int] = []

    def end() -> None:
        getattr(other, how)()
        ended.append(1)

    assert await _attempt(RUN, on_look=end) == ["worked"]
    assert ended == [1], "the work did not wait for the other process"


async def test_the_box_is_held_while_the_work_runs_and_let_go_after(holding):
    lock = _the_lock_of(RUN)
    seen: list[int] = []

    def work() -> None:
        with pytest.raises(AssertionError):  # the other process is refused the lock
            _Process(lock)
        seen.append(1)

    async def begin():
        await acts._heartbeat_while(work, "p#1", stop=Stop(), box=RUN)

    await ActivityEnvironment().run(begin)

    assert seen == [1]
    holding(lock)  # free again


async def test_another_card_and_a_remote_box_wait_for_no_process(holding):
    holding(_the_lock_of(RUN))

    assert await _attempt(RunJobInput(project="p", issue="#2", sandbox="worktree")) == ["worked"]
    assert await _attempt(RunJobInput(project="p", issue="#1", sandbox="fargate")) == ["worked"]


async def test_a_state_directory_that_holds_no_lock_leaves_one_process_as_it_was(monkeypatch,
                                                                                 tmp_path):
    (tmp_path / "a-file").write_text("")
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "a-file"))

    assert await _attempt(RUN) == ["worked"]


# ── the toolbox's staging ────────────────────────────────────────────────────────────────────────

def test_a_boot_leaves_the_staging_another_process_fills_and_cleans_an_abandoned_one(
        baked, tmp_path, holding):  # noqa: F811 — the fixture
    live = tmp_path / "live"
    filled, older = live / ".toolbox-staging-other", live / ".toolbox-staging-7"
    for staging in (filled, older):  # `older` as a release before the lock left it
        staging.mkdir(parents=True)
        (staging / "codex").write_text("half")
    other = holding(f"{filled}.lock")

    toolbox.populate(source=baked, live=live)

    assert (filled / "codex").read_text() == "half", "another process's staging was removed"
    assert not older.exists()
    assert (live / "codex").read_text() != "half"

    other.kill()
    toolbox.populate(source=baked, live=live, force=True)

    assert not list(live.glob(".toolbox-staging-*")), "an abandoned staging or its lock was left"


def test_no_two_boots_stage_under_one_name(baked, tmp_path, monkeypatch):  # noqa: F811
    """Two containers can run their worker under the same process id."""
    names: list[str] = []
    copy = toolbox._copy
    monkeypatch.setattr(toolbox, "_copy", lambda entry, target: (
        names.append(target.parent.name), copy(entry, target)))

    toolbox.populate(source=baked, live=tmp_path / "live")
    toolbox.populate(source=baked, live=tmp_path / "live", force=True)

    assert len(set(names)) == 2


def test_a_lock_file_whose_boot_died_before_it_copied_goes_and_a_new_one_stays(
        baked, tmp_path):  # noqa: F811
    live = tmp_path / "live"
    live.mkdir()
    old, new = live / ".toolbox-staging-old.lock", live / ".toolbox-staging-new.lock"
    for lock in (old, new):
        lock.write_text("")
    os.utime(old, (1, 1))

    toolbox.populate(source=baked, live=live)

    assert not old.exists() and new.exists()


def test_a_volume_that_holds_no_lock_still_gets_its_toolbox(baked, tmp_path, monkeypatch):  # noqa: F811
    class _NoLock:
        def __init__(self, path) -> None:
            self.path = str(path)

        def acquire(self, timeout=None) -> None:
            raise OSError("Function not implemented")

    monkeypatch.setattr(toolbox, "lock_for", _NoLock)
    live = tmp_path / "live"
    left = live / ".toolbox-staging-7"
    left.mkdir(parents=True)

    toolbox.populate(source=baked, live=live)

    assert (live / "codex").is_file() and not left.exists()


# ── a cancel as the work starts ─────────────────────────────────────────────────────────────────

async def test_a_cancel_that_meets_the_work_starting_never_lets_go_of_a_box_at_work():
    """Whichever comes first wins whole: the work starts and keeps the box, or it does not start."""
    started = acts._CardBox("p", "1")
    await started.take(0)
    assert started.claim()
    started.release_if_unclaimed()
    with pytest.raises(AssertionError):
        _Process(_the_lock_of(RUN))     # still held
    started.release()

    cancelled = acts._CardBox("p", "1")
    await cancelled.take(0)
    meets: list[bool] = []

    class _Meets:
        """The work tries to start the moment the cancel has looked."""

        def __init__(self, real) -> None:
            self.real = real

        def __enter__(self):
            return self.real.__enter__()

        def __exit__(self, *exc):
            self.real.__exit__(*exc)
            if not meets:
                meets.append(False)
                meets[0] = cancelled.claim()

    cancelled._mutex = _Meets(cancelled._mutex)
    cancelled.release_if_unclaimed()

    assert meets == [False], "the work started on a box that was let go"
