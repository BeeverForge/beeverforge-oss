"""A STOP THAT REACHES THE WORK, NOT ONLY ITS WORKFLOW (#44).

`stop` terminates a job's workflow. The job's work is not there: `run_job` runs the blocking
`JobRunner` in a worker thread (`asyncio.to_thread`), and a Python thread cannot be cancelled. So
on a deployment a stopped job went on through its agent pass and, 46 minutes later, opened a pull
request, merged it and said "Merged" on the stopped card, while the slot it had freed ran another
card of the same repository.

`Stop` is the one object both halves hold. The activity's heartbeat loop, which is awake, calls
`request` when the engine says the workflow is gone. That sets a flag the runner thread checks
before each step that reaches the forge or the board (`JobRunner._unless_stopped`, which raises
`JobStopped`), and kills what the job's box started, so the agent pass in flight ends now instead
of at its four-hour wall.

THE RUNNER ALSO ASKS THE ENGINE ITSELF before each of those steps (`confirm`, review of #453). The
heartbeat loop hears a terminate only when a heartbeat reaches the server, and temporalio throttles
heartbeats to `min(0.8 × heartbeat_timeout, max_heartbeat_throttle_interval)` — 60 s with the
job's 120 s timeout and the SDK's default (temporalio 1.35, `worker/_worker.py`). A runner whose
agent finished inside that minute would publish; `ask`, set by the heartbeat loop, closes it.

WHAT IS KILLED, AND WHY TWO WAYS (review of #453, measured). A process group alone does not hold
a job's processes: a background child outlives the command that started it (`npm run dev &`), and
a descendant that starts a session of its own leaves the group altogether (`setsid`, Node's
`spawn(..., {detached: true})`, a browser launcher). Claude Code is one: measured on this machine
(claude 2.1.317, started in a group of its own as the box starts it), every Bash tool command ran
with `pid == pgid == sid`, a session of its own, outside the harness's group. So:

- A GROUP STAYS ADOPTED UNTIL IT IS EMPTY, not until its leader returns (`settle`).
  `os.killpg(pgid, 0)` raising `ProcessLookupError` is the moment to let it go: a group id cannot
  be handed to anybody else while any member of it lives.
- EVERY PROCESS THE JOB STARTED CARRIES `MARK` IN ITS ENVIRONMENT (`MARK_VAR=<this stop's mark>`,
  set by the box), which every descendant inherits through `setsid` and a detached spawn alike;
  `request` kills each process whose `/proc/<pid>/environ` carries it. It reaches the agent's own
  tool commands: measured with claude 2.1.317 and `BEEVERFORGE_JOB_MARK` set in its environment, a
  Bash tool command it ran saw the variable (`env | grep -c` gave 1) while being its own session
  leader (`pid == sid == pgid`), out of the group's reach. LINUX ONLY: elsewhere there
  is no `/proc` to read, and the stop degrades to the group kill. Not airtight even on Linux: a
  process started with a cleared environment (`env -i`) drops the mark, and only a per-job cgroup
  would hold that one — which a worker without cgroup delegation cannot create.

ONE COMMAND IS ENDED WITHOUT THE JOB (#455, `Started`). What an agent's pass leaves running has to
be gone before the job's next step, and what `setup:` started (a database the gates need) has to
stay, so each command also carries a mark of its own (`COMMAND_VAR`), and ending one kills its
group and the processes that carry that mark, under the same two reaches and the same limits.

THREAD-SAFE BY ONE LOCK, and the lock is what closes the race: a box that starts a command after
the stop was requested is killed the moment it adopts it, so no command started between the stop
and the runner's next check outlives it.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import threading
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("beeverforge.sandbox.stopping")

#: The variable a job's box puts in each command's environment, valued with its stop's `mark`.
MARK_VAR = "BEEVERFORGE_JOB_MARK"

#: …and the one it puts beside it, valued with the mark of that command alone (`Started`).
COMMAND_VAR = "BEEVERFORGE_COMMAND_MARK"

#: How many sweeps of `/proc` a stop makes at most: one finds what runs, and the next ones find a
#: child forked while the first was reading. Bounded, because a sweep that kept finding processes
#: would be a fork bomb, and the stop must return.
_SWEEPS = 8


class JobStopped(BaseException):
    """The job was stopped by a person, and this step was not taken.

    A `BaseException`, NOT an `Exception`, and deliberately. The runner's best-effort writes —
    `_preserve_for_hold`, `_preserve_partial`, `_say_on_ticket`, the knowledge gate — catch
    `Exception` and carry on; a stop they swallowed would carry on to the push or the comment it
    exists to prevent. It leaves through `run()`'s `finally`, which removes the worktree."""

    def __init__(self, step: str, why: str = "") -> None:
        self.step = step
        self.why = why
        super().__init__(f"the job was stopped before `{step}`" + (f" ({why})" if why else ""))


