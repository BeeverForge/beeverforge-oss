"""ONE REFRESH OF THE CODE MAP, AND THE TIME IT HAS.

A merge makes every concept that cites a changed file stale, and the refresh re-authors each with an
agent pass: up to the project's budget of them (`okf_concept_budget`), one after another. The budget
bounds how MANY. Nothing bounded how LONG: an agent pass carries the agent's own wall, which is
hours, and the refresh publishes everything in one commit at its end. So a round with a few passes
to make ran to its activity's limit, was cancelled, and lost what it had written — and the next
round began the same list again (twice in one morning on a deployment, ten minutes each).

So the round knows its own time, and everything that spends it asks:

  `Round`     when the authoring must stop (`left`), one pass's own bound (`passing`), the step it
              is on (`at`, for the heartbeat and the log), and whether it was given up (`give_up`).
  `running`   installs it for the refresh's thread, as `product/stop.holding` does for a turn, so
              the authoring deep inside asks `current()` with no parameter threaded to it. A
              job's own authoring and a shell's onboarding run outside a round, unbounded as
              before; the worker's onboarding runs in one as long as its own ceiling, so a run the
              engine gave up on ends its pass (`onboard._passes_end_with`).
  `alone`     one refresh of a project at a time, in a checkout of its own (`cache_key`).

WHAT IS NOT REACHED IS NOT LOST: the renewal records each concept it left as a `stale` gap, and
publishes what it did finish. The next round goes on from there.
"""

from __future__ import annotations

import logging
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta

log = logging.getLogger("beeverforge.knowledge.rounds")

#: The limit of one refresh on the worker (its activity's `start_to_close_timeout`). It holds no
#: lane: a job ends at its merge and the refresh runs on its own.
ROUND_CEILING = timedelta(minutes=35)
#: How long the worker may go without saying the refresh is alive before the engine calls it lost.
ROUND_HEARTBEAT = timedelta(minutes=2)
#: How often it says so.
HEARTBEAT_EVERY_SECONDS = 20.0

#: What the refresh keeps of its limit for everything that is not authoring: surveying the tree,
#: publishing, and the product's system layer after it.
_KEPT_FOR_THE_REST_SECONDS = 10 * 60
#: The longest one agent pass may take. Well under the round's time, so a pass that is stuck costs
#: its own module this round and never the others.
PASS_SECONDS = 10 * 60
#: With less than this left a pass is not begun: it would be killed before it could answer, and be
#: paid for all the same.
PASS_FLOOR_SECONDS = 2 * 60

#: How long a refresh waits for another of the same project before it says so and is tried again.
WAIT_FOR_THE_OTHER_SECONDS = 60.0


class PassOutOfTime(TimeoutError):
    """One agent pass did not answer in its time, and was ended with everything it had started."""


class GivenUp(RuntimeError):
    """Nobody is waiting for this refresh any more: its activity was cancelled or timed out."""


def authoring_seconds(limit: timedelta) -> float:
    """How long a refresh under `limit` may author for. Derived from the limit it was GIVEN, never
    a second number beside it: a job begun before the refresh left it still gives ten minutes."""
    total = limit.total_seconds()
    return max(total / 2, total - _KEPT_FOR_THE_REST_SECONDS)