def _kill_group(pgid: int) -> None:
    try:
        os.killpg(pgid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        # gone already (it finished, or another stop got there first): nothing left to end
        pass


def _groups_gone(groups: list[int]) -> bool:
    """Nothing in any group the kill signalled is still running, within the bound (`_all_gone`'s).
    A ZOMBIE IS NOT RUNNING: a killed command stays in its group until its parent reaps it, and it
    holds no file and runs nothing (`_running`)."""
    for _ in range(_GONE_CHECKS):
        if not any(_group_running(g) for g in groups):
            return True
        _pause()
    return not any(_group_running(g) for g in groups)


def _group_running(pgid: int) -> bool:
    """A process of group `pgid` is still running. Read from `/proc/<pid>/stat` where there is one
    (the state and the group follow the command's closing parenthesis); elsewhere, the group not
    being empty."""
    if not sys.platform.startswith("linux") or not _PROC.is_dir():
        return not _group_is_empty(pgid)
    for entry in _PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            stat = (entry / "stat").read_text()
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) > 2 and fields[2] == str(pgid) and fields[0] not in ("Z", "X"):
            return True
    return False


def _group_is_empty(pgid: int) -> bool:
    """No process is left in group `pgid` — the only moment its id may be let go of."""
    try:
        os.killpg(pgid, 0)
    except ProcessLookupError:
        return True
    except PermissionError:
        return False  # somebody lives in it: not ours to signal, and not empty
    return False


_PROC = Path("/proc")


def _marked(needle: bytes) -> set[int]:
    """The pids whose environment carries `needle` (`NAME=value`), read from `/proc`. Empty where
    there is no `/proc`. A process that went, or that is not this user's, is passed over."""
    if not sys.platform.startswith("linux") or not _PROC.is_dir():
        return set()
    found = set()
    me = os.getpid()
    for entry in _PROC.iterdir():
        if not entry.name.isdigit() or int(entry.name) == me:
            continue
        try:
            environ = (entry / "environ").read_bytes()
        except OSError:
            continue
        if needle in environ.split(b"\0"):
            found.add(int(entry.name))
    return found


def _kill_marked(needle: bytes) -> bool:
    """SIGKILL every process carrying `needle`, sweeping again while a sweep finds a new one.
    Answers whether the kill FINISHED CLEAN (review of #504): a sweep found nothing new, and every
    process it killed is gone (`_all_gone`). False when the sweeps ran out still finding processes,
    or one it killed is still running past the bound."""
    killed: set[int] = set()
    for _ in range(_SWEEPS):
        fresh = _marked(needle) - killed
        if not fresh:
            return _all_gone(killed)
        for pid in fresh:
            try:
                os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
        killed |= fresh
    log.warning("BEEVERFORGE_JOB_STOP_SWEEPS a stop swept /proc %s times and was still finding "
                "processes of the job; what started after the last sweep was not killed", _SWEEPS)
    return False


#: How many times, and how far apart, a kill looks for what it killed to be gone: SIGKILL is sent,
#: not waited for, and a process in uninterruptible sleep outlives it for a while. Bounded at about
#: five seconds; module values, so a test replaces the pause.
_GONE_CHECKS = 100
_GONE_PAUSE = 0.05


def _pause() -> None:
    threading.Event().wait(_GONE_PAUSE)


def _running(pid: int) -> bool:
    """`pid` is still a running process: its `/proc` entry is there and it is not a zombie (which
    holds no file and runs nothing)."""
    try:
        status = (_PROC / str(pid) / "status").read_text()
    except OSError:
        return False
    state = next((line.split()[1] for line in status.splitlines() if line.startswith("State:")),
                 "")
    return state not in ("Z", "X")


def _all_gone(pids: set[int]) -> bool:
    """Every one of `pids` has stopped running, within the bound."""
    for _ in range(_GONE_CHECKS):
        if not any(_running(pid) for pid in pids):
            return True
        _pause()
    return not any(_running(pid) for pid in pids)


def holders(path: Path) -> set[int]:
    """The pids of the processes this user can read that hold `path` open (`/proc/<pid>/fd`). A
    git writing the index holds its `index.lock` open until it renames it; a git that was killed
    holds nothing. A process of another user is not readable and not counted — the job's own
    processes run as this user on the worktree box."""
    if not sys.platform.startswith("linux") or not _PROC.is_dir():
        return set()
    want = str(path)
    found = set()
    for entry in _PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            fds = list((entry / "fd").iterdir())
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink(fd) == want:
                    found.add(int(entry.name))
                    break
            except OSError:
                continue
    return found