class Round:
    """One refresh's time. Read from its thread; `give_up` is called from the activity's loop."""

    def __init__(self, seconds: float, *, pass_seconds: float = PASS_SECONDS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._ends = clock() + seconds
        self._pass_seconds = pass_seconds
        self._gone = threading.Event()
        self._lock = threading.Lock()
        self._stop = None               # the running pass's, so `give_up` ends it
        self._since = clock()
        #: the step the refresh is on, in words — its heartbeat, and the cause of a refresh that
        #: was stopped at its limit
        self.step = "starting"
        #: a pass was not begun because the time was gone
        self.ran_out = False

    def at(self, step: str) -> None:
        """The refresh goes on to `step`; the one before it is logged with what it took."""
        now = self._clock()
        log.info("BEEVERFORGE_KNOWLEDGE_ROUND %s took %.0fs", self.step, now - self._since)
        self.step, self._since = step, now

    def left(self) -> float:
        """The seconds the authoring still has: 0 once given up."""
        return 0.0 if self._gone.is_set() else max(0.0, self._ends - self._clock())

    def room_for_a_pass(self) -> bool:
        if self.left() >= min(PASS_FLOOR_SECONDS, self._pass_seconds):
            return True
        self.ran_out = True
        return False

    def check(self) -> None:
        """Raise when nobody is waiting any more. Asked before anything is published."""
        if self._gone.is_set():
            raise GivenUp("the refresh was given up before it published")

    def give_up(self) -> None:
        """End the pass in flight, begin no other, publish nothing."""
        self._gone.set()
        with self._lock:
            stop = self._stop
        if stop is not None:
            stop.request("its refresh was given up")

    @contextmanager
    def passing(self, box, workspace) -> Iterator[None]:
        """One agent pass in `box`, ended with every process it started when its time is up.

        THROUGH THE BOX'S OWN STOP (`sandbox/stopping.Stop`), lent for this pass alone: the harness
        picks its wall by the phase, and the phase these passes run in has the builder's, so a
        timeout handed down would be a new argument on every harness."""
        from beeverforge.adapters.sandbox.stopping import Stop
        from beeverforge.adapters.sandbox.worktree import tmpdir_of

        stop = Stop()
        stop.lent = True
        with self._lock:
            self._stop = stop
        seconds = min(self._pass_seconds, self.left())
        bell = threading.Timer(seconds, stop.request, args=("its time ran out",))
        bell.daemon = True
        before = getattr(box, "stop", None)
        box.stop = stop
        bell.start()
        try:
            yield
        finally:
            bell.cancel()
            box.stop = before
            with self._lock:
                self._stop = None
            shutil.rmtree(tmpdir_of(workspace, stop), ignore_errors=True)
        if stop.requested:
            raise PassOutOfTime(f"the agent pass did not answer in {seconds:.0f}s and was ended")


_CURRENT: ContextVar[Round | None] = ContextVar("beeverforge_knowledge_round", default=None)


def current() -> Round | None:
    """The round this thread runs inside, or None (a job's own authoring, a shell's onboarding)."""
    return _CURRENT.get()


@contextmanager
def running(round_: Round) -> Iterator[Round]:
    token = _CURRENT.set(round_)
    try:
        yield round_
    finally:
        _CURRENT.reset(token)


def bounded(ask: Callable[[str], str], box, workspace) -> Callable[[str], str]:
    """`ask`, held to the round it is called in; outside one, exactly `ask`."""
    def within(prompt: str) -> str:
        round_ = current()
        if round_ is None:
            return ask(prompt)
        with round_.passing(box, workspace):
            return ask(prompt)

    return within


def at(step: str) -> None:
    """Say the step the running refresh is on. Nothing outside one."""
    round_ = current()
    if round_ is not None:
        round_.at(step)


def check() -> None:
    round_ = current()
    if round_ is not None:
        round_.check()


def cache_key(project_name: str) -> str:
    """The refresh's own repository-cache key, never the project's, which the jobs' worktrees are
    cut from. The refresh stages the bundle INSIDE the checkout it maps and runs beside the next
    job: on the shared key, a job's sync replaced the tree under it, and what it wrote landed in the
    job's."""
    return f"{project_name}-knowledge"


@contextmanager
def alone(project_name: str) -> Iterator[None]:
    """One refresh of a project at a time, for the threads and processes of this machine: the
    schedule's tick, a merge's, and a retry beside an attempt that has not let go yet."""
    from beeverforge.runtime.repo_cache import RepoCache
    from beeverforge.util.filelock import Waited, lock_beside

    lock = lock_beside(RepoCache().root / f"{cache_key(project_name)}.refresh")
    try:
        lock.acquire(timeout=WAIT_FOR_THE_OTHER_SECONDS)
    except Waited as exc:
        raise RuntimeError(f"another refresh of {project_name}'s code map is still "
                           f"running") from exc
    try:
        yield
    finally:
        lock.release()


__all__ = ["PASS_SECONDS", "ROUND_CEILING", "ROUND_HEARTBEAT", "GivenUp", "PassOutOfTime",
           "Round", "alone", "at", "authoring_seconds", "bounded", "cache_key", "check", "current",
           "running"]