class Stop:
    """The flag a job's runner checks, the process groups its box started, and the mark its
    commands carry."""

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._groups: set[int] = set()
        self.why = ""
        #: This job's own value of `MARK_VAR`: random, so no other job's process carries it.
        self.mark = uuid.uuid4().hex
        #: LENT, NOT A JOB'S: a stop a caller lends to one command at a time (a product turn's,
        #: `product/stop.py`), on a view other turns of the product may share. Its commands get a
        #: temporary directory named by its mark (`worktree.tmpdir_of`), so two turns on one
        #: shared view do not remove each other's.
        self.lent = False
        #: The engine's answer, asked from the runner's thread (`confirm`): a reason when the
        #: job's workflow is no longer running, None while it is or when the engine cannot say.
        #: Set by the activity's heartbeat loop; None asks nothing.
        self.ask: Callable[[], str | None] | None = None
        #: The attempt ended without a person ending the job (#259): its activity timed out and
        #: the job's workflow is still running. Killed like a stop, but what the agent wrote is
        #: committed and pushed to the job's branch before the worktree goes (`keeping`). A later
        #: request that keeps nothing (a person's stop) clears it.
        self.keep = False
        self._keeping = False
        #: Held by `request` from before the flag is set until its last kill is done, and taken by
        #: `keeping` before the window opens (#259, found on main's CI after #503): the kill sweeps
        #: `/proc` for this job's mark up to `_SWEEPS` times, and the keep's own commands carry the
        #: mark, so a window opened during the sweep had its `git commit` killed and the work was
        #: lost with the worktree.
        self._killing = threading.Lock()
        #: Whether the last kill finished clean (`_kill_marked`, `_groups_gone`): nothing the job
        #: started is still running. The keep reads it before it clears a lock a killed git left.
        self.kill_clean = False
        #: WHAT ENDS THE JOB WHERE THIS HOST'S KILL DOES NOT REACH (#506): set by a box whose
        #: commands run elsewhere (the container box), answers whether nothing of the job is left
        #: there. Asked by `keeping`, on the runner's thread: it may wait on a daemon, and
        #: `request` runs on the loop every heartbeat of the worker beats on.
        self.inside: Callable[[], bool] | None = None

    def groups(self) -> set[int]:
        """The process groups this stop holds now: what was started under it and has not ended."""
        with self._lock:
            return set(self._groups)

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    def confirm(self) -> bool:
        """Whether the job is stopped, asking the engine when the heartbeat has not said so yet —
        and requesting the stop when it answers that the workflow is gone."""
        if self.requested:
            return True
        ask = self.ask
        why = ask() if ask is not None else None
        if why:
            self.request(why)
        return self.requested

    def env(self) -> dict[str, str]:
        """What a job's box adds to each command's environment."""
        return {MARK_VAR: self.mark}

    def request(self, why: str = "", *, keep: bool = False) -> None:
        """End the work: set the flag, kill every group adopted so far and every process carrying
        this job's mark. Idempotent — the first reason stays, and a second call only kills again
        what is still there.

        `keep` (#259): the attempt ended and the job did not — keep what the agent wrote
        (`keeping`). Only the first request can ask for it; a request that keeps nothing clears
        it, so a person's stop arriving after a timeout publishes nothing."""
        with self._killing:
            with self._lock:
                if not self._event.is_set():
                    self.why = why
                    self.keep = keep
                    self._event.set()
                elif not keep:
                    self.keep = self._keeping = False  # a person's stop closes an open window too
                groups = list(self._groups)
            self.kill_clean = self._kill_all(groups)

    def _kill_all(self, groups: list[int]) -> bool:
        """Kill `groups` and every process carrying the job's mark; whether it finished clean."""
        for pgid in groups:
            _kill_group(pgid)
        marked = _kill_marked(f"{MARK_VAR}={self.mark}".encode())
        return marked and _groups_gone(groups)

    def end_the_job(self) -> bool:
        """End everything the job started, with no stop requested: for a job that parks because an
        agent could not be ended (#455), before it commits what is on disk (#506). Whether nothing
        of it is still running; what runs out of this kill's reach (`inside`) is asked outside
        `_killing`, as `keeping` asks it."""
        with self._killing:
            with self._lock:
                groups = list(self._groups)
            self.kill_clean = self._kill_all(groups)
        ended = self.inside is None or self.inside()
        with self._killing:
            self.kill_clean = self.kill_clean and ended
            return self.kill_clean

    def adopt(self, proc: subprocess.Popen) -> None:
        """A command the box just started in its own group (`process_group=0`, so its pid is its
        group id). Killed at once when the stop is already requested."""
        with self._lock:
            self._prune()
            if not self._event.is_set() or self._keeping:
                self._groups.add(proc.pid)
                return
        _kill_group(proc.pid)

    @property
    def keeping_now(self) -> bool:
        """Inside `keeping`: the runner is committing and pushing what the attempt wrote."""
        return self._keeping

    def still_keeping(self) -> bool:
        """Inside `keeping`, whether the push may still go: ASKS THE ENGINE (review of #503).
        Nothing else can deliver a person's stop here — the heartbeat loop has handled its one
        cancellation and beats no more — so a workflow that is no longer running (a person stopped
        the job while its timed-out attempt was keeping) closes the window through `request`,
        which keeps nothing. An engine that cannot say leaves the window open: the workflow was
        running when the timeout was read, and the push is the job's own branch."""
        if not self._keeping:
            return False
        ask = self.ask
        why = ask() if ask is not None else None
        if why:
            self.request(why)
        return self._keeping

    @contextmanager
    def keeping(self) -> Iterator[bool]:
        """The window in which a timed-out attempt's runner keeps its work (#259): the commands
        it starts run instead of being killed on adoption, and its publishing checks let the push
        through. Yields whether there is anything to keep — False for a stop that keeps nothing,
        and then the window does not open.

        NOT BEFORE THE KILL IS OVER (`_killing`): the keep's commands carry the job's mark, and a
        sweep still running would kill them. Nor before what runs out of its reach was ended too
        (`inside`, #506), whose answer is part of whether the kill finished clean."""
        with self._killing:
            inside = self.inside if self.keep else None
        ended = inside is None or inside()
        with self._killing, self._lock:
            self.kill_clean = self.kill_clean and ended
            self._keeping = self.keep
        try:
            yield self._keeping
        finally:
            with self._lock:
                self._keeping = False

    def settle(self, proc: subprocess.Popen) -> None:
        """The command returned. Its group is let go of only once it is EMPTY: a child it left
        running in the background is still the job's, and still killed by a stop."""
        with self._lock:
            if _group_is_empty(proc.pid):
                self._groups.discard(proc.pid)
            self._prune()

    def _prune(self) -> None:
        """Let go of every group that has emptied since (under the lock)."""
        self._groups = {g for g in self._groups if not _group_is_empty(g)}

    def end(self, proc: subprocess.Popen, needle: str) -> bool:
        """Kill what `proc` started and the job has not let go of: its group, and every process
        whose environment carries `needle`. Whether nothing of it is still running.

        THE GROUP ONLY WHILE IT IS ADOPTED: one let go of was empty, and its id may since be
        somebody else's. The leader is reaped here, because a killed one nobody waited for keeps
        its group from reading as empty where there is no `/proc`."""
        with self._lock:
            held = proc.pid in self._groups
            if held:
                _kill_group(proc.pid)
        marked = _kill_marked(needle.encode())
        try:
            proc.wait(timeout=_GONE_CHECKS * _GONE_PAUSE)
        except subprocess.TimeoutExpired:
            return False
        gone = not held or _groups_gone([proc.pid])
        with self._lock:
            self._prune()
        return marked and gone


class Started:
    """One command of a stoppable box, which can be ended without ending the job (#455)."""

    def __init__(self, stop: Stop) -> None:
        self._stop = stop
        self.mark = uuid.uuid4().hex
        self.proc: subprocess.Popen | None = None

    def env(self) -> dict[str, str]:
        """What the box adds to this command's environment: the job's mark and its own."""
        return {**self._stop.env(), COMMAND_VAR: self.mark}

    def end(self) -> bool:
        """End everything the command started; whether nothing of it is still running."""
        return self.proc is None or self._stop.end(self.proc, f"{COMMAND_VAR}={self.mark}")


def own_group(stop: Stop | None) -> dict[str, int]:
    """The `Popen` keyword that puts a stoppable box's command in a group of its own — nothing for
    a box that carries no stop, which keeps today's behaviour (see `base.run_and_stream`)."""
    return {"process_group": 0} if stop is not None else {}


@contextmanager
def adopted(stop: Stop | None, proc: subprocess.Popen) -> Iterator[None]:
    """`proc`'s group belongs to `stop` while the block runs, and after it for as long as anything
    is left in it."""
    if stop is None:
        yield
        return
    stop.adopt(proc)
    try:
        yield
    finally:
        stop.settle(proc)
